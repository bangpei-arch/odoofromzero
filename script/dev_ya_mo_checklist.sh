#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(hostname -s) == odoo19c && $# == 1 && ( $1 == --check || $1 == --apply ) ]] || {
  echo 'DEV odoo19c only. Use --check or --apply'; exit 2; }
db=erp-yussyakmal-mrp-test-RO_SO
mod=ya_mo_checklist
live=/opt/odoo19/custom-addons/$mod
py=/opt/odoo19/venv/bin/python3
odoo=/opt/odoo19/odoo/odoo-bin
sql() { sudo -u postgres psql -XAt -v ON_ERROR_STOP=1 -d "$db" -c "$1"; }
state() { sql "SELECT state FROM ir_module_module WHERE name='$mod'"; }
python3 -B script/check_ya_mo_checklist.py
systemctl is-active --quiet odoo19
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE state='installed' AND (name IN ('ya_production_menus','ya_capacity_reporting') OR (name='ya_sale_production_capacity' AND latest_version='19.0.1.23.0'))") == 3 ]] || {
  echo "STOP: check installed dependencies"
  sql "SELECT name,state,latest_version FROM ir_module_module WHERE name IN ('ya_capacity_reporting','ya_sale_production_capacity','ya_production_menus')"
  exit 2; }
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')") == 0 ]]
[[ $(state) =~ ^(uninstalled)?$ ]] && sudo test ! -e "$live" || { echo "STOP: check existing addon"; exit 2; }
sudo -u odoo19 "$py" -B "$odoo" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 <<'PY'
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
assert env.ref("ya_capacity_reporting.menu_ya_reporting").active
assert env.ref("mrp.group_mrp_user")
for model, path in [
    ("mrp.production", "ya_packing_batch_line_id.batch_id"),
    ("ya.sale.mo2.release.line", "finalization_id"),
    ("ya.p3.line", "finalization_id"),
]:
    target = env[model]
    for part in path.split("."):
        target = env[target._fields[part].comodel_name]
    assert {"delivery_date", "slot"} <= set(target._fields)
    if model != "mrp.production":
        assert env[model]._fields["mo_id"].comodel_name == "mrp.production"
print("CHECKLIST_LINKS_OK")
env.cr.rollback()
print("DEV_YA_MO_CHECKLIST_PREFLIGHT_OK")
PY
if [[ $1 == --check ]]; then exit 0; fi
umask 077
work=$(mktemp -d "$HOME/ya-checklist-dev.XXXXXXXX")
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
sudo install -m 0644 "addons/$mod/"{__init__.py,__manifest__.py,wizard.py,grouping.py,ir.model.access.csv,checklist.xml} "$live/"
sudo -u odoo19 "$py" -B "$odoo" -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 -i "$mod" --stop-after-init
[[ $(state) == installed ]]
sudo -u odoo19 "$py" -B "$odoo" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 <<'PY'
menu = env.ref("ya_mo_checklist.menu_checklist")
assert menu.active and menu.action and menu.parent_id == env.ref("ya_capacity_reporting.menu_ya_reporting")
print(menu.complete_name)
orders = env["mrp.production"].search([
    ("company_id", "=", env.company.id), ("ya_packing_batch_line_id", "!=", False),
    ("state", "in", ["confirmed", "progress", "to_close", "done"])], order="id desc", limit=1)
if orders:
    batch = orders.ya_packing_batch_line_id.batch_id
    wizard = env["ya.mo.checklist"].create(dict(delivery_date=batch.delivery_date,
        slot=batch.slot, history=orders.state=="done"))
    pages = wizard._pages()
    assert any(orders.name in ref for page in pages for line in page["lines"] for ref in line["refs"])
    html, fmt = env["ir.actions.report"]._render_qweb_html("ya_mo_checklist.print_checklist", wizard.ids)
    assert fmt == "html" and "Qty Buat" in str(html)
    print("CHECKLIST_HTML_OK", batch.delivery_date, batch.slot, len(pages))
else:
    print("CHECKLIST_HTML_SKIPPED_NO_MO1")
env.cr.rollback()
print("DEV_YA_MO_CHECKLIST_REGISTRY_OK")
PY
sudo systemctl start odoo19
trap - EXIT
systemctl is-active odoo19
echo DEV_YA_MO_CHECKLIST_INSTALLED
