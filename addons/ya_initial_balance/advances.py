"""Consume imported partner advances without recreating historical receipts."""
import base64
from datetime import datetime, timedelta
from io import BytesIO

from openpyxl import load_workbook
from psycopg2.errors import UniqueViolation

from odoo import api, fields, models, Command
from odoo.exceptions import UserError

from .models import guard
from .posting import posted_hash, signature
from .reader import TEMPLATE


class AdvanceDemo(models.TransientModel):
    _inherit = 'ya.opening.wizard'

    def action_dp_demo(self):
        guard(self)
        wb = load_workbook(TEMPLATE)
        out = BytesIO()
        try:
            today = datetime.combine(fields.Date.context_today(self),datetime.min.time())
            who = self.env.user.partner_id
            def fill(sheet,i,values):
                for k,value in enumerate(values,1):
                    cell = wb[sheet].cell(i,k)
                    cell.value = value
                    if isinstance(value,str):
                        cell.data_type = 's'
            for i,x in enumerate((self.env.company.name,today-timedelta(minutes=1),today,'Contoh DP Uji'),5):
                wb['Mulai'].cell(i,3).value=x
                if isinstance(x,str):
                    wb['Mulai'].cell(i,3).data_type='s'
            for i,(group,code,dr,cr) in enumerate([
                    ('Piutang','1120010',300000,0),('Utang','2110010',0,250000),
                    ('DPJual','28110010',0,300000),('DPBeli','11800000',250000,0)],2):
                fill('Neraca',i,[code,code,group,group,dr,cr])
            partner=['ID:'+str(who.id),who.name]
            for group,code,amount in [('Piutang','1120010',300000),('Utang','2110010',250000)]:
                fill(group,2,partner+['DEMO-'+group,'Faktur',today-timedelta(days=5),
                                      today+timedelta(days=7),code,amount])
            for group,code,order,gross in [('DPJual','28110010','SO-DEMO',350000),
                                            ('DPBeli','11800000','PO-DEMO',300000)]:
                fill(group,2,partner+['DEMO-'+group,today-timedelta(days=10),order,code,gross,50000])
            wb.save(out)
        finally:
            wb.close()
        demo = self.create({'filename':'demo-dp.xlsx','upload':base64.b64encode(out.getvalue())})
        return demo.action_preview()


class AdvanceRun(models.Model):
    _inherit = 'ya.opening.run'

    dp_ids = fields.One2many('ya.opening.dp','run_id')
    has_advances = fields.Boolean(compute='_has_advances')

    @api.depends('dp_ids')
    def _has_advances(self):
        for run in self:
            run.has_advances = bool(run.dp_ids)

    def action_advances(self):
        guard(self)
        act = self.env['ir.actions.actions']._for_xml_id('ya_initial_balance.dp_action')
        act['domain'] = [('run_id','=',self.id)]
        return act

    def _link_advances(self,move,advances):
        vals, seen = [], set()
        for aid,pid,label,amount,doc in advances:
            group,number,issued,order,gross,previous = doc
            partner = self.env['res.partner'].browse(pid).commercial_partner_id
            key = (group,partner.id,number.casefold())
            if key in seen:
                raise UserError('Bukti DP ganda: '+number)
            seen.add(key)
            line = move.line_ids.filtered(lambda l:l.account_id.id==aid and l.partner_id.id==pid and l.name==label)
            if len(line)!=1 or self.company_id.currency_id.compare_amounts(line.balance,float(amount)):
                raise UserError('Jurnal DP tidak sesuai: '+number)
            if self.env['account.move.line'].search_count([
                    ('company_id','=',self.company_id.id),('account_id','=',aid),
                    ('partner_id.commercial_partner_id','=',partner.id),('parent_state','=','posted'),
                    ('move_id','!=',move.id),'|',('move_id.name','=',number),('move_id.ref','=',number)]):
                raise UserError('Periksa bukti DP yang sudah ada di jurnal: '+number)
            vals.append(dict(run_id=self.id,line_id=line.id,number=number,issued=issued,
                             side=group,order_ref=order,gross=gross,previous=previous))
        if vals:
            self.env['ya.opening.dp'].with_context({}).sudo().create(vals)

    def _check_advance_rollback(self):
        for use in self.dp_ids.allocation_ids:
            if (not use.reverse_id or use.reverse_id.state!='posted' or use.reverse_id.reversal_move_ids
                    or use.move_id.state!='posted' or signature(use.reverse_id,-1)!=signature(use.move_id)):
                raise UserError('Batalkan pemakaian DP sebelum rollback saldo awal.')


class Advance(models.Model):
    _name = 'ya.opening.dp'
    _description = 'DP saldo awal'
    _rec_name = 'number'
    _order = 'issued, id'

    run_id = fields.Many2one('ya.opening.run',required=True,ondelete='restrict',string='Simulasi')
    company_id = fields.Many2one(related='run_id.company_id',store=True)
    line_id = fields.Many2one('account.move.line',required=True,ondelete='restrict')
    account_id = fields.Many2one(related='line_id.account_id',string='Akun DP')
    partner_id = fields.Many2one(related='line_id.partner_id',store=True)
    move_id = fields.Many2one(related='line_id.move_id',string='Jurnal pembukaan')
    number = fields.Char(required=True,string='Bukti DP')
    side = fields.Selection([('DPJual','Customer'),('DPBeli','Supplier')],required=True,string='Jenis')
    issued = fields.Date(string='Tanggal DP')
    order_ref = fields.Char(string='SO atau PO')
    gross = fields.Float(digits=(20,2),string='DP awal Rp')
    previous = fields.Float(digits=(20,2),string='Terpakai sebelum migrasi Rp')
    opening = fields.Float(compute='_totals',digits=(20,2),string='Saldo pembukaan Rp')
    used = fields.Float(compute='_totals',digits=(20,2),string='Terpakai di Odoo Rp')
    remaining = fields.Float(compute='_totals',digits=(20,2),string='Sisa DP Rp')
    allocation_ids = fields.One2many('ya.opening.allocation','dp_id')
    state = fields.Selection([('open','Tersedia'),('partial','Sebagian'),('done','Habis'),
                              ('reversed','Dibalik')],compute='_totals',string='Status')
    _one = models.Constraint('UNIQUE(line_id)','Baris DP sudah ada.')

    @api.depends('line_id.balance','run_id.reversal_id','allocation_ids.reverse_id','allocation_ids.amount')
    def _totals(self):
        for dp in self:
            dp.opening = abs(dp.line_id.balance)
            dp.used = dp.company_id.currency_id.round(sum(dp.allocation_ids.filtered(
                lambda a:not a.reverse_id).mapped('amount')))
            dp.remaining = 0 if dp.run_id.reversal_id else dp.company_id.currency_id.round(dp.opening-dp.used)
            dp.state = ('reversed' if dp.run_id.reversal_id else 'done' if not dp.remaining
                        else 'partial' if dp.used else 'open')

    def _lock_dp(self):
        guard(self)
        run = self.run_id
        run._lock_run()
        self.env.cr.execute('SELECT id FROM ya_opening_dp WHERE id=%s FOR UPDATE',[self.id])
        self.invalidate_recordset()
        if (run.posted_company_id!=self.env.company or self.move_id!=run.move_id or run.reversal_id
                or self.move_id.state!='posted' or self.move_id.reversal_move_ids
                or posted_hash(self.move_id)!=run.journal_hash):
            raise UserError('Periksa jurnal pembukaan dan perusahaan aktif.')
        for use in self.allocation_ids:
            if (use.move_id.state!='posted' or posted_hash(use.move_id)!=use.digest
                    or (not use.reverse_id and use.move_id.reversal_move_ids)
                    or (use.reverse_id and (use.reverse_id.state!='posted' or use.reverse_id.reversal_move_ids
                        or signature(use.reverse_id,-1)!=signature(use.move_id)))):
                raise UserError('Jurnal penggunaan DP berubah di luar menu ini.')
        if self.account_id.reconcile and self.company_id.currency_id.compare_amounts(
                abs(self.line_id.amount_residual),self.remaining):
            raise UserError('Sisa akun DP tidak cocok. Periksa rekonsiliasi.')

    def action_use(self):
        guard(self)
        if self.remaining<=0:
            raise UserError('Tidak ada sisa DP.')
        return dict(type='ir.actions.act_window',name='Gunakan DP',target='new',views=[(False,'form')],
                    res_model='ya.opening.use',context={'default_dp_id':self.id})


class Allocation(models.Model):
    _name = 'ya.opening.allocation'
    _description = 'Pemakaian DP saldo awal'
    _rec_name = 'reference'

    dp_id = fields.Many2one('ya.opening.dp',required=True,ondelete='restrict')
    company_id = fields.Many2one(related='dp_id.company_id',store=True)
    reference = fields.Char(required=True,string='Bukti pemakaian')
    target_id = fields.Many2one('account.move.line',required=True,ondelete='restrict',string='Baris faktur')
    target_name = fields.Char(string='Faktur')
    amount = fields.Float(required=True,digits=(20,2),string='Nominal Rp')
    move_id = fields.Many2one('account.move',required=True,ondelete='restrict',string='Jurnal')
    digest = fields.Char(required=True)
    reverse_id = fields.Many2one('account.move',ondelete='restrict',string='Jurnal pembalik')
    operator_id = fields.Many2one('res.users',string='Petugas')
    cancelled_by = fields.Many2one('res.users',string='Dibatalkan oleh')
    _unique_ref = models.Constraint('UNIQUE(dp_id,reference)','Bukti pemakaian sudah digunakan.')

    def action_reverse(self):
        guard(self)
        dp = self.dp_id
        dp._lock_dp()
        move = self.move_id
        if self.reverse_id or move.reversal_move_ids or move.date<=self.company_id._get_user_fiscal_lock_date(move.journal_id):
            raise UserError('Pemakaian sudah dibalik atau terkunci.')
        with self.env.cr.savepoint():
            target = self.target_id
            _lock_lines(move.line_ids | target | dp.line_id)
            if target.parent_state!='posted' or target.move_id.reversal_move_ids:
                raise UserError('Faktur telah berubah.')
            for line in move.line_ids:
                expected = dp.line_id if line.account_id==dp.account_id else target
                links = line.matched_debit_ids | line.matched_credit_ids
                if (line.statement_line_id or (line.account_id.reconcile and (
                        len(links)!=1 or expected not in (links.debit_move_id | links.credit_move_id)
                        or self.company_id.currency_id.compare_amounts(links.amount,self.amount)))):
                    raise UserError('Rekonsiliasi pemakaian telah berubah.')
            restored = abs(target.amount_residual)+self.amount
            old = dp.remaining
            reverse = move._reverse_moves([{'date':move.date,'ref':'BATAL '+move.ref}],cancel=True)
            if (reverse.state!='posted' or reverse.date!=move.date or signature(reverse,-1)!=signature(move)
                    or self.company_id.currency_id.compare_amounts(abs(target.amount_residual),restored)):
                raise UserError('Pembalikan DP tidak sesuai.')
            self.sudo().write({'reverse_id':reverse.id,'cancelled_by':self.env.uid})
            if self.company_id.currency_id.compare_amounts(dp.remaining,old+self.amount):
                raise UserError('Sisa DP belum pulih.')
        return {'type':'ir.actions.client','tag':'reload'}


def _lock_lines(lines):
    lines.env.flush_all()
    lines.env.cr.execute('SELECT id FROM account_move_line WHERE id=ANY(%s) ORDER BY id FOR UPDATE',[lines.ids])
    lines.invalidate_recordset()


class Use(models.TransientModel):
    _name = 'ya.opening.use'
    _description = 'Gunakan DP saldo awal'

    dp_id = fields.Many2one('ya.opening.dp',required=True,string='Bukti DP')
    partner_id = fields.Many2one(related='dp_id.partner_id')
    remaining = fields.Float(related='dp_id.remaining',string='Sisa DP Rp')
    source = fields.Selection([('legacy','Faktur saldo awal'),('invoice','Invoice atau tagihan Odoo')],
                              default='legacy',required=True,string='Tujuan')
    allowed_ids = fields.Many2many('account.move.line',compute='_allowed')
    target_id = fields.Many2one('account.move.line',required=True,string='Faktur / termin')
    unpaid = fields.Float(compute='_unpaid',digits=(20,2),string='Sisa tagihan Rp')
    amount = fields.Float(digits=(20,2),required=True,string='Gunakan Rp')
    date = fields.Date(default=fields.Date.context_today,required=True,string='Tanggal')
    reference = fields.Char(required=True,string='No. bukti pemakaian')

    def _eligible(self):
        dp = self.dp_id
        sale = dp.side=='DPJual'
        if self.source=='legacy':
            return dp.run_id.item_ids.filtered(lambda it:it.partner_id==dp.partner_id and it.kind=='Faktur'
                and it.side==('Piutang' if sale else 'Utang') and it.status in ('open','partial')).line_id
        return self.env['account.move.line'].search([
            ('company_id','=',dp.company_id.id),('partner_id','=',dp.partner_id.id),
            ('parent_state','=','posted'),('move_id.move_type','=','out_invoice' if sale else 'in_invoice'),
            ('account_id.account_type','=','asset_receivable' if sale else 'liability_payable'),
            ('reconciled','=',False),('currency_id','=',dp.company_id.currency_id.id),
            ('amount_residual','>' if sale else '<',0)]).filtered(
                lambda l:not l.move_id.invoice_line_ids.filtered('is_downpayment')
                and dp.account_id not in l.move_id.line_ids.account_id and not l.move_id.reversal_move_ids)

    @api.depends('source','dp_id')
    def _allowed(self):
        for w in self:
            w.allowed_ids = w._eligible() if w.dp_id else False

    @api.depends('target_id','target_id.amount_residual')
    def _unpaid(self):
        for w in self:
            w.unpaid = abs(w.target_id.amount_residual)

    @api.onchange('source')
    def _reset(self):
        self.target_id = False
        self.amount = 0

    @api.onchange('target_id')
    def _default_amount(self):
        self.amount = min(self.remaining,self.unpaid)

    def action_apply(self):
        guard(self)
        dp, target = self.dp_id,self.target_id
        dp._lock_dp()
        _lock_lines(target | dp.line_id)
        sale = dp.side=='DPJual'
        sign = 1 if sale else -1
        cur = self.env.company.currency_id
        if (target not in self._eligible() or target.amount_residual*sign<=0
                or target.move_id.payment_state=='blocked' or not target.account_id.reconcile):
            raise UserError('Pilih faktur terbuka dengan partner dan jenis yang sesuai.')
        if (not self.date or self.date<max(dp.run_id.cutoff,target.date)
                or self.date>fields.Date.context_today(self)
                or self.date<=self.env.company._get_user_fiscal_lock_date(dp.move_id.journal_id)):
            raise UserError('Periksa tanggal, cut-off dan periode terkunci.')
        ref=(self.reference or '').strip().upper()
        if not ref or ref in dp.allocation_ids.mapped('reference'):
            raise UserError('Gunakan bukti unik untuk setiap pemakaian DP.')
        before = abs(target.amount_residual)
        old = dp.remaining
        if self.amount<=0 or cur.compare_amounts(self.amount,min(old,before))>0:
            raise UserError('Nilai harus positif dan tidak melebihi sisa DP atau tagihan.')
        amount=sign*self.amount
        label=f'DP {dp.number} / {ref}'
        def line(account,value):
            return Command.create(dict(account_id=account.id,partner_id=dp.partner_id.id,
                name=label,balance=value,tax_ids=[Command.clear()],date_maturity=self.date if account==target.account_id else False))
        try:
            with self.env.cr.savepoint():
                move=self.env['account.move'].with_context({},allowed_company_ids=[self.env.company.id]).create({
                    'date':self.date,'journal_id':dp.move_id.journal_id.id,'move_type':'entry',
                    'ref':f'YA-DP/{dp.id}/{ref}','line_ids':[line(dp.account_id,amount),line(target.account_id,-amount)]})
                move.action_post()
                offset=move.line_ids.filtered(lambda l:l.account_id==target.account_id)
                advance=move.line_ids-offset
                if (move.state!='posted' or move.date!=self.date or len(offset)!=1 or len(advance)!=1
                        or advance.account_id!=dp.account_id or cur.compare_amounts(advance.balance,amount)
                        or any(l.partner_id!=dp.partner_id for l in move.line_ids)):
                    raise UserError('Jurnal pemakaian tidak sesuai.')
                (target | offset).reconcile()
                if dp.account_id.reconcile:
                    (dp.line_id | advance).reconcile()
                if not offset.reconciled or cur.compare_amounts(abs(target.amount_residual),before-self.amount):
                    raise UserError('Sisa faktur tidak sesuai.')
                self.env['ya.opening.allocation'].with_context({}).sudo().create({
                    'dp_id':dp.id,'target_id':target.id,'amount':self.amount,'move_id':move.id,
                    'target_name':target.name if self.source=='legacy' else target.move_id.name,
                    'digest':posted_hash(move),'operator_id':self.env.uid,'reference':ref})
                if cur.compare_amounts(dp.remaining,old-self.amount):
                    raise UserError('Sisa DP tidak sesuai.')
        except UniqueViolation as exc:
            raise UserError('Bukti pemakaian ganda.') from exc
        return dict(type='ir.actions.act_window',res_model=dp._name,res_id=dp.id,
                    name='Saldo DP',views=[(False,'form')],target='current')
