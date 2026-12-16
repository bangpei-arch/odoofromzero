#!/usr/bin/env bash
# Run from DEV. Only the new uat-03-data service uses this private addon tree.
set -euo pipefail
[[ $(hostname -s) == odoo19c && $# == 2 && $1 =~ ^--(check|apply)$ && $2 =~ ^/opt/uat03-code-[a-z0-9_]{8}$ ]] || {
  echo 'Usage on DEV: bash script/activate_uat03.sh --check|--apply /opt/uat03-code-xxxxxxxx'; exit 2; }
ssh -T -p 22 root@erp.yussyakmal.id "bash -s -- $1 $2" <<'REMOTE'
set -euo pipefail
umask 077
[[ $(hostname -s) == erp-19632 && $EUID == 0 ]]
cd /opt
db=uat-03-data
unit=odoo-uat03.service
svc=/etc/systemd/system/$unit
stage=$2
py=/opt/odoo/venv/bin/python3
bin=/opt/odoo/odoo/odoo-bin
[[ -x $py && -f $bin && -f $stage/inventory.json && ! -L $stage ]]
[[ ! -e $svc && ! -L $svc && $(systemctl show "$unit" -p LoadState --value) == not-found ]] || { echo "STOP: existing UAT03 unit"; exit 2; }
sql() { sudo -u postgres env PGOPTIONS='-c default_transaction_read_only=on' psql -XAt -v ON_ERROR_STOP=1 -d "$db" -c "$1"; }
[[ $(sql 'select current_database()') == "$db" ]]
work=$(mktemp -d /opt/ya03.XXXXXXXX)
echo "WORK=$work"
created=0
finished=0
cleanup() {
    rc=$?
    trap - EXIT
    if (( ! finished && created )); then
        systemctl disable --now "$unit" || true
        mv "$svc" "$work/failed.unit"
        systemctl daemon-reload
    fi
    if (( ! finished )); then chmod 700 "$work"; fi
    exit "$rc"
}
trap cleanup EXIT
sql "select name,state,latest_version from ir_module_module where state in ('installed','to install','to upgrade','to remove') order by name" > "$work/modules"
python3 - "$stage" "$work" <<'PY'
from pathlib import Path
import sys,json,hashlib,socket
stage,work=map(Path,sys.argv[1:])
with socket.socket() as sock:
    sock.bind(('127.0.0.1',8083))
rows=json.loads((stage/'inventory.json').read_text())
actual=[r.split('|') for r in (work/'modules').read_text().splitlines()]
assert len(rows)==len(actual)==120 and all(s=='installed' and rows[n]['db']==v==rows[n]['source'] for n,s,v in actual), 'Module versions differ'
extra={n:r for n,r in rows.items() if 'files' in r}
assert len(extra)==35 and {'ya_mo_checklist','ya_production_menus','ya_sale_production_capacity'}<=set(extra)
expected={'ya_sale_production_capacity/models/'+name+'.py' for name in (
    'capacity_reservation','mo2_release','planning_revision','pp1_native_sources','sale_order','p3_dev_gate')}
expected.add('ya_store_ro/models/packing_lock.py')
found=set()
old=b'erp-yussyakmal-mrp-test-RO_SO'
for name,row in extra.items():
    assert name.isidentifier()
    for rel,digest in row['files'].items():
        assert not Path(rel).is_absolute() and '..' not in Path(rel).parts
        key=name+'/'+rel
        data=(stage/'extra-addons'/key).read_bytes()
        assert hashlib.sha256(data).hexdigest()==digest,key
        if rel.endswith('.py'):
            if old in data:
                print('DB_GUARD',key)
                found.add(key)
                assert data.count(old)==1 and any(q+old+q in data for q in (b"'",b'"')),key
                data=data.replace(old,b'uat-03-data')
            compile(data,key,'exec')
        dst=work/'extra-addons'/key
        dst.parent.mkdir(parents=True,exist_ok=True)
        dst.write_bytes(data)
assert found==expected,('Review guards',sorted(found^expected))
print('UAT03_GUARDS_OK',len(found))
PY
sql "select distinct store_fname from ir_attachment where store_fname is not null and store_fname<>''" > "$work/attachments"
chgrp -R odoo "$work"
chmod -R g+rX "$work"
paths="/opt/odoo/odoo/addons,$work/extra-addons"
sudo -u odoo "$py" -B - "$work" "$paths" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0,'/opt/odoo/odoo')
from odoo.modules.module import Manifest,initialize_sys_path
from odoo.tools import config
from odoo import release
root=Path(sys.argv[1])
config.parse_config(['-c','/etc/odoo.conf','-d','uat-03-data','--addons-path='+sys.argv[2]],setup_logging=False)
initialize_sys_path()
assert release.version_info[0]==19
bad=[]
for line in (root/'modules').read_text().splitlines():
    name,state,version=line.split('|')
    m=Manifest.for_addon(name,display_warning=False)
    local=root/'extra-addons'/name
    if not m or m.version!=version or (local.exists() and Path(m.path).resolve()!=local):
        bad.append(name)
assert not bad,('Review missing or mismatched source',bad)
print('UAT03_MANIFEST_OK',release.version)
fs=Path(config.filestore('uat-03-data'))
refs=(root/'attachments').read_text().splitlines()
missing=sum(1 for ref in refs if not (fs/ref).resolve().is_relative_to(fs.resolve()) or not (fs/ref).is_file())
print('FILESTORE',fs,'REFERENCES',len(refs),'MISSING',missing)
assert not missing, 'Restore missing filestore files before activation'
PY
rm -f "$work/attachments"
if [[ $1 == --check ]]; then
    echo UAT03_PREFLIGHT_OK
    exit 0
fi
backup=$(mktemp -d /root/uat03-before.XXXXXXXX)
echo "BACKUP=$backup"
sudo -u postgres pg_dump -Fc "$db" > "$backup/db.dump"
pg_restore -l "$backup/db.dump" > "$backup/contents"
sudo -u odoo "$py" -B "$bin" shell -c /etc/odoo.conf -d "$db" --addons-path="$paths" --db-filter='^uat-03-data$' --no-http --max-cron-threads=0 <<'PY'
from odoo.addons.ya_sale_production_capacity.models.p3_dev_gate import design_b_enabled
from odoo.addons.ya_store_ro.models.packing_lock import CLONE_DB
assert env.cr.dbname==CLONE_DB=='uat-03-data' and design_b_enabled(env)
assert env.ref('ya_mo_checklist.menu_checklist').active
assert env.ref('ya_production_menus.pod_menu').active
for name in ('ya.p3.line','ya.sale.mo2.release.line','ya.mo.checklist'):
    assert name in env
env.cr.execute("select count(*) from ir_module_module where state='installed'")
assert env.cr.fetchone()[0]==120
env.cr.rollback()
print('UAT03_REGISTRY_OK')
PY
cat > "$work/unit" <<UNIT
[Unit]
Description=YA UAT 03 data
After=network.target postgresql.service
[Service]
User=odoo
Group=odoo
WorkingDirectory=/opt/odoo/odoo
ExecStart=$py -B $bin -c /etc/odoo.conf -d $db --db-filter=^uat-03-data$ --addons-path=$paths --http-interface=127.0.0.1 --http-port=8083 --workers=0 --max-cron-threads=0 --no-database-list
Restart=on-failure
RestartSec=8
[Install]
WantedBy=multi-user.target
UNIT
install -m 0644 "$work/unit" "$svc"
created=1
systemctl daemon-reload
systemctl start "$unit"
curl -fsS --retry 15 --retry-connrefused --retry-delay 1 --max-time 15 -o "$work/login.html" 'http://127.0.0.1:8083/web/login?db=uat-03-data'
grep -q 'name="login"' "$work/login.html"
systemctl is-active --quiet "$unit"
systemctl enable "$unit"
finished=1
echo UAT03_ACTIVE_LOCAL_8083
REMOTE
