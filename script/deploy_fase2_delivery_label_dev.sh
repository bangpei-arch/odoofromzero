#!/usr/bin/env bash
# Deploy exactly the six tested source files. No schema/data migration or -u.
set -Eeuo pipefail
umask 077
fail() { echo "STOP: $*" >&2; exit 1; }
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong DEV host"
[[ "${1:-}" == --apply ]] || fail "Explicit --apply required"
cd "$(dirname "$0")/.."
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || fail "Wrong repository"
CANDIDATE=588956c82480f68794ce1794543a70949d2bdd8c
BASE=c51f9a3541dde1ce8de995e8eb5b091975766b78
SCRAP_BASE=f856e0607daacdf9182333ad04d1448cdabae583
QA=6ca42323d6bf6232480aa77f3372ebe0a3d6cffc
PY=/opt/odoo19/venv/bin/python3
CONF=/etc/odoo19.conf
BIN=/opt/odoo19/odoo/odoo-bin
DB=erp-yussyakmal-mrp-test-RO_SO
LIVE=/opt/odoo19/custom-addons
FILES=(
ya_finished_packing_transfer/models/finished_packing.py
ya_packing_store_delivery/models/store_delivery.py
ya_sale_production_capacity/models/final_packing_delivery_bridge.py
ya_sale_production_capacity/models/finished_packing_integration.py
ya_sale_production_capacity/models/mo2_finished_goods_wave.py
ya_sale_production_capacity/models/mo_scrap_guard.py
)
git merge-base --is-ancestor "$QA" HEAD || fail "Reviewed QA not in HEAD"
git merge-base --is-ancestor "$CANDIDATE" HEAD || fail "Candidate not in HEAD"
for rel in "${FILES[@]}"; do
    git diff --quiet "$CANDIDATE" HEAD -- "addons/$rel" || fail "Candidate changed since QA: $rel"
done
sudo -v
sudo systemctl is-active --quiet odoo19 || fail "DEV service not active"
CONFIGURED="$(sudo "$PY" - "$CONF" <<'PY'
import configparser,sys
c=configparser.RawConfigParser(strict=False)
assert c.read(sys.argv[1])
print(c.get("options","addons_path"))
PY
)"
IFS=',' read -ra ROOTS <<< "$CONFIGURED"
for addon in ya_finished_packing_transfer ya_packing_store_delivery ya_sale_production_capacity; do
    found=""
    for root in "${ROOTS[@]}"; do
        root="$(echo "$root" | xargs)"
        if sudo test -f "$root/$addon/__manifest__.py"; then
            [[ -z "$found" ]] || fail "Multiple active addon paths: $addon"
            found="$(sudo readlink -f "$root/$addon")"
        fi
    done
    [[ "$found" == "$LIVE/$addon" ]] || fail "Unexpected addon location: $addon $found"
done
STAGE="$(mktemp -d /tmp/ya-delivery-label-deploy.XXXXXXXX)"
BACKUP=""
STARTED=0
SUCCESS=0
cleanup() {
    local rc=$? failed=0
    trap - EXIT
    if (( STARTED && ! SUCCESS )); then
        set +e
        echo "ROLLBACK_DEPLOYMENT: $BACKUP"
        sudo systemctl stop odoo19 || failed=1
        for rel in "${FILES[@]}"; do
            sudo cp -p "$BACKUP/$rel" "$LIVE/$rel" || failed=1
            sudo cmp -s "$BACKUP/$rel" "$LIVE/$rel" || failed=1
        done
        if (( failed == 0 )); then
            sudo systemctl start odoo19 && sudo systemctl is-active --quiet odoo19 || failed=1
        fi
        if (( failed )); then
            echo "ROLLBACK_NEEDS_MANUAL_ATTENTION: $BACKUP"
        else
            echo DEPLOYMENT_ROLLBACK_RESTORED
        fi
        rc=1
    fi
    rm -rf -- "$STAGE"
    exit "$rc"
}
trap cleanup EXIT
count=0
for rel in "${FILES[@]}"; do
    mkdir -p "$STAGE/new/$(dirname "$rel")" "$STAGE/base/$(dirname "$rel")"
    ref="$BASE"
    [[ "$rel" != */mo_scrap_guard.py ]] || ref="$SCRAP_BASE"
    git show "$ref:addons/$rel" > "$STAGE/base/$rel"
    git show "$CANDIDATE:addons/$rel" > "$STAGE/new/$rel"
    sudo test -f "$LIVE/$rel" && ! sudo test -L "$LIVE/$rel" || fail "Invalid live file: $rel"
    sudo -u odoo19 test -r "$LIVE/$rel" || fail "Unreadable live file: $rel"
    if sudo cmp -s "$STAGE/new/$rel" "$LIVE/$rel"; then
        count=$((count+1))
    else
        sudo cmp -s "$STAGE/base/$rel" "$LIVE/$rel" || fail "Live baseline drift: $rel"
    fi
done
[[ "$count" == 0 || "$count" == 6 ]] || fail "Mixed candidate/baseline; inspect before deployment"
sudo "$PY" -c 'from pathlib import Path; import sys; [compile(p.read_bytes(),str(p),"exec") for p in Path(sys.argv[1]).rglob("*.py")]' "$STAGE/new"
echo PINNED_SIX_FILE_COMPILE_AND_BASELINE_PASS
if [[ "$count" == 0 ]]; then
    BACKUP="$(mktemp -d "$HOME/backup-fase2-delivery-label.XXXXXXXX")"
    for rel in "${FILES[@]}"; do
        mkdir -p "$BACKUP/$(dirname "$rel")"
        sudo cp -p "$LIVE/$rel" "$BACKUP/$rel"
        sudo cmp -s "$LIVE/$rel" "$BACKUP/$rel" || fail "Backup mismatch: $rel"
    done
    echo "BACKUP: $BACKUP"
    STARTED=1
    sudo systemctl stop odoo19
    for rel in "${FILES[@]}"; do
        sudo cp "$STAGE/new/$rel" "$LIVE/$rel"
        sudo chown --reference="$BACKUP/$rel" "$LIVE/$rel"
        sudo chmod --reference="$BACKUP/$rel" "$LIVE/$rel"
        echo "INSTALLED: $rel"
    done
else
    echo ALREADY_CANDIDATE_BYTES
fi
for rel in "${FILES[@]}"; do
    sudo cmp -s "$LIVE/$rel" "$STAGE/new/$rel" || fail "Installed bytes mismatch: $rel"
done
sudo -u odoo19 env PYTHONDONTWRITEBYTECODE=1 "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http <<'PY'
from pathlib import Path
from odoo.addons.ya_finished_packing_transfer.models import finished_packing
from odoo.addons.ya_packing_store_delivery.models import store_delivery
from odoo.addons.ya_sale_production_capacity.models import final_packing_delivery_bridge, finished_packing_integration, mo2_finished_goods_wave, mo_scrap_guard
from odoo.addons.ya_store_ro.models.date_labels import format_ymondd
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
env.cr.rollback()
env.invalidate_all(flush=False)
env.cr.execute("SET TRANSACTION READ ONLY")
try:
    for module in (finished_packing,store_delivery,final_packing_delivery_bridge,finished_packing_integration,mo2_finished_goods_wave,mo_scrap_guard):
        path=Path(module.__file__).resolve()
        assert path.is_relative_to(Path("/opt/odoo19/custom-addons")),path
        print("LIVE_SOURCE_LOADED:",path)
    assert not env["ir.module.module"].sudo().search_count([("name","=","ya_delivery_schedule"),("state","in",["installed","to install","to upgrade"])])
    M=env["mrp.production"]
    menu=M.action_ya_open_scrap_production()
    eligible=M.search(menu["domain"]).filtered(lambda m:m.ya_scrap_nav_status=="ready")
    for mo in eligible[:10]:
        batch=mo_scrap_guard.design_b_batch(mo,mo.product_id)
        expected="%s / Pengiriman %s %s"%(mo.picking_type_id.warehouse_id.code,format_ymondd(batch.delivery_date),batch.slot)
        a=mo.button_scrap()
        assert a==mo.action_ya_scrap_from_list()
        assert a["context"]["default_origin"]==expected
        print("LIVE_SCRAP_DEFAULT_PASS:",mo.name,expected)
    if not eligible:
        print("LIVE_SCRAP_DEFAULT_GUI_PENDING_NO_ELIGIBLE_MO")
    print("LIVE_DELIVERY_LABEL_REGISTRY_READONLY_PASS")
finally:
    env.cr.rollback()
PY
if (( STARTED )); then
    sudo systemctl start odoo19
fi
sudo systemctl is-active --quiet odoo19
SUCCESS=1
echo DEV_DELIVERY_LABEL_DEPLOY_PASS
echo ODOO19_SERVICE_ACTIVE
echo "CANDIDATE: $CANDIDATE"
echo "BUSINESS_DATA_WRITES: NONE; MODULE_UPGRADE: NONE; SCHEMA_CHANGE: NONE"
echo "GUI: PENDING; HISTORICAL_DOCUMENTS_UNCHANGED"
