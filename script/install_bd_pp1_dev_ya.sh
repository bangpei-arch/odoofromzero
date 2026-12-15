#!/usr/bin/env bash
# Only initial DEV install. No database dump, no configuration edits, no UAT.
set -euo pipefail
cd "$(dirname "$0")/.."
db=erp-yussyakmal-mrp-test-RO_SO
root=/opt/odoo19/custom-addons
cap=ya_sale_production_capacity
addon=ya_kitchen_buffer
py=/opt/odoo19/venv/bin/python3
bin=/opt/odoo19/odoo/odoo-bin
base=94dc96cbc291cf540fbb5a0cbd2642d5a36239f8
[[ $(hostname -s) == odoo19c && $# == 1 && $1 == --apply ]] || {
  echo "DEV odoo19c only: $0 --apply"; exit 2; }
sql() { sudo -u postgres psql -XAt -v ON_ERROR_STOP=1 -d "$db" -c "$1"; }
status_bd() { sql "SELECT state FROM ir_module_module WHERE name='ya_kitchen_buffer'"; }
[[ $(sql "SELECT state||':'||latest_version FROM ir_module_module WHERE name='$cap'") == installed:19.0.1.22.7 ]] || {
  echo 'STOP: Check installed version of ya_sale_production_capacity.'; exit 2; }
[[ $(sql "SELECT count(*) FROM ir_module_module WHERE state IN ('to install','to upgrade','to remove')") == 0 ]] || {
  echo 'STOP: pending module changes'; exit 2; }
[[ $(status_bd) =~ ^(uninstalled)?$ ]] && sudo test ! -e "$root/$addon" || {
  echo 'STOP: BD already present. Do not repeat installation.'; exit 2; }
systemctl is-active --quiet odoo19
back=$(mktemp -d "$HOME/backup-bd-pp1-source.XXXXXXXX")
echo "SOURCE_BACKUP=$back"
mkdir -p "$back"/{old,new}/{models,wizard}
# Preserve the installed Design B policy. Apply only the five PP1 integration
# diffs to the verified DEV sources, without copying main's unrelated changes.
cat > "$back/files" <<'FILES'
models/consolidation_timer_queue.py 654bb64a5a0cbb1b98839223af2d81baeab9a286c0e074cd67bfa26568eea5ef f8e2d8445715529f46964f7a08aa35e8a051aca2a8a7a1629d2a4da46181c7f8
models/pp1_design_b_rules.py 23729a2445e14ec88503e979b4c35decf83802607f40cdccd631906967174e6b 84cc624dbc6d0630fd541e1736fb30d2a752237cbf88139135d6a92406f2b579
models/pp1_native_sources.py a0771c2f2dd155a1198040f10aa95c17f44e1ddcab99ca0ebed0bd302fb2c7d5 1f59e75cf283f7e4b20852de925dba88d09fbd312190fe35e00e9bddd9bf8ee6
models/sales_impact_preview.py b0cf47400657fe114c52648fcad85ba9c2db125f31275506fcf5b9bf8cc31e6d b8997e798d86c5668023c752977b989c24ae973994309a7dfd262884381b7ea0
wizard/consolidation_review_wizard.py 888d3c45f8b54ebbbfb0c45ab3036cc4c844402b069c9392196fbba9b6428001 dc7a7413c6417719cce04e397dcc7d36ca15efd3d379b138920cee160cb27f9f
FILES
while read -r file old new; do
  sudo cat "$root/$cap/$file" > "$back/old/$file"
  printf '%s  %s\n' "$old" "$back/old/$file" | sha256sum -c -
  cp "$back/old/$file" "$back/new/$file"
  git diff --no-ext-diff --no-color -U2 "$base" HEAD -- "addons/$cap/$file" |
    patch --batch --fuzz=0 "$back/new/$file"
  printf '%s  %s\n' "$new" "$back/new/$file" | sha256sum -c -
done < "$back/files"
python3 -m compileall -q "$back/new"
for f in addons/$addon/*.py; do
  sudo -u odoo19 "$py" -c 'import sys; compile(sys.stdin.read(),"BD","exec")' < "$f"
done
sudo -u odoo19 "$py" -c 'import openpyxl'
restore_service() {
  rc=$?
  trap - EXIT
  set +e
  if [[ $rc != 0 ]]; then
    state=$(status_bd) || state=unknown
    if [[ $state == uninstalled || -z $state ]]; then
      while read -r file old new; do
        sudo cp "$back/old/$file" "$root/$cap/$file"
      done < "$back/files"
      if sudo test -d "$root/$addon"; then sudo mv "$root/$addon" "$back/failed-addon"; fi
      echo "BD installation failed. Check source backup $back"
    else
      echo "BD state=$state. Retained matching sources. Review install log."
    fi
  fi
  sudo systemctl start odoo19 || exit 1
  exit "$rc"
}
trap restore_service EXIT
sudo systemctl stop odoo19
while read -r file old new; do
  sudo cp "$back/new/$file" "$root/$cap/$file"
done < "$back/files"
sudo mkdir "$root/$addon"
sudo install -m 0644 addons/$addon/*.py addons/$addon/*.xml addons/$addon/*.csv "$root/$addon/"
sudo chmod 0755 "$root/$addon"
sudo -u odoo19 "$py" -B "$bin" -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 -i "$addon" --stop-after-init
[[ $(status_bd) == installed ]] || { echo 'BD module not installed'; exit 1; }
sudo systemctl start odoo19
trap - EXIT
systemctl is-active odoo19
echo DEV_BD_PP1_INSTALLED
sudo -u odoo19 "$py" -B "$bin" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 < script/qa_bd_pp1_dev_ya.py
