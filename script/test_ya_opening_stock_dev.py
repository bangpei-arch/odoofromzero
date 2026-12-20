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
p=env['product.product'].search([('default_code','=','10002')])
before=counts()
old=p.standard_price
print('BEFORE',before,old)
try:
 tuna=env['product.product'].search([('default_code','=','12379')]).ensure_one()
 if staging:
  wh=env['stock.warehouse'].search([('company_id','=',env.company.id),('code','=','T_RSD')]).ensure_one()
  env['stock.quant']._update_available_quantity(tuna,wh.lot_stock_id,5)
 w=M.browse(M.create({}).action_demo()['res_id'])
 r=run(w)
 reject(r.action_post_stock)
 assert not r.move_id and counts()[:3]==before[:3] and counts()[3]==before[3]+int(staging)
 r.action_cancel()
 for attach in [False,True]:
  w=M.browse(M.create({}).action_stock_demo()['res_id'])
  r=run(w)
  Form(r)
  assert 'HPP masuk' in r.report
  if not attach:
   with patch.object(type(r),'_verify_stock',side_effect=UserError('gagal sesudah mutasi')):
    try:
     r.action_post_stock()
    except UserError as e:
     assert str(e)=='gagal sesudah mutasi',str(e)
    else:
     raise AssertionError('unexpected posting')
   assert counts()[:3]==before[:3] and counts()[3]==before[3]+int(staging) and not r.move_id and p.standard_price==old and not p.qty_available
   print('ATOMIC_STOCK_OK')
  if attach:
   r.action_post_opening()
  n=counts()[0]
  r.action_post_stock()
  env.flush_all()
  env.invalidate_all()
  print('POST',attach,r.status,r.move_id.name,p.qty_available,p.standard_price,p.total_value,[(m.location_dest_id.complete_name,m.quantity,m.value) for m in r.stock_moves])
  assert counts()[0]==n+(not attach)
  assert p.qty_available==40 and p.standard_price==4250 and p.total_value==170000
  assert sorted(r.stock_moves.mapped('value'))==[50000,120000]
  reject(r.action_post_stock)
  reject(r.action_post_opening)
  with env.cr.savepoint() as sp:
   p.standard_price=4600
   reject(r.action_rollback_opening)
   sp.rollback()
  if not attach:
   with patch.object(type(env['account.move']),'_reverse_moves',side_effect=UserError('gagal sesudah retur')):
    try:
     r.action_rollback_opening()
    except UserError as e:
     assert str(e)=='gagal sesudah retur',str(e)
    else:
     raise AssertionError('unexpected reversal')
   assert p.qty_available==40 and p.standard_price==4250 and not r.return_moves
   print('ATOMIC_REVERSE_OK')
  assert not r.reversal_id
  r.action_rollback_opening()
  print('REVERSE',r.reversal_id.name,len(r.return_moves),p.qty_available,p.standard_price,p.total_value)
  assert p.qty_available==0 and old==p.standard_price and len(r.return_moves)==2
  assert counts()[0]==n+(not attach)+1
  reject(r.action_rollback_opening)
 print('PASS')
finally:
 env.cr.rollback()
 print('ROLLBACK',counts(),p.standard_price,p.qty_available)
 assert counts()==before and old==p.standard_price
