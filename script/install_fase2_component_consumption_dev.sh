#!/usr/bin/env bash
# Install isolated opt-in addon on approved DEV DB only, then native rollback test.
# Existing addons and business BoM configuration are not modified.
set -Eeuo pipefail
umask 077
fail(){ echo "STOP: $*" >&2; exit 1; }
[[ "${1:-}" == --apply ]] || fail "Use --apply for isolated DEV install + rollback QA"
[[ "$(hostname -s)" == odoo19c ]] || fail "Wrong host"
cd "$(dirname "$0")/.."
[[ "$(git remote get-url origin)" == *bangpei-arch/odoofromzero* ]] || fail "Wrong repo"
CANDIDATE=b24741be2e5c76a9d8577377c94c6da56ee23cfb
TEST_REF=aaa5f541d0af691b44555d67e95eb281a2c1053d
DB=erp-yussyakmal-mrp-test-RO_SO
ADDON=ya_mo_component_consumption
ACTIVE=/opt/odoo19/custom-addons
CONF=/etc/odoo19.conf
PY=/opt/odoo19/venv/bin/python3
BIN=/opt/odoo19/odoo/odoo-bin
git merge-base --is-ancestor "$CANDIDATE" origin/main || fail "Candidate missing from main"
git merge-base --is-ancestor "$TEST_REF" origin/main || fail "Test missing from main"
sudo -v
sudo systemctl is-active --quiet odoo19 || fail "Service not active"
sudo -u odoo19 test -r "$CONF" && sudo -u odoo19 test -x "$PY" && sudo -u odoo19 test -r "$BIN" || fail "Runtime missing"
# Require existing OCA installation: never implicitly install dependencies.
for module in ya_sale_production_capacity mrp_account stock_no_negative; do
    state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$module'")"
    [[ "$state" == installed ]] || fail "Required dependency not installed: $module ($state). No changes."
done
state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$ADDON'")"
case "$state" in ""|uninstalled) ;; *) fail "Addon already registered in state $state; do not reinstall";; esac
pending="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT name FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')")"
[[ -z "$pending" ]] || fail "Other pending module operations: $pending"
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
    if sudo test -e "$root/$ADDON" || sudo test -L "$root/$ADDON"; then
        fail "Existing addon directory: $root/$ADDON"
    fi
done
[[ "$found" == 1 ]] || fail "Configured active addon directory not unique"
sudo test -d "$ACTIVE" || fail "Active addon root missing"
# Ensure previous approved Scrap code is still the tested active candidate.
for file in __init__.py mo_scrap_guard.py finished_packing_integration.py final_packing_supply.py closing_lifecycle.py; do
    git show "f856e0607daacdf9182333ad04d1448cdabae583:addons/ya_sale_production_capacity/models/$file" |         sudo cmp -s - "$ACTIVE/ya_sale_production_capacity/models/$file" || fail "Protected live file differs: $file"
done
STAGE="$(mktemp -d /tmp/ya-component-basis.XXXXXXXX)"
PHASE=preflight
BACKUP=""
cleanup(){
    rc=$?
    trap - EXIT
    rm -rf -- "$STAGE"
    if (( rc )); then
        echo "STOP_COMPONENT_INSTALL_PHASE: $PHASE BACKUP: $BACKUP" >&2
        case "$PHASE" in
            backup) sudo systemctl start odoo19 || true ;;
            qa) sudo systemctl start odoo19 || true
                echo "Addon installed, QA not PASS. No persistent BoM configuration. Do not activate."
                ;;
            install) echo "Installation interrupted. Preserve backup; do not restore or retry blindly." >&2 ;;
        esac
    fi
    exit "$rc"
}
trap cleanup EXIT
mkdir "$STAGE/$ADDON"
git archive "$CANDIDATE" "addons/$ADDON" | tar -x -C "$STAGE/$ADDON" --strip-components=2
git show "$TEST_REF:script/test_fase2_automatic_mixed_consumption_rollback.py" > "$STAGE/test.py"
sudo "$PY" - "$STAGE" <<'PY'
from pathlib import Path
from lxml import etree
import ast,sys
p=Path(sys.argv[1])
for f in p.rglob("*.py"):
    compile(f.read_bytes(),str(f),"exec")
for f in p.rglob("*.xml"):
    etree.parse(str(f))
manifest=ast.literal_eval((p/"ya_mo_component_consumption"/"__manifest__.py").read_text())
assert manifest["depends"]==["ya_sale_production_capacity","mrp_account","stock_no_negative"]
assert not manifest["auto_install"]
print("COMPONENT_ADDON_STATIC_PREFLIGHT_PASS")
PY
BACKUP="$(mktemp -d "$HOME/backup-fase2-component-basis.XXXXXXXX")"
echo "BACKUP: $BACKUP"
PHASE=backup
sudo systemctl stop odoo19
sudo -u postgres pg_dump -Fc "$DB" > "$BACKUP/RO_SO.dump"
pg_restore -l "$BACKUP/RO_SO.dump" > "$BACKUP/RO_SO-toc.txt"
echo "DB_BACKUP_LISTABLE_PASS"
PHASE=install
sudo install -d -m 0755 -o odoo19 -g odoo19 "$ACTIVE/$ADDON"
sudo cp -a "$STAGE/$ADDON/." "$ACTIVE/$ADDON/"
sudo chown -R odoo19:odoo19 "$ACTIVE/$ADDON"
sudo chmod -R u=rwX,go=rX "$ACTIVE/$ADDON"
sudo -u odoo19 "$PY" "$BIN" -c "$CONF" -d "$DB" -i "$ADDON" --stop-after-init --no-http --max-cron-threads=0
state="$(sudo -u postgres psql -X -At -v ON_ERROR_STOP=1 -d "$DB" -c "SELECT state FROM ir_module_module WHERE name='$ADDON'")"
[[ "$state" == installed ]] || fail "Module not installed"
echo "DEV_COMPONENT_ADDON_INSTALL_PASS"
PHASE=qa
sudo -u odoo19 "$PY" "$BIN" shell -c "$CONF" -d "$DB" --no-http < "$STAGE/test.py"
sudo systemctl start odoo19
sudo systemctl is-active --quiet odoo19 || fail "Service inactive"
PHASE=done
echo "DEV_COMPONENT_ADDON_AND_ROLLBACK_QA_PASS"
echo "ODOO19_SERVICE_ACTIVE: YES"
echo "PERSISTENT_BOM_CONFIGURATION: NONE"
echo "GUI: PENDING"
