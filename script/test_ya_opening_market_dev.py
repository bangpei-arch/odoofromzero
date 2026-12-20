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
from odoo import fields
def snapshot():
 return counts()+[env[k].search_count([]) for k in ('ya.rs.wallet','ya.rs.operation','ya.opening.market','ya.rs.fee','sale.order')]
def payout(row,ref,value):
 a=row.action_pay()
 f=Form(env[a['res_model']].with_user(u).with_context(**a['context']),view='ya_ready_stock.operation_form')
 assert f.amount==row.balance and f.wallet_id==row.wallet_id and f.kind=='pay'
 f.reference=ref
 f.journal_id=journal
 f.amount=value
 return f.save()
def check_gl(move,values):
 print(move.name,[(l.account_id.code,l.balance) for l in move.line_ids])
 assert move.state=='posted' and sorted((l.account_id.code,l.balance) for l in move.line_ids)==sorted(values)
before=snapshot()
print('INIT',before)
try:
 tuna=env['product.product'].search([('default_code','=','12379')]).ensure_one()
 if staging:
  wh=env['stock.warehouse'].search([('company_id','=',env.company.id),('code','=','T_RSD')]).ensure_one()
  env['stock.quant']._update_available_quantity(tuna,wh.lot_stock_id,5)
 menu=env.ref('ya_initial_balance.market_menu').with_user(u)
 print(menu.complete_name,menu.id in menu._visible_menu_ids(False),menu.action.id)
 assert menu.id in menu._visible_menu_ids(False)
 journal=env['account.journal'].with_user(u).search([('company_id','=',env.company.id),('code','=','BNK1')])
 w=M.browse(M.create({}).action_market_demo()['res_id'])
 print(w.comments)
 r=run(w)
 r.action_post_opening()
 reject(r.action_post_opening)
 check_gl(r.move_id,[('1120090',300000),('1120090',200000),('31510010',-500000)])
 assert counts()[0]==before[0]+1
 sh=r.market_ids.filtered(lambda x:x.wallet_id.channel=='shopee')
 tk=r.market_ids-sh
 assert sh.balance==300000 and tk.balance==200000 and not r.market_ids.wallet_id.operation_ids
 assert Form(sh,view='ya_initial_balance.market_form').amount==300000
 for ref,value in [(sh.reference,1),('OVER',300001),('BEFORE',100)]:
  op=payout(sh,ref,value)
  if ref=='BEFORE': op.date=r.cutoff
  reject(op.action_post)
  op.unlink()
 op=env['ya.rs.operation'].with_user(u).create(dict(wallet_id=sh.wallet_id.id,kind='settle',reference=sh.reference,amount=300000))
 reject(op.action_post)
 op.unlink()
 for row,amt in [(sh,100000),(tk,200000)]:
  original=row.balance
  op=payout(row,'OUT1',amt)
  op.action_post()
  check_gl(op.move_id,[('11120004',amt),('1120090',-amt)])
  print('PENDING',row.wallet_id.display_name,row.balance,row.pending,row.line_id.amount_residual)
  assert row.balance==original-amt==row.line_id.amount_residual and row.pending==amt
  assert (r.market_ids-row).balance==(r.market_ids-row).amount
  reject(op.action_post)
  reject(r.action_rollback_opening)
  bank=env['account.bank.statement.line'].with_user(u).create(dict(journal_id=journal.id,date=op.date,amount=amt,payment_ref='UJI '+row.reference))
  op.bank_id=bank
  op.action_match()
  check_gl(bank.move_id,[('11120001',amt),('11120004',-amt)])
  assert bank.is_reconciled and op.state=='matched' and not row.pending
  reject(op.action_match)
  reject(r.action_rollback_opening)
  op.action_reverse_payout()
  check_gl(op.opening_reverse_id,[('11120004',-amt),('1120090',amt)])
  assert not bank.is_reconciled and row.balance==original==row.line_id.amount_residual and not row.pending
  reject(op.action_reverse_payout)
 p=payout(sh,'OUT2',300000)
 p.action_post()
 assert not sh.balance and sh.pending==300000
 p.action_reverse_payout()
 assert sh.balance==300000 and not sh.pending
 r.action_rollback_opening()
 assert not any(r.market_ids.wallet_id.mapped('balance')) and not any(r.market_ids.wallet_id.mapped('pending'))
 reject(r.action_rollback_opening)
 reject(sh.action_pay)
 # Fresh, independent settlement after reopening, with no historical invoices recreated.
 r2=run(M.browse(M.create({}).action_market_demo()['res_id']))
 r2.action_post_opening()
 for row in r2.market_ids:
  wallet=row.wallet_id
  # The same imported order cannot be settled again under a new batch.
  from odoo import Command
  with env.cr.savepoint() as sp:
   dup=env['sale.order'].with_user(u).create(dict(
     partner_id=u.partner_id.id,rs_ready=True,rs_channel=wallet.channel,
     rs_account=wallet.name,rs_reference=row.reference.lower(),ya_is_capacity_so=False,
     order_line=[Command.create(dict(product_id=tuna.id,product_uom_qty=1,price_unit=20000))]))
   dup.action_confirm()
   dup.picking_ids.move_ids.picked=True
   dup.picking_ids.button_validate()
   old=dup._create_invoices()
   old.action_post()
   repeated=env['ya.rs.operation'].with_user(u).create(dict(wallet_id=wallet.id,kind='settle',
      reference='OTHER-BATCH',amount=old.amount_total,invoice_ids=[Command.set(old.ids)]))
   reject(repeated.action_post)
   assert not repeated.move_id and old.amount_residual==old.amount_total
   sp.rollback()
  order=env['sale.order'].with_user(u).create(dict(
    partner_id=u.partner_id.id,rs_ready=True,rs_channel=wallet.channel,
    rs_account=wallet.name,rs_reference='TEST-NEW-'+wallet.channel,ya_is_capacity_so=False,
    order_line=[Command.create(dict(product_id=tuna.id,product_uom_qty=1,price_unit=20000))]))
  order.action_confirm()
  order.picking_ids.move_ids.picked=True
  order.picking_ids.button_validate()
  assert order.picking_ids.state=='done'
  inv=order._create_invoices()
  inv.action_post()
  fee=env['account.account'].search([('code','=','7999090'),('company_ids','in',env.company.ids)]).ensure_one()
  net=inv.amount_total-1000
  op=env['ya.rs.operation'].with_user(u).create(dict(wallet_id=wallet.id,kind='settle',
    reference='NEW-BATCH',amount=net,invoice_ids=[Command.set(inv.ids)],
    fee_ids=[Command.create(dict(name='Komisi',account_id=fee.id,amount=1000))]))
  op.action_post()
  print('SETTLE',wallet.channel,inv.amount_total,net,wallet.balance,inv.payment_state)
  assert not inv.amount_residual and wallet.balance==row.amount+net
  check_gl(op.move_id,[('1120010',-inv.amount_total),('7999090',1000),('1120090',net)])
  reject(op.action_post)
  pay=payout(row,'MIX',wallet.balance)
  pay.action_post()
  assert wallet.balance==0 and row.line_id.reconciled
  pay.action_reverse_payout()
  assert wallet.balance==row.amount+net and not row.line_id.reconciled
 r2.action_rollback_opening()
 for row in r2.market_ids:
  assert row.balance==row.wallet_id.operation_ids.filtered(lambda o:o.kind=='settle').amount
 print('PASS')
finally:
 env.cr.rollback()
 print('ROLLBACK',snapshot())
 assert snapshot()==before
