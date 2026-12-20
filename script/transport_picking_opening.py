"""Local validation by default. Only explicit --apply can stop a target service."""
import argparse
import ast
import configparser
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
from typing import NamedTuple
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'addons'
PLAN = json.loads(Path(__file__).with_name('picking_opening_baseline.json').read_text())
NEW = PLAN['candidate']
OLD = {
    'ya_so_picking_list': ['19.0.1.0.0', 7, '489a5a326591c50c960fc08f92b3cf5f895cbbdc4bf1cb18cae90565a4b0cba0'],
    'ya_initial_balance': ['19.0.1.9.0', 25, 'd02edacad986a8752eaef8510c4d34935951efc57999723386a4364937fbb47b'],
}


class Target(NamedTuple):
    db: str
    role: str
    service: str
    port: int
    home: Path
    config: str
    data: Path

    @property
    def live(self):
        return self.home / 'extra-addons'

    @property
    def python(self):
        return str(self.home / 'venv/bin/python3')

    @property
    def paths(self):
        return f'--addons-path={self.home}/odoo/addons,{self.live}'


DEV = Target('uat-03-data', 'odoo_dev', 'odoo-uat03', 8083, Path('/opt/odoo-dev'),
             '/etc/odoo-dev.conf', Path('/var/lib/odoo-dev'))
STAGE = Target('uat-02', 'odoo_staging', 'odoo-uat02', 8079, Path('/opt/odoo-uat02'),
               '/etc/odoo-staging.conf', Path('/var/lib/odoo-staging'))
TARGETS = {'dev': DEV, 'staging': STAGE}


def need(ok, reason):
    if not ok:
        raise RuntimeError('STOP ' + reason)


def inspect_source(root, expected):
    for name in OLD:
        folder = root / name
        need(not folder.is_symlink(), str(folder))
        if name not in expected:
            need(not folder.exists(), 'unexpected ' + name)
            continue
        need(folder.is_dir(), 'missing ' + name)
        digest = hashlib.sha256()
        count = 0
        for f in sorted(folder.rglob('*')):
            need(not f.is_symlink(), str(f))
            if f.is_dir() or '__pycache__' in f.parts or f.suffix == '.pyc':
                continue
            need(f.is_file(), str(f))
            data = f.read_bytes()
            digest.update(f'{hashlib.sha256(data).hexdigest()}  {f.relative_to(root)}\n'.encode())
            count += 1
            if f.suffix == '.py':
                compile(data, str(f), 'exec')
            if f.suffix == '.xml':
                ElementTree.fromstring(data)
        meta = ast.literal_eval((folder / '__manifest__.py').read_text())
        need([meta['version'], count, digest.hexdigest()] == expected[name], 'source ' + name)
        need(all((folder / f).is_file() for f in meta['data']), 'manifest ' + name)
        if expected == NEW:
            need(meta.get('pre_init_hook') == 'check_database', 'hook ' + name)


def source_check():
    need(set(NEW) == set(OLD) and sum(v[1] for v in NEW.values()) == 32, 'candidate scope')
    tables = PLAN['tables']
    need(len(tables) == len(set(tables)) == 99 and
         all(re.fullmatch('[a-z0-9_]+', t) for t in tables), 'transaction tables')
    inspect_source(SOURCE, NEW)
    print('SOURCE_OK', {k: v[0] for k, v in NEW.items()}, flush=True)


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def query(t, sql):
    return run('runuser', '-u', t.role, '--', 'env', 'PGOPTIONS=-c default_transaction_read_only=on',
               'psql', '-XAtw', '-v', 'ON_ERROR_STOP=1', '-U', t.role, '-d', t.db, '-c', sql)


def config_check(t):
    cfg = configparser.ConfigParser(interpolation=None)
    need(Path(t.config).resolve() == Path(t.config), 'config path')
    cfg.read(t.config)
    opts = cfg['options']
    need(opts.get('db_user') == t.role and opts.get('data_dir') == str(t.data), 'config isolation')
    need(opts.get('db_host', 'False') in ('False', '', '/var/run/postgresql') and
         opts.get('db_port', 'False') in ('False', '', '5432'), 'local database endpoint')
    need(opts.get('db_name', 'False') in ('False', '', t.db), 'config database')


def runtime(t):
    config_check(t)
    pid = run('systemctl', 'show', t.service, '-p', 'MainPID', '--value')
    need(int(pid) > 0 and run('systemctl', 'is-active', t.service) == 'active', 'inactive')
    need(run('systemctl', 'show', t.service, '-p', 'User', '--value') == t.role, 'service user')
    argv = Path(f'/proc/{pid}/cmdline').read_bytes().decode().split('\0')
    need(argv[0] == t.python and str(t.home / 'odoo/odoo-bin') in argv and
         t.config in argv and argv.count('-d') == 1 and argv[argv.index('-d')+1] == t.db and
         f'--db-filter=^{t.db}$' in argv and t.paths in argv and
         f'--http-port={t.port}' in argv, 'runtime command')
    run('runuser', '-u', t.role, '--', t.python, '-B', '-c', 'import openpyxl,xlsxwriter,reportlab')
    return pid


def counts(t, with_addons):
    tables = list(PLAN['tables'])
    if with_addons:
        tables += ['ya_opening_' + s for s in
                   'run item receipt cash dp allocation market continuation continuation_line check'.split()]
    rows = query(t, ' UNION ALL '.join(f"SELECT '{s}',count(*) FROM public.{s}" for s in tables))
    result = {key: int(value) for key, value in (row.split('|') for row in rows.splitlines())}
    need(set(result) == set(tables), 'incomplete transaction snapshot')
    if t == STAGE:
        need(not any(result.values()), 'staging contains transactions')
    return result


def baseline(t, after):
    expected = NEW if after else (OLD if t == DEV else {})
    need(t.live.resolve() == t.live and t.live.is_dir() and t.data.resolve() == t.data,
         'isolated paths')
    inspect_source(t.live, expected)
    need(query(t, "SELECT current_database(),current_user,current_setting('is_superuser')") ==
         f'{t.db}|{t.role}|off', 'database role')
    need(query(t, "SELECT value FROM ir_config_parameter WHERE key='ya.design_b.enabled'") == '1',
         'Design B')
    need(query(t, "SELECT count(*),md5(string_agg(name||latest_version,',' order by name)) "
               "FROM ir_module_module WHERE state='installed' AND name NOT IN "
               "('ya_initial_balance','ya_so_picking_list')") == '128|91800da08fd5bad58e21699d4f88624c',
         'base modules')
    rows = query(t, "SELECT name,latest_version,state FROM ir_module_module WHERE "
                 "state IN ('to install','to upgrade','to remove') OR "
                 "name IN ('ya_initial_balance','ya_so_picking_list')")
    need(sorted(rows.splitlines()) == sorted(f'{k}|{v[0]}|installed' for k, v in expected.items()),
         'module state/version')
    if not expected:
        need(query(t, "SELECT count(*) FROM pg_tables WHERE schemaname='public' AND "
                   "(tablename ~ '^ya_opening_' OR tablename='ya_so_pick')") == '0', 'stale tables')
    if after:
        need(query(t, "SELECT count(*) FROM ir_model_data WHERE module IN "
                   "('ya_initial_balance','ya_so_picking_list') AND model='ir.ui.menu'") == '11',
             'menu registry')
    return counts(t, bool(expected))


def idle(t):
    need(query(t, "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
               "AND pid<>pg_backend_pid()") == '0', 'other database connections')


def backup(t, dest):
    store = t.data / 'filestore' / t.db
    need(store.is_dir() and store.resolve() == store, 'filestore')
    blobs = query(t, "SELECT DISTINCT store_fname FROM ir_attachment WHERE store_fname IS NOT NULL")
    for ref in blobs.splitlines():
        need(re.fullmatch('[a-f0-9]{2}/[a-f0-9]{40}', ref) and ref[:2] == ref[3:5], 'attachment name')
        blob = store / ref
        need(blob.resolve() == blob and blob.is_file(), 'missing attachment')
        with blob.open('rb') as handle:
            need(hashlib.file_digest(handle, 'sha1').hexdigest() == blob.name, 'attachment content')
    dump = dest / 'database.dump'
    with dump.open('xb') as out:
        subprocess.run(['runuser', '-u', 'postgres', '--', 'pg_dump', '-w', '-Fc', '-d', t.db],
                       stdout=out, check=True)
    need('TABLE DATA public ir_module_module' in run('pg_restore', '-l', dump), 'dump contents')
    run('pg_restore', '-f', '/dev/null', dump)
    for folder in (store, t.live):
        archive = dest / (folder.name + '.tgz')
        run('tar', '-czf', archive, '-C', folder.parent, folder.name)
        run('tar', '-dzf', archive, '-C', folder.parent)
    files = [dump, *sorted(dest.glob('*.tgz'))]
    (dest / 'SHA256SUMS').write_text(run('sha256sum', *files) + '\n')
    run('sha256sum', '-c', dest / 'SHA256SUMS')
    print('BACKUP_VALIDATED', dest, flush=True)


def verify(t):
    runtime(t)
    snapshot = baseline(t, True)
    page = run('curl', '--noproxy', '*', '-fsS', '--retry', '12', '--retry-connrefused',
               '--retry-delay', '1', '--max-time', '15', f'http://127.0.0.1:{t.port}/web/login?db={t.db}')
    need(re.search("""name=["']login["']""", page), 'login page')
    print('VERIFIED', t.db, flush=True)
    return snapshot


def upgrade_command(t):
    need(t in (DEV, STAGE), 'unknown target')
    return ['runuser', '-u', t.role, '--', t.python, '-B', str(t.home / 'odoo/odoo-bin'),
            '-c', t.config, '-d', t.db, t.paths, f'--db-filter=^{t.db}$', '--data-dir=' + str(t.data),
            '-r', t.role, '--no-http', '--max-cron-threads=0',
            '-u' if t == DEV else '-i', ','.join(NEW), '--stop-after-init']


def apply(t, pid):
    if t == STAGE:
        verify(DEV)
    dest = Path(tempfile.mkdtemp(prefix=f'{t.db}-picking-opening-', dir='/root'))
    work = Path(tempfile.mkdtemp(prefix='.picking-opening-', dir=t.home))
    print('BACKUP_DIR', dest, 'SOURCE_WORK', work, flush=True)
    for name in NEW:
        shutil.copytree(SOURCE / name, work / name, symlinks=True,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for f in [work / name, *(work / name).rglob('*')]:
            need(not f.is_symlink(), 'symlink')
            f.chmod(0o755 if f.is_dir() else 0o644)
    inspect_source(work, NEW)
    need(runtime(t) == pid, 'service changed')
    run('systemctl', 'stop', t.service)
    changed = []
    started = False
    try:
        idle(t)
        before = baseline(t, False)
        backup(t, dest)
        idle(t)
        need(baseline(t, False) == before, 'changed during backup')
        for name in NEW:
            if t == DEV:
                (t.live / name).rename(work / (name + '.old'))
            changed.append(name)
            (work / name).rename(t.live / name)
        inspect_source(t.live, NEW)
        started = True
        subprocess.run(upgrade_command(t), check=True)
        after = baseline(t, True)
        need(all(after[k] == v for k, v in before.items()), 'transaction counts changed')
        run('systemctl', 'start', t.service)
        need(verify(t) == after, 'counts changed on startup')
    except BaseException:
        if started:
            run('systemctl', 'stop', t.service)
            print('MANUAL_RECOVERY_REQUIRED', t.db, dest, work, flush=True)
        else:
            for name in reversed(changed):
                if (t.live / name).exists():
                    (t.live / name).rename(work / (name + '.failed'))
                if t == DEV:
                    (work / (name + '.old')).rename(t.live / name)
            run('systemctl', 'start', t.service)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    for mode in ('source-check', 'check', 'verify', 'apply'):
        modes.add_argument('--' + mode, action='store_true')
    parser.add_argument('--target', choices=TARGETS)
    parser.add_argument('--confirm')
    args = parser.parse_args(argv)
    source_check()
    if not (args.check or args.verify or args.apply):
        need(not args.target and not args.confirm, 'local mode only')
        return
    need(args.target in TARGETS, 'target required')
    t = TARGETS[args.target]
    need(args.confirm == (t.db if args.apply else None), 'confirm exact database for apply only')
    need(os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'erp-19632', 'host/root')
    need(not any(k.startswith('PG') for k in os.environ), 'unexpected PostgreSQL environment')
    if args.verify:
        verify(t)
        return
    with open(__file__, 'rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pid = runtime(t)
        baseline(t, False)
        print('BASELINE_OK', t.db, flush=True)
        if args.apply:
            apply(t, pid)


if __name__ == '__main__':
    main()
