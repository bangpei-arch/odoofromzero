#!/usr/bin/env bash
# DEV only. No operation on UAT, no tests confirming customer orders.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(hostname -s) == odoo19c && $# == 1 && ( $1 == --check || $1 == --apply ) ]] || {
    echo 'DEV odoo19c: bash script/dev_ya_p3.sh --check or --apply'; exit 2; }
db=erp-yussyakmal-mrp-test-RO_SO
mod=ya_sale_production_capacity
live=/opt/odoo19/custom-addons/$mod
py=/opt/odoo19/venv/bin/python3
bin=/opt/odoo19/odoo/odoo-bin
sql() { sudo -u postgres psql -XAt -v ON_ERROR_STOP=1 -d "$db" -c "$1"; }
version() { sql "SELECT state||':'||latest_version FROM ir_module_module WHERE name='$mod'"; }
systemctl is-active --quiet odoo19
[[ $(version) == installed:19.0.1.22.7 ]] || { echo "STOP: $(version)"; exit 2; }
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE state IN ('to install','to remove','to upgrade')") == 0 ]]
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE name='ya_kitchen_buffer' AND state='installed'") == 1 ]]
sudo grep -q 'erp-yussyakmal-mrp-test-RO_SO' "$live/models/pp1_native_sources.py"
umask 077
work=$(mktemp -d "$HOME/ya-p3-dev.XXXXXXXX")
echo "WORK=$work"
python3 -B script/test_ya_p3.py
# Only the service account reads restricted addon sources. The invoking
# user owns the private snapshot and runs all checkout scripts unprivileged.
mkdir -m 0700 "$work/source"
sudo -u odoo19 tar -C "$live" --exclude=__pycache__ -cf - -- \
    __manifest__.py models security views wizard |
    tar -C "$work/source" --no-same-owner --no-same-permissions -xf -
python3 -B script/stage_ya_p3_dev.py "$work/source" "$work/new"
# The venv may also be inaccessible to the operator. Stream Python files
# for compilation only, without granting odoo19 access to the home directory.
tar -C "$work/new" -cf - . | sudo -u odoo19 "$py" -I -B -c '
import sys, tarfile
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
    for item in archive:
        if item.isfile() and item.name.endswith(".py"):
            compile(archive.extractfile(item).read(), item.name, "exec")
print("DEV_P3_COMPILE_OK")
'
find "$work/new" -type f ! -name '*.pyc' -printf '%P\n' | sort > "$work/list"
sql "SELECT origin,state,count(*) FROM mrp_production WHERE origin LIKE 'MO_ / 2026-Dec-25 / S1' GROUP BY origin,state ORDER BY origin"
if [[ $1 == --check ]]; then echo DEV_P3_PREFLIGHT_OK; exit 0; fi
sudo cp -a "$live" "$work/old"
recover() {
    rc=$?
    trap - EXIT
    if [[ $rc != 0 ]]; then
        echo "Inspect $work before retrying."
        if [[ $(version || echo unknown) == installed:19.0.1.22.7 ]]; then
            while read -r f; do
                if sudo test -f "$work/old/$f"; then sudo cp -p "$work/old/$f" "$live/$f"
                elif sudo test -f "$live/$f"; then sudo mv "$live/$f" "$work/failed-$(basename "$f")"; fi
            done < "$work/list"
        else
            echo 'Version changed or unknown. Keep matching code. Verify database before restarting.'
            exit "$rc"
        fi
    fi
    sudo systemctl start odoo19
    exit "$rc"
}
sudo systemctl stop odoo19
trap recover EXIT
sudo -u postgres pg_dump -Fc "$db" > "$work/before.dump"
pg_restore -l "$work/before.dump" > "$work/contents"
while read -r f; do sudo install -m 0644 "$work/new/$f" "$live/$f"; done < "$work/list"
sudo -u odoo19 "$py" -B "$bin" -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 -u "$mod" --stop-after-init
[[ $(version) == installed:19.0.1.23.0 ]]
sudo -u odoo19 "$py" -B "$bin" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 <<'PY'
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
for suffix in ("","_p2","_p3"):
    menu=env.ref("ya_sale_production_capacity.menu_ya_consolidation_timer_queue"+suffix)
    assert menu.active and menu.action
assert "p3_increment" in env["ya.sale.capacity.reservation"]._fields
assert "mr3" in dict(env["ya.mr.stage.register"]._fields["stage"].selection)
env["ya.mr.stage.register"].search_count([("stage","=","mr3")])
print("P3_RELEASES",env["ya.p3.release"].search_count([]))
env.cr.rollback()
print("DEV_P3_REGISTRY_OK")
PY
sudo systemctl start odoo19
trap - EXIT
systemctl is-active odoo19
echo DEV_P3_INSTALLED
