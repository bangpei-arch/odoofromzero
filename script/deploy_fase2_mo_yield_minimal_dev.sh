#!/usr/bin/env bash
# Deploy only the four reviewed Fase2 MO1/MO2 yield Python files to DEV.
# Usage: bash script/deploy_fase2_mo_yield_minimal_dev.sh --check|--apply
# Standard workflow: cd ~/odoofromzero && git pull --ff-only && bash script/deploy_fase2_mo_yield_minimal_dev.sh --apply
# No database writes, no Odoo -u, no Fase1 addon edits. --apply restarts odoo19.
set -Eeuo pipefail
umask 077

MODE="${1:---check}"
case "$MODE" in
    --check|--apply) ;;
    *) echo "STOP: use --check or --apply" >&2; exit 2 ;;
esac

fail() { echo "STOP: $*" >&2; exit 1; }
HOST="$(hostname -s)"
[[ "$HOST" == "odoo19c" ]] || fail "Expected development host odoo19c, got $HOST"

REPO="${YA_REPO:-$HOME/odoofromzero}"
CONF="/etc/odoo19.conf"
PYTHON="/opt/odoo19/venv/bin/python3"
TARGET_REF="origin/main"
# Fixed known-good source baseline before the four-file yield correction.
BASE_REF="5ff20aefb17eb229073726c09b03615aa7cb1a53"
PREFIX="addons/ya_sale_production_capacity/models"
FILES=(
  finished_packing_integration.py
  finished_packing_display.py
  final_packing_supply.py
  mo2_finished_goods_rules.py
)

[[ -d "$REPO" ]] || fail "Repository checkout missing: $REPO"
# Feri's unprivileged test can report a false "missing" for protected paths.
# Check existence and runtime access separately; do not guess alternate paths.
echo "ODOO_CONFIG_PATH: $CONF"
echo "ODOO_PYTHON_PATH: $PYTHON"
sudo -v || fail "sudo access required for deployment preflight"
sudo test -f "$CONF" || fail "Odoo configuration file not found (checked with sudo): $CONF"
sudo test -x "$PYTHON" || fail "Odoo Python missing or not executable (checked with sudo): $PYTHON"
sudo -u odoo19 test -r "$CONF" || fail "Odoo service user cannot read configuration: $CONF"
sudo -u odoo19 test -x "$PYTHON" || fail "Odoo service user cannot execute Python: $PYTHON"
echo "ODOO_CONFIG_AND_PYTHON_PREFLIGHT: PASS"
git -C "$REPO" rev-parse --is-inside-work-tree >/dev/null || fail "Invalid Git checkout"

# Only configured Odoo addons roots may be deployment targets. Never assume
# that /opt/odoo19/custom-addons exists; never create a new addon directory
# just to make this patch deployable.
ADDONS_CONFIG="$(
    sudo "$PYTHON" - "$CONF" <<'PY'
import configparser
import os
import sys
cfg = configparser.RawConfigParser(strict=False)
if not cfg.read(sys.argv[1]):
    sys.exit("Cannot read Odoo config")
if not cfg.has_section("options"):
    sys.exit("Missing [options] section in Odoo config")
raw = cfg.get("options", "addons_path", fallback="").strip()
if not raw:
    sys.exit("No addons_path in Odoo config")
for root in raw.split(","):
    root = root.strip()
    if root:
        print(os.path.abspath(os.path.expanduser(root)))
PY
)" || fail "Failed to parse configured Odoo addons paths"
mapfile -t ADDONS_ROOTS <<< "$ADDONS_CONFIG"
CANDIDATES=()
echo "CONFIGURED_ADDONS_PATHS:"
for root in "${ADDONS_ROOTS[@]}"; do
    echo "  $root"
    # Inspect protected deployment directories with the same privileges as
    # the configuration preflight, not Feri's unprivileged shell.
    if ! sudo test -d "$root"; then
        echo "    ROOT_NOT_FOUND (sudo): $root"
        continue
    fi
    addon="$root/ya_sale_production_capacity"
    if ! sudo test -e "$addon" && ! sudo test -L "$addon"; then
        echo "    ADDON_NOT_FOUND (sudo): $addon"
        continue
    fi
    sudo test -f "$addon/__manifest__.py" &&
        sudo test -d "$addon/models" &&
        sudo test -f "$addon/models/finished_packing_integration.py" ||
        fail "Incomplete addon source (checked with sudo): $addon"
    sudo -u odoo19 test -r "$addon/__manifest__.py" &&
        sudo -u odoo19 test -x "$addon/models" &&
        sudo -u odoo19 test -r "$addon/models/finished_packing_integration.py" ||
        fail "Odoo service user cannot access addon: $addon"
    resolved="$(sudo readlink -f "$addon/models")" ||
        fail "Cannot resolve addon models path: $addon"
    echo "    ADDON_FOUND: $resolved"
    CANDIDATES+=("$resolved")
done
if (( ${#CANDIDATES[@]} != 1 )); then
    echo "MATCHING_ACTIVE_ADDON_COUNT: ${#CANDIDATES[@]}"
    fail "Expected exactly one installed YA Fase2 addon in configured paths. No deployment, no restart."
fi
LIVE="${CANDIDATES[0]}"
echo "ACTIVE_ADDON_MODELS_PATH: $LIVE"

git -C "$REPO" rev-parse --verify "$TARGET_REF^{commit}" >/dev/null ||
    fail "Missing origin/main locally. Run git pull --ff-only"
git -C "$REPO" rev-parse --verify "$BASE_REF^{commit}" >/dev/null ||
    fail "Missing historical main baseline"
REMOTE="$(git -C "$REPO" remote get-url origin)"
[[ "$REMOTE" == *"bangpei-arch/odoofromzero"* ]] ||
    fail "Unexpected repository remote: $REMOTE"
sudo test -f "$LIVE/finished_packing_integration.py" || fail "Installed addon source missing"
sudo systemctl is-active --quiet odoo19 || fail "odoo19 service is not active"

STAGE="$(mktemp -d /tmp/ya-mo-yield-pr3-stage.XXXXXXXX)"
BACKUP=""
DEPLOY_STARTED=0
DEPLOY_OK=0

cleanup() {
    rc=$?
    trap - EXIT
    if (( DEPLOY_STARTED == 1 && DEPLOY_OK == 0 )); then
        echo "ROLLBACK: deployment did not finish; restoring backed-up Python files" >&2
        for file in "${FILES[@]}"; do
            if sudo test -f "$BACKUP/$file"; then
                sudo cp -p "$BACKUP/$file" "$LIVE/$file" || true
            fi
        done
        sudo systemctl restart odoo19 || true
        echo "ROLLBACK_ATTEMPTED_BACKUP: $BACKUP" >&2
    fi
    rm -rf "$STAGE"
    exit "$rc"
}
trap cleanup EXIT

mkdir -p "$STAGE/new" "$STAGE/base"
echo "MODE: $MODE"
echo "HOST: $HOST"
echo "MAIN_COMMIT: $(git -C "$REPO" rev-parse --short "$TARGET_REF")"
echo "BASE_COMMIT: $(git -C "$REPO" rev-parse --short "$BASE_REF")"
git -C "$REPO" merge-base --is-ancestor "$BASE_REF" "$TARGET_REF" ||
    fail "Unexpected main history; cannot prove deployment baseline"

# Only four reviewed application files are eligible. Require current installed
# versions to equal the GitHub main baseline (or already equal the PR target).
# This prevents overwriting unrelated local hotfixes or a different addon version.
needs_update=0
for file in "${FILES[@]}"; do
    rel="$PREFIX/$file"
    git -C "$REPO" show "$BASE_REF:$rel" > "$STAGE/base/$file" ||
        fail "Cannot read baseline $rel"
    git -C "$REPO" show "$TARGET_REF:$rel" > "$STAGE/new/$file" ||
        fail "Cannot read PR target $rel"
    sudo test -f "$LIVE/$file" && ! sudo test -L "$LIVE/$file" || fail "Missing/symlink live file: $file"
    sudo -u odoo19 test -r "$LIVE/$file" || fail "Odoo service user cannot read live file: $file"
    if sudo cmp -s "$STAGE/new/$file" "$LIVE/$file"; then
        echo "ALREADY_TARGET: $file"
    elif sudo cmp -s "$STAGE/base/$file" "$LIVE/$file"; then
        echo "READY_TO_UPDATE: $file"
        needs_update=$((needs_update + 1))
    else
        fail "$file differs from both historical main and current main. No files changed. Inspect live diff before deployment."
    fi
done

# Use the verified Python with sudo, without creating root-owned pycache.
sudo "$PYTHON" -c 'import sys; from pathlib import Path; [compile(Path(p).read_bytes(), p, "exec") for p in sys.argv[1:]]' "$STAGE/new/"*.py ||
    fail "Python syntax failed before installation"
echo "PREFLIGHT_PYTHON_COMPILE: PASS"
echo "FILES_REQUIRING_UPDATE: $needs_update"

if [[ "$MODE" == "--check" ]]; then
    echo "CHECK_PASS: no files written, no restart"
    exit 0
fi

if (( needs_update == 0 )); then
    # A repo-based addons_path can already point at main after git pull,
    # while the shared Odoo worker still has the old Python code imported.
    echo "ALREADY_TARGET: active addon files equal current main"
    sudo systemctl restart odoo19 || fail "odoo19 restart failed"
    sudo systemctl is-active --quiet odoo19 || fail "odoo19 not active after restart"
    echo "DEPLOY_MAIN_MO_YIELD_DEV_PASS"
    echo "FILES_UPDATED: 0; WORKER_RESTARTED: YES"
    echo "DATABASE_WRITES: NONE; ADDON_UPGRADE: NONE"
    echo "NATIVE_MO_TO_PCK_TEST: STILL_PENDING"
    exit 0
fi

BACKUP="$(mktemp -d "$HOME/backup-fase2-mo-yield-pr3.XXXXXXXX")"
for file in "${FILES[@]}"; do
    sudo cp -p "$LIVE/$file" "$BACKUP/$file" ||
        fail "Could not back up $file; no deployment started"
done
echo "BACKUP: $BACKUP"

# Rollback is enabled immediately before the first live file replacement.
DEPLOY_STARTED=1
for file in "${FILES[@]}"; do
    if ! sudo cmp -s "$STAGE/new/$file" "$LIVE/$file"; then
        sudo cp "$STAGE/new/$file" "$LIVE/$file"
        sudo chown --reference="$BACKUP/$file" "$LIVE/$file"
        sudo chmod --reference="$BACKUP/$file" "$LIVE/$file"
        echo "UPDATED: $file"
    fi
done

for file in "${FILES[@]}"; do
    sudo cmp -s "$STAGE/new/$file" "$LIVE/$file" ||
        fail "Installed file mismatch: $file"
done

sudo systemctl restart odoo19 || fail "odoo19 restart failed"
sudo systemctl is-active --quiet odoo19 || fail "odoo19 not active after restart"
DEPLOY_OK=1
echo "DEPLOY_MAIN_MO_YIELD_DEV_PASS"
echo "ONLY_FOUR_FASE2_PYTHON_FILES_CHANGED: YES"
echo "ODOO19_SERVICE_ACTIVE: YES"
echo "DATABASE_WRITES: NONE"
echo "ADDON_UPGRADE: NONE"
echo "NATIVE_MO_TO_PCK_TEST: STILL_PENDING"
