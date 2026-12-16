#!/usr/bin/env bash
set -euo pipefail
[[ $(hostname -s) == odoo19c && $# == 1 && ( $1 == --check || $1 == --apply ) ]] || {
  echo 'STOP: DEV odoo19c only, --check or --apply'; exit 2; }
cd "$(dirname "$0")/.."
db=erp-yussyakmal-mrp-test-RO_SO
rel=ya_sale_production_capacity/models
live=/opt/odoo19/custom-addons/$rel
src=addons/$rel
py=/opt/odoo19/venv/bin/python3
bin=/opt/odoo19/odoo/odoo-bin
umask 077
python3 -B script/test_dev_planning_p1.py
systemctl is-active --quiet odoo19
sudo -v
work=$(mktemp -d "$HOME/ya-p1-guard.XXXXXXXX")
echo "WORK=$work"
sudo test ! -e "$live/planning_p1_guard.py" || { echo 'STOP: existing P1 guard'; exit 2; }
sudo -u odoo19 cat "$live/__init__.py" > "$work/original"
python3 - "$work/original" "$src" <<'PY'
from pathlib import Path
import sys
original,src=map(Path,sys.argv[1:])
for filename in ('__init__.py','planning_p1_guard.py'):
    compile((src/filename).read_bytes(),filename,'exec')
assert (src/'__init__.py').read_text().rstrip()==original.read_text().rstrip()+'\n\nfrom . import planning_p1_guard','DEV import list differs'
PY
check_registry() {
sudo -u odoo19 env YA_P1_PHASE="$1" "$py" -B "$bin" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 <<'PY'
import os
from odoo.exceptions import UserError
from odoo.addons.ya_sale_production_capacity.models.closing_lifecycle import design_b_enabled
from odoo.addons.ya_sale_production_capacity.models.consolidation_cutoff_gate import current_clock
assert env.cr.dbname=='erp-yussyakmal-mrp-test-RO_SO' and design_b_enabled(env)
M=env['ir.module.module'].search([('name','=','ya_sale_production_capacity')])
assert M.state=='installed' and M.latest_version=='19.0.1.23.0'
P=env['ya.production.planning']
W=env['ya.production.planning.import']
assert P.action_publish and W.action_save_draft and W.action_validate_preview
batches=env['ya.packing.batch'].search([],order='id desc',limit=100)
keys={(b.delivery_date,b.slot) for b in batches if b.delivery_date and b.slot}
keys.update((r.delivery_date,r.slot) for r in env['ya.consolidation.closing'].search([('stage','=','pp1'),('closed_at','!=',False)]))
closed=[]
for day,slot in sorted(keys,reverse=True):
    if current_clock(env,day,slot)['ro_closed']:
        closed.append((day,slot))
        drafts=P.search([('delivery_date','=',day),('slot','=',slot),('state','=','draft')])
        if drafts:
            print('CLOSED_WITH_DRAFT',day,slot,drafts.mapped('kitchen_code'))
print('CLOSED_SLOTS_CHECKED',len(closed))
if os.environ['YA_P1_PHASE']=='after':
    from odoo.addons.ya_sale_production_capacity.models.planning_p1_guard import _check_slots
    assert closed, 'No closed slot for rollout test'
    day,slot=closed[0]
    values=dict(delivery_date=day,slot=slot)
    wizard=W.new(values)
    draft=P.new(dict(values,state='draft'))
    for label,trigger in [('preview',wizard.action_validate_preview),('save',wizard.action_save_draft),
                          ('publish',draft.action_publish),('write',lambda:draft.write({'state':'published'})),
                          ('create',lambda:P.create(dict(values,kitchen_code='P1TEST')))]:
        try:
            with env.cr.savepoint():
                trigger()
                raise AssertionError('Unexpected admission '+label)
        except UserError as exc:
            assert 'P1 sudah ditutup' in str(exc),str(exc)
            print('BLOCKED',label,day,slot)
env.cr.rollback()
print('P1_REGISTRY_OK',os.environ['YA_P1_PHASE'])
PY
}
check_registry before
echo DEV_P1_PLANNING_PREFLIGHT_OK
[[ $1 == --apply ]] || exit 0
sudo cmp "$work/original" "$live/__init__.py"
sudo test ! -e "$live/planning_p1_guard.py"
sudo systemctl stop odoo19
restore() {
    rc=$?
    trap - EXIT
    sudo install -m 0644 "$work/original" "$live/__init__.py"
    if sudo test -f "$live/planning_p1_guard.py"; then
        sudo mv "$live/planning_p1_guard.py" "$work/failed-guard.py"
    fi
    sudo systemctl restart odoo19
    echo DEV_P1_GUARD_ROLLED_BACK
    exit "$rc"
}
trap restore EXIT
sudo install -m 0644 "$src/planning_p1_guard.py" "$live/"
sudo install -m 0644 "$src/__init__.py" "$live/"
check_registry after
sudo systemctl start odoo19
systemctl is-active --quiet odoo19
trap - EXIT
echo DEV_P1_PLANNING_GUARD_UPDATED
