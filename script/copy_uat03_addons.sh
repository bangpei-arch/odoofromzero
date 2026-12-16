#!/usr/bin/env bash
# Source only, no database changes, Odoo restart, update or installation.
set -euo pipefail
umask 077
[[ $(hostname -s) == odoo19c ]] || { echo "STOP: run on DEV odoo19c"; exit 2; }
db=erp-yussyakmal-mrp-test-RO_SO
case "${1:-}" in
--pack)
    out=$(mktemp -d "$HOME/uat03-addons.XXXXXXXX")
    echo "WORK=$out"
    sudo -v
    code=$(cat <<'PY'
import csv, sys, tarfile, io, os, json, hashlib
from pathlib import Path
sys.path.insert(0, '/opt/odoo19/odoo')
from odoo.modules.module import Manifest, initialize_sys_path
from odoo.tools import config
config.parse_config(['-c','/etc/odoo19.conf'],setup_logging=False)
initialize_sys_path()
rows=list(csv.DictReader(sys.stdin))
if not rows or any(r['state']!='installed' for r in rows):
    sys.exit('STOP: check DEV pending modules')
native=(Path('/opt/odoo19/odoo/addons'),Path('/opt/odoo19/odoo/odoo/addons'))
extra=(Path('/opt/odoo19/custom-addons'),Path('/opt/odoo19/oca-addons'))
inventory={}
def fail(error):
    raise error
with tarfile.open(fileobj=sys.stdout.buffer,mode='w|gz') as tar:
    for row in rows:
        name=row['name']
        mod=Manifest.for_addon(name,display_warning=False)
        if not mod or not name.isidentifier():
            sys.exit('STOP: missing DEV source '+name)
        root=Path(mod.path).resolve()
        item=inventory[name]=dict(db=row['latest_version'],source=mod.version)
        if root.parent in native:
            continue
        if root.name!=name or not any(root.is_relative_to(p) for p in extra):
            sys.exit('STOP: review addon path '+str(root))
        files=item['files']={}
        for folder,dirs,names in os.walk(root,onerror=fail):
            dirs[:]=sorted(d for d in dirs if d not in ('.git','__pycache__'))
            for d in dirs:
                if (Path(folder)/d).is_symlink():
                    sys.exit('STOP: symlink '+d)
            for f in sorted(names):
                if f.endswith(('.pyc','.pyo')) or f=='.DS_Store':
                    continue
                p=Path(folder)/f
                if p.is_symlink() or not p.is_file() or f.startswith('.env') or f.endswith(('.pem','.key','.dump','.conf')):
                    sys.exit('STOP: review '+str(p))
                data=p.read_bytes()
                rel=p.relative_to(root).as_posix()
                files[rel]=hashlib.sha256(data).hexdigest()
                if f.endswith('.py') and b'erp-yussyakmal-mrp-test-RO_SO' in data:
                    item.setdefault('db_refs',[]).append(rel)
                info=tarfile.TarInfo('extra-addons/'+name+'/'+rel)
                info.size=len(data)
                tar.addfile(info,io.BytesIO(data))
        if '__manifest__.py' not in files:
            sys.exit('STOP: incomplete '+name)
    data=json.dumps(inventory,sort_keys=True).encode()
    info=tarfile.TarInfo('inventory.json')
    info.size=len(data)
    tar.addfile(info,io.BytesIO(data))
mods=[n for n,v in inventory.items() if 'files' in v]
if not {'ya_mo_checklist','ya_production_menus','ya_sale_production_capacity'} <= set(mods):
    sys.exit('STOP: DEV missing expected recent addons')
print('PACKED',len(mods),' '.join(mods),file=sys.stderr)
PY
)
    sudo -u postgres env PGOPTIONS='-c default_transaction_read_only=on' psql -X --csv -v ON_ERROR_STOP=1 -d "$db" -c "SELECT name,state,latest_version FROM ir_module_module WHERE state IN ('installed','to install','to upgrade','to remove') ORDER BY name" |
      sudo -u odoo19 /opt/odoo19/venv/bin/python3 -B -c "$code" > "$out/addons.tgz.part"
    gzip -t "$out/addons.tgz.part"
    mv "$out/addons.tgz.part" "$out/addons.tgz"
    cp "$0" "$out/copy_uat03_addons.sh"
    (cd "$out" && sha256sum addons.tgz > SHA256SUMS)
    echo "DEV_PACK_OK=$out"
    ;;
    --copy)
    out=$(cd "$(dirname "$0")" && pwd)
    ;;
    *) echo "Use --pack or --copy"; exit 2;;
esac
cd "$out"
sha256sum -c SHA256SUMS
receiver=$(cat <<'PY'
import hashlib, io, json, os, socket, subprocess, sys, tarfile, tempfile
from pathlib import Path
from configparser import RawConfigParser
if socket.gethostname().split('.')[0]!='erp-19632' or os.geteuid()!=0:
    sys.exit('STOP: expected root on erp-19632')
os.umask(0o077)
db='uat-03-data'
def query(sql):
    return subprocess.check_output(['sudo','-u','postgres','env','PGOPTIONS=-c default_transaction_read_only=on','psql','-XAt','-v','ON_ERROR_STOP=1','-d',db,'-c',sql],text=True).strip()
if query('select current_database()')!=db:
    sys.exit('STOP: target mismatch')
out={}
for r in query("SELECT name,state,latest_version FROM ir_module_module WHERE state IN ('installed','to install','to upgrade','to remove') ORDER BY name").splitlines():
    name,state,version=r.split('|')
    if state!='installed':
        sys.exit('STOP: pending '+name+' '+state)
    out[name]=version
print('TARGET',db,len(out),flush=True)
base=Path(tempfile.mkdtemp(prefix='uat03-code-',dir='/opt'))
print('STAGE',base,flush=True)
package=base/'addons.tgz'
digest=hashlib.sha256()
with package.open('xb') as dst:
    while True:
        chunk=sys.stdin.buffer.read(1024*1024)
        if not chunk: break
        digest.update(chunk)
        dst.write(chunk)
if digest.hexdigest()!=sys.argv[1]:
    sys.exit('STOP: checksum mismatch')
with tarfile.open(package,'r:gz') as tar:
    inventory=json.load(tar.extractfile('inventory.json'))
    (base/'inventory.json').write_text(json.dumps(inventory,indent=2))
    extras={n:v for n,v in inventory.items() if 'files' in v}
    for name in sorted(set(out)|set(inventory)):
        item=inventory.get(name,{})
        if name not in out or name not in inventory or out[name]!=item['db'] or item['source']!=item['db']:
            print('REVIEW_VERSION',name,out.get(name),item.get('db'),item.get('source'))
    count=0
    for name,item in extras.items():
        if name not in out or out[name]!=item['db'] or item['source']!=item['db']:
            continue
        if not name.isidentifier(): sys.exit('STOP: bad module')
        for rel,expected in item['files'].items():
            if Path(rel).is_absolute() or '..' in Path(rel).parts: sys.exit('STOP: bad path')
            member=tar.getmember('extra-addons/'+name+'/'+rel)
            if not member.isfile(): sys.exit('STOP: unexpected member')
            data=tar.extractfile(member).read()
            if hashlib.sha256(data).hexdigest()!=expected: sys.exit('STOP: file hash '+name)
            dst=base/'extra-addons'/name/rel
            dst.parent.mkdir(parents=True,exist_ok=True)
            with dst.open('xb') as f: f.write(data)
        count+=1
        if item.get('db_refs'): print('CHECK_DB_NAME',name,len(item['db_refs']))
print('UAT03_STAGED',count,'of',len(extras))
print('DESIGN_B',query("select case when value in ('1','true','True') then 'enabled' else 'disabled' end from ir_config_parameter where key='ya.design_b.enabled'") or 'unset')
for service in subprocess.check_output(['systemctl','list-units','--type=service','--all','--no-legend','--plain','*odoo*'],text=True).splitlines():
    unit=service.split()[0]
    pid=subprocess.check_output(['systemctl','show',unit,'-p','MainPID','--value'],text=True).strip()
    print('SERVICE',unit,pid)
    if not pid.isdigit() or pid=='0': continue
    args=Path('/proc',pid,'cmdline').read_bytes().decode(errors='replace').split(chr(0))
    def arg(*keys):
        for i,a in enumerate(args):
            if a in keys and i+1<len(args): return args[i+1]
            if a.partition('=')[0] in keys and '=' in a: return a.partition('=')[2]
        return ''
    cfg=arg('-c','--config')
    c=RawConfigParser(strict=False)
    if cfg and cfg.startswith('/'): c.read(cfg)
    opts=dict(c.items('options')) if c.has_section('options') else {}
    paths=arg('--addons-path') or opts.get('addons_path','')
    print('CONFIG',cfg,'DB',arg('-d','--database') or opts.get('db_name',''),'FILTER',arg('--db-filter') or opts.get('dbfilter',''),'PORT',arg('--http-port') or opts.get('http_port',''))
    print('ADDONS_PATH',paths)
    if not paths: continue
    for name,item in extras.items():
        if name not in out: continue
        dirs=[Path(p.strip())/name for p in paths.split(',') if p.strip().startswith('/')]
        src=next((p for p in dirs if (p/'__manifest__.py').is_file()),None)
        if not src: print('ABSENT_IN_PATH',name)
        elif any(not (src/r).is_file() or hashlib.sha256((src/r).read_bytes()).hexdigest()!=h for r,h in item['files'].items()):
            print('DIFFERENT',name)
print('UAT03_COPY_OK_NO_ACTIVATION')
PY
)
hash=$(sha256sum addons.tgz | cut -d' ' -f1)
payload=$(printf '%s' "$receiver" | base64 -w0)
ssh -T -p 22 root@erp.yussyakmal.id "python3 -B -c \"import base64;exec(base64.b64decode('$payload'))\" '$hash'" < addons.tgz
