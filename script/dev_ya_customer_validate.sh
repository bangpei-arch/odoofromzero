#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(hostname -s) == odoo19c && $# == 1 && ( $1 == --check || $1 == --apply ) ]] || exit 2
db=erp-yussyakmal-mrp-test-RO_SO
rel=ya_sale_production_capacity/models/final_packing_distribution.py
live=/opt/odoo19/custom-addons/$rel
py=/opt/odoo19/venv/bin/python3
bin=/opt/odoo19/odoo/odoo-bin
systemctl is-active --quiet odoo19
python3 -B script/test_customer_validate_ya.py
umask 077
work=$(mktemp -d "$HOME/ya-do-customer.XXXXXXXX")
echo "WORK=$work"
sudo -u odoo19 cat "$live" > "$work/original"
python3 - "$work" "addons/$rel" <<'PY'
import hashlib,sys
from pathlib import Path
work=Path(sys.argv[1])
live=(work/"original").read_text()
src=Path(sys.argv[2]).read_text()
key='    def _ya_check_approved_customer('
assert live.count(key)==src.count(key)==1
old=live[live.index(key):].rstrip()+"\n"
new=src[src.index(key):].rstrip()+"\n"
if hashlib.sha256(old.encode()).hexdigest()!="a6f86a3a2ee5a7bd0640fe4d25e3cf5d0f54c9548479f235f19bcbd0e849539f":
    raise SystemExit("STOP: DEV guard already patched or different. "+hashlib.sha256(old.encode()).hexdigest())
assert hashlib.sha256(new.encode()).hexdigest()=="97d101cb799517dea51a71d6c81c4d131f7e15bddb2925afcbee186fbded3ef9"
new=new.replace("if not design_b_enabled(self.env):","if self.env.cr.dbname!=DB:")
assert "self.env.cr.dbname!=DB" in new
(work/"candidate").write_text(live[:live.index(key)]+new)
PY
sudo -u odoo19 "$py" -B -c 'import sys;compile(sys.stdin.read(),"customer","exec")' < "$work/candidate"
sudo -u odoo19 "$py" -B "$bin" shell -c /etc/odoo19.conf -d "$db" --no-http --max-cron-threads=0 <<'PY'
assert env.cr.dbname=="erp-yussyakmal-mrp-test-RO_SO"
dist=env["ya.final.packing.distribution"].search([("release_id.company_id","=",env.company.id)])
pending=dist.customer_ids.filtered(lambda p:p.state not in ("cancel","done"))
print("OPEN_CUSTOMER_DO",len(pending))
for p in pending.sorted("id",reverse=True)[:10]:
    for m in p.move_ids:
        print(p.name,m.product_id.default_code,m.state,"Demand",m.product_uom_qty,"Qty",m.quantity,"Picked",m.picked,"Details",len(m.move_line_ids))
env.cr.rollback()
PY
echo DEV_CUSTOMER_DO_CHECK_OK
if [[ $1 == --check ]]; then exit 0; fi
sudo cmp "$work/original" "$live"
swap_file() {
    sudo cp -p "$live" "$live.ya-tmp" &&
    sudo cp "$1" "$live.ya-tmp" &&
    sudo mv -f "$live.ya-tmp" "$live"
}
swap_file "$work/candidate"
if ! sudo cmp "$work/candidate" "$live" || ! sudo systemctl restart odoo19 || ! systemctl is-active --quiet odoo19; then
    swap_file "$work/original"
    sudo systemctl restart odoo19
    echo DEV_CUSTOMER_DO_ROLLED_BACK
    exit 1
fi
echo DEV_CUSTOMER_DO_UPDATED
