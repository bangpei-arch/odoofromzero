#!/usr/bin/env bash
# Install only isolated report addon, no transaction addon upgrade.
set -Eeuo pipefail
umask 077
fail(){ echo "STOP: $*" >&2; exit 1; }
[[ "${1:-}" == --apply ]] || fail "Explicit --apply required"
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong DEV host"
cd "$(dirname "$0")/.."
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || fail "Wrong repository"
CANDIDATE=08dbe5b19b816e057f657bdd4e32d8420e38e6ed
DB=erp-yussyakmal-mrp-test-RO_SO
ADDON=ya_capacity_reporting
ACTIVE=/opt/odoo19/custom-addons
CONF=/etc/odoo19.conf
PY=/opt/odoo19/venv/bin/python3
BIN=/opt/odoo19/odoo/odoo-bin
git merge-base --is-ancestor "$CANDIDATE" HEAD || fail "Candidate missing"
git diff --quiet "$CANDIDATE" HEAD -- "addons/$ADDON" || fail "Candidate changed"
sudo -v
sudo systemctl is-active --quiet odoo19 || fail "Service inactive"
sudo -u odoo19 test -r "$CONF" && sudo -u odoo19 test -x "$PY" && sudo -u odoo19 test -r "$BIN" || fail "Runtime missing"
for module in ya_sale_production_capacity ya_workflow_navigation ya_packing_store_delivery ya_mo_component_consumption ya_mo_scrap_navigation; do
    state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$module'")"
    [[ "$state" == installed ]] || fail "Required dependency absent: $module"
done
state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$ADDON'")"
case "$state" in ""|uninstalled) ;; *) fail "Existing module state $state; do not reinstall";; esac
pending="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT name FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')")"
[[ -z "$pending" ]] || fail "Other pending module operations: $pending"
CONFIGURED="$(sudo "$PY" - "$CONF" <<'PY'
import configparser,sys
c=configparser.RawConfigParser(strict=False)
assert c.read(sys.argv[1])
print(c.get("options","addons_path"))
PY
)"
IFS=',' read -ra ROOTS <<< "$CONFIGURED"
found=0
for root in "${ROOTS[@]}"; do
    root="$(echo "$root" | xargs)"
    [[ "$root" != "$ACTIVE" ]] || found=$((found+1))
    if sudo test -e "$root/$ADDON" || sudo test -L "$root/$ADDON"; then
        fail "Existing addon directory: $root/$ADDON"
    fi
done
[[ "$found" == 1 ]] || fail "Configured active addon path not unique"
# Protected source: last deployed six-file label candidate must be unchanged.
for rel in ya_finished_packing_transfer/models/finished_packing.py ya_packing_store_delivery/models/store_delivery.py ya_sale_production_capacity/models/final_packing_delivery_bridge.py ya_sale_production_capacity/models/finished_packing_integration.py ya_sale_production_capacity/models/mo2_finished_goods_wave.py ya_sale_production_capacity/models/mo_scrap_guard.py; do
    git show "588956c82480f68794ce1794543a70949d2bdd8c:addons/$rel" | sudo cmp -s - "$ACTIVE/$rel" || fail "Protected live source drift: $rel"
done
STAGE="$(mktemp -d /tmp/ya-receipt-report.XXXXXXXX)"
PHASE=preflight
BACKUP=""
cleanup(){
    rc=$?
    trap - EXIT
    rm -rf -- "$STAGE"
    if (( rc )); then
        echo "STOP_REPORT_INSTALL_PHASE: $PHASE BACKUP: $BACKUP" >&2
        case "$PHASE" in
            backup) sudo systemctl start odoo19 || true ;;
            qa) sudo systemctl start odoo19 || true
                echo "Report installed but QA not PASS. Do not use new report until investigated." ;;
            install) echo "Installation interrupted. Preserve backup; inspect module state before retry." >&2 ;;
        esac
    fi
    exit "$rc"
}
trap cleanup EXIT
mkdir "$STAGE/$ADDON"
git archive "$CANDIDATE" "addons/$ADDON" | tar -x -C "$STAGE/$ADDON" --strip-components=2
sudo "$PY" - "$STAGE/$ADDON" <<'PY'
from pathlib import Path
from lxml import etree
import ast,sys
p=Path(sys.argv[1])
for f in p.rglob("*.py"):
    compile(f.read_bytes(),str(f),"exec")
for f in p.rglob("*.xml"):
    etree.parse(str(f))
manifest=ast.literal_eval((p/"__manifest__.py").read_text())
assert manifest["depends"]==["ya_workflow_navigation","ya_sale_production_capacity","ya_packing_store_delivery"]
assert not manifest["auto_install"]
print("REPORT_STATIC_PREFLIGHT_PASS")
PY
BACKUP="$(mktemp -d "$HOME/backup-fase2-receipt-report.XXXXXXXX")"
echo "BACKUP: $BACKUP"
PHASE=backup
sudo systemctl stop odoo19
sudo -u postgres pg_dump -Fc "$DB" > "$BACKUP/RO_SO.dump"
pg_restore -l "$BACKUP/RO_SO.dump" > "$BACKUP/RO_SO-toc.txt"
echo DB_BACKUP_LISTABLE_PASS
PHASE=install
sudo install -d -m 0755 -o odoo19 -g odoo19 "$ACTIVE/$ADDON"
sudo cp -a "$STAGE/$ADDON/." "$ACTIVE/$ADDON/"
sudo chown -R odoo19:odoo19 "$ACTIVE/$ADDON"
sudo chmod -R u=rwX,go=rX "$ACTIVE/$ADDON"
sudo -u odoo19 "$PY" "$BIN" -c "$CONF" -d "$DB" -i "$ADDON" --stop-after-init --no-http --max-cron-threads=0
state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$ADDON'")"
[[ "$state" == installed ]] || fail "Report addon not installed"
echo DEV_REPORT_ADDON_INSTALL_PASS
PHASE=qa
sudo -u odoo19 "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http <<'PY'
from odoo.exceptions import AccessError
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
env.cr.rollback()
env.invalidate_all(flush=False)
env.cr.execute("SET TRANSACTION READ ONLY")
try:
    operator=env["res.users"].sudo().browse(2).exists()
    assert operator and operator.active and operator.with_user(operator).has_group("ya_store_ro.group_ya_packing_admin")
    company=operator.company_id
    Report=env["ya.store.receipt.difference"].with_user(operator).with_context(
        allowed_company_ids=[company.id]).with_company(company).sudo(False)
    assert not Report.env.su
    expected,counts=Report._read_source_rows()
    print("LIVE_REPORT_SOURCE_COUNTS:",counts,"DIFFERENCES:",len(expected))
    sample=[r for r in expected if Report.env["stock.picking"].browse(r["dispatch_id"]).name=="PCK/OUT/00064"
        and Report.env["product.product"].browse(r["product_id"]).default_code=="12379"]
    assert len(sample)==1, ("STOP_EXPECTED_DEV_SAMPLE_NOT_FOUND",sample)
    row=sample[0]
    assert (row["qty_sent"],row["qty_received"],row["qty_difference"])==(40,30,10)
    assert Report.env["stock.picking"].browse(row["receipt_id"]).name=="T_KD/IN/00006"
    assert Report.env["stock.warehouse"].browse(row["store_id"]).code=="T_KD"
    assert str(row["delivery_date"])=="2026-12-20" and row["slot"]=="S1"
    print("DEV_ACTUAL_DIFFERENCE_40_30_10_PASS:",Report.env["product.product"].browse(row["product_id"]).display_name)
    menu=env.ref("ya_capacity_reporting.menu_ya_reporting")
    assert menu.parent_id==env.ref("ya_production_planning.menu_ya_capacity_root") and menu.sequence==40
    print("REPORT_MENU_SIBLING_PASS")
finally:
    env.cr.rollback()
    env.invalidate_all(flush=False)
# Create only temporary report rows, verify access and drill-down, rollback.
env.cr.execute("SET TRANSACTION READ WRITE")
created=[]
try:
    action=Report.action_open_report()
    assert action["res_model"]==Report._name and action["view_mode"]=="list"
    ids=action["domain"][0][2]
    created=list(ids)
    result=Report.search([("id","in",ids)])
    assert len(result)==len(expected)
    assert {(r.dispatch_id.id,r.receipt_id.id,r.product_id.id,r.qty_sent,r.qty_received,r.qty_difference) for r in result}=={
        (r["dispatch_id"],r["receipt_id"],r["product_id"],r["qty_sent"],r["qty_received"],r["qty_difference"]) for r in expected}
    native=result.filtered(lambda r:r.dispatch_id.name=="PCK/OUT/00064" and r.product_id.default_code=="12379").ensure_one()
    assert native.action_open_dispatch()["res_id"]==native.dispatch_id.id
    assert native.action_open_receipt()["res_id"]==native.receipt_id.id
    try:
        Report.create([row])
    except AccessError:
        print("MANUAL_REPORT_CREATE_BLOCKED_PASS")
    else:
        raise AssertionError("Manual report creation accepted")
    try:
        native.write({"qty_difference":999})
    except AccessError:
        print("MANUAL_REPORT_EDIT_BLOCKED_PASS")
    else:
        raise AssertionError("Manual report edit accepted")
    print("REPORT_LIST_NATIVE_DRILLDOWN_PASS")
finally:
    env.cr.rollback()
    env.invalidate_all(flush=False)
    with env.registry.cursor() as cr:
        cr.execute("SET TRANSACTION READ ONLY")
        cr.execute("SELECT count(*) FROM ya_store_receipt_difference WHERE id=ANY(%s)",[created])
        assert cr.fetchone()[0]==0
    print("REPORT_QA_ROWS_ROLLED_BACK")
print("DEV_REPORT_SOURCE_AND_ROLLBACK_QA_PASS")
PY
sudo systemctl start odoo19
sudo systemctl is-active --quiet odoo19
PHASE=done
echo DEV_STORE_RECEIPT_REPORT_INSTALL_AND_QA_PASS
echo ODOO19_SERVICE_ACTIVE
echo "NEW REPORT SCHEMA ONLY; EXISTING TRANSACTION ADDON UPGRADES: NONE"
echo "GUI: PENDING"
