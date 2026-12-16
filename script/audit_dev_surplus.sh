#!/usr/bin/env bash
set -euo pipefail
[[ $(hostname -s) == odoo19c && $# == 1 && $1 =~ ^[1-9][0-9]*$ ]] || {
    echo 'Gunakan di DEV odoo19c dengan satu ID product.product'; exit 2; }
sudo -u odoo19 env YA_AUDIT_PID="$1" /opt/odoo19/venv/bin/python3 -B /opt/odoo19/odoo/odoo-bin shell \
    -c /etc/odoo19.conf -d erp-yussyakmal-mrp-test-RO_SO --no-http --max-cron-threads=0 <<'PY'
from collections import Counter,defaultdict
import os
from odoo.addons.ya_packing_surplus.packing import batch_of, qty, stock_by_batch
assert env.cr.dbname=='erp-yussyakmal-mrp-test-RO_SO'
env.cr.rollback()
env.cr.execute('SET TRANSACTION READ ONLY')
company=env.company.id
pid=int(os.environ['YA_AUDIT_PID'])
prod=env['product.product'].browse(pid).exists()
assert prod,'Product ID tidak ditemukan'
pck=env['stock.warehouse'].search([('company_id','=',company),('code','=','PCK')])
pck.ensure_one()
root=pck.lot_stock_id
print('DEV_READ_ONLY',env.cr.dbname,root.complete_name)
print('PRODUCT',pid,prod.default_code,prod.display_name,prod.uom_id.name)
domain=[('company_id','=',company),('product_id','=',pid)]
physical=reserved=excluded=0
for q in env['stock.quant'].search(domain+[('location_id','child_of',root.id)]):
    if q.location_id==root and not(q.lot_id or q.package_id or q.owner_id):
        physical+=q.quantity
        reserved+=q.reserved_quantity
    elif q.quantity or q.reserved_quantity:
        excluded+=q.quantity
        print('EXCLUDED',q.location_id.complete_name,'qty',q.quantity,'reserved',q.reserved_quantity,
              'lot',bool(q.lot_id),'package',bool(q.package_id),'owner',bool(q.owner_id))
print('PCK_PHYSICAL',physical,'RESERVED',reserved,'FREE',physical-reserved,'EXCLUDED',excluded)
rel=env['ya.final.packing.release'].search([('company_id','=',company)])
assembly={mo.id:r.batch_id.id for r in rel for mo in r.assembly_ids}
dists=env['ya.final.packing.distribution'].search([('release_id','in',rel.ids)])
dispatch={p.id:d.release_id.batch_id.id for d in dists for p in d.dispatch_ids|d.customer_ids}
regular=set(dists.release_id.batch_id.ids)
ledger=defaultdict(Counter)
unlinked=Counter()
moves=env['stock.move'].search(domain+[('state','!=','cancel'),'|',('location_id','=',root.id),
                                    ('location_dest_id','=',root.id)],order='date,id')
for m in moves:
    p=m.picking_id
    done=m.state=='done'
    incoming=m.location_dest_id==root
    outgoing=m.location_id==root
    if incoming and outgoing: continue
    bid=False
    kind='OTHER_IN' if incoming else 'OTHER_OUT'
    if p and p.state=='done' and p.location_dest_id==root and batch_of(p):
        bid=batch_of(p).id
        if incoming and not m.scrap_id: kind='IN'
        elif outgoing and m.scrap_id: kind='LOSS'
    elif outgoing and m.raw_material_production_id.id in assembly:
        bid=assembly[m.raw_material_production_id.id]
        kind='USED'
    elif incoming and m.production_id.id in assembly and m.production_id.product_id==prod:
        bid=assembly[m.production_id.id]
        kind='ASSEMBLED'
    elif outgoing and not m.scrap_id and p and (p.id in dispatch or (p.ya_sp_batch_id and not p.ya_sp_source_id)):
        bid=dispatch.get(p.id) or p.ya_sp_batch_id.id
        kind='SENT' if done else 'PENDING'
    n=qty(m) if done else qty(m,'product_uom_qty')
    if bid and kind in ('IN','LOSS','USED','ASSEMBLED','SENT','PENDING') and (done or kind=='PENDING'):
        ledger[bid][kind]+=n
    else:
        sign=1 if incoming else -1
        if done: unlinked[kind]+=sign*n
        print('CHECK_MOVE',m.id,str(m.date)[:10],m.state,p.name or m.reference or '-',
              m.location_id.complete_name,'->',m.location_dest_id.complete_name,
              'qty',n,'store_batch',p.ya_store_batch_id.id or '-', 'scrap',m.scrap_id.id or '-')
total=0
for bid,c in sorted(ledger.items()):
    b=env['ya.packing.batch'].browse(bid)
    left=c['IN']-c['LOSS']+c['ASSEMBLED']-c['USED']-c['SENT']
    total+=max(0,left)
    print('BATCH',bid,b.delivery_date,b.slot,'HAS_DO',bid in regular,
          'IN',c['IN'],'SCRAP',c['LOSS'],'ASSEMBLY_OUT',c['ASSEMBLED'],'USED',c['USED'],
          'SENT',c['SENT'],'PENDING',c['PENDING'],'BALANCE',left,'AFTER_DO',left-c['PENDING'])
print('OTHER_MOVES_NET',dict(unlinked),'TOTAL_CLAIMS',total,'PHYSICAL_MINUS_CLAIMS',physical-total)
for bid,(need,waiting,issue) in stock_by_batch(env,root,sorted(regular)).items():
    if issue or need:
        b=env['ya.packing.batch'].browse(bid)
        print('SURPLUS_CANDIDATES',b.delivery_date,b.slot,[(k,env['product.product'].browse(k).default_code,v) for k,v in sorted(need.items())],issue or '')
env.cr.rollback()
print('DEV_SURPLUS_AUDIT_OK')
PY
