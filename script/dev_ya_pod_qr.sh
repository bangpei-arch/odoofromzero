#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(hostname -s) == odoo19c && $# == 1 && ( $1 == --check || $1 == --apply ) ]] || {
  echo 'DEV odoo19c only. Use --check or --apply'; exit 2; }
db=erp-yussyakmal-mrp-test-RO_SO
mod=ya_pod_qr
live=/opt/odoo19/custom-addons/$mod
py=/opt/odoo19/venv/bin/python3
odoo=/opt/odoo19/odoo/odoo-bin
sql() { sudo -u postgres psql -XAt -v ON_ERROR_STOP=1 -d "$db" -c "$1"; }
state() { sql "SELECT state FROM ir_module_module WHERE name='$mod'"; }
systemctl is-active --quiet odoo19
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE name='ya_production_menus' AND state='installed'") == 1 ]] || { echo 'STOP: ya_production_menus must be installed'; exit 2; }
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE state IN ('to install','to remove','to upgrade')") == 0 ]]
[[ $(state) =~ ^(uninstalled)?$ ]] && sudo test ! -e "$live" || { echo 'STOP: check existing QR addon'; exit 2; }
umask 077
work=$(mktemp -d "$HOME/ya-qr-dev.XXXXXXXX")
echo "WORK=$work"
# Keep the checkout private. Run the standalone checks inside the Odoo venv via stdin.
tar -cf - "addons/$mod/"{__init__.py,__manifest__.py,codec.py,mobile.py,models.py,views.xml,ir.model.access.csv} script/test_ya_qr.py |
sudo -u odoo19 "$py" -I -B -c '
import sys,runpy,tempfile,pathlib,tarfile
with tempfile.TemporaryDirectory() as root:
    with tarfile.open(fileobj=sys.stdin.buffer,mode="r|") as archive:
        for f in archive:
            out=pathlib.Path(root)/f.name
            assert f.isfile() and pathlib.Path(root) in out.resolve().parents
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_bytes(archive.extractfile(f).read())
    runpy.run_path(root+"/script/test_ya_qr.py",run_name="__main__")
'
cat "addons/$mod/codec.py" > "$work/check.py"
cat >> "$work/check.py" <<'PY'
from urllib.parse import urlsplit
from odoo.tools import config
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
env.ref("ya_production_menus.pod_list")
env.ref("stock.view_picking_form")
assert hasattr(env["stock.picking"],"_check_customer_delivery")
assert "photo" in env["ya.delivery.proof"]._fields
params=env["ir.config_parameter"].sudo()
base=params.get_param("ya.pod.base_url") or params.get_param("web.base.url")
try:
    url=link(base,env.cr.dbname,"X"*43)
except ValueError as exc:
    print("POD_URL_NEEDS_CONFIG",str(exc))
    print("ODOO_HTTP_PORT",config["http_port"])
    env.cr.rollback()
    raise SystemExit(2)
print("POD_BASE_URL",url.split("/web/login")[0])
if url.startswith("http:"):
    print("DEV_ONLY_HTTP: use only isolated test data and disposable test accounts. HTTPS required for field use.")
assert png(url).startswith(b"\x89PNG")
dist=env["ya.final.packing.distribution"].search([("release_id.company_id","=",env.company.id)])
waiting=dist.customer_ids.filtered(lambda p:p.state=="done" and not p.ya_pod_ids)
print("WAITING_POD",len(waiting),waiting[:10].mapped("name"))
env.cr.rollback()
print("DEV_POD_QR_CHECK_OK")
PY
hostname -I | awk '{for(i=1;i<=NF;i++) if ($i ~ /^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)/) print "LAN_CANDIDATE", $i}'
sudo -u odoo19 "$py" -B "$odoo" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 < "$work/check.py" | tee "$work/preflight.log"
grep -q '^DEV_POD_QR_CHECK_OK' "$work/preflight.log"
if [[ $1 == --check ]]; then exit 0; fi
restore_service() {
  rc=$?
  trap - EXIT
  if [[ $rc != 0 ]] && sudo test -d "$live"; then
    status=$(state || echo unknown)
    if [[ -z $status || $status == uninstalled ]]; then
      sudo mv "$live" "$work/failed-addon"
    fi
  fi
  sudo systemctl start odoo19
  exit "$rc"
}
sudo systemctl stop odoo19
trap restore_service EXIT
sudo -u postgres pg_dump -Fc "$db" > "$work/before.dump"
pg_restore -l "$work/before.dump" > "$work/contents"
sudo mkdir -m 0755 "$live"
sudo install -m 0644 "addons/$mod/"{__init__.py,__manifest__.py,codec.py,mobile.py,models.py,views.xml,ir.model.access.csv} "$live/"
sudo -u odoo19 "$py" -B "$odoo" -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 -i "$mod" --stop-after-init
[[ $(state) == installed ]]
sudo systemctl start odoo19
trap - EXIT
systemctl is-active odoo19
echo DEV_POD_QR_INSTALLED
