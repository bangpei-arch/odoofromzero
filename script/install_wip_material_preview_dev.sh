#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 || $1 != --apply-after-gui-backup ]]; then
    printf '%s\n' 'Selesaikan backup ZIP via Odoo Database Manager di DEV, lalu jalankan dengan --apply-after-gui-backup.' >&2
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
[[ -f $source_dir/__manifest__.py ]]

baseline=$(sudo -u postgres psql -XAt -v ON_ERROR_STOP=1 -d "$database" <<'SQL'
SELECT name || ':' || state || ':' || COALESCE(latest_version, '')
FROM ir_module_module
WHERE name IN ('ya_wip_management', 'ya_wip_planning')
   OR (name = 'ya_wip_material_preview' AND state <> 'uninstalled')
   OR state IN ('to install', 'to upgrade', 'to remove')
ORDER BY name;
SQL
)
expected=$'ya_wip_management:installed:19.0.1.0.2\nya_wip_planning:installed:19.0.1.0.6'
if [[ $baseline != "$expected" || -e $active_dir || -L $active_dir ]]; then
    printf 'STOP: baseline berbeda atau folder addon sudah ada.\n%s\n' "$baseline" >&2
    exit 2
fi

systemctl is-active --quiet odoo19
sudo systemctl stop odoo19
trap 'sudo systemctl start odoo19' EXIT
sudo cp -a -- "$source_dir" "$active_dir"
sudo chown -R odoo19:odoo19 -- "$active_dir"
sudo -u odoo19 /opt/odoo19/venv/bin/python3 /opt/odoo19/odoo/odoo-bin \
    -c /etc/odoo19.conf -d "$database" -i "$addon" --stop-after-init --no-http

installed=$(sudo -u postgres psql -XAt -v ON_ERROR_STOP=1 -d "$database" \
    -c "SELECT state || ':' || latest_version FROM ir_module_module WHERE name = 'ya_wip_material_preview'")
[[ $installed == installed:19.0.1.0.0 ]]
sudo systemctl start odoo19
trap - EXIT
systemctl is-active odoo19
printf '%s\n' 'DEV_WIP_MATERIAL_PREVIEW_INSTALLED; GUI verifikasi masih pending.'
