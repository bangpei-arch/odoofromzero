#!/usr/bin/env bash
# Run from a trusted checkout or git archive. --apply-all stops all three services after live preflight.
set -Eeuo pipefail
[[ $EUID == 0 && $(hostname -s) == erp-19632 && $# == 1 && ( $1 == --check || $1 == --apply || $1 == --apply-all ) ]] || {
 echo 'STOP: root on erp-19632 only, --check, --apply or --apply-all'; exit 2; }
cd "$(dirname "$0")/.."
umask 077
exec 9>/run/lock/ya03-surplus.lock
flock -n 9
db=uat-03-data
svc=odoo-uat03
mod=ya_packing_surplus
extra=/opt/ya03.d1Tauajf/extra-addons
paths=/opt/odoo/odoo/addons,$extra
live=$extra/$mod
py=/opt/odoo/venv/bin/python3
stop(){ echo "STOP: $*" >&2; exit 2; }
sha256sum -c - <<'HASH'
e38bbf13e3fe22c8a049560d15240dff267577d75ba25df1be82bd49b091da2c  addons/ya_packing_surplus/__init__.py
d5463fa46b08d2a08d55eae9b184a287a28fc997a01d2bd0e8d6d2bfe1efeb4e  addons/ya_packing_surplus/__manifest__.py
44a11fe0332a05848fd886ace8a290963dd303981c1b08fe1cf70f6ec03ca074  addons/ya_packing_surplus/ir.model.access.csv
379d6b43195855306a266b7afbf76e5fabc90786977a17689c06b22310e0deef  addons/ya_packing_surplus/packing.py
d68764fdc3f7323e8964b9c935a51140c641816e8f0317890d9f7291c5973835  addons/ya_packing_surplus/rules.py
c63467fb63eeb0e1e600e95d67296cae318cd2786b7f09401390559f07966222  addons/ya_packing_surplus/views.xml
5247641e60322ce302f5d2ee94c1a88b6cde18c140826c0ac7b250ec20ff7819  script/surplus_probe.py
1a16519d2837d1ee01fdba7d488246fd9d222b7987b80de6e952ee4d46e39c91  script/test_packing_surplus.py
HASH
python3 -B script/test_packing_surplus.py
systemctl is-active --quiet "$svc"
[[ $(systemctl show "$svc" -p User --value) == odoo && $(realpath "$extra") == "$extra" && -d $extra ]] || stop 'runtime'
bin=$(python3 - <<'PY'
import subprocess, pathlib, configparser, os
def require(ok,msg):
    if not ok: raise SystemExit('STOP: '+msg)
extra='/opt/ya03.d1Tauajf/extra-addons'
for name in ['odoo','odoo-uat02','odoo-uat03']:
    pid=subprocess.check_output(['systemctl','show',name,'-p','MainPID','--value'],text=True).strip()
    require(pid.isdigit() and int(pid)>0,name+" must be running for preflight")
    a=pathlib.Path('/proc/'+pid+'/cmdline').read_bytes().decode().rstrip(chr(0)).split(chr(0))
    def opt(*keys):
        val=None
        for i,v in enumerate(a):
            if v in keys: val=a[i+1]
            elif v.split('=')[0] in keys and '=' in v: val=v.split('=',1)[1]
        return val
    require(opt('-c','--config')=='/etc/odoo.conf',name+' config')
    cfg=configparser.ConfigParser(interpolation=None)
    cfg.read('/etc/odoo.conf')
    paths=opt('--addons-path') or cfg['options']['addons_path']
    if name!='odoo-uat03':
        require(all(os.path.realpath(x.strip())!=extra for x in paths.split(',')),name+' shares path')
        continue
    require(a[0]=='/opt/odoo/venv/bin/python3','unexpected Python')
    cwd=pathlib.Path('/proc/'+pid+'/cwd').resolve(strict=True)
    root=pathlib.Path('/opt/odoo/odoo').resolve(strict=True)
    require(cwd==root,'unexpected UAT03 working directory')
    rest=a[1:]
    while rest and rest[0] in ('-B','-u','-s','-E','--'):
        rest=rest[1:]
    if rest[:2]==['-m','odoo']:
        require((root/'odoo/__main__.py').is_file(),'missing odoo module')
        entry='module'
    else:
        require(rest and pathlib.Path(rest[0]).name=='odoo-bin',
                'expected odoo-bin or -m odoo; check service launcher')
        entry=(cwd/rest[0]).resolve()
        require(entry==root/'odoo-bin' and entry.is_file(),'unexpected odoo-bin path')
    require(opt('-d','--database')=='uat-03-data' and opt('--db-filter')=='^uat-03-data$','database')
    require(paths=='/opt/odoo/odoo/addons,'+extra,'addons')
    require(not any(x.startswith(('--db_host','--db_port','--db_user','--db-host','--db-port','--db-user')) for x in a),'DB override')
    print(entry)
PY
)
echo "UAT03_BIN=$bin"
sql(){ runuser -u postgres -- psql -XAt -v ON_ERROR_STOP=1 -d "$db" -c "$1"; }
state(){ sql "SELECT state FROM ir_module_module WHERE name='$mod'"; }
ready(){
 [[ ! -e $live && ! -L $live && ! -e /opt/odoo/odoo/addons/$mod && $(state) =~ ^(uninstalled)?$ ]] || stop 'existing addon'
 [[ $(sql "SELECT count(*) FROM ir_module_module WHERE state='installed' AND (name IN ('ya_production_menus','ya_capacity_reporting','ya_store_ro') OR (name='ya_sale_production_capacity' AND latest_version='19.0.1.23.0'))") == 4 ]] || stop dependencies
 [[ $(sql "SELECT count(*) FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')") == 0 ]] || stop 'pending modules'
}
ready
cd /opt/odoo/odoo
src=$OLDPWD
if [[ $bin == module ]]; then runtime=("$py" -B -m odoo); else runtime=("$py" -B "$bin"); fi
args=(-c /etc/odoo.conf -d "$db" '--db-filter=^uat-03-data$' "--addons-path=$paths" --no-http --max-cron-threads=0)
uuid=$(sql "SELECT value FROM ir_config_parameter WHERE key='database.uuid'")
[[ -n $uuid ]] || stop uuid
probe(){
 local out
 out=$({
 echo "import os"
 echo "assert __debug__ and env.cr.dbname == 'uat-03-data'"
 echo "assert env['ir.config_parameter'].sudo().get_param('database.uuid') == os.environ['EXPECTED_UUID']"
 echo "from odoo.addons.ya_sale_production_capacity.models.final_packing_proposal_rules import source_digest"
 echo "from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot"
 echo "from odoo.modules.module import get_module_path"
 echo "assert (os.path.realpath(get_module_path('ya_packing_surplus')) == '$live') if os.environ['SP_PHASE']=='after' else not get_module_path('ya_packing_surplus')"
 sed 's/erp-yussyakmal-mrp-test-RO_SO/uat-03-data/g' "$src/script/surplus_probe.py"
 } | runuser -u odoo -- env EXPECTED_UUID="$uuid" SP_PHASE="$1" "${runtime[@]}" shell "${args[@]}") || { echo "$out"; stop probe; }
 echo "$out"
 grep -Fxq "SURPLUS_PROBE_OK $1" <<<"$out" || stop 'probe incomplete'
}
probe before
echo UAT03_PACKING_SURPLUS_PREFLIGHT_OK
[[ $1 != --check ]] || exit 0
services=("$svc")
if [[ $1 == --apply-all ]]; then services+=(odoo-uat02 odoo); fi
restore_services(){
 local unit failed=0
 for unit in "${services[@]}"; do
   systemctl start "$unit" || failed=1
 done
 sleep 4
 for unit in "${services[@]}"; do
   printf '%s ' "$unit"
   systemctl is-active "$unit" || failed=1
 done
 return "$failed"
}
work=$(mktemp -d /root/ya03-surplus.XXXXXXXX)
echo "BACKUP=$work"
created=0
finish(){
 rc=$?
 trap - EXIT
 set +e
 if ((rc != 0 && created)); then
   status=$(state || echo unknown)
   if [[ $status =~ ^(uninstalled)?$ ]]; then mv "$live" "$work/failed-addon"
   else echo "Check module state $status. Source retained. Do not reinstall."; fi
 fi
 restore_services || rc=1
 exit "$rc"
}
trap finish EXIT
echo "STOPPING ${services[*]}"
systemctl stop "${services[@]}"
idle(){
 [[ $(sql "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND backend_type='client backend'") == 0 ]] || stop 'other connections to uat-03-data'
}
idle
ready
runuser -u postgres -- pg_dump -Fc "$db" > "$work/before.dump"
pg_restore -l "$work/before.dump" > "$work/contents"
test -s "$work/contents"
echo BACKUP_TOC_OK
idle
mkdir -m 0755 "$live"
created=1
install -m 0644 "$src/addons/$mod/"{__init__.py,__manifest__.py,packing.py,rules.py,ir.model.access.csv,views.xml} "$live/"
runuser -u odoo -- "${runtime[@]}" "${args[@]}" -i "$mod" --stop-after-init
[[ $(state) == installed ]] || stop 'install incomplete'
probe after
restore_services
trap - EXIT
echo UAT03_PACKING_SURPLUS_INSTALLED
