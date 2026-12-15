#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(hostname -s) == odoo19c && $# == 1 && ( $1 == --check || $1 == --apply ) ]] || {
  echo 'DEV odoo19c only. Use --check or --apply'; exit 2; }
db=erp-yussyakmal-mrp-test-RO_SO
mod=ya_production_menus
live=/opt/odoo19/custom-addons/$mod
py=/opt/odoo19/venv/bin/python3
odoo=/opt/odoo19/odoo/odoo-bin
sql() { sudo -u postgres psql -XAt -v ON_ERROR_STOP=1 -d "$db" -c "$1"; }
state() { sql "SELECT state FROM ir_module_module WHERE name='$mod'"; }
python3 -B script/check_ya_menus.py
systemctl is-active --quiet odoo19
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE state='installed' AND (name IN ('ya_kitchen_buffer','ya_capacity_reporting') OR (name='ya_sale_production_capacity' AND latest_version='19.0.1.23.0'))") == 3 ]] || {
  echo "STOP: check installed dependencies"
  sql "SELECT name,state,latest_version FROM ir_module_module WHERE name IN ('ya_capacity_reporting','ya_sale_production_capacity','ya_kitchen_buffer')"
  exit 2; }
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')") == 0 ]]
[[ $(state) =~ ^(uninstalled)?$ ]] && sudo test ! -e "$live" || { echo "STOP: check existing addon"; exit 2; }
sudo -u odoo19 "$py" -B "$odoo" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 <<'PY'
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
ref=env.ref
root=ref("ya_production_planning.menu_ya_capacity_root").parent_id
config=ref("mrp.menu_mrp_configuration",raise_if_not_found=False)
if not config or config.parent_id!=root:
    config=env["ir.ui.menu"].with_context(lang="en_US").search([("parent_id","=",root.id),("name","=","Configuration")])
assert root and len(config)==1, "Configuration not located"
report=ref("ya_capacity_reporting.menu_ya_reporting")
print("REPORT_CHILDREN",report.child_id.mapped("name"))
assert report.child_id
for key in ("menu_ya_consolidation_timer_queue","menu_ya_consolidation_timer_queue_p2","menu_ya_consolidation_timer_queue_p3","menu_ya_cutoff_settings","menu_ya_special_cutoff","menu_ya_consolidation_review_wizard"):
    assert ref("ya_sale_production_capacity."+key).active
assert ref("ya_packing_store_delivery.menu_ya_store_distribution_batches").action
assert ref("ya_workflow_navigation.menu_ya_after_production").active
assert hasattr(env["ya.packing.batch"],"action_ya_open_fg_display")
assert hasattr(env["ya.final.packing.review.wizard"],"_reopen")
env.cr.rollback()
print("DEV_YA_MENU_PREFLIGHT_OK")
PY
if [[ $1 == --check ]]; then exit 0; fi
umask 077
work=$(mktemp -d "$HOME/ya-menu-dev.XXXXXXXX")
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
sudo install -m 0644 "addons/$mod/"{__init__.py,__manifest__.py,navigation.py,ir.model.access.csv,menus.xml} "$live/"
sudo -u odoo19 "$py" -B "$odoo" -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 -i "$mod" --stop-after-init
[[ $(state) == installed ]]
sudo -u odoo19 "$py" -B "$odoo" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 <<'PY'
report=env.ref("ya_capacity_reporting.menu_ya_reporting").with_context(lang="en_US")
cap=env.ref("ya_production_planning.menu_ya_capacity_root")
assert report.name=="Report" and report.parent_id==cap.parent_id and report.child_id
print("REPORT",report.complete_name,report.child_id.mapped("name"))
for key in ("allocation_menu","pod_menu"):
    menu=env.ref("ya_production_menus."+key)
    assert menu.active and menu.action and menu.parent_id==env.ref("ya_workflow_navigation.menu_ya_after_production")
    print(menu.complete_name)
env.cr.rollback()
print("DEV_YA_MENU_REGISTRY_OK")
PY
sudo systemctl start odoo19
trap - EXIT
systemctl is-active odoo19
echo DEV_YA_MENUS_INSTALLED
