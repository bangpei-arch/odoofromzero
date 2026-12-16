"""Read-only DEV probe. Called by dev_packing_surplus.sh inside Odoo shell."""
import os
from odoo.addons.ya_sale_production_capacity.models.closing_lifecycle import design_b_enabled
assert env.cr.dbname == 'erp-yussyakmal-mrp-test-RO_SO' and design_b_enabled(env)
assert env.ref('ya_production_menus.allocation_list')
assert env.ref('stock.view_picking_form')
P=env['stock.picking']
assert {'ya_fg_batch_id','ya_mo2_fg_release_line_id','ya_mo3_fg_release_line_id'} <= set(P._fields)
assert hasattr(env['ya.packing.batch'],'_sp_balance') == (os.environ['SP_PHASE']=='after')
wh=env['stock.warehouse'].search([('company_id','=',env.company.id),('code','in',['T_KD','T_SD','PCK'])])
for w in wh:
    print('WAREHOUSE',w.code,w.name)
assert set(wh.mapped('code'))=={'T_KD','T_SD','PCK'}, 'Cek kode gudang default'
assert all(w.in_type_id and w.lot_stock_id for w in wh)
pck=wh.filtered(lambda w:w.code=='PCK')
assert pck.int_type_id.code=='internal'
transit=env['stock.location'].search([('usage','=','transit'),('name','=','Inter-warehouse transit'),('company_id','in',[False,env.company.id])])
assert len(transit)==1
dists=env['ya.final.packing.distribution'].search([('release_id.company_id','=',env.company.id)],order='id desc')
batches=dists.release_id.batch_id
print('BATCHES_WITH_REGULAR_DO',len(batches))
if os.environ['SP_PHASE']=='after':
    from odoo.addons.ya_packing_surplus.packing import stock_by_batch
    assert env.ref('ya_packing_surplus.surplus_form')
    assert env.ref('ya_packing_surplus.allocation_surplus')
    env['ya.packing.surplus'].get_view(view_type='form')
    env['ya.packing.batch'].get_view(view_id=env.ref('ya_production_menus.allocation_list').id,view_type='list')
    data=stock_by_batch(env,pck.lot_stock_id,batches.ids)
    preview=False
    for batch in batches:
        need, waiting, issue=data[batch.id]
        print('BATCH',batch.delivery_date,batch.slot,batch.ya_sp_status,'SKU',len(need),issue or '')
        if need and not issue and not preview:
            with env.cr.savepoint():
                action=batch.action_sp_open()
                wizard=env['ya.packing.surplus'].browse(action['res_id'])
                assert set(wizard.store_ids.mapped('code'))=={'T_KD','T_SD'}
                for pid,n in need.items():
                    assert sum(l.amount for l in wizard.line_ids if l.product_id.id==pid)==n
                print('SURPLUS_PREVIEW_OK',batch.id,len(wizard.line_ids))
                preview=True
    if not preview: print('NO_ELIGIBLE_SURPLUS_FOR_PREVIEW')
env.cr.rollback()
print('SURPLUS_PROBE_OK',os.environ['SP_PHASE'])
