#!/usr/bin/env bash
# Date presentation patch only, upgrade isolated reporting addon.
set -Eeuo pipefail
umask 077
fail(){ echo "STOP: $*" >&2; exit 1; }
[[ "${1:-}" == --apply ]] || fail "Explicit --apply required"
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong DEV host"
cd "$(dirname "$0")/.."
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || fail "Wrong repository"
BASE=08dbe5b19b816e057f657bdd4e32d8420e38e6ed
CANDIDATE=9019d7361f5eea6ff3897dc2d1b7bea583330150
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
[[ "$state" == installed ]] || fail "Reporting not installed"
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
    if [[ "$root" != "$ACTIVE" ]] && sudo test -e "$root/$ADDON"; then
        fail "Duplicate report addon directory: $root/$ADDON"
    fi
done
[[ "$found" == 1 ]] || fail "Configured active addon path not unique"
# Protected source: last deployed six-file label candidate must be unchanged.
for rel in ya_finished_packing_transfer/models/finished_packing.py ya_packing_store_delivery/models/store_delivery.py ya_sale_production_capacity/models/final_packing_delivery_bridge.py ya_sale_production_capacity/models/finished_packing_integration.py ya_sale_production_capacity/models/mo2_finished_goods_wave.py ya_sale_production_capacity/models/mo_scrap_guard.py; do
    git show "588956c82480f68794ce1794543a70949d2bdd8c:addons/$rel" | sudo cmp -s - "$ACTIVE/$rel" || fail "Protected live source drift: $rel"
done
FILES=(__manifest__.py models/store_receipt_report.py views/store_receipt_report_views.xml)
for file in "${FILES[@]}"; do
    sudo test -f "$ACTIVE/$ADDON/$file" && ! sudo test -L "$ACTIVE/$ADDON/$file" || fail "Missing live file: $file"
    git show "$BASE:addons/$ADDON/$file" | sudo cmp -s - "$ACTIVE/$ADDON/$file" || fail "Live report source differs: $file"
done
STAGE="$(mktemp -d /tmp/ya-report-date.XXXXXXXX)"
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
BACKUP="$(mktemp -d "$HOME/backup-fase2-report-date.XXXXXXXX")"
echo "BACKUP: $BACKUP"
PHASE=backup
sudo systemctl stop odoo19
sudo -u postgres pg_dump -Fc "$DB" > "$BACKUP/RO_SO.dump"
pg_restore -l "$BACKUP/RO_SO.dump" > "$BACKUP/RO_SO-toc.txt"
echo DB_BACKUP_LISTABLE_PASS
PHASE=install
sudo cp -a "$ACTIVE/$ADDON" "$BACKUP/"
for file in "${FILES[@]}"; do
    sudo cp "$STAGE/$ADDON/$file" "$ACTIVE/$ADDON/$file"
    sudo cmp -s "$STAGE/$ADDON/$file" "$ACTIVE/$ADDON/$file" || fail "Copy failed: $file"
done
sudo -u odoo19 "$PY" "$BIN" -c "$CONF" -d "$DB" -u "$ADDON" --stop-after-init --no-http --max-cron-threads=0
state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$ADDON'")"
[[ "$state" == installed ]] || fail "Report addon not installed"
echo DEV_REPORT_DATE_UPGRADE_PASS
PHASE=qa
sudo -u odoo19 "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http <<'PY'
from datetime import date
from lxml import etree
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
env.cr.rollback()
env.invalidate_all(flush=False)
env.cr.execute("SET TRANSACTION READ ONLY")
try:
    Report=env["ya.store.receipt.difference"]
    assert Report._fields["delivery_date"].type=="date"
    assert Report._fields["delivery_date_label"].type=="char"
    assert not Report._fields["delivery_date_label"].store
    assert Report._order.startswith("delivery_date desc")
    row=Report.new({"delivery_date":date(2026,12,20)})
    assert row.delivery_date_label=="2026-Dec-20"
    row.delivery_date=date(2027,1,2)
    assert row.delivery_date_label=="2027-Jan-02"
    print("REPORT_DATE_LABEL_PASS: 2026-Dec-20; 2027-Jan-02")
    v=env.ref("ya_capacity_reporting.view_store_receipt_difference_list")
    tree=etree.fromstring(v.arch_db.encode())
    assert tree.xpath("./field[@name='delivery_date_label']")
    assert tree.xpath("./field[@name='delivery_date'][@optional='hide']")
    s=env.ref("ya_capacity_reporting.view_store_receipt_difference_search")
    search=etree.fromstring(s.arch_db.encode())
    assert search.xpath("./field[@name='delivery_date']")
    assert search.xpath("./filter[@date='delivery_date']")
    assert search.xpath("./filter[@name='group_date'][contains(@context,'delivery_date:day')]")
    print("NATIVE_DATE_FILTER_AND_ORDER_PRESERVED_PASS")
finally:
    env.cr.rollback()
PY
sudo systemctl start odoo19
sudo systemctl is-active --quiet odoo19
PHASE=done
echo DEV_REPORT_DATE_FORMAT_PASS
echo ODOO19_SERVICE_ACTIVE
echo "ONLY_REPORT_ADDON_UPGRADE; BUSINESS_TRANSACTION_WRITES: NONE"
echo "GUI: PENDING"
