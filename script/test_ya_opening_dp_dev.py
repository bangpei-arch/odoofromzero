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
 return [env[k].search_count([]) for k in ('account.move','account.move.line','stock.move','stock.quant','ya.opening.run','account.partial.reconcile','account.payment','ya.opening.item','ya.opening.dp','ya.opening.allocation','account.bank.statement.line')]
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
from odoo import fields, Command
def use(dp,line,amount,ref,source='legacy'):
 a=dp.action_use()
 f=Form(env[a['res_model']].with_user(u).with_context(**a['context']))
 f.source=source
 f.target_id=line
 assert f.amount==min(dp.remaining,abs(line.amount_residual)),(f.amount,dp.remaining,line.amount_residual)
 f.amount=amount
 f.reference=ref
 f.save().action_apply()
 env.flush_all()
 op=dp.allocation_ids.sorted('id')[-1]
 print('USED',dp.number,dp.remaining,line.amount_residual,[(l.account_id.code,l.balance) for l in op.move_id.line_ids])
 return op
def invoice(sale):
 a=env['account.account'].search([('account_type','=','income' if sale else 'expense'),('company_ids','in',env.company.ids)],limit=1)
 m=env['account.move'].with_user(u).with_context(tracking_disable=True).create({
  'move_type':'out_invoice' if sale else 'in_invoice','partner_id':u.partner_id.id,
  'invoice_date':fields.Date.context_today(u),'ref':'DP TEST BILL',
  'invoice_line_ids':[Command.create({'name':'Uji DP','account_id':a.id,'quantity':1,'price_unit':100000,'tax_ids':[Command.clear()]})]})
 m.action_post()
 return m.line_ids.filtered(lambda l:l.account_id.account_type in ('asset_receivable','liability_payable'))
def pay(it,amount,ref,code='BNK1'):
 a=it.action_pay()
 payModel=env[a['res_model']].with_user(u).with_context(**a['context'])
 f=Form(payModel)
 assert f.amount==abs(it.remaining)
 f.journal_id=env['account.journal'].with_user(u).search([('code','=',code)],limit=1)
 f.reference=ref
 f.amount=amount
 w=f.save()
 w.action_apply()
 env.flush_all()
 it.invalidate_recordset()
 print(it.number,it.remaining,it.status,[(l.account_id.code,l.balance) for l in it.receipts[-1].move_id.line_ids])
before=counts()
print('INIT',before)
try:
 menu=env.ref('ya_initial_balance.dp_menu').with_user(u)
 print(menu.complete_name,menu.id in menu._visible_menu_ids(False),menu.action.id)
 w=M.browse(M.create({}).action_dp_demo()['res_id'])
 print(w.comments)
 r=run(w)
 r.action_post_opening()
 env.flush_all()
 print('POST',r.action_advances()['domain'],r.move_id.name,r.has_advances,len(r.move_id.line_ids),counts())
 assert len(r.dp_ids)==2 and len(r.move_id.line_ids)==4 and counts()[0]==before[0]+1
 reject(r.action_post_opening)
 customer=r.dp_ids.filtered(lambda x:x.side=='DPJual')
 supplier=r.dp_ids-customer
 ar=r.item_ids.filtered(lambda x:x.side=='Piutang')
 ap=r.item_ids-ar
 Form(customer)
 assert customer.remaining==300000 and supplier.remaining==250000
 reject(lambda:use(customer,ap.line_id,100,'wrong'))
 for dp,item in [(customer,ar),(supplier,ap)]:
  old=dp.remaining
  first=use(dp,item.line_id,100000,'UJI-1')
  assert dp.remaining==item.remaining==old-100000
  reject(lambda:use(dp,item.line_id,50000,'uji-1'))
  reject(lambda:use(dp,item.line_id,old,'UJI-2'))
  reject(r.action_rollback_opening)
  last=use(dp,item.line_id,old-100000,'UJI-2')
  assert dp.remaining==item.remaining==0 and item.status=='done'
  reject(dp.action_use)
  last.action_reverse()
  assert dp.remaining==item.remaining==old-100000
  reject(last.action_reverse)
  first.action_reverse()
  assert dp.remaining==item.remaining==old
 assert counts()[0]==before[0]+9
 for sale,dp in [(True,customer),(False,supplier)]:
  line=invoice(sale)
  old=dp.remaining
  op=use(dp,line,100000,'UJI-3','invoice')
  assert not line.move_id.amount_residual and dp.remaining==old-100000
  reject(r.action_rollback_opening)
  op.action_reverse()
  assert line.move_id.amount_residual==100000 and dp.remaining==old
 for dp,item in [(customer,ar),(supplier,ap)]:
  with env.cr.savepoint() as sp:
   initial=counts()
   op=use(dp,item.line_id,100000,'UJI-4')
   pay(item,item.remaining,'BANK-1')
   assert item.remaining==0 and item.status=='done'
   assert counts()[0]==initial[0]+2 and counts()[6]==initial[6]+1
   item.receipts.action_cancel_receipt()
   assert item.remaining==item.original-100000
   op.action_reverse()
   assert item.remaining==item.original and dp.remaining==dp.opening
   print('MIXED PASS',item.side)
   sp.rollback()
 r.action_rollback_opening()
 env.invalidate_all()
 print('REV',r.reversal_id.name,[(x.state,x.remaining) for x in r.dp_ids])
 assert all(x.state=='reversed' and not x.remaining for x in r.dp_ids)
 assert counts()[6]==before[6] and counts()[-1]==before[-1]
 reject(r.action_rollback_opening)
 print('PASS')
finally:
 env.cr.rollback()
 print('ROLLBACK',counts())
 assert counts()==before
