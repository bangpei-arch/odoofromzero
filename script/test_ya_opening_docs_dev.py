"""Isolated DEV or staging Odoo shell only. Roll back all fixtures."""
import socket
from odoo.addons.ya_initial_balance import check_database
if not __debug__ or socket.gethostname().split('.')[0] != 'erp-19632':
 raise RuntimeError('Expected erp-19632 with Python assertions enabled')
check_database(env)
staging = env.cr.dbname == 'uat-02'
if staging and any(env[m].search_count([],limit=1) for m in (
 'account.move','stock.move','stock.quant','sale.order','purchase.order','mrp.production','pos.session','ya.opening.run')):
 raise RuntimeError('Expected empty staging before rollback test')
from odoo.exceptions import UserError
from odoo.tests import Form

u=env.ref('base.user_admin')
M=env['ya.opening.wizard'].with_user(u)
R=env['ya.opening.run'].with_user(u)
def counts():
 return [env[k].search_count([]) for k in ('account.move','account.move.line','stock.move','stock.quant','ya.opening.run','account.partial.reconcile','account.payment','ya.opening.cash','account.bank.statement.line')]
def reject(action):
 try:
  with env.cr.savepoint():
   action()
 except UserError as e:
  print('BLOCK',str(e)[:110])
 else:
  raise AssertionError('not rejected')
def run(w):
 w.action_preview()
 assert w.state=='valid',w.comments
 return R.browse(w.action_register()['res_id'])
from io import BytesIO
from openpyxl import load_workbook
import base64
def snapshot():
 return counts()+[env[k].search_count([]) for k in ('sale.order','purchase.order','stock.picking','mrp.production','ya.opening.continuation','ya.opening.continuation.line')]
def demo():
 w=M.browse(M.create({}).action_continuation_demo()['res_id'])
 print(w.comments)
 return w
def bykind(r,k):
 return r.continuation_ids.filtered(lambda d:d.kind==k and d.line_ids[:1].origin!="PRODUKSI").ensure_one()
def gl():
 assert counts()[:2]==before[:2]
before=snapshot()
print('INIT',before)
try:
 tuna=env['product.product'].search([('default_code','=','12379')]).ensure_one()
 if staging:
  wh=env['stock.warehouse'].search([('company_id','=',env.company.id),('code','=','T_RSD')]).ensure_one()
  env['stock.quant']._update_available_quantity(tuna,wh.lot_stock_id,5)
 menu=env.ref('ya_initial_balance.continuation_menu').with_user(u)
 print(menu.complete_name,menu.id in menu._visible_menu_ids(False),menu.action.id)
 assert menu.id in menu._visible_menu_ids(False)
 w=demo()
 r=run(w)
 print('IMPORTED',r.status,r.continuation_ids.mapped('number'))
 assert r.status=='imported' and not r.move_id and len(r.continuation_ids)==5
 assert snapshot()[:3]==before[:3] and snapshot()[3]==before[3]+int(staging) and snapshot()[9:13]==before[9:13]
 reject(lambda:run(w))
 reject(r.action_post_opening)
 reject(r.action_post_stock)
 reject(r.action_cancel)
 gl()
 s=bykind(r,'SO')
 assert 'DEMO-SO-T_RSD' in w.report
 assert Form(s,view='ya_initial_balance.continuation_form').number==s.number
 for k in ['SO','PO','Transfer']:
  doc=bykind(r,k)
  a=doc.action_draft()
  rec=doc.target
  print('DRAFT',k,rec.display_name,rec.state)
  assert a['res_id']==rec.id and rec.state=='draft'
  assert doc.action_open_target()['res_id']==rec.id
  assert len(doc.line_ids)==1
  if k=='SO':
   assert rec.order_line.product_uom_qty==1 and rec.rs_channel=='b2b' and rec.warehouse_id.code=='T_RSD'
  elif k=='PO':
   assert rec.order_line.product_qty==1 and rec.picking_type_id.warehouse_id.code=='T_RSD'
  else:
   assert rec.move_ids.product_uom_qty==1 and rec.location_dest_id.warehouse_id.code=='T_SD'
  reject(doc.action_draft)
  reject(doc.action_finish)
  gl()
 prod=r.continuation_ids.filtered(lambda d:d.line_ids[:1].origin=='PRODUKSI').ensure_one()
 prod.action_draft()
 act=prod.target.action_confirm()
 assert prod.target.state=='draft' and prod.target.ya_is_capacity_so and not prod.target.rs_ready
 assert act['res_model']=='ya.sale.capacity.confirm.wizard' and act['context']['default_slot']=='S1'
 assert act['context']['default_delivery_date']==prod.line_ids.target_date
 print('PRODUCTION GUARD',act['res_model'])
 reject(bykind(r,'MO1').action_draft)
 with env.cr.savepoint() as sp:
  s.target.action_confirm()
  assert s.target.state=='sale' and s.target.picking_ids.state=='assigned'
  s.action_finish()
  reject(r.action_rollback_documents)
  s.action_reopen()
  reject(r.action_rollback_documents)
  gl()
  sp.rollback()
 r.action_rollback_documents()
 print('REVERSED',r.status,[(d.kind,d.state) for d in r.continuation_ids])
 assert r.status=='cancel' and all(d.target.state=='cancel' for d in r.continuation_ids if d.created_target)
 reject(r.action_rollback_documents)
 gl()
 # Existing document must survive register rollback.
 from odoo import Command
 src=env['sale.order'].with_user(u).create(dict(
  partner_id=u.partner_id.id,rs_ready=True,rs_channel='b2b',ya_is_capacity_so=False,
  order_line=[Command.create(dict(product_id=tuna.id,product_uom_qty=1,price_unit=20000))]))
 print('EXISTING',src.state,src.order_line.product_id.ids)
 wb=load_workbook(BytesIO(base64.b64decode(w.upload)))
 wb['Dokumen']['C2']='ID:'+str(src.partner_id.id)
 out=BytesIO()
 wb.save(out)
 wb.close()
 r2=run(M.create(dict(upload=base64.b64encode(out.getvalue()),filename='link.xlsx')))
 link=bykind(r2,'SO')
 a=link.action_link()
 L=env[a['res_model']].with_user(u).with_context(**a['context'])
 form=Form(L,view='ya_initial_balance.continuation_link')
 form.target=f'sale.order,{src.id}'
 form.save().action_apply()
 assert link.action_open_target()['res_id']==src.id
 reject(link.action_draft)
 link.action_detach()
 L.create(dict(target=f'sale.order,{src.id}')).action_apply()
 state=src.state
 r2.action_rollback_documents()
 assert src.state==state
 gl()
 # Combined upload reuses the single journal and the existing receivable.
 debt=M.browse(M.create({}).action_debt_demo()['res_id'])
 wb=load_workbook(BytesIO(base64.b64decode(debt.upload)))
 for i,v in enumerate(['SO','LEGACY','ID:'+str(u.partner_id.id),'12379','T_RSD','Customer',1,
                       tuna.uom_id.name,None,'S1','Terbuka','DEV-AR-1',
                       'Pelunasan','Finance'],1):
  wb['Dokumen'].cell(2,i).value=v
 out=BytesIO()
 wb.save(out)
 wb.close()
 r3=run(M.create(dict(upload=base64.b64encode(out.getvalue()),filename='gabungan.xlsx')))
 assert not r3.continuation_ids
 r3.action_post_opening()
 assert counts()[0]==before[0]+1 and len(r3.move_id.line_ids)==5
 d=bykind(r3,'SO')
 assert d.action_finance()['res_id']==r3.item_ids.filtered(lambda i:i.number=='DEV-AR-1').id
 reject(d.action_draft)
 reject(r3.action_post_opening)
 reject(r3.action_rollback_documents)
 r3.action_rollback_opening()
 assert counts()[0]==before[0]+2 and d.state=='cancel'
 print('PASS')
finally:
 env.cr.rollback()
 print('ROLLBACK',snapshot())
 assert snapshot()==before
