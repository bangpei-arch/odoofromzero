#!/usr/bin/env bash
# Upgrade manual WIP template draft. Never upgrade configuration addon.
set -Eeuo pipefail
umask 077
fail(){ echo "STOP: $*" >&2; exit 1; }
[[ "${1:-}" == --apply ]] || fail "Use --apply on approved DEV only"
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong host"
cd "$(dirname "$0")/.."
[[ "$(git remote get-url origin)" == *yussyakmal-dotcom/odoofromzero* ]] || fail "Wrong repo"
[[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]] || fail "Pull main first"
DB=erp-yussyakmal-mrp-test-RO_SO
ADDON=ya_wip_planning
ACTIVE=/opt/odoo19/custom-addons
CONF=/etc/odoo19.conf
PY=/opt/odoo19/venv/bin/python3
BIN=/opt/odoo19/odoo/odoo-bin
sudo -v
sudo systemctl is-active --quiet odoo19 || fail "Service not active"
sql(){ sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "$1"; }
for module in mrp stock ya_wip_management ya_sale_production_capacity ya_capacity_reporting stock_no_negative; do
    [[ "$(sql "SELECT state FROM ir_module_module WHERE name='$module'")" == installed ]] || fail "Missing installed dependency/baseline: $module"
done
[[ "$(sql "SELECT latest_version FROM ir_module_module WHERE name='ya_wip_management'")" == 19.0.1.0.2 ]] || fail "Expected accepted WIP config 19.0.1.0.2; do not upgrade automatically"
for file in __manifest__.py models/maximum_stock.py views/wip_maximum_stock_views.xml security/wip_security.xml security/ir.model.access.csv; do
    git show "1a9cbecaae39a88fffee20d4f8b16276fd5ca37f:addons/ya_wip_management/$file" | sudo cmp -s - "$ACTIVE/ya_wip_management/$file" || fail "Protected WIP config file differs: $file"
done
[[ -z "$(sql "SELECT name FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')")" ]] || fail "Pending module changes"
case "$(sql "SELECT state || ':' || latest_version FROM ir_module_module WHERE name='$ADDON'")" in
  installed:19.0.1.0.0) BASELINE=3834936888c73f091e0d27255150290bb19741df ;;
  installed:19.0.1.0.1) BASELINE=5e36407ed2f2b421c2d320965692326c4acc9fc1 ;;
  installed:19.0.1.0.2) BASELINE=2ad0e5c35eb3bb313e0dfb3af6aa3fbd68647b9c ;;
  installed:19.0.1.0.3) BASELINE=5b483082fed75663cfe65ffa6cce513416eed5af ;;
  *) fail "Expected installed WIP Planning V1.0 to V1.3 baseline" ;;
esac
CONFIGURED="$(sudo "$PY" - "$CONF" <<'PY'
import configparser,sys
cfg=configparser.RawConfigParser(strict=False)
assert cfg.read(sys.argv[1])
print(cfg.get("options","addons_path"))
PY
)"
IFS=',' read -ra ROOTS <<< "$CONFIGURED"
found=0
for root in "${ROOTS[@]}"; do
    root="$(echo "$root" | xargs)"
    [[ "$root" != "$ACTIVE" ]] || found=$((found+1))
    if [[ "$root" != "$ACTIVE" ]] && { sudo test -e "$root/$ADDON" || sudo test -L "$root/$ADDON"; }; then fail "Duplicate addon path: $root/$ADDON"; fi
done
[[ "$found" == 1 ]] || fail "Active addon root not unique"
for file in __manifest__.py models/planning.py views/planning_views.xml; do
    git show "$BASELINE:addons/$ADDON/$file" | sudo cmp -s - "$ACTIVE/$ADDON/$file" || fail "Live planning baseline differs: $file"
done
STAGE="$(mktemp -d /tmp/ya-wip-web-save.XXXXXXXX)"
PHASE=preflight
BACKUP=""
cleanup(){
    rc=$?
    trap - EXIT
    rm -rf -- "$STAGE"
    if (( rc )); then
        echo "STOP_WIP_CONFIG_PHASE: $PHASE BACKUP: $BACKUP" >&2
        case "$PHASE" in
            backup|qa) sudo systemctl start odoo19 || true ;;
            install) echo "Install interrupted; preserve backup, inspect before retry or restarting." >&2 ;;
        esac
    fi
    exit "$rc"
}
trap cleanup EXIT
git archive HEAD "addons/$ADDON" script/test_wip_planning_template_rollback_ya.py | tar -x -C "$STAGE"
sudo "$PY" - "$STAGE" <<'PY'
from pathlib import Path
from lxml import etree
import ast,csv,sys
p=Path(sys.argv[1])
for f in p.rglob("*.py"): compile(f.read_bytes(),str(f),"exec")
for f in p.rglob("*.xml"): etree.parse(str(f))
a=p/"addons/ya_wip_planning"
m=ast.literal_eval((a/"__manifest__.py").read_text())
assert set(m["depends"])=={"ya_wip_management"} and not m["auto_install"]
assert all((a/f).is_file() for f in m["data"])
assert len(list(csv.DictReader((a/"security/ir.model.access.csv").open())))==2
print("WIP_TEMPLATE_STATIC_PREFLIGHT_PASS")
PY
BACKUP="$(mktemp -d "$HOME/backup-wip-planning-template.XXXXXXXX")"
echo "BACKUP: $BACKUP"
PHASE=backup
sudo systemctl stop odoo19
sudo -u postgres pg_dump -Fc "$DB" > "$BACKUP/RO_SO.dump"
pg_restore -l "$BACKUP/RO_SO.dump" > "$BACKUP/RO_SO-toc.txt"
sql "SELECT name || ':' || coalesce(latest_version,'') FROM ir_module_module WHERE state='installed' AND name<>'$ADDON' ORDER BY name" > "$BACKUP/installed-before.txt"
echo "DB_BACKUP_LISTABLE_PASS"
sql "SELECT id,company_id,warehouse_id,product_id,uom_id,maximum_stock FROM ya_wip_maximum_stock ORDER BY id" > "$BACKUP/config-before.txt"
for table in ya_wip_planning ya_wip_planning_line; do
    sql "SELECT (to_jsonb(t) - 'material_method')::text FROM $table t ORDER BY id" > "$BACKUP/$table-before.txt"
done
PHASE=install
for file in __manifest__.py models/planning.py views/planning_views.xml; do
    mkdir -p "$BACKUP/source/$(dirname "$file")"
    sudo cat "$ACTIVE/$ADDON/$file" > "$BACKUP/source/$file"
    sudo install -m 0644 -o odoo19 -g odoo19 "$STAGE/addons/$ADDON/$file" "$ACTIVE/$ADDON/$file"
done
sudo -u odoo19 "$PY" "$BIN" -c "$CONF" -d "$DB" -u "$ADDON" --stop-after-init --no-http --max-cron-threads=0
[[ "$(sql "SELECT state || ':' || latest_version FROM ir_module_module WHERE name='$ADDON'")" == "installed:19.0.1.0.4" ]] || fail "Upgrade not confirmed"
sql "SELECT name || ':' || coalesce(latest_version,'') FROM ir_module_module WHERE state='installed' AND name<>'$ADDON' ORDER BY name" > "$BACKUP/installed-after.txt"
cmp "$BACKUP/installed-before.txt" "$BACKUP/installed-after.txt" || fail "Existing installed module list/version changed"
sql "SELECT id,company_id,warehouse_id,product_id,uom_id,maximum_stock FROM ya_wip_maximum_stock ORDER BY id" > "$BACKUP/config-after.txt"
cmp "$BACKUP/config-before.txt" "$BACKUP/config-after.txt" || fail "Existing WIP config changed"
for table in ya_wip_planning ya_wip_planning_line; do
    sql "SELECT (to_jsonb(t) - 'material_method')::text FROM $table t ORDER BY id" > "$BACKUP/$table-after.txt"
    cmp "$BACKUP/$table-before.txt" "$BACKUP/$table-after.txt" || fail "Existing planning changed"
done
[[ "$(sql "SELECT count(*) FROM ya_wip_planning_line WHERE material_method IS NOT NULL")" == 0 ]] || fail "Existing drafts unexpectedly assigned material method"
echo "DEV_WIP_TEMPLATE_UPGRADE_PASS"
PHASE=qa
sudo -u odoo19 env YA_WIP_TEMPLATE_ROLLBACK=YES "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http < "$STAGE/script/test_wip_planning_template_rollback_ya.py"
sudo systemctl start odoo19
sudo systemctl is-active --quiet odoo19 || fail "Service inactive"
PHASE=done
echo "DEV_WIP_PLANNING_TEMPLATE_PASS"
echo "ODOO19_SERVICE_ACTIVE: YES"
echo "ONLY_WIP_PLANNING_UPGRADE_EXISTING_CONFIG_AND_DRAFT_PRESERVED"
echo "GUI_WIP_TEMPLATE: PENDING"
