"""Reconcile opening liquidity to evidence and clearing items to existing bank lines."""
import base64
from datetime import datetime, timedelta
from io import BytesIO

from openpyxl import load_workbook
from psycopg2.errors import UniqueViolation

from odoo import api, fields, models
from odoo.exceptions import UserError

from .models import guard
from .posting import posted_hash
from .reader import TEMPLATE


class CashDemo(models.TransientModel):
    _inherit = 'ya.opening.wizard'

    def _cash_kind(self, j, code, physical, amount):
        if j.type not in ('bank','cash') or (j.currency_id and j.currency_id!=self.env.company.currency_id):
            raise ValueError('Pilih jurnal kas atau bank IDR.')
        if code == j.default_account_id.code:
            if j.type=='cash' and min(physical,amount)<0:
                raise ValueError('Kas tidak boleh negatif.')
            return j.type
        if j.type=='bank' and code in ('11120004','11120005'):
            account = self.env['account.account'].search([('company_ids','in',self.env.company.ids),('code','=',code)])
            if not account.reconcile or not j.suspense_account_id or account==j.suspense_account_id:
                raise ValueError('Periksa akun perantara dan suspense bank.')
            if physical or not amount or (amount>0)!=(code=='11120004'):
                raise ValueError('Dana tertunda memakai F nol dan G positif untuk penerimaan atau negatif untuk pengeluaran.')
            return 'pending'
        raise ValueError(f'Akun {code} tidak sesuai jurnal {j.code}. Periksa akun {j.default_account_id.code}.')

    def action_cash_demo(self):
        guard(self)
        wb = load_workbook(TEMPLATE)
        out = BytesIO()
        try:
            start = datetime.combine(fields.Date.context_today(self),datetime.min.time())
            for i,x in enumerate((self.env.company.name,start-timedelta(minutes=1),start,'Demo kas bank DEV'),5):
                wb['Mulai'].cell(i,3).value=x
            records = [
                ('11110001','Kas toko','CSH1',500000,0,''),
                ('11120001','Rekening bank','BNK1',2000000,0,''),
                ('11120004','Setoran tertunda','BNK1',0,150000,'Setoran belum masuk rekening'),
                ('11120005','Transfer tertunda','BNK1',0,-50000,'Transfer belum didebit')]
            for i,(code,label,journal,balance,adjust,reason) in enumerate(records,2):
                for k,x in enumerate([code,'Dahlia',label,journal,f'DEV-KB-{i-1}',balance,adjust,None,reason],1):
                    if x is not None:
                        wb['KasBank'].cell(i,k).value=x
                amount=balance+adjust
                for k,x in enumerate([code,code,label,'KasBank',max(0,amount),max(0,-amount)],1):
                    wb['Neraca'].cell(i,k).value=x
            for k,x in enumerate(['31100020','31100020','Modal','Lainnya',0,2600000],1):
                wb['Neraca'].cell(6,k).value=x
            wb.save(out)
        finally:
            wb.close()
        demo = self.create({'filename':'demo-kas-bank.xlsx','upload':base64.b64encode(out.getvalue())})
        return demo.action_preview()


class CashRun(models.Model):
    _inherit = 'ya.opening.run'

    cash_ids = fields.One2many('ya.opening.cash','run_id')
    has_cash = fields.Boolean(compute='_cash_available')

    @api.depends('cash_ids')
    def _cash_available(self):
        for run in self:
            run.has_cash = bool(run.cash_ids)

    def _cash_total(self, account):
        lines = self.env['account.move.line']
        return lines._read_group([('company_id','=',self.company_id.id),('account_id','=',account.id),
            ('parent_state','=','posted'),('date','<=',self.cutoff)],aggregates=['balance:sum'])[0][0] or 0

    def _check_cash_basis(self, rows):
        for aid in sorted({r[0] for r in rows}):
            account = self.env['account.account'].browse(aid)
            if account.code not in ('11120004','11120005') and not self.company_id.currency_id.is_zero(self._cash_total(account)):
                raise UserError(f'Akun {account.code} sudah memiliki saldo pada cut-off. Periksa sebelum posting.')

    def _link_cash(self, move, rows):
        vals = []
        for aid,label,amount,doc in rows:
            _,unit,title,code,proof,physical,adjust,reason = doc
            journal = self.env['account.journal'].search([('company_id','=',self.company_id.id),('code','=',code)]).ensure_one()
            line = move.line_ids.filtered(lambda l:l.account_id.id==aid and l.name==label)
            if len(line)!=1 or self.company_id.currency_id.compare_amounts(line.balance,float(amount)):
                raise UserError('Saldo tidak cocok dengan jurnal: '+proof)
            vals.append(dict(run_id=self.id,line_id=line.id,unit=unit,title=title,journal_id=journal.id,
                proof=proof,physical=physical,adjustment=adjust,reason=reason,
                pending=journal.default_account_id!=line.account_id))
        if vals:
            self.env['ya.opening.cash'].with_context({}).sudo().create(vals)

    def action_cash_rows(self):
        guard(self)
        action = self.env['ir.actions.actions']._for_xml_id('ya_initial_balance.cash_action')
        action['domain']=[('run_id','=',self.id)]
        return action


class Cash(models.Model):
    _name = 'ya.opening.cash'
    _description = 'Rekonsiliasi saldo awal kas dan bank'
    _rec_name = 'proof'
    _order = 'id'

    run_id = fields.Many2one('ya.opening.run',required=True,ondelete='restrict',string='Simulasi')
    company_id = fields.Many2one(related='run_id.company_id',store=True)
    cutoff = fields.Date(related='run_id.cutoff',string='Cut-off')
    journal_id = fields.Many2one('account.journal',required=True,string='Jurnal')
    line_id = fields.Many2one('account.move.line',required=True,ondelete='restrict')
    account_id = fields.Many2one(related='line_id.account_id',string='Akun')
    move_id = fields.Many2one(related='line_id.move_id',string='Jurnal pembukaan')
    currency_id = fields.Many2one(related='company_id.currency_id')
    unit = fields.Char(string='Unit')
    title = fields.Char(string='Rincian')
    proof = fields.Char(string='Bukti Excel',required=True)
    physical = fields.Monetary(string='Fisik atau rekening koran')
    adjustment = fields.Monetary(string='Koreksi')
    reason = fields.Char(string='Alasan koreksi')
    amount = fields.Monetary(related='line_id.balance',string='Saldo buku')
    pending = fields.Boolean(string='Dana dalam perjalanan')
    bank_id = fields.Many2one('account.bank.statement.line',ondelete='restrict',string='Mutasi bank')
    bank_hash = fields.Char()
    evidence = fields.Char(string='Referensi pemeriksaan')
    checked_by = fields.Many2one('res.users',string='Diperiksa oleh')
    checked_on = fields.Datetime(string='Diperiksa pada')
    audit = fields.Text(string='Riwayat pemeriksaan')
    demo = fields.Boolean(compute='_is_demo')

    def _is_demo(self):
        for row in self:
            row.demo = row.pending and row.run_id.filename=='demo-kas-bank.xlsx' and row.proof in ('DEV-KB-3','DEV-KB-4')

    def _audit_text(self, action, evidence):
        return (self.audit or '') + f'{fields.Datetime.now()} UTC / {self.env.user.name} / {action} / {evidence or self.proof}\n'

    state = fields.Selection([('open','Belum cocok'),('matched','Cocok'),('reversed','Dibalik'),
                              ('review','Periksa ulang')],compute='_state',string='Status')
    _one_line = models.Constraint('UNIQUE(line_id)','Baris jurnal sudah terkait.')
    _one_bank = models.Constraint('UNIQUE(bank_id)','Mutasi bank sudah dipakai.')

    def _state(self):
        for row in self:
            if row.run_id.reversal_id:
                row.state = 'reversed'
            elif row.move_id.state!='posted' or row.move_id.reversal_move_ids:
                row.state = 'review'
            elif not row.checked_by:
                row.state = 'open'
            elif row.pending:
                row.state = 'matched' if row.line_id.reconciled and row.bank_id.is_reconciled else 'review'
            else:
                row.state = 'matched' if row._balanced() else 'review'

    def _balanced(self):
        siblings = self.run_id.cash_ids.filtered(lambda r:r.account_id==self.account_id)
        return not self.currency_id.compare_amounts(self.run_id._cash_total(self.account_id),sum(siblings.mapped('amount')))

    def _lock_cash(self):
        guard(self)
        run = self.run_id
        run._lock_run()
        self.invalidate_recordset()
        if (run.posted_company_id!=self.env.company or self.move_id!=run.move_id or run.reversal_id
                or self.move_id.state!='posted' or self.move_id.reversal_move_ids
                or posted_hash(self.move_id)!=run.journal_hash):
            raise UserError('Jurnal pembukaan berubah atau tidak aktif.')

    def _bank_lines(self, bank):
        if not bank or bank.journal_id!=self.journal_id or bank.company_id!=self.company_id:
            raise UserError('Pilih mutasi dari jurnal dan perusahaan yang sama.')
        bank.check_access('write')
        cr = self.env.cr
        cr.execute('SELECT id FROM account_bank_statement_line WHERE id=%s FOR UPDATE',[bank.id])
        bank.invalidate_recordset()
        cr.execute('SELECT id FROM account_move WHERE id=%s FOR UPDATE',[bank.move_id.id])
        cr.execute('SELECT id FROM account_move_line WHERE move_id=ANY(%s) ORDER BY id FOR UPDATE',
                   [[bank.move_id.id,self.move_id.id]])
        bank.move_id.invalidate_recordset()
        (bank.line_ids | self.line_id).invalidate_recordset()
        if (bank.journal_id!=self.journal_id or bank.company_id!=self.company_id
                or self.journal_id.type!='bank' or bank.move_id.state!='posted' or bank.foreign_currency_id
                or bank.date<=self.cutoff or bank.date>fields.Date.context_today(self)
                or bank.date<=self.company_id._get_user_fiscal_lock_date(self.journal_id)
                or self.currency_id.compare_amounts(bank.amount,self.amount)
                or bank.payment_ids or bank.move_id.reversal_move_ids):
            raise UserError('Periksa perusahaan, tanggal setelah cut-off, nilai bertanda dan status mutasi.')
        liquidity,suspense,other = bank._seek_for_lines()
        if (len(liquidity)!=1 or self.currency_id.compare_amounts(liquidity.balance,self.amount)
                or liquidity.matched_debit_ids or liquidity.matched_credit_ids):
            raise UserError('Baris likuiditas bank tidak sesuai.')
        return suspense,other

    def action_match(self):
        guard(self)
        return dict(type='ir.actions.act_window',res_model='ya.opening.match',name='Cocokkan saldo',
                    views=[(False,'form')],target='new',context={'default_cash_id':self.id})

    def action_test_statement(self):
        self._lock_cash()
        if not self.demo or self.checked_by or self.state!='open':
            raise UserError('Uji sementara hanya tersedia untuk dana tertunda contoh DEV.')
        currency = self.currency_id
        amount = self.amount
        # Exercise the real bank and reconciliation code, then discard all test writes.
        with self.env.cr.savepoint() as trial:
            bank = self.env['account.bank.statement.line'].with_context(
                {},allowed_company_ids=[self.company_id.id],tracking_disable=True).create({
                    'journal_id':self.journal_id.id,'date':fields.Date.context_today(self),
                    'amount':amount,'payment_ref':'SIMULASI DEV '+self.proof})
            wizard = self.env['ya.opening.match'].with_context({}).create({
                'cash_id':self.id,'bank_id':bank.id})
            wizard.action_confirm()
            if not bank.is_reconciled or not currency.is_zero(self.line_id.amount_residual):
                raise UserError('Sisa akun perantara belum nol.')
            self.action_unmatch()
            if bank.is_reconciled or currency.compare_amounts(self.line_id.amount_residual,amount):
                raise UserError('Saldo belum pulih.')
            trial.rollback()
        if self.checked_by or currency.compare_amounts(self.line_id.amount_residual,amount):
            raise UserError('Periksa pemulihan saldo awal.')
        return {'type':'ir.actions.client','tag':'display_notification','params':{
            'title':'Uji pencocokan berhasil','type':'success','sticky':True,
            'message':f'Mutasi Rp {amount:,.2f} cocok, sisa sempat nol. Uji dibatalkan dan mutasi contoh tidak disimpan.'}}

    def action_unmatch(self):
        self._lock_cash()
        if not self.checked_by:
            raise UserError('Belum ada pencocokan.')
        with self.env.cr.savepoint():
            if self.pending:
                b = self.bank_id
                suspense,other = self._bank_lines(b)
                links = self.line_id.matched_debit_ids | self.line_id.matched_credit_ids
                if (suspense or len(other)!=1 or len(links)!=1 or not self.line_id.reconciled
                        or not other.reconciled or posted_hash(b.move_id)!=self.bank_hash
                        or other not in (links.debit_move_id | links.credit_move_id)):
                    raise UserError('Rekonsiliasi sudah berubah. Periksa mutasi secara manual.')
                links.unlink()
                other.write({'account_id':self.journal_id.suspense_account_id.id})
                if b.is_reconciled or self.line_id.reconciled or self.currency_id.compare_amounts(self.line_id.amount_residual,self.amount):
                    raise UserError('Pembatalan rekonsiliasi gagal.')
            self.sudo().write(dict(audit=self._audit_text('Batal',self.evidence),checked_by=False,checked_on=False,bank_id=False,bank_hash=False,evidence=False))
        return {'type':'ir.actions.client','tag':'reload'}


class Match(models.TransientModel):
    _name = 'ya.opening.match'
    _description = 'Pemeriksaan kas dan bank'

    cash_id = fields.Many2one('ya.opening.cash',required=True,string='Bukti Excel')
    pending = fields.Boolean(related='cash_id.pending')
    journal_id = fields.Many2one(related='cash_id.journal_id')
    currency_id = fields.Many2one(related='cash_id.currency_id')
    adjustment = fields.Monetary(related='cash_id.adjustment',string='Koreksi Excel')
    observed = fields.Monetary(string='Nilai fisik atau rekening koran')
    difference = fields.Monetary(compute='_diff',string='Selisih')
    evidence = fields.Char(string='Referensi bukti pemeriksaan')
    bank_id = fields.Many2one('account.bank.statement.line',string='Mutasi bank')

    @api.depends('observed','cash_id')
    def _diff(self):
        for w in self:
            w.difference = w.observed+w.adjustment-w.cash_id.amount

    def action_confirm(self):
        guard(self)
        row = self.cash_id
        row._lock_cash()
        if row.checked_by:
            raise UserError('Baris ini sudah cocok.')
        evidence = (self.evidence or '').strip()
        try:
            with self.env.cr.savepoint():
                if row.pending:
                    b = self.bank_id
                    suspense,other = row._bank_lines(b)
                    if (b.is_reconciled or len(suspense)!=1 or other or suspense.matched_debit_ids
                            or suspense.matched_credit_ids or row.line_id.matched_debit_ids or row.line_id.matched_credit_ids
                            or row.currency_id.compare_amounts(suspense.balance,-row.amount)
                            or row.currency_id.compare_amounts(row.line_id.amount_residual,row.amount)):
                        raise UserError('Pilih mutasi utuh yang belum direkonsiliasi.')
                    suspense.write({'account_id':row.account_id.id})
                    (row.line_id | suspense).reconcile()
                    if not row.line_id.reconciled or not b.is_reconciled:
                        raise UserError('Mutasi belum cocok.')
                    vals = dict(bank_id=b.id,bank_hash=posted_hash(b.move_id),evidence=b.payment_ref)
                else:
                    if not evidence or not row.currency_id.is_zero(self.difference) or not row._balanced():
                        raise UserError('Periksa bukti, selisih fisik dan saldo buku per akun pada cut-off.')
                    vals = dict(evidence=evidence)
                row.sudo().write(dict(vals,audit=row._audit_text('Cocok',vals['evidence']),checked_by=self.env.uid,checked_on=fields.Datetime.now()))
        except UniqueViolation as exc:
            raise UserError('Mutasi sudah dicocokkan.') from exc
        return dict(type='ir.actions.act_window',res_model=row._name,res_id=row.id,
                    name='Kas dan Bank Awal',views=[(False,'form')],target='current')
