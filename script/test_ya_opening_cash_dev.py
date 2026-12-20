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
def check(row,bank=None,observed=0):
 a=row.action_match()
 f=Form(env[a['res_model']].with_user(u).with_context(**a['context']))
 if bank:
  f.bank_id=bank
 else:
  f.evidence='Uji bukti '+row.proof
  f.observed=observed
 f.save().action_confirm()
 row.invalidate_recordset()
 assert row.state=='matched'
def statement(j,amt,date):
 return env['account.bank.statement.line'].with_user(u).create({'journal_id':j.id,'date':date,'amount':amt,'payment_ref':'UJI '+str(amt)})
from odoo import fields
before=counts()
print('INIT',before)
try:
 menu=env.ref('ya_initial_balance.cash_menu').with_user(u)
 print(menu.complete_name,menu.id in menu._visible_menu_ids(False),menu.action.id)
 w=M.browse(M.create({}).action_cash_demo()['res_id'])
 r=run(w)
 r.action_post_opening()
 env.flush_all()
 print('POST',r.action_cash_rows()['domain'],r.move_id.name,r.has_cash,len(r.move_id.line_ids),counts())
 assert len(r.cash_ids)==4 and len(r.move_id.line_ids)==5 and counts()[0]==before[0]+1
 reject(r.action_post_opening)
 cash,bank,inc,out=r.cash_ids.sorted('id')
 Form(cash)
 print('BOOK',cash.amount,bank.amount,inc.amount,out.amount)
 assert cash.amount==500000 and bank.amount==2000000 and inc.amount==150000 and out.amount==-50000
 reject(lambda:check(cash,observed=480000))
 check(cash,observed=500000)
 check(bank,observed=2000000)
 reject(lambda:check(bank,observed=2000000))
 reject(r.action_rollback_opening)
 cash.action_unmatch()
 bank.action_unmatch()
 reject(bank.action_unmatch)
 baseline=counts()
 for row in (inc,out):
  print('TRIAL',row.action_test_statement()['params']['title'])
  assert row.state=='open' and counts()==baseline and not row.checked_by
 today=fields.Date.context_today(w)
 with env.cr.savepoint() as sp:
  early=statement(bank.journal_id,150000,r.cutoff)
  reject(lambda:check(inc,early))
  sp.rollback()
 a=statement(bank.journal_id,150000,today)
 b=statement(bank.journal_id,-50000,today)
 total=counts()[0]
 assert total==before[0]+3
 reject(lambda:check(inc,b))
 check(inc,a)
 reject(lambda:check(inc,a))
 check(out,b)
 print('MATCH',inc.line_id.amount_residual,out.line_id.amount_residual,counts())
 assert a.is_reconciled and b.is_reconciled and counts()[0]==total
 reject(r.action_rollback_opening)
 inc.action_unmatch()
 out.action_unmatch()
 assert not a.is_reconciled and not b.is_reconciled
 print('UNDO',inc.line_id.amount_residual,out.line_id.amount_residual,counts())
 assert counts()[0]==total and 'Batal' in inc.audit
 assert a._seek_for_lines()[1].account_id==bank.journal_id.suspense_account_id
 r.action_rollback_opening()
 env.invalidate_all()
 print('REV',r.reversal_id.name,[x.state for x in r.cash_ids])
 assert all(row.state=='reversed' for row in r.cash_ids)
 assert counts()[0]==total+1
 reject(r.action_rollback_opening)
 print('PASS')
finally:
 env.cr.rollback()
 print('ROLLBACK',counts())
 assert counts()==before
