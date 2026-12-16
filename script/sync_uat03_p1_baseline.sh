#!/usr/bin/env bash
# One-time, source-only P1 sync for the reviewed 2026-12-17 UAT03 plan.
set -euo pipefail
[[ $(hostname -s) == odoo19c && $# == 1 && $1 == --apply ]] || { echo 'Run on odoo19c with --apply'; exit 2; }
ssh -T root@erp.yussyakmal.id 'python3 -B -' <<'REMOTE'
import ast, fcntl, hashlib, json, os, shutil, socket, subprocess, tempfile, time, signal
from pathlib import Path
def need(ok,msg):
    if not ok: raise RuntimeError('STOP: '+msg)
def run(*args,**kw):
    return subprocess.check_output(args,text=True,**kw).strip()
def sha(raw): return hashlib.sha256(raw).hexdigest()
def files(root):
    out={}
    for p in root.rglob('*'):
        need(not p.is_symlink(),'symlink '+str(p))
        if p.is_dir() or '__pycache__' in p.parts or '.git' in p.parts or p.suffix in ('.pyc','.pyo') or p.name=='.DS_Store': continue
        need(p.is_file(),'unexpected file')
        out[p.relative_to(root).as_posix()]=sha(p.read_bytes())
    return out

need(os.geteuid()==0 and socket.gethostname().split('.')[0]=='erp-19632','server')
os.umask(0o077)
lock=open('/run/lock/ya03-surplus.lock','a')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
stage=Path('/root/ya03-baseline-h6frrsmb')
live=Path('/opt/ya03.d1Tauajf/extra-addons')
db='uat-03-data'
svc='odoo-uat03'
mod='ya_sale_production_capacity'
init='models/__init__.py'
guard='models/planning_p1_guard.py'
paths='--addons-path=/opt/odoo/odoo/addons,'+str(live)
need(live.resolve()==live and stage.resolve()==stage,'paths')
raw=(stage/'plan.json').read_bytes()
need(sha(raw)=='00a94b2040357e0d4d165e52dd2c866bd434c53e84ec5d4a5b686c943ae3f763','plan hash')
plan=json.loads(raw)
mods=plan['modules']
need(len(mods)==25 and not plan['review'] and plan['changed']==[mod] and mods[mod]['changed']==[init,guard],'unexpected delta')
def runtime():
    pid=run('systemctl','show',svc,'-p','MainPID','--value')
    need(int(pid)>0,'service down')
    a=Path('/proc/'+pid+'/cmdline').read_bytes().decode().split(chr(0))
    need(a[0]=='/opt/odoo/venv/bin/python3' and '/opt/odoo/odoo/odoo-bin' in a and paths in a and '--db-filter=^uat-03-data$' in a and a[a.index('-d')+1]==db and '--http-port=8083' in a,'runtime')
    return pid
def verify(which):
    query="SELECT name,state,latest_version FROM ir_module_module WHERE state in ('installed','to install','to upgrade','to remove')"
    rows=run('runuser','-u','postgres','--','env','PGOPTIONS=-c default_transaction_read_only=on','psql','-XAt','-v','ON_ERROR_STOP=1','-d',db,'-c',query)
    actual={}
    for row in rows.splitlines():
        n,state,v=row.split('|')
        need(state=='installed','pending '+n)
        actual[n]=v
    need(actual==plan['uat'],'installed module changes')
    for n,r in mods.items():
        root=live/n
        need(root.resolve()==root and actual[n]==r['version'] and files(root)==r[which],'drift '+n)
def login():
    run('systemctl','is-active','--quiet',svc)
    page=run('curl','--noproxy','*','-fsS','--retry','10','--retry-connrefused','--retry-delay','1','--max-time','15','http://127.0.0.1:8083/web/login?db=uat-03-data')
    need('name="login"' in page,'login page')
def replace(path,data,stat):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        temp=Path(f.name)
        f.write(data)
        os.fchown(f.fileno(),stat.st_uid,stat.st_gid)
        os.fchmod(f.fileno(),stat.st_mode & 0o777)
    os.replace(temp,path)
def probe():
    code="""
from unittest.mock import patch
from odoo.addons.ya_sale_production_capacity.models import planning_p1_guard as g
from odoo.exceptions import UserError
assert __debug__ and env.cr.dbname=='uat-03-data'
env.cr.rollback()
env.cr.execute('SET TRANSACTION READ ONLY')
assert g.design_b_enabled(env)
assert g.Planning in type(env['ya.production.planning']).__mro__
assert g.PlanningImport in type(env['ya.production.planning.import']).__mro__
assert hasattr(env['ya.packing.batch'],'_sp_balance')
pairs=[('2026-12-31','S2')]
with patch.object(g,'current_clock',return_value={'ro_closed':False}):
    g._check_slots(env,pairs,preview=True)
with patch.object(g,'current_clock',return_value={'ro_closed':True}):
    try: g._check_slots(env,pairs,preview=True)
    except UserError: pass
    else: raise AssertionError('closed P1 accepted')
env.cr.rollback()
print('P1_REGISTRY_AND_MOCK_CLOCK_OK')
"""
    out=run('runuser','-u','odoo','--','/opt/odoo/venv/bin/python3','-B','/opt/odoo/odoo/odoo-bin','shell','-c','/etc/odoo.conf','-d',db,paths,'--db-filter=^uat-03-data$','--no-http','--max-cron-threads=0',input=code)
    print(out,flush=True)
    need('P1_REGISTRY_AND_MOCK_CLOCK_OK' in out.splitlines(),'registry')
os.chdir('/opt/odoo/odoo')
pid=runtime()
source=stage/'candidate'/mod
target=live/mod
data={k:(source/k).read_bytes() for k in (init,guard)}
for k,v in data.items():
    need(sha(v)==mods[mod]['after'][k],k)
    compile(v,k,'exec')
need(sha(data[guard])=='91428117e29d81b8de2eb9b8114d807e21036c1f8a635a390b52287175eeebc6','unreviewed guard')
old=(target/init).read_bytes()
st=(target/init).stat()
need(ast.dump(ast.parse(old+b'\nfrom . import planning_p1_guard\n'))==ast.dump(ast.parse(data[init])),'unexpected import')
need(guard not in mods[mod]['before'] and not (target/guard).exists(),'guard already present')
verify('before')
backup=Path(tempfile.mkdtemp(prefix='ya03-p1-',dir='/root'))
print('BACKUP',backup,flush=True)
(backup/'__init__.py').write_bytes(old)
(backup/'plan.json').write_bytes(raw)
with (backup/'before.dump').open('xb') as f:
    subprocess.run(['runuser','-u','postgres','--','pg_dump','-Fc',db],stdout=f,check=True)
need('TABLE DATA' in run('pg_restore','-l',backup/'before.dump'),'backup TOC')
print('BACKUP_TOC_OK',flush=True)
need(runtime()==pid,'service changed')
def interrupted(*args): raise RuntimeError('interrupted')
for sig in (signal.SIGHUP,signal.SIGTERM): signal.signal(sig,interrupted)
modified=False
try:
    run('systemctl','stop',svc)
    verify('before')
    modified=True
    replace(target/guard,data[guard],st)
    replace(target/init,data[init],st)
    verify('after')
    probe()
    run('systemctl','start',svc)
    login()
    need(runtime()!=pid,'service did not restart')
    verify('after')
except BaseException:
    try:
        if modified:
            run('systemctl','stop',svc)
            replace(target/init,old,st)
            (target/guard).unlink(missing_ok=True)
            print('P1_SOURCE_RESTORED',flush=True)
    finally:
        run('systemctl','start',svc)
        login()
    raise
print('UAT03_LOGIN_OK 8083')
print('UAT03_YA_BASELINE_MATCH 25 DB_GUARDS 7')
REMOTE
