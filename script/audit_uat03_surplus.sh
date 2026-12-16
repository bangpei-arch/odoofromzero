#!/usr/bin/env bash
set -euo pipefail
[[ $EUID == 0 && $(hostname -s) == erp-19632 && $# == 0 ]] || exit 2
systemctl is-active --quiet odoo-uat03
cd /opt/odoo/odoo
extra=/opt/ya03.d1Tauajf/extra-addons
cd "$extra/ya_packing_surplus"
sha256sum -c - <<'HASH'
379d6b43195855306a266b7afbf76e5fabc90786977a17689c06b22310e0deef  packing.py
d68764fdc3f7323e8964b9c935a51140c641816e8f0317890d9f7291c5973835  rules.py
HASH
cd /opt/odoo/odoo
runuser -u odoo -- /opt/odoo/venv/bin/python3 -B /opt/odoo/odoo/odoo-bin shell \
 -c /etc/odoo.conf -d uat-03-data '--db-filter=^uat-03-data$' \
 "--addons-path=/opt/odoo/odoo/addons,$extra" --no-http --max-cron-threads=0 <<'PY'
import sys
from odoo.addons.ya_packing_surplus.packing import stock_by_batch
assert env.cr.dbname=='uat-03-data'
env.cr.rollback()
env.cr.execute('SET TRANSACTION READ ONLY')
pid=2361
product=env['product.product'].browse(pid).exists()
assert product
company=env.company.id
root=env['stock.warehouse'].search([('company_id','=',company),('code','=','PCK')]).ensure_one().lot_stock_id
print('PRODUCT',pid,product.display_name,product.uom_id.name,'LOCATION',root.complete_name,'COMPANY',company)
batches=env['ya.final.packing.distribution'].search([('release_id.company_id','=',company)]).release_id.batch_id
# Capture only the aggregate dictionaries from the installed routine in this shell.
data={}
keys='received used sent pending outstanding physical reserved'.split()
def capture(frame,event,arg):
    if event=='return' and frame.f_code is stock_by_batch.__code__ and arg is not None:
        values=frame.f_locals
        data.update({k:values[k] for k in keys})
old=sys.getprofile()
try:
    sys.setprofile(capture)
    result=stock_by_batch(env,root,batches.ids)
finally:
    sys.setprofile(old)
print('BATCH DATE SLOT | IN_NET USED SENT PENDING PROTECTED | SURPLUS_2361')
ids=set().union(*(data[k] for k in keys[:4]))
total=0
for bid in sorted(ids):
    a,b,c,d=[data[k].get(bid,{}).get(pid,0) for k in keys[:4]]
    if not any((a,b,c,d)): continue
    batch=env['ya.packing.batch'].browse(bid)
    left=max(0,a-b-c)
    total+=left
    print(bid,batch.delivery_date,batch.slot,'|',a,b,c,d,left,'|',result[bid][0].get(pid,0) if bid in result else 'NO_REGULAR_DO')
physical,reserved,protected=[data[k].get(pid,0) for k in ('physical','reserved','outstanding')]
assert abs(total-protected)<1e-7
print('PCK_COUNTED',physical,'RESERVED',reserved,'PROTECTED',protected,'GAP',protected-physical)
quants=env['stock.quant'].search([('company_id','=',company),('location_id','child_of',root.id),('product_id','=',pid)])
print('PCK_INCL_CHILDREN_LOTS_PACKAGES_OWNERS',sum(quants.mapped('quantity')))
for bid,(need,waiting,issue) in sorted(result.items()):
    if need:
        print('CANDIDATE',bid,[(env['product.product'].browse(i).display_name,n) for i,n in need.items()],issue or 'OK')
moves=env['stock.move'].search([('company_id','=',company),('state','=','done'),('product_id','=',pid),'|',('location_id','=',root.id),('location_dest_id','=',root.id)],order='date,id')
print('DONE_MOVES',len(moves))
for m in moves:
    print(m.id,m.date,m.picking_id.name or m.reference,m.location_id.complete_name,'->',m.location_dest_id.complete_name,m.quantity,m.product_uom.name)
env.cr.rollback()
print('UAT03_SURPLUS_AUDIT_OK')
PY
