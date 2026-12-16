#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(hostname -s) == odoo19c && $# == 1 && ( $1 == --check || $1 == --apply ) ]] || {
  echo 'DEV odoo19c only. Use --check or --apply'; exit 2; }
db=erp-yussyakmal-mrp-test-RO_SO
mod=ya_packing_surplus
live=/opt/odoo19/custom-addons/$mod
py=/opt/odoo19/venv/bin/python3
odoo=/opt/odoo19/odoo/odoo-bin
sql() { sudo -u postgres psql -XAt -v ON_ERROR_STOP=1 -d "$db" -c "$1"; }
state() { sql "SELECT state FROM ir_module_module WHERE name='$mod'"; }
python3 -B script/test_packing_surplus.py
systemctl is-active --quiet odoo19
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE state='installed' AND (name IN ('ya_production_menus','ya_capacity_reporting') OR (name='ya_sale_production_capacity' AND latest_version='19.0.1.23.0'))") == 3 ]] || {
  echo "STOP: check installed dependencies"
  sql "SELECT name,state,latest_version FROM ir_module_module WHERE name IN ('ya_capacity_reporting','ya_sale_production_capacity','ya_production_menus')"
  exit 2; }
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')") == 0 ]]
[[ $(state) =~ ^(uninstalled)?$ ]] && sudo test ! -e "$live" || { echo "STOP: check existing addon"; exit 2; }
probe() {
    sudo -u odoo19 env SP_PHASE="$1" "$py" -B "$odoo" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 < script/surplus_probe.py
}
probe before
echo DEV_PACKING_SURPLUS_PREFLIGHT_OK
if [[ $1 == --check ]]; then exit 0; fi
umask 077
work=$(mktemp -d "$HOME/ya-surplus-dev.XXXXXXXX")
echo "BACKUP=$work"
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
sudo install -m 0644 "addons/$mod/"{__init__.py,__manifest__.py,packing.py,rules.py,ir.model.access.csv,views.xml} "$live/"
sudo -u odoo19 "$py" -B "$odoo" -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 -i "$mod" --stop-after-init
[[ $(state) == installed ]]
probe after
sudo systemctl start odoo19
trap - EXIT
systemctl is-active odoo19
echo DEV_PACKING_SURPLUS_INSTALLED
