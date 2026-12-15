#!/usr/bin/env bash
# DEV only. Change the non-stored quotation display, preserving the installed
# activation policy. No module upgrade, SQL, data writes or UAT changes.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(hostname -s) == odoo19c && $# == 1 && $1 == --apply ]] || {
    echo 'Run on odoo19c with --apply'; exit 2; }
base=41dddf91eb36cd41611a76cd2f10f620048b90ab
rel=ya_sale_production_capacity/models/sales_capacity_display.py
live=/opt/odoo19/custom-addons/$rel
py=/opt/odoo19/venv/bin/python3
before=9527fd6454a8911eeee1d63c0ddc6ab1246d06a01f8aad7d1eddc6618f114753
after=19b1e3b7bae0f1aace926e7b7e82e85223e67f04bb301a2f16221e0367082a7a
hash_live() { sudo sha256sum "$live" | cut -d' ' -f1; }
systemctl is-active --quiet odoo19
current=$(hash_live)
if [[ $current == "$after" ]]; then echo DEV_BD_SALES_DISPLAY_ALREADY_PRESENT; exit 0; fi
[[ $current == "$before" ]] || { echo "STOP: DEV sales display differs: $current"; exit 2; }
dir=$(mktemp -d "$HOME/backup-bd-sales-display.XXXXXXXX")
echo "SOURCE_BACKUP=$dir"
sudo cat "$live" > "$dir/original.py"
cp "$dir/original.py" "$dir/display.py"
git diff --no-ext-diff --no-color -U2 "$base" HEAD -- "addons/$rel" |
    patch --batch -F0 "$dir/display.py"
printf '%s  %s\n' "$after" "$dir/display.py" | sha256sum -c -
sudo -u odoo19 "$py" -c 'import sys; compile(sys.stdin.read(),"sales_capacity_display.py","exec")' < "$dir/display.py"
sudo -u odoo19 "$py" -B - "$(dirname "$live")" <<'PY'
import runpy,sys
rules=runpy.run_path(sys.argv[1]+"/pp1_design_b_rules.py")
r=rules["preview_before_pp1_release"](draft_so_qty=1,confirmed_so_qty=20,
    original_ro_package_qty=0,original_ro_store_qty=45,bom_output=250,
    published_max=250,ro_closed=False,bd_qty=100)
for key,expected in (("before",(100,85,185)),("after",(100,84,184))):
    f=r[key]
    assert (f["bd_included"],f["rounding_surplus"],f["forecast_unallocated_surplus"])==expected
print("DEV_BD_SALES_RULES_PASS")
PY
[[ $(hash_live) == "$before" ]]
replace_file() {
    sudo cp -p "$live" "$live.bd-tmp" &&
    sudo cp "$1" "$live.bd-tmp" &&
    sudo mv -f "$live.bd-tmp" "$live"
}
replace_file "$dir/display.py"
if [[ $(hash_live) != "$after" ]] || ! sudo systemctl restart odoo19 || ! systemctl is-active --quiet odoo19; then
    replace_file "$dir/original.py"
    sudo systemctl restart odoo19
    echo 'STOP: BD display reverted'
    exit 1
fi
echo DEV_BD_SALES_DISPLAY_UPDATED
