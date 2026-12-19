#!/usr/bin/env python3
"""Baseline-locked production transport. Owner explicitly waived a new DB backup.

--check reads only. --apply stops only production and retains old source directories.
A schema-upgrade failure leaves production stopped for diagnosis. Source-only
rollback cannot restore a modified database. No database backup is created here.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time

DB = 'erp-yussyakmal-01'
ROOT = Path('/opt/odoo')
LIVE = ROOT / 'custom-addons'
CONFIG = '/etc/odoo-prod.conf'
ARCHIVE_SHA = 'b6c9a0660beddda74f578431243a721dbc740bbef91fcb9cb158477e185e391a'
MODULES = ('ya_sale_production_capacity', 'ya_store_ro', 'ya_capacity_reporting',
           'ya_mo_component_consumption', 'ya_mo_scrap_navigation', 'ya_wip_management',
           'ya_wip_material_preview', 'ya_wip_planning', 'ya_kitchen_buffer',
           'ya_production_menus', 'ya_packing_surplus')
NEW = ('ya_kitchen_buffer', 'ya_production_menus', 'ya_packing_surplus')
TRANSACTIONS = ('stock_move', 'stock_move_line', 'stock_quant', 'stock_picking',
                'sale_order', 'purchase_order', 'mrp_production', 'account_move',
                'account_move_line', 'pos_order', 'pos_session', 'ya_production_planning',
                'ya_store_ro', 'ya_packing_batch', 'ya_consolidation_slot_fence')
MASTERS = ('product_product', 'product_template', 'res_partner', 'res_users',
           'res_company', 'mrp_bom', 'mrp_bom_line', 'stock_warehouse',
           'stock_location', 'account_account', 'account_journal', 'account_tax',
           'product_value', 'ya_purchase_uom_rule', 'ya_wip_maximum_stock')


def need(ok, message):
    if not ok:
        raise RuntimeError(message)


def run(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def sql(query, write=False):
    prefix = 'BEGIN; ' if write else 'BEGIN READ ONLY; '
    return run('runuser', '-u', 'odoo', '--', 'psql', '-U', 'odoo_prod', '-XAtq',
               '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c', prefix + query + '; COMMIT;').splitlines()


def tree(path):
    if not path.exists():
        return None
    need(path.is_dir() and not path.is_symlink(), 'Unexpected source path ' + str(path))
    result = {}
    for item in path.rglob('*'):
        rel = item.relative_to(path)
        if any(x in ('.git', '__pycache__') for x in rel.parts) or item.suffix in ('.pyc', '.pyo'):
            continue
        if item.is_symlink():
            result[str(rel)] = hashlib.sha256(('symlink:' + os.readlink(item)).encode()).hexdigest()
            continue
        if item.is_file():
            result[str(rel)] = hashlib.sha256(item.read_bytes()).hexdigest()
    h = hashlib.sha256()
    for name, digest in sorted(result.items()):
        h.update(name.encode() + b'\0' + bytes.fromhex(digest))
    return {'count': len(result), 'sha256': h.hexdigest()}


def inventory():
    return dict(row.split('|') for row in sql("SELECT name,latest_version FROM ir_module_module WHERE state='installed' ORDER BY name"))


def zero_transactions():
    for table in TRANSACTIONS:
        need(sql('SELECT count(*) FROM ' + table) == ['0'], 'Transaction baseline changed ' + table)


def master_hashes(columns=None):
    if columns is None:
        columns = {}
        for table in MASTERS:
            columns[table] = sql("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='" + table + "' AND column_name NOT IN ('write_date','write_uid') ORDER BY ordinal_position")
    result = {}
    for table, names in columns.items():
        identifiers = ','.join('"' + n.replace('"', '""') + '"' for n in names)
        result[table] = sql(f"SELECT count(*),md5(COALESCE(string_agg(h,'' ORDER BY h),'')) FROM (SELECT md5(to_jsonb(x)::text) h FROM (SELECT {identifiers} FROM public.\"{table}\") x) z")[0]
    return columns, result


def check(baseline):
    need(socket.gethostname().split('.')[0] == 'erp-19632' and os.geteuid() == 0, 'Host/user mismatch')
    need(sql('SELECT current_database(),current_user') == [DB + '|odoo_prod'], 'Database/role mismatch')
    need(run('systemctl', 'is-active', 'odoo') == 'active', 'Production unavailable')
    need(run('systemctl', 'show', '-p', 'MainPID', '--value', 'odoo') == baseline['pid'], 'Production PID changed')
    need(hashlib.sha256(Path(CONFIG).read_bytes()).hexdigest() == baseline['config_sha256'], 'Config changed')
    for path, expected in baseline['source'].items():
        need(tree(Path(path)) == expected, 'Source baseline changed ' + path)
    need(inventory() == baseline['installed'], 'Module inventory changed')
    need(sql("SELECT count(*) FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')") == ['0'], 'Queued modules')
    need(sql("SELECT value FROM ir_config_parameter WHERE key='ya.design_b.enabled'") == [], 'Design B already configured')
    zero_transactions()
    need(shutil.disk_usage(ROOT).free > 1024 ** 3, 'Low disk space')
    print('PRODUCTION_BASELINE_CHECK_PASS', flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--baseline', required=True)
    p.add_argument('--archive', required=True)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    baseline_path = Path(args.baseline)
    need(hashlib.sha256(baseline_path.read_bytes()).hexdigest() == 'bc2dca1e98b55b69dbd1d7e239b34f70413fe911d64751447412d470be09414b', 'Unreviewed baseline file')
    baseline = json.loads(baseline_path.read_text())
    archive = Path(args.archive)
    need(hashlib.sha256(archive.read_bytes()).hexdigest() == ARCHIVE_SHA, 'Candidate archive changed')
    check(baseline)
    if not args.apply:
        return
    lock = open('/run/lock/ya-production-transport.lock', 'w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    other_pids = {s: run('systemctl', 'show', '-p', 'MainPID', '--value', s) for s in ('odoo-uat02', 'odoo-uat03')}
    evidence = Path(tempfile.mkdtemp(prefix='production-transport-', dir='/root'))
    print('APPLY_EVIDENCE_DIR', evidence, flush=True)
    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            need(not member.issym() and not member.islnk() and not member.name.startswith('/') and '..' not in Path(member.name).parts, 'Unsafe archive member')
        tar.extractall(evidence, filter='data')
    candidate = evidence / 'addons'
    need({d.name for d in candidate.iterdir()} == set(MODULES), 'Unexpected candidate scope')
    run('systemctl', 'stop', 'odoo')
    need(run('systemctl', 'show', '-p', 'MainPID', '--value', 'odoo') == '0', 'Production stop failed')
    need(sql('SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()') == ['0'], 'Other application connections')
    zero_transactions()
    columns, before = master_hashes()
    (evidence / 'master-before.json').write_text(json.dumps({'columns': columns, 'data': before}, indent=2))
    for name in MODULES:
        target = LIVE / name
        if target.exists():
            target.rename(evidence / (name + '.previous'))
        shutil.copytree(candidate / name, target)
        run('chown', '-R', 'root:odoo', str(target))
        run('runuser', '-u', 'odoo', '--', 'test', '-r', str(target / '__manifest__.py'))
        need(tree(target) == tree(candidate / name), 'Copy mismatch ' + name)
    sql("INSERT INTO ir_config_parameter(key,value,create_uid,write_uid,create_date,write_date) VALUES ('ya.design_b.enabled','1',1,1,now(),now())", write=True)
    command = ['runuser', '-u', 'odoo', '--', str(ROOT / 'venv/bin/python3'), '-B',
               str(ROOT / 'odoo/odoo-bin'), '-c', CONFIG, '-d', DB, '--db-filter=^' + DB + '$',
               '--no-http', '--max-cron-threads=0', '--skip-auto-install', '--stop-after-init',
               '-u', 'ya_sale_production_capacity', '-i', ','.join(NEW), '--logfile=/dev/stderr']
    with (evidence / 'upgrade.log').open('w') as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
    log = (evidence / 'upgrade.log').read_text(errors='replace')
    need(result.returncode == 0 and 'Some modules are not loaded' not in log and 'not installable, skipped' not in log, 'Upgrade failed; leave service stopped and diagnose with retained source evidence. No fresh DB backup exists.')
    expected = dict(baseline['installed'])
    expected['ya_sale_production_capacity'] = '19.0.1.23.0'
    expected.update({n: '19.0.1.0.0' for n in NEW})
    need(inventory() == expected and len(expected) == 120, 'Post-upgrade module mismatch')
    need(sql("SELECT count(*) FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')") == ['0'], 'Modules queued after upgrade')
    zero_transactions()
    _, after = master_hashes(columns)
    need(before == after, 'Master data changed; diagnose before service start')
    run('systemctl', 'start', 'odoo')
    for _ in range(30):
        response = subprocess.run(['curl', '-s', '-o', '/dev/null', '-w', '%{http_code}', '--max-time', '5', 'http://127.0.0.1:8069/web/login?db=' + DB], capture_output=True, text=True)
        if response.stdout == '200':
            break
        time.sleep(2)
    need(response.stdout == '200', 'Production HTTP login failed')
    for service, pid in other_pids.items():
        need(run('systemctl', 'show', '-p', 'MainPID', '--value', service) == pid, service + ' PID changed')
    print('PRODUCTION_TRANSPORT_PASS 120_MODULES TRANSACTIONS_ZERO MASTERS_MATCH HTTP_200', flush=True)


if __name__ == '__main__':
    main()
