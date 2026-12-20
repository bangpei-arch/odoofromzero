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
 return [env[k].search_count([]) for k in ('account.move','account.move.line','stock.move','stock.quant','ya.opening.run','account.partial.reconcile','account.payment','ya.opening.item','ya.opening.receipt')]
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
 menu=env.ref('ya_initial_balance.items_menu').with_user(u)
 print(menu.complete_name,menu.id in menu._visible_menu_ids(False),menu.action.id)
 w=M.browse(M.create({}).action_debt_demo()['res_id'])
 r=run(w)
 r.action_post_opening()
 env.flush_all()
 print(r.action_documents()['domain'],r.move_id.name,r.has_documents,len(r.move_id.line_ids),counts())
 assert r.has_documents and len(r.item_ids)==4 and len(r.move_id.line_ids)==5
 assert counts()[0]==before[0]+1
 reject(r.action_post_opening)
 items={x.number:x for x in r.item_ids}
 ar,ap=items['DEV-AR-1'],items['DEV-AP-1']
 Form(ar)
 with env.cr.savepoint() as sp:
  pay(ar,100000,'T01')
  assert ar.remaining==200000 and ar.status=='partial'
  reject(lambda:pay(ar,100000,'t01'))
  reject(lambda:pay(ar,210000,'T02'))
  reject(r.action_rollback_opening)
  pay(ar,200000,'T02')
  assert ar.status=='done' and ar.remaining==0
  reject(ar.action_pay)
  pay(ap,75000,'T03','CSH1')
  assert ap.remaining==175000 and ap.status=='partial'
  pay(ap,175000,'T04')
  assert ap.status=='done' and ap.remaining==0
  assert items['DEV-AR-2'].remaining==150000 and items['DEV-AP-2'].remaining==100000
  assert counts()[0]==before[0]+5 and counts()[6]==before[6]+4
  reject(r.action_rollback_opening)
  for it in (ar,ap):
   for receipt in it.receipts.sorted('id',reverse=True):
    receipt.action_cancel_receipt()
    reject(receipt.action_cancel_receipt)
   assert it.remaining==it.original and it.status=='open'
  print('PAYMENTS_CANCELLED',ar.remaining,ap.remaining)
  assert all(m.state=='cancel' for m in r.item_ids.receipts.move_id)
 r.action_rollback_opening()
 env.flush_all()
 print('REV',r.reversal_id.name,[(it.status,it.remaining) for it in r.item_ids])
 assert all(it.status=='reversed' and not it.remaining for it in r.item_ids)
 assert counts()[0]==before[0]+6
 assert all(m.state=='cancel' for m in r.item_ids.receipts.move_id)
 reject(r.action_rollback_opening)
 print('PASS')
finally:
 env.cr.rollback()
 print('ROLLBACK',counts())
 assert before==counts()
