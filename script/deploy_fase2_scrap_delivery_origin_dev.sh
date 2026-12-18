#!/usr/bin/env bash
# Deploy only native Scrap Source Document default; existing posting guard unchanged.
# DEV only; no -u, no schema changes, no business data changes.
set -Eeuo pipefail
umask 077
MODE="${1:---check}"
case "$MODE" in --check|--apply) ;; *) echo STOP_USE_CHECK_OR_APPLY; exit 2;; esac
fail() { echo "STOP: $*" >&2; exit 1; }
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong DEV host"
cd "$(dirname "$0")/.."
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || fail "Wrong repository"
BASE=f856e0607daacdf9182333ad04d1448cdabae583
CANDIDATE=25e879f9da035853b991d540543bb306975431a6
PREFIX=addons/ya_sale_production_capacity/models
ADDON=ya_sale_production_capacity
CONF=/etc/odoo19.conf
PY=/opt/odoo19/venv/bin/python3
BIN=/opt/odoo19/odoo/odoo-bin
DB=erp-yussyakmal-mrp-test-RO_SO
# __init__ last, so its new imports are already present.
FILES=(mo_scrap_guard.py)
git merge-base --is-ancestor "$BASE" "$CANDIDATE" || fail "Wrong candidate ancestry"
git merge-base --is-ancestor "$CANDIDATE" origin/main || fail "Candidate not on origin/main"
sudo -v
sudo -u odoo19 test -r "$CONF" && sudo -u odoo19 test -x "$PY" && sudo -u odoo19 test -r "$BIN" || fail "Odoo config/runtime unavailable"
sudo systemctl is-active --quiet odoo19 || fail "Service not active"
CONFIGURED="$(sudo "$PY" - "$CONF" <<'PY'
import configparser,sys
cfg=configparser.RawConfigParser(strict=False)
assert cfg.read(sys.argv[1])
print(cfg.get("options","addons_path"))
PY
)"
IFS=',' read -ra ROOTS <<< "$CONFIGURED"
LIVE=""
for root in "${ROOTS[@]}"; do
    root="$(echo "$root" | xargs)"
    if sudo test -f "$root/$ADDON/__manifest__.py"; then
        [[ -z "$LIVE" ]] || fail "Multiple active addons"
        LIVE="$(sudo readlink -f "$root/$ADDON/models")"
    fi
done
[[ "$LIVE" == "/opt/odoo19/custom-addons/$ADDON/models" ]] || fail "Unexpected live addon: $LIVE"
sudo -u odoo19 test -x "$LIVE" || fail "Odoo cannot traverse live models"
STAGE="$(mktemp -d /tmp/ya-mo-scrap-deploy.XXXXXXXX)"
BACKUP=""
STARTED=0
SUCCESS=0
cleanup() {
    local rc=$? restore_failed=0
    trap - EXIT
    if (( STARTED && ! SUCCESS )); then
        set +e
        echo "ROLLBACK_DEPLOYMENT: $BACKUP" >&2
        sudo systemctl stop odoo19 || restore_failed=1
        for file in "${FILES[@]}"; do
            if sudo test -f "$BACKUP/$file"; then
                sudo cp -p "$BACKUP/$file" "$LIVE/$file" || restore_failed=1
                sudo cmp -s "$BACKUP/$file" "$LIVE/$file" || restore_failed=1
            elif grep -Fxq "$file" "$BACKUP/absent.txt"; then
                sudo rm -f -- "$LIVE/$file" || restore_failed=1
                if sudo test -e "$LIVE/$file"; then restore_failed=1; fi
            else
                restore_failed=1
            fi
        done
        if (( restore_failed == 0 )); then
            sudo systemctl start odoo19 && sudo systemctl is-active --quiet odoo19 || restore_failed=1
        fi
        if (( restore_failed )); then
            echo "ROLLBACK_NEEDS_MANUAL_ATTENTION: $BACKUP" >&2
        else
            echo "DEPLOYMENT_ROLLBACK_RESTORED"
        fi
        rc=1
    fi
    rm -rf -- "$STAGE"
    exit "$rc"
}
trap cleanup EXIT
mkdir -p "$STAGE/new" "$STAGE/base"
echo "MODE: $MODE"
echo "BASE: $BASE"
echo "CANDIDATE: $CANDIDATE"
echo "ACTIVE_ADDON_MODELS_PATH: $LIVE"
changes=0
for file in "${FILES[@]}"; do
    rel="$PREFIX/$file"
    git show "$CANDIDATE:$rel" > "$STAGE/new/$file"
    if sudo test -L "$LIVE/$file"; then fail "Live symlink: $file"; fi
    if sudo test -e "$LIVE/$file"; then
        sudo test -f "$LIVE/$file" && sudo -u odoo19 test -r "$LIVE/$file" || fail "Invalid live file: $file"
        if sudo cmp -s "$STAGE/new/$file" "$LIVE/$file"; then
            echo "ALREADY_CANDIDATE: $file"
            continue
        fi
        git show "$BASE:$rel" > "$STAGE/base/$file" 2>/dev/null || fail "Unexpected existing file: $file"
        sudo cmp -s "$STAGE/base/$file" "$LIVE/$file" || fail "Live baseline differs: $file"
        echo "READY_UPDATE: $file"
    else
        fail "Missing original live file: $file"
        echo "READY_NEW: $file"
    fi
    changes=$((changes+1))
done
# Retain the previously deployed yield rule and original production gate.
for file in mo2_finished_goods_rules.py closing_lifecycle.py; do
    git show "$CANDIDATE:$PREFIX/$file" > "$STAGE/base/$file"
    sudo cmp -s "$STAGE/base/$file" "$LIVE/$file" || fail "Protected source differs: $file"
done
sudo "$PY" -c 'from pathlib import Path; import sys; [compile(p.read_bytes(),str(p),"exec") for p in Path(sys.argv[1]).glob("*.py")]' "$STAGE/new"
echo "PREFLIGHT_COMPILE_AND_BASELINE_PASS"
echo "FILES_REQUIRING_UPDATE: $changes"
if [[ "$MODE" == --check ]]; then
    echo "SCRAP_DEV_CHECK_PASS: NO_LIVE_WRITE_NO_RESTART"
    exit 0
fi
BACKUP="$(mktemp -d "$HOME/backup-fase2-scrap-delivery-origin.XXXXXXXX")"
: > "$BACKUP/absent.txt"
for file in "${FILES[@]}"; do
    if sudo test -f "$LIVE/$file"; then
        sudo cp -p "$LIVE/$file" "$BACKUP/$file"
        sudo cmp -s "$BACKUP/$file" "$LIVE/$file" || fail "Backup mismatch: $file"
    else
        printf '%s\n' "$file" >> "$BACKUP/absent.txt"
    fi
done
echo "BACKUP: $BACKUP"
# Stop DEV workers during the multi-file replacement; never expose mixed imports.
STARTED=1
sudo systemctl stop odoo19
for file in "${FILES[@]}"; do
    if sudo cmp -s "$STAGE/new/$file" "$LIVE/$file"; then continue; fi
    if sudo test -f "$LIVE/$file"; then
        sudo cp "$STAGE/new/$file" "$LIVE/$file"
        sudo chown --reference="$BACKUP/$file" "$LIVE/$file"
        sudo chmod --reference="$BACKUP/$file" "$LIVE/$file"
    else
        owner="$(sudo stat -c %u "$LIVE/finished_packing_integration.py")"
        group="$(sudo stat -c %g "$LIVE/finished_packing_integration.py")"
        sudo install -m 0644 -o "$owner" -g "$group" "$STAGE/new/$file" "$LIVE/$file"
    fi
    echo "INSTALLED: $file"
done
for file in "${FILES[@]}"; do
    sudo cmp -s "$STAGE/new/$file" "$LIVE/$file" || fail "Installed bytes mismatch: $file"
    sudo -u odoo19 test -r "$LIVE/$file" || fail "Installed file unreadable: $file"
done
# Verify registry and loaded runtime from the actual configured addon, no
# fixture, no module upgrade, no commit. Shell smoke uses read-only SQL
# transaction after registry startup and explicit rollback.
sudo -u odoo19 env PYTHONDONTWRITEBYTECODE=1 "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http <<'PY'
import inspect
from pathlib import Path
from odoo.addons.ya_sale_production_capacity.models import mo_scrap_guard, mo_scrap_native_source, final_packing_supply
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
env.cr.rollback()
env.invalidate_all(flush=False)
env.cr.execute("SET TRANSACTION READ ONLY")
try:
    root=Path("/opt/odoo19/custom-addons/ya_sale_production_capacity/models").resolve()
    for module in (mo_scrap_guard,mo_scrap_native_source,final_packing_supply):
        assert Path(module.__file__).resolve().parent==root, module.__file__
    for model,method,file in (
        ("ya.packing.batch","action_ya_fg_move_to_packing","finished_packing_integration.py"),
        ("ya.packing.batch","_compute_ya_fg_display","finished_packing_display.py"),
        ("ya.sale.mo2.release.line","_ya_create_mo2_fg_transfer","mo2_finished_goods_wave.py"),
        ("stock.scrap","do_scrap","mo_scrap_guard.py"),
        ("mrp.production","button_scrap","mo_scrap_guard.py"),
    ):
        fn=getattr(type(env[model]),method)
        source=Path(inspect.getsourcefile(fn)).resolve()
        assert source==root/file,(model,method,str(source))
        print("LIVE_RUNTIME_METHOD:",model,method,str(source))
    from odoo.addons.ya_store_ro.models.date_labels import format_ymondd
    # Read-only menu/default proof for the actual available linked MO(s).
    M=env["mrp.production"]
    menu_action=M.action_ya_open_scrap_production()
    eligible=M.search(menu_action["domain"]).filtered(lambda m:m.ya_scrap_nav_status=="ready")
    for mo in eligible[:10]:
        batch=mo_scrap_guard.design_b_batch(mo,mo.product_id)
        expected="Pengiriman %s %s"%(format_ymondd(batch.delivery_date),batch.slot)
        native=mo.button_scrap()
        assert native==mo.action_ya_scrap_from_list()
        assert native["context"]["default_origin"]==expected
        Scrap=env["stock.scrap"].with_context(native["context"])
        assert Scrap.default_get(["origin","production_id","product_id"])==dict(
            origin=expected,production_id=mo.id,product_id=mo.product_id.id)
        print("NATIVE_SCRAP_DELIVERY_ORIGIN_DEFAULT_PASS:",mo.name,expected)
    if not eligible:
        print("LIVE_ORIGIN_DEFAULT_CHECK_SKIPPED: no eligible MO; GUI pending")
    print("LIVE_SCRAP_REGISTRY_READONLY_PASS")
finally:
    env.cr.rollback()
PY
sudo systemctl start odoo19
sudo systemctl is-active --quiet odoo19 || fail "Service start failed"
SUCCESS=1
echo "DEV_SCRAP_DELIVERY_ORIGIN_DEPLOY_PASS"
echo "ODOO19_SERVICE_ACTIVE: YES"
echo "CANDIDATE: $CANDIDATE"
echo "ONLY_SOURCE_DOCUMENT_DEFAULT_CHANGED: YES"
echo "BUSINESS_DATA_WRITES: NONE; ADDON_UPGRADE: NONE"
echo "GUI: PENDING; HISTORICAL_SCRAP_UNCHANGED"
