#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || $1 != --apply-after-gui-backup ]]; then
    printf '%s\n' 'Selesaikan backup ZIP via Odoo Database Manager di DEV sebelum upgrade.' >&2
    exit 2
fi
if [[ $(hostname -s) != odoo19c ]]; then
    printf '%s\n' 'STOP: jalankan hanya pada odoo19c (DEV).' >&2
    exit 2
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
database=erp-yussyakmal-mrp-test-RO_SO
addon=ya_wip_material_preview
source_dir="addons/$addon"
active_dir="/opt/odoo19/custom-addons/$addon"

module_versions() {
    sudo -u postgres psql -XAt -v ON_ERROR_STOP=1 -d "$database" <<'SQL'
SELECT name || ':' || state || ':' || COALESCE(latest_version, '')
FROM ir_module_module
WHERE name IN ('ya_wip_management', 'ya_wip_planning', 'ya_wip_material_preview')
   OR state IN ('to install', 'to upgrade', 'to remove')
ORDER BY name;
SQL
}

expected=$'ya_wip_management:installed:19.0.1.0.2\nya_wip_material_preview:installed:19.0.1.0.1\nya_wip_planning:installed:19.0.1.0.6'
baseline=$(module_versions)
previous_files=(__init__.py __manifest__.py material_preview.py security/ir.model.access.csv views/material_preview_views.xml)
case "$baseline" in
    "$expected")
        baseline_commit=61a3ac4a1d5acf0a116943cfde51e54a92d01ed3
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.2}")
        baseline_commit=74aea3081d058391f48ed815dc8382ad92737500
        previous_files+=(stock_picking.py)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.3}")
        baseline_commit=b6e94c7390894531cdcfdbeb3ae28b1edb464580
        previous_files+=(stock_picking.py)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.4}")
        baseline_commit=30883c29f1e8297f4e4a2dc03e1472eeb01ef6f0
        previous_files+=(stock_picking.py)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.5}")
        baseline_commit=ace786b4fefabe9ed107ae4112088048bbe63b2b
        previous_files+=(stock_picking.py mrp_production.py)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.6}")
        baseline_commit=d4db27d06448ef544e23d9bd3d2e0af0e9413025
        previous_files+=(stock_picking.py mrp_production.py buffer_transfer.py views/buffer_transfer_views.xml)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.7}")
        baseline_commit=ed939eb4ca771aa217c4201f4a54cc304d35f6b1
        previous_files+=(stock_picking.py mrp_production.py buffer_transfer.py views/buffer_transfer_views.xml)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.8}")
        baseline_commit=e7430d983bb9220c43e95ce16e64b83f6251539c
        previous_files+=(stock_picking.py mrp_production.py buffer_transfer.py views/buffer_transfer_views.xml)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.9}")
        baseline_commit=cdd9bc9ae7c7fe10d8cecfb722b629b6ef97fbca
        previous_files+=(stock_picking.py mrp_production.py buffer_transfer.py views/buffer_transfer_views.xml)
        previous_files+=(bom_accuracy_report.py views/bom_accuracy_report_views.xml)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.10}")
        baseline_commit=ced427f7d0992ba28cdecc3276fe4869d2d0994e
        previous_files+=(stock_picking.py mrp_production.py buffer_transfer.py views/buffer_transfer_views.xml)
        previous_files+=(bom_accuracy_report.py views/bom_accuracy_report_views.xml)
        previous_files+=(premix_supply.py premix_planning.py views/premix_planning_views.xml)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.11}")
        baseline_commit=1950de597dcac705d43dc3e2aea2753062c1bb08
        previous_files+=(stock_picking.py mrp_production.py buffer_transfer.py views/buffer_transfer_views.xml)
        previous_files+=(bom_accuracy_report.py views/bom_accuracy_report_views.xml)
        previous_files+=(premix_supply.py premix_planning.py views/premix_planning_views.xml)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.12}")
        baseline_commit=c41fa1d09b2fc7179c963284e12bf18e566397d9
        previous_files+=(stock_picking.py mrp_production.py buffer_transfer.py views/buffer_transfer_views.xml)
        previous_files+=(bom_accuracy_report.py views/bom_accuracy_report_views.xml)
        previous_files+=(premix_supply.py premix_planning.py views/premix_planning_views.xml)
        ;;
    "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.13}")
        baseline_commit=4c7f2ed8f767f1739a2eb457b0c3afacb18e7239
        previous_files+=(stock_picking.py mrp_production.py buffer_transfer.py views/buffer_transfer_views.xml)
        previous_files+=(bom_accuracy_report.py views/bom_accuracy_report_views.xml)
        previous_files+=(premix_supply.py premix_planning.py views/premix_planning_views.xml)
        ;;
    *)
        printf 'STOP: versi atau status modul DEV berbeda.\n%s\n' "$baseline" >&2
        exit 2
        ;;
esac
if ! sudo test -d "$active_dir" || ! sudo test ! -L "$active_dir"; then
    printf 'STOP: folder addon aktif tidak ditemukan, tidak dapat diperiksa, atau berupa symlink: %s\n' "$active_dir" >&2
    exit 2
fi

for file in "${previous_files[@]}"; do
    if ! git show "$baseline_commit:$source_dir/$file" | sudo cmp -s - "$active_dir/$file"; then
        printf 'STOP: source aktif berbeda pada %s.\n' "$file" >&2
        exit 2
    fi
done

systemctl is-active --quiet odoo19
source_backup=$(mktemp -d "$HOME/backup-wip-internal-transfer-source.XXXXXXXX")
sudo cp -a -- "$active_dir" "$source_backup/"
printf 'SOURCE_BACKUP: %s\n' "$source_backup"

sudo systemctl stop odoo19
trap 'sudo systemctl start odoo19' EXIT
sudo cp -a -- "$source_dir/." "$active_dir/"
sudo chown -R odoo19:odoo19 -- "$active_dir"
sudo -u odoo19 /opt/odoo19/venv/bin/python3 /opt/odoo19/odoo/odoo-bin \
    -c /etc/odoo19.conf -d "$database" -u "$addon" --stop-after-init --no-http

installed=$(module_versions)
[[ $installed == "${expected/ya_wip_material_preview:installed:19.0.1.0.1/ya_wip_material_preview:installed:19.0.1.0.14}" ]]
sudo systemctl start odoo19
trap - EXIT
systemctl is-active odoo19
printf '%s\n' 'DEV_PREMIX_STOCK_REPORTS_UPDATED; GUI verifikasi masih pending.'
