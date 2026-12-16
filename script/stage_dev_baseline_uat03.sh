#!/usr/bin/env bash
# Source only, no database changes, Odoo restart, update or installation.
set -euo pipefail
umask 077
[[ $(hostname -s) == odoo19c ]] || { echo "STOP: run on DEV odoo19c"; exit 2; }
db=erp-yussyakmal-mrp-test-RO_SO
if [[ $# == 3 && $1 == --resume ]]; then
    [[ $2 =~ ^/home/feri/uat03-addons\.[a-zA-Z0-9]{8}$ && $3 =~ ^/root/ya03-baseline-[a-z0-9_]{8}$ ]] || exit 2
    cd "$2"
elif [[ $# == 0 ]]; then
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
    cd "$out"
    sha256sum addons.tgz > SHA256SUMS
    echo "DEV_PACK_OK=$out"
else
    echo "Use no arguments or --resume DEV_PACK_DIR UAT_STAGE_DIR"; exit 2
fi
sha256sum -c SHA256SUMS
receiver=$(cat <<'PY'
import hashlib,json,os,re,socket,subprocess,sys,tarfile,tempfile
from pathlib import Path
def need(ok,msg):
    if not ok: sys.exit('STOP: '+msg)
def sha(raw): return hashlib.sha256(raw).hexdigest()
need(socket.gethostname().split('.')[0]=='erp-19632' and os.geteuid()==0,'host')
os.umask(0o077)
db='uat-03-data'
live=Path('/opt/ya03.d1Tauajf/extra-addons')
need(live.resolve()==live and live.is_dir(),'UAT03 path')
pid=subprocess.check_output(['systemctl','show','odoo-uat03','-p','MainPID','--value'],text=True).strip()
need(int(pid)>0,'start UAT03')
args=Path('/proc/'+pid+'/cmdline').read_bytes().decode().split(chr(0))
need('-d' in args and args[args.index('-d')+1]==db and '--db-filter=^uat-03-data$' in args and '--addons-path=/opt/odoo/odoo/addons,'+str(live) in args,'UAT03 runtime')
sql="SELECT name,state,latest_version FROM ir_module_module WHERE state IN ('installed','to install','to upgrade','to remove') ORDER BY name"
rows=subprocess.check_output(['runuser','-u','postgres','--','env','PGOPTIONS=-c default_transaction_read_only=on','psql','-XAt','-v','ON_ERROR_STOP=1','-d',db,'-c',sql],text=True)
actual={}
for row in rows.splitlines():
    n,state,v=row.split('|')
    need(state=='installed','pending '+n)
    actual[n]=v
stage=Path(tempfile.mkdtemp(prefix='ya03-baseline-',dir='/root'))
print('STAGE',stage,flush=True)
pkg=stage/'addons.tgz'
with pkg.open('xb') as target:
    import shutil
    shutil.copyfileobj(sys.stdin.buffer,target)
need(sha(pkg.read_bytes())==sys.argv[1],'archive checksum')
old=b'erp-yussyakmal-mrp-test-RO_SO'
guards={'ya_sale_production_capacity/models/'+n+'.py' for n in ('capacity_reservation','mo2_release','planning_revision','pp1_native_sources','sale_order','p3_dev_gate')}
guards.add('ya_store_ro/models/packing_lock.py')
found=set()
report={'archive':sys.argv[1],'uat':actual,'modules':{},'review':[]}
review=report['review']
def version(v):
    need(re.fullmatch(r'[0-9]+(?:[.][0-9]+)*',v) is not None,'invalid version '+v)
    return tuple(map(int,v.split('.')))
def files(root):
    out={}
    for p in root.rglob('*'):
        need(not p.is_symlink(),'symlink '+str(p))
        if p.is_dir() or '__pycache__' in p.parts or '.git' in p.parts or p.suffix in ('.pyc','.pyo') or p.name=='.DS_Store': continue
        need(p.is_file(),'unexpected file')
        out[p.relative_to(root).as_posix()]=sha(p.read_bytes())
    return out
with tarfile.open(pkg,'r:gz') as tar:
    inv=json.load(tar.extractfile('inventory.json'))
    names={n for n in set(inv)|set(actual) if n.startswith('ya_')}
    need({'ya_packing_surplus','ya_production_planning','ya_sale_production_capacity','ya_store_ro'}<=names,'YA modules missing')
    for n in sorted(set(inv)|set(actual)):
        item=inv.get(n,{})
        src=item.get('source')
        if n not in names:
            if actual.get(n)!=src: print('OTHER_VERSION',n,actual.get(n),src)
            continue
        need(n.isidentifier(),'module name')
        if not src or 'files' not in item or n not in actual:
            review.append('installed set differs '+n)
            continue
        if item['db']!=src or version(actual[n])>version(src):
            review.append('version '+n+' DEV-db='+item['db']+' DEV-source='+src+' UAT='+actual[n])
        base=live/n
        need(base.is_dir() and not base.is_symlink(),'missing '+n)
        before=files(base)
        after={}
        for rel,digest in item['files'].items():
            need(not Path(rel).is_absolute() and '..' not in Path(rel).parts,'bad path')
            key=n+'/'+rel
            member=tar.getmember('extra-addons/'+key)
            need(member.isfile(),key)
            raw=tar.extractfile(member).read()
            need(sha(raw)==digest,key)
            if old in raw and Path(rel).suffix.lower() in ('.md','.rst'):
                print('DOC_REF_UNCHANGED',key)
            elif old in raw:
                need(key in guards and raw.count(old)==1 and any(q+old+q in raw for q in (b"'",b'"')),'review DEV reference '+key)
                found.add(key)
                raw=raw.replace(old,db.encode())
            if rel.endswith('.py'): compile(raw,key,'exec')
            dest=stage/'candidate'/key
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(raw)
            after[rel]=sha(raw)
        changed=sorted(k for k in set(before)|set(after) if before.get(k)!=after.get(k))
        if changed or src!=actual[n]:
            print('DIFF',n,'UAT',actual[n],'DEV',src,'FILES',len(changed))
            for k in changed[:40]: print(' ', 'ADD' if k not in before else 'REMOVE' if k not in after else 'MOD', k)
            if set(before)-set(after): review.append('UAT-only files '+n)
        report['modules'][n]=dict(before=before,after=after,version=src,changed=changed)
if guards!=found: review.append('guard mismatch '+str(sorted(guards^found)))
changed=[n for n,r in report['modules'].items() if r['changed'] or r['version']!=actual[n]]
report['changed']=changed
(stage/'plan.json').write_text(json.dumps(report,sort_keys=True,indent=2))
print('YA_COMPARED',len(report['modules']),'DB_GUARDS',len(found),'CHANGED',len(changed))
print('PLAN_SHA256',sha((stage/'plan.json').read_bytes()))
for reason in review: print('REVIEW',reason)
print('UAT03_BASELINE_STAGED_ONLY' if review or changed else 'UAT03_YA_BASELINE_MATCH')
PY
)
hash=$(sha256sum addons.tgz | cut -d' ' -f1)
payload=$(printf '%s' "$receiver" | base64 -w0)
if [[ $# == 3 ]]; then
    ssh -T -p 22 root@erp.yussyakmal.id "python3 -B -c \"import base64;exec(base64.b64decode('$payload'))\" '$hash' < '$3/addons.tgz'" </dev/null
else
    ssh -T -p 22 root@erp.yussyakmal.id "python3 -B -c \"import base64;exec(base64.b64decode('$payload'))\" '$hash'" < addons.tgz
fi
