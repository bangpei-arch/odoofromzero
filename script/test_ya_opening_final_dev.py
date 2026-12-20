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
import base64
from datetime import datetime,timedelta
from io import BytesIO
from unittest.mock import patch
from openpyxl import load_workbook
from odoo import Command
from odoo.addons.ya_initial_balance.reader import TEMPLATE

def snapshot():
 return counts()+[env[k].search_count([]) for k in ('ya.opening.check','pos.session','sale.order','stock.picking')]
def make(cut):
 wb=load_workbook(TEMPLATE)
 for i,v in enumerate([env.company.name,cut,cut+timedelta(days=1),'Uji DEV'],5):
  wb['Mulai'].cell(i,3).value=v
 for i,(code,dr,cr) in enumerate([('1210015',123456,0),('31100020',0,123456)],2):
  for j,v in enumerate([code,code,'Akun','Lainnya',dr,cr],1):
   wb['Neraca'].cell(i,j).value=v
 wb['Checklist']['E18']='Selesai'
 wb['Checklist']['F18']='Hanya uji, tidak disetujui'
 out=BytesIO()
 wb.save(out)
 wb.close()
 return run(M.create({'filename':'uji.xlsx','upload':base64.b64encode(out.getvalue())}))
def update(c,state='done',proof='UJI DEV'):
 a=c.action_edit()
 f=Form(env[a['res_model']].with_user(u).with_context(**a['context']))
 f.pic='Tester'
 f.state=state
 f.proof=proof
 f.save().action_save()
def inspect(r):
 r.invalidate_recordset()
 rows,issues,n,state=r._final_data()
 print('RESULT',len(rows),issues[:5],n,state)
 return rows,issues,n,state
before=snapshot()
print('INIT',before)
try:
 menu=env.ref('ya_initial_balance.final_menu').with_user(u)
 print(menu.complete_name,menu.id in menu._visible_menu_ids(False),menu.action.id)
 assert menu.id in menu._visible_menu_ids(False)
 cut=datetime(2026,11,19)
 r=make(cut)
 assert len(r.check_ids)==18
 assert r.check_ids[-2].state=='todo' and 'Selesai' in r.check_ids[-2].hint
 r.action_final_review()
 assert len(r.check_ids)==18
 assert Form(r,view='ya_initial_balance.final_form').final_status=='hold'
 update(r.check_ids[0])
 assert r.check_ids[0].checked_by==u and r.check_ids[0].history
 reject(lambda:update(r.check_ids[-2],'na'))
 reject(lambda:update(r.check_ids[-3]))
 reject(lambda:env['ya.opening.update'].with_user(u).create(dict(check_id=r.check_ids[1].id,state='done',pic='Test')).action_save())
 assert counts()[0]==before[0]
 vals,*_=r._prepare_post()
 Move=env['account.move'].with_user(u)
 with env.cr.savepoint() as sp:
  m=Move.create(dict(vals,ref='MANUAL'))
  reject(r.action_post_opening)
  m.action_post()
  reject(r.action_post_opening)
  sp.rollback()
 r.action_post_opening()
 reject(r.action_post_opening)
 rows,issues,n,state=inspect(r)
 assert len(rows)==2 and all(x[2]==x[3]==x[4] for x in rows)
 assert n==1 and all('POS' in x for x in issues) and state==('hold' if issues else 'manual')
 real_issues=issues
 assert counts()[0]==before[0]+1
 with env.cr.savepoint() as sp:
  copy=Move.create(dict(vals,ref='MANUAL'))
  copy.action_post()
  rows,issues,n,state=inspect(r)
  assert any('ganda' in x for x in issues) and all(x[-1]!=0 for x in rows)
  sp.rollback()
 with env.cr.savepoint() as sp:
  m=Move.create(dict(vals,ref='YA-OPEN/TEST',date=cut+timedelta(days=1)))
  rows,issues,n,state=inspect(r)
  assert any('ganda' in x for x in issues) and not any(x[-1] for x in rows)
  sp.rollback()
 with env.cr.savepoint() as sp:
  r.sudo().write({'journal_hash':'tampered'})
  assert any('Integritas' in x for x in inspect(r)[1])
  sp.rollback()
 # Only emulate a closed POS for a separate readiness test. No session changes.
 with patch.object(type(env['pos.session']),'search_count',return_value=0):
  assert inspect(r)[3]=='manual'
  reject(lambda:update(r.check_ids[-2]))
  for c in r.check_ids[1:-1]:
   update(c)
  assert inspect(r)[3]=='ready'
  update(r.check_ids[0],'blocked','Uji perubahan')
  assert inspect(r)[3]=='manual'
 assert inspect(r)[3]==('hold' if real_issues else 'manual')
 a=r.action_export_final()
 export=M.browse(int(a['url'].split('/')[4]))
 wb=load_workbook(BytesIO(base64.b64decode(export.sample)))
 assert wb.sheetnames==['Kontrol','Rekonsiliasi','Checklist']
 assert wb['Checklist'].max_row==19 and wb['Rekonsiliasi']['G2'].value==0
 wb.close()
 assert counts()[0]==before[0]+1
 print('XLSX_OK')
 r.action_rollback_opening()
 reject(r.action_final_review)
 r=make(cut)
 r.action_post_opening()
 assert not any('ganda' in x for x in inspect(r)[1])
 r.action_rollback_opening()
 r=run(M.browse(M.create({}).action_debt_demo()['res_id']))
 r.action_post_opening()
 rows,issues,n,state=inspect(r)
 if staging:
  assert not any(x[-1] for x in rows)
  with env.cr.savepoint() as sp:
   extra=Move.create(dict(vals,ref='CONTROL-OUTSIDE',date=r.cutoff))
   extra.action_post()
   assert any(x[1]=='Di luar Excel' and x[-1] for x in inspect(r)[0])
   sp.rollback()
 else:
  assert any(x[1]=='Di luar Excel' for x in rows) and any(x[-1] for x in rows)
 assert not any(x[-2] for x in rows)
 print('CURRENT CUTOFF',r.cutoff,[(x[0],float(x[-1])) for x in rows if x[-1]])
 assert ('Di luar Excel' in r.final_report)==(not staging)
 r.action_rollback_opening()
 print('PASS')
finally:
 env.cr.rollback()
 print('ROLLBACK',snapshot())
 assert before==snapshot()
