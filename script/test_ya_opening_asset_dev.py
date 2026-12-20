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
from io import BytesIO
from openpyxl import load_workbook
import base64

def snapshot():
 return counts()+[env[k].with_context(active_test=False).search_count([]) for k in ('account.asset','account.asset.line','account.asset.profile')]
before=snapshot()
print('INIT',before)
try:
 menu=env.ref('ya_initial_balance.asset_menu').with_user(u)
 print(menu.complete_name,menu.id in menu._visible_menu_ids(False),menu.action.id)
 assert menu.id in menu._visible_menu_ids(False)
 w=M.browse(M.create({}).action_asset_demo()['res_id'])
 print(w.comments)
 r=run(w)
 r.action_post_opening()
 a=r._assets().ensure_one()
 print('CARD',a.code,a.state,a.value_depreciated,a.value_residual,a.ya_next)
 print('GL',[(l.account_id.code,l.balance) for l in r.move_id.line_ids])
 print('SCHEDULE',[(l.line_date,l.amount,l.init_entry) for l in a.depreciation_line_ids])
 assert a.value_residual==8000000 and a.value_depreciated==4000000 and not a.profile_id.account_asset_id.asset_profile_id
 assert counts()[0]==before[0]+1 and len(r.move_id.line_ids)==3 and len(a._pending())==8
 assert not a.depreciation_line_ids.move_id
 assert Form(a,view='ya_initial_balance.asset_form').code==a.code
 reject(r.action_post_opening)
 reject(a.depreciation_line_ids.filtered('init_entry')[-1].create_move)
 reject(a._pending()[1].create_move)
 first=a._pending()[0]
 a.action_next_depreciation()
 print('DEP',first.move_id.name,[(l.account_id.code,l.balance) for l in first.move_id.line_ids],a.value_residual)
 assert a.value_residual==7000000 and counts()[0]==before[0]+2
 reject(first.create_move)
 reject(a.action_next_depreciation)
 reject(r.action_rollback_opening)
 a.action_reverse_last()
 assert a.value_residual==8000000 and not first.move_id
 reject(a.action_reverse_last)
 a.action_next_depreciation()
 a.action_reverse_last()
 r.action_rollback_opening()
 reject(r.action_rollback_opening)
 reject(first.create_move)
 assert not a.active and not a.profile_id.active and counts()[0]==before[0]+6
 print('REVERSED',r.reversal_id.name)
 wb=load_workbook(BytesIO(base64.b64decode(w.upload)))
 s=wb['Aset']
 s['H2']=1
 for j,v in enumerate(['DEV-FULL','Full','Dapur',s['D2'].value,500000,500000,None,0,'Linear','1210015','1210016',None,'5121033'],1):
  if v!=None: s.cell(3,j).value=v
 wb['Neraca']['E2']=12500000
 wb['Neraca']['F3']=4500000
 out=BytesIO()
 wb.save(out)
 wb.close()
 r2=run(M.create({'upload':base64.b64encode(out.getvalue()),'filename':'two.xlsx'}))
 r2.action_post_opening()
 full=r2._assets().filtered(lambda x:x.code=='DEV-FULL')
 assert full.state=='close' and not full.value_residual and not full._pending()
 b=r2._assets()-full
 b.action_next_depreciation()
 assert b.state=='close' and not b.value_residual
 b.action_reverse_last()
 assert b.state=='open' and b.value_residual==8000000
 r2.action_rollback_opening()
 print('PASS')
finally:
 env.cr.rollback()
 print('ROLLBACK',snapshot())
 assert snapshot()==before
