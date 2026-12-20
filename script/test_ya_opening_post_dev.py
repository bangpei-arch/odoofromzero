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
from unittest.mock import patch
from odoo.addons.ya_initial_balance.reader import TEMPLATE
from io import BytesIO
from datetime import datetime
from openpyxl import load_workbook
import base64
u=env.ref('base.user_admin')
M=env['ya.opening.wizard'].with_user(u)
R=env['ya.opening.run'].with_user(u)
def counts():
 return [env[k].search_count([]) for k in ('account.move','account.move.line','stock.move','stock.quant','ya.opening.run','account.partial.reconcile')]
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
def upload(credit=False):
 wb=load_workbook(TEMPLATE.parent/'example.xlsx')
 wb['Mulai']['C5']=env.company.name
 wb['Mulai']['C6']=datetime(2026,12,30,23,59)
 if credit:
  wb['Neraca']['B2']='1120010'
  wb['Neraca']['D2']='Piutang'
  for i in [2,3]:
   for c in wb['Stok'][i]: c.value=None
  for k,val in enumerate(['ID:'+str(u.partner_id.id),u.partner_id.name,'DEMO-1','Faktur',datetime(2026,12,1),datetime(2027,1,10),'1120010',160000],1):
   wb['Piutang'].cell(2,k).value=val
 out=BytesIO()
 wb.save(out)
 return M.create({'upload':base64.b64encode(out.getvalue()),'filename':'test.xlsx'})
before=counts()
print('INIT',before)
try:
 w=M.browse(M.create({}).action_demo()['res_id'])
 r=run(w)
 print('SAVED',r.status,r.cutoff,r.debit)
 Form(r)
 with env.cr.savepoint() as sp:
  r.sudo().write({'source_hash':'changed'})
  reject(r.action_post_opening)
  sp.rollback()
 def fail_post(moves):
  raise UserError('Test kegagalan setelah draft dibuat')
 with patch.object(type(env['account.move']),'action_post',fail_post):
  try:
   r.action_post_opening()
  except UserError as exc:
   assert str(exc).startswith('Test kegagalan')
  else:
   raise AssertionError('kegagalan tidak terdeteksi')
 assert counts()[:2]==before[:2] and not r.posted_company_id and not r.move_id
 print('ATOMIC_OK')
 r.action_post_opening()
 print('POSTED',r.status,r.move_id.name,r.move_id.state,[(l.account_id.code,l.balance) for l in r.move_id.line_ids])
 assert r.status=='posted'
 reject(r.action_post_opening)
 reject(r.action_cancel)
 with env.cr.savepoint() as sp:
  r.sudo().write({'journal_hash':'changed'})
  reject(r.action_rollback_opening)
  sp.rollback()
 r2=run(upload(True))
 reject(r2.action_post_opening)
 r.action_rollback_opening()
 print('REVERSED',r.status,r.reversal_id.name,r.reversal_id.state)
 assert r.status=='reversed'
 reject(r.action_rollback_opening)
 reject(r.action_post_opening)
 r2.action_post_opening()
 ar=r2.move_id.line_ids.filtered(lambda l:l.account_id.code=='1120010')
 print('AR',ar.partner_id.id,ar.date_maturity,ar.amount_residual)
 assert ar.partner_id==u.partner_id and str(ar.date_maturity)=='2027-01-10'
 with env.cr.savepoint() as sp:
  m=env['account.move'].create({'journal_id':r2.move_id.journal_id.id,'date':r2.cutoff,'line_ids':[(0,0,{'account_id':l.account_id.id,'name':'Test','partner_id':l.partner_id.id,'balance':-l.balance/2}) for l in r2.move_id.line_ids]})
  m.action_post()
  (ar | m.line_ids.filtered(lambda l:l.account_id==ar.account_id)).reconcile()
  assert ar.amount_residual==80000
  reject(r2.action_rollback_opening)
  sp.rollback()
 r2.action_rollback_opening()
 print('AR REVERSED',ar.amount_residual)
 assert ar.amount_residual==0
 assert counts()[2:4]==before[2:4]
 print('PASS')
finally:
 env.cr.rollback()
 print('ROLLBACK',counts())
 assert before==counts()
