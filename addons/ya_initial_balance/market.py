"""Import net funds already settled at cut-off, then use Ready Stock payouts."""
import base64
from datetime import timedelta
from io import BytesIO

from openpyxl import load_workbook
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.addons.ya_ready_stock.marketplace import Operation

from .models import guard
from .posting import posted_hash, signature
from .reader import TEMPLATE


class MarketDemo(models.TransientModel):
    _inherit = 'ya.opening.wizard'

    def _lookup(self,kind,*args):
        if kind!='wallet':
            return super()._lookup(kind,*args)
        channel,name,reference,amount = args
        company = self.env.company
        account = self.env['account.account'].search([
            ('code','=','1120090'),('company_ids','in',company.ids)])
        if (len(account)!=1 or not account.reconcile or account.account_type!='asset_current'
                or company.currency_id.round(float(amount))!=float(amount)):
            raise ValueError('Periksa akun rekonsiliasi 1120090 dan pembulatan IDR.')

    def action_market_demo(self):
        guard(self)
        wb = load_workbook(TEMPLATE)
        out = BytesIO()
        try:
            today = fields.Date.context_today(self)
            cutoff = today-timedelta(days=1)
            for i,v in enumerate([self.env.company.name,cutoff,today,'Demo Marketplace Uji'],5):
                wb['Mulai'].cell(i,3).value=v
            wb['Mulai']['C5'].data_type='s'
            def fill(sheet,i,values):
                for j,v in enumerate(values,1):
                    wb[sheet].cell(i,j).value=v
            fill('Neraca',2,['1120090','1120090','Dompet','Marketplace',500000,0])
            fill('Neraca',3,['31510010','31510010','Contoh lawan','Lainnya',0,500000])
            for i,(platform,amount) in enumerate([('Shopee',300000),('Tokopedia',200000)],2):
                fill('Marketplace',i,[platform,'Dahlia Demo','DEMO-'+platform,'Di dompet',
                                      cutoff,'1120090',amount,'Laporan uji '+platform])
            wb.save(out)
        finally:
            wb.close()
        demo = self.create(dict(filename='demo-marketplace.xlsx',upload=base64.b64encode(out.getvalue())))
        return demo.action_preview()


class MarketRun(models.Model):
    _inherit = 'ya.opening.run'

    market_ids = fields.One2many('ya.opening.market','run_id')

    def action_market(self):
        guard(self)
        act = self.env['ir.actions.actions']._for_xml_id('ya_initial_balance.market_action')
        act['domain'] = [('run_id','=',self.id)]
        return act

    def _link_wallets(self,move,rows):
        Wallet = self.env['ya.rs.wallet'].with_context({},allowed_company_ids=self.company_id.ids)
        vals = []
        for account,label,amount,doc in rows:
            _,channel,name,reference,date,proof = doc
            wallet = Wallet.search([('company_id','=',self.company_id.id),
                                    ('channel','=',channel),('name','=',name)])
            if not wallet:
                wallet = Wallet.create(dict(channel=channel,name=name,company_id=self.company_id.id))
            wallet._opening_lock()
            if (wallet._opening_rows() or wallet.operation_ids.filtered(
                    lambda o:o.state not in ('draft','reversed') or o.reference==reference)):
                raise UserError('Periksa saldo atau transaksi yang sudah ada pada '+wallet.display_name)
            line = move.line_ids.filtered(lambda l:l.account_id==account and l.name==label)
            if len(line)!=1 or line.balance!=float(amount) or line.amount_residual!=line.balance:
                raise UserError('Jurnal dompet tidak sesuai '+label)
            vals.append(dict(wallet_id=wallet.id,run_id=self.id,line_id=line.id,
                             reference=reference,issued=date,proof=proof))
        if vals:
            self.env['ya.opening.market'].with_context({}).sudo().create(vals)

    def _check_wallet_rollback(self):
        for wallet in self.market_ids.wallet_id:
            wallet._opening_lock()
            if wallet.operation_ids.filtered(lambda o:o.kind=='pay' and o.state in ('pending','matched')):
                raise UserError('Balik pencairan aktif dahulu pada '+wallet.display_name)
            wallet._verify_opening()


class MarketRow(models.Model):
    _name = 'ya.opening.market'
    _description = 'Saldo awal marketplace'
    _rec_name = 'reference'

    run_id = fields.Many2one('ya.opening.run',required=True,ondelete='restrict',string='Pembukaan')
    company_id = fields.Many2one(related='run_id.company_id',store=True)
    wallet_id = fields.Many2one('ya.rs.wallet',required=True,ondelete='restrict',string='Dompet')
    currency_id = fields.Many2one(related='company_id.currency_id')
    line_id = fields.Many2one('account.move.line',required=True,ondelete='restrict',string='Baris jurnal')
    reference = fields.Char(required=True,string='Order / batch')
    issued = fields.Date(required=True,string='Tanggal laporan')
    proof = fields.Char(required=True,string='Bukti laporan')
    amount = fields.Monetary(related='line_id.balance',string='Saldo awal')
    balance = fields.Monetary(related='wallet_id.balance',string='Tersedia di dompet')
    pending = fields.Monetary(related='wallet_id.pending',string='Dalam perjalanan')
    status = fields.Selection(related='run_id.status')
    _line = models.Constraint('UNIQUE(line_id)','Jurnal dompet sudah digunakan.')
    _ref = models.Constraint('UNIQUE(run_id,wallet_id,reference)','Batch ganda.')

    def action_pay(self):
        guard(self)
        if self.company_id!=self.env.company or self.status!='posted' or self.balance<=0:
            raise UserError('Periksa perusahaan, status dan saldo.')
        return dict(type='ir.actions.act_window',name='Pencairan Marketplace',res_model='ya.rs.operation',
                    views=[(self.env.ref('ya_ready_stock.operation_form').id,'form')],
                    context=dict(default_kind='pay',default_wallet_id=self.wallet_id.id,
                                 default_amount=self.balance))

    def action_history(self):
        guard(self)
        act = self.env['ir.actions.actions']._for_xml_id('ya_ready_stock.rs_pay')
        act['domain'] = [('wallet_id','=',self.wallet_id.id),('kind','=','pay')]
        act['context'] = dict(default_kind='pay',default_wallet_id=self.wallet_id.id)
        return act


class OpeningWallet(models.Model):
    _inherit = 'ya.rs.wallet'

    opening_ids = fields.One2many('ya.opening.market','wallet_id')

    def _opening_lock(self):
        self.ensure_one()
        self.env.cr.execute('UPDATE ya_rs_wallet SET revision=revision+1 WHERE id=%s',[self.id])
        self.invalidate_recordset()

    def _opening_rows(self):
        return self.opening_ids.filtered(lambda r:r.run_id.posted_company_id)

    def _verify_opening(self):
        rows = self._opening_rows()
        for run in rows.run_id:
            if (run.move_id.state!='posted' or run.move_id.reversal_move_ids
                    or run.journal_hash!=posted_hash(run.move_id)):
                raise UserError('Periksa jurnal pembukaan dompet.')
        for op in self.operation_ids.filtered('opening_reverse_id'):
            rev = op.opening_reverse_id
            if (rev.state!='posted' or rev.reversal_move_ids or op.move_id.state!='posted'
                    or signature(op.move_id)!=signature(rev,-1)):
                raise UserError('Periksa jurnal pembalik pencairan.')
        return rows

    @api.depends('opening_ids.run_id.posted_company_id','opening_ids.amount',
                 'operation_ids.state','operation_ids.kind','operation_ids.amount')
    def _balances(self):
        super()._balances()
        for w in self:
            w.balance += sum(w._opening_rows().mapped('amount')) + sum(
                w.operation_ids.filtered(lambda o:o.state=='reversed').mapped('amount'))


class MarketOperation(models.Model):
    _inherit = 'ya.rs.operation'

    state = fields.Selection(selection_add=[('reversed','Dibalik')],ondelete={'reversed':'set default'})
    opening_run_id = fields.Many2one('ya.opening.run',copy=False,readonly=True,ondelete='restrict')
    opening_reverse_id = fields.Many2one('account.move',copy=False,readonly=True,ondelete='restrict',string='Jurnal pembalik')
    opening_hash = fields.Char(copy=False,readonly=True)
    opening_bank_hash = fields.Char(copy=False,readonly=True)
    opening_bank_ref = fields.Char(copy=False,readonly=True,string='Bukti bank sebelumnya')

    @api.model_create_multi
    def create(self,vals_list):
        for vals in vals_list:
            for key in ('opening_run_id','opening_reverse_id','opening_hash','opening_bank_hash','opening_bank_ref'):
                vals[key]=False
        return super().create(vals_list)

    def write(self,vals):
        if any(k.startswith('opening_') for k in vals):
            raise UserError('Riwayat pencairan terkunci.')
        return super().write(vals)

    def _match_wallet(self):
        super()._match_wallet()
        rows = self.wallet_id._verify_opening()
        if not rows:
            return
        # Only the imported debits belonging to this shop, never all lines of MISC.
        debits = rows.line_id.filtered(lambda l:l.amount_residual>0)
        credits = self.wallet_id.operation_ids.move_id.line_ids.filtered(
            lambda l:l.account_id==rows.line_id.account_id and l.amount_residual<0)
        if debits and credits:
            (debits | credits).reconcile()

    def action_post(self):
        self.ensure_one()
        rows = self.wallet_id._verify_opening()
        if rows:
            guard(self)
            imported = set(rows.mapped('reference'))
            orders = self.invoice_ids.invoice_line_ids.sale_line_ids.order_id
            if any((o.rs_reference or '').strip().upper() in imported for o in orders):
                raise UserError('Nomor order sudah masuk saldo awal dompet. Periksa laporan sebelum settlement.')
            if self.date<=rows.run_id.cutoff or self.reference in imported:
                raise UserError('Gunakan tanggal sesudah cut-off dan referensi baru. Saldo awal sudah neto.')
        with self.env.cr.savepoint():
            result = super().action_post()
            if rows and self.kind=='pay':
                # The base operation locks all posted fields. Only append internal audit data here.
                super(Operation,self).write(dict(opening_run_id=rows.run_id.id,opening_hash=posted_hash(self.move_id)))
            return result

    def action_match(self):
        result = super().action_match()
        if self.opening_run_id:
            super(Operation,self).write(dict(opening_bank_hash=posted_hash(self.bank_id.move_id)))
        return result

    def action_reverse_payout(self):
        guard(self)
        self._lock()
        self.invalidate_recordset()
        wallet = self.wallet_id
        wallet._opening_lock()
        rows = wallet._verify_opening()
        move = self.move_id
        if (not self.opening_run_id or rows.run_id!=self.opening_run_id or self.company_id!=self.env.company
                or self.kind!='pay' or self.state not in ('pending','matched') or self.opening_reverse_id
                or move.state!='posted' or move.reversal_move_ids or self.opening_hash!=posted_hash(move)
                or move.date<=self.company_id._get_user_fiscal_lock_date(move.journal_id)):
            raise UserError('Periksa periode terbuka dan status jurnal pencairan saldo awal.')
        debit = move.line_ids.filtered(lambda l:l.account_id.code=='11120004')
        credit = move.line_ids.filtered(lambda l:l.account_id.code=='1120090')
        if len(debit)!=1 or len(credit)!=1 or debit.balance!=self.amount or credit.balance!=-self.amount:
            raise UserError('Jurnal pencairan berubah.')
        with self.env.cr.savepoint():
            bank = self.bank_id
            evidence = False
            if self.state=='matched':
                self.env.cr.execute('SELECT id FROM account_bank_statement_line WHERE id=%s FOR UPDATE',[bank.id])
                liquidity,suspense,other = bank._seek_for_lines()
                links = debit.matched_credit_ids
                if (not bank.is_reconciled or bank.journal_id!=self.journal_id
                        or bank.date<=self.company_id._get_user_fiscal_lock_date(bank.journal_id)
                        or self.opening_bank_hash!=posted_hash(bank.move_id) or len(liquidity)!=1
                        or suspense or len(other)!=1 or len(links)!=1 or links.credit_move_id!=other
                        or links.amount!=self.amount or not bank.journal_id.suspense_account_id):
                    raise UserError('Rekonsiliasi bank berubah. Periksa secara manual.')
                evidence = f'{bank.move_id.name} / {bank.payment_ref}'
                links.unlink()
                other.write({'account_id':bank.journal_id.suspense_account_id.id})
                if bank.is_reconciled:
                    raise UserError('Mutasi belum kembali ke status terbuka.')
            if debit.amount_residual!=self.amount:
                raise UserError('Periksa akun dana dalam perjalanan.')
            links = credit.matched_debit_ids
            sources = rows.line_id | wallet.operation_ids.filtered(
                lambda o:o.kind=='settle' and o.state=='posted').move_id.line_ids
            if links.debit_move_id-sources or sum(links.mapped('amount'))!=self.amount:
                raise UserError('Pencocokan dompet berubah.')
            links.unlink()
            rev = move._reverse_moves([dict(date=move.date,ref='ROLLBACK '+move.ref)],cancel=True)
            if (rev.state!='posted' or rev.date!=move.date or signature(rev,-1)!=signature(move)
                    or not credit.reconciled or not debit.reconciled):
                raise UserError('Jurnal pembalik pencairan tidak sesuai.')
            super(Operation,self).write(dict(state='reversed',opening_reverse_id=rev.id,
                                             bank_id=False,opening_bank_ref=evidence))
        return {'type':'ir.actions.client','tag':'reload'}
