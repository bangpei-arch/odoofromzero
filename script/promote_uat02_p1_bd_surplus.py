#!/usr/bin/env python3
"""Guarded promotion from the reviewed DEV source to isolated staging only.

--source-check is local and makes no external connection.
--check is read-only on erp-19632. --apply creates and validates a quiescent
server-side database and filestore backup before changing source or schema.
A failed database upgrade is not reversible by restoring Python source alone.
"""
import argparse
import ast
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import tempfile
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'script/uat02_staging_promotion_baseline.json'
SERVICE, DATABASE, USER = 'odoo-uat02', 'uat-02', 'odoo_staging'
CORE = Path('/opt/odoo-uat02/odoo')
LIVE = Path('/opt/odoo-uat02/extra-addons')
PYTHON = '/opt/odoo-uat02/venv/bin/python3'
CONFIG = '/etc/odoo-staging.conf'
PATHS = '--addons-path=' + str(CORE / 'addons') + ',' + str(LIVE)
UPDATE = 'ya_sale_production_capacity'
INSTALL = ('ya_kitchen_buffer', 'ya_production_menus', 'ya_packing_surplus')


def need(ok, message):
    if not ok:
        raise RuntimeError('STOP: ' + message)


def run(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def fingerprints(root):
    if not root.exists():
        return None
    need(root.is_dir() and not root.is_symlink(), str(root))
    result = {}
    for path in root.rglob('*'):
        rel = path.relative_to(root)
        if ('__pycache__' in rel.parts or '.git' in rel.parts
                or path.suffix in ('.pyc', '.pyo') or path.name == '.DS_Store'):
            continue
        need(not path.is_symlink(), 'symlink ' + str(path))
        if path.is_file():
            result[rel.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def manifest(path):
    return ast.literal_eval((path / '__manifest__.py').read_text())


def source_check(plan):
    modules = (UPDATE,) + INSTALL
    need(set(plan['candidate']) == set(modules), 'candidate scope')
    need(plan['db'] == DATABASE and plan['installed'].get(UPDATE) == '19.0.1.22.7',
         'baseline database/version')
    need(all(name not in plan['installed'] and plan['before'].get(name) is None for name in INSTALL),
         'unexpected installed/active dependency')
    for name in plan['preserve']:
        need(fingerprints(ROOT/'addons'/name) == plan['before'][name], 'staging guard mismatch '+name)
    available = set(plan['installed']) | set(modules)
    for name in modules:
        path = ROOT / 'addons' / name
        need(fingerprints(path) == plan['candidate'][name], 'candidate fingerprint '+name)
        meta = manifest(path)
        need(set(meta.get('depends', [])) <= available, 'missing dependency '+name)
        for file in meta.get('data', []):
            need((path / file).is_file(), 'missing manifest file '+name+'/'+file)
        for file in path.rglob('*.py'):
            compile(file.read_bytes(), str(file), 'exec')
        for file in path.rglob('*.xml'):
            ElementTree.parse(file)
    cap = ROOT / 'addons' / UPDATE / 'models'
    need(not (cap / 'p3_dev_gate.py').exists(), 'DEV-only gate in candidate')
    need('from . import planning_p1_guard' in (cap/'__init__.py').read_text(), 'P1 import')
    need('design_b_enabled' in (cap/'planning_p1_guard.py').read_text(), 'P1 policy')
    # These standalone historical diagnostics are not in the addon import tree.
    for name in modules:
        for file in (ROOT/'addons'/name).rglob('*.py'):
            if file.name in ('cdc_commitment_diagnostic.py','pck_native_claim_review.py'):
                continue
            content = file.read_text()
            need('uat-03-data' not in content and 'p3_dev_gate' not in content,
                 'DEV selector in '+str(file))
    print('STAGING_PROMOTION_SOURCE_CHECK_PASS', flush=True)


def query(sql):
    return run('runuser','-u',USER,'--','env','PGOPTIONS=-c default_transaction_read_only=on',
               'psql','-XAt','-v','ON_ERROR_STOP=1','-U',USER,'-d',DATABASE,'-c',sql)


def installed():
    rows = query("SELECT name,state,latest_version FROM ir_module_module WHERE state IN "
                 "('installed','to install','to upgrade','to remove') ORDER BY name")
    result = {}
    for row in rows.splitlines():
        name,state,version = row.split('|')
        need(state == 'installed', 'pending '+name)
        result[name] = version
    return result


def runtime():
    pid = run('systemctl','show',SERVICE,'-p','MainPID','--value')
    need(int(pid)>0 and run('systemctl','is-active',SERVICE)=='active','staging inactive')
    argv = Path('/proc/'+pid+'/cmdline').read_bytes().decode().split('\0')
    need(argv[0]==PYTHON and str(CORE/'odoo-bin') in argv and CONFIG in argv
         and '-d' in argv and argv[argv.index('-d')+1]==DATABASE
         and '--db-filter=^uat-02$' in argv and PATHS in argv
         and '--http-port=8079' in argv,'staging command')
    need(run('systemctl','show',SERVICE,'-p','User','--value')==USER,'staging user')
    return pid


def other_services():
    return {s:run('systemctl','show',s,'-p','MainPID','-p','ActiveState')
            for s in ('odoo','odoo-uat03')}


def login():
    page=run('curl','--noproxy','*','-fsSL','-b','','--max-redirs','5',
             '--retry','10','--retry-connrefused','--retry-delay','1','--max-time','20',
             'http://127.0.0.1:8079/web/login?db=uat-02')
    need(bool(re.search(r'name=["\']login["\']',page)),'staging login')


def baseline_check(plan):
    need(os.geteuid()==0 and socket.gethostname().split('.')[0]=='erp-19632','host/root')
    need(LIVE.resolve()==LIVE and CORE.resolve()==CORE,'runtime paths')
    pid=runtime()
    need(query("SELECT current_database()||'|'||current_user||'|'||current_setting('is_superuser')")
         =='uat-02|odoo_staging|off','database role')
    need(query("SELECT value FROM ir_config_parameter WHERE key='ya.design_b.enabled'")=='1',
         'Design B disabled')
    need(installed()==plan['installed'],'installed module baseline')
    for name,expected in plan['before'].items():
        need(fingerprints(LIVE/name)==expected,'staging fingerprint '+name)
    run('runuser','-u',USER,'--',PYTHON,'-B','-c','import openpyxl')
    login()
    print('UAT02_STAGING_BASELINE_CHECK_PASS',flush=True)
    return pid


def expected_after(plan):
    result=dict(plan['installed'])
    for name in (UPDATE,)+INSTALL:
        result[name]=manifest(ROOT/'addons'/name)['version']
    return result


def post_check(plan):
    need(installed()==expected_after(plan),'unexpected module inventory after upgrade')
    for name,expected in plan['candidate'].items():
        need(fingerprints(LIVE/name)==expected,'installed source '+name)
    for name in plan['preserve']:
        need(fingerprints(LIVE/name)==plan['before'][name],'preserved guard '+name)
    code = '''from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled
from odoo.addons.ya_sale_production_capacity.models import planning_p1_guard as guard
from odoo.addons.ya_packing_surplus import packing
assert env.cr.dbname == 'uat-02'
env.cr.rollback()
env.cr.execute('SET TRANSACTION READ ONLY')
assert design_b_enabled(env)
assert guard.Planning in type(env['ya.production.planning']).__mro__
assert guard.PlanningImport in type(env['ya.production.planning.import']).__mro__
from unittest.mock import patch
from odoo.exceptions import UserError
with patch.object(guard, 'current_clock', return_value={'ro_closed': False}):
    guard._check_slots(env,[('2026-12-31','S2')],preview=True)
with patch.object(guard, 'current_clock', return_value={'ro_closed': True}):
    try:
        guard._check_slots(env,[('2026-12-31','S2')],preview=True)
    except UserError:
        pass
    else:
        raise AssertionError('P1 guard did not reject closed slot')
assert hasattr(env['ya.packing.batch'], '_sp_balance')
assert 'ya_mo3_fg_release_line_id' in env['stock.picking']._fields
assert env.ref('ya_packing_surplus.surplus_form')
assert env.ref('ya_production_menus.allocation_list')
assert env.ref('ya_kitchen_buffer.view_bd_form')
env['ya.packing.surplus'].get_view(view_type='form')
env.cr.rollback()
print('UAT02_STAGING_PROMOTION_REGISTRY_OK')
'''
    out=run('runuser','-u',USER,'--',PYTHON,'-B',str(CORE/'odoo-bin'),'shell','-c',CONFIG,
            '-d',DATABASE,PATHS,'--db-filter=^uat-02$','--no-http','--max-cron-threads=0',input=code)
    print(out,flush=True)
    need('UAT02_STAGING_PROMOTION_REGISTRY_OK' in out.splitlines(),'registry check')


def server_backup(backup):
    """Take a quiescent staging backup and verify both artifacts before apply."""
    data_dir=Path('/var/lib/odoo-staging')
    filestore=data_dir/'filestore'/DATABASE
    need(filestore.is_dir() and not filestore.is_symlink(),'staging filestore path')
    db_bytes=int(query("SELECT pg_database_size(current_database())"))
    fs_bytes=sum(p.stat().st_size for p in filestore.rglob('*') if p.is_file())
    need(shutil.disk_usage(backup).free > 2*(db_bytes+fs_bytes),'insufficient space for verified backup')
    dump=backup/(DATABASE+'.dump')
    archive=backup/(DATABASE+'-filestore.tar.gz')
    with dump.open('wb') as stream:
        subprocess.run(['runuser','-u','postgres','--','pg_dump','--format=custom','--dbname='+DATABASE],
                       stdout=stream,check=True)
    run('tar','--numeric-owner','--acls','--xattrs','-czf',str(archive),'-C',str(filestore.parent),DATABASE)
    toc=run('pg_restore','--list',str(dump))
    need('TABLE DATA' in toc and 'SCHEMA' in toc,'database backup TOC')
    tarlist=run('tar','-tzf',str(archive))
    need(bool(tarlist) and all(line.startswith(DATABASE+'/') for line in tarlist.splitlines()),
         'filestore backup listing')
    sums=run('sha256sum',str(dump),str(archive))
    manifest=backup/'BACKUP_VALIDATED.txt'
    manifest.write_text('host=erp-19632\ndatabase=uat-02\nfilestore=/var/lib/odoo-staging/filestore/uat-02\n'
                        'consistency=odoo-uat02 stopped; no application connections\n'
                        'pg_restore --list: PASS\ntar -tzf: PASS\n'+sums+'\n')
    manifest.chmod(0o600)
    print('UAT02_DATABASE_BACKUP_VALID',dump,flush=True)
    print('UAT02_FILESTORE_BACKUP_VALID',archive,flush=True)
    print('UAT02_BACKUP_SHA256',sums,flush=True)


def apply(plan, pid):
    others=other_services()
    # Staging is the only service stopped or restarted. Database and filestore
    # are backed up and validated while Odoo is stopped, before source/schema changes.
    os.umask(0o077)
    backup=Path(tempfile.mkdtemp(prefix='uat02-stage-promotion-',dir='/root'))
    shutil.copytree(LIVE/UPDATE,backup/UPDATE)
    shutil.copy2(PLAN,backup/'baseline.json')
    need(fingerprints(backup/UPDATE)==plan['before'][UPDATE],'source backup')
    print('UAT02_SOURCE_BACKUP',backup,flush=True)
    swapped=[]
    upgrade_started=False
    stopped=False
    def interrupted(*_):
        raise RuntimeError('interrupted')
    for sig in (signal.SIGHUP,signal.SIGTERM):signal.signal(sig,interrupted)
    try:
        need(baseline_check(plan)==pid and other_services()==others,'baseline changed')
        run('systemctl','stop',SERVICE)
        stopped=True
        need(run('systemctl','show',SERVICE,'-p','MainPID','--value')=='0','staging did not stop')
        need(query("SELECT count(*) FROM pg_stat_activity WHERE datname='uat-02' AND pid<>pg_backend_pid()")== '0',
             'staging DB still has application connections')
        server_backup(backup)
        need(installed()==plan['installed'],'module inventory drift')
        for name in (UPDATE,)+INSTALL:
            target=LIVE/name
            need(fingerprints(target)==plan['before'][name],'source drift '+name)
            temp=Path(tempfile.mkdtemp(prefix='.uat02-candidate-',dir=LIVE))
            shutil.copytree(ROOT/'addons'/name,temp/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.pyo','.git','.DS_Store'))
            need(fingerprints(temp/name)==plan['candidate'][name],'staged candidate '+name)
            # Root owns the code; only the staging user/group needs read/traverse.
            for file in [temp/name,*((temp/name).rglob('*'))]:
                shutil.chown(file,user='root',group=USER)
                file.chmod(0o750 if file.is_dir() else 0o640)
            if target.exists():
                target.rename(backup/(name+'.original'))
            swapped.append(name)
            (temp/name).rename(target)
            temp.rmdir()
        upgrade_started=True
        subprocess.run(['runuser','-u',USER,'--',PYTHON,'-B',str(CORE/'odoo-bin'),'-c',CONFIG,
                        '-d',DATABASE,PATHS,'--db-filter=^uat-02$','--no-http','--max-cron-threads=0',
                        '-u',UPDATE,'-i',','.join(INSTALL),'--stop-after-init'],check=True)
        post_check(plan)
        run('systemctl','start',SERVICE)
        login()
        need(runtime()!=pid and other_services()==others,'service scope')
        print('UAT02_STAGING_PROMOTION_APPLIED_LOGIN_OK',flush=True)
    except BaseException:
        if upgrade_started:
            subprocess.run(['systemctl','stop',SERVICE],check=False)
            print('STOP: upgrade entered; staging stopped. Assess database state and restore matched GUI ZIP/source if necessary. No automatic retry.',flush=True)
        elif stopped:
            for name in reversed(swapped):
                target=LIVE/name
                if target.exists():target.rename(backup/(name+'.candidate-failed'))
                original=backup/(name+'.original')
                if original.exists():original.rename(target)
            run('systemctl','start',SERVICE)
            login()
            print('UAT02_SOURCE_ROLLBACK_LOGIN_OK',flush=True)
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--source-check',action='store_true')
    mode.add_argument('--check',action='store_true')
    mode.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    plan=json.loads(PLAN.read_text())
    source_check(plan)
    if args.source_check:return
    if args.apply:
        with open('/run/lock/ya-uat02-promotion.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            pid=baseline_check(plan)
            apply(plan,pid)
    else:
        baseline_check(plan)


if __name__=='__main__':
    main()
