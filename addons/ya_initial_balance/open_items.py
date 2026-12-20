"""Open items refer to individual lines of the one opening entry."""
import base64
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook
from psycopg2.errors import UniqueViolation

from odoo import api, fields, models
from odoo.exceptions import UserError

from .models import guard
from .posting import posted_hash
from .reader import TEMPLATE


class Demo(models.TransientModel):
    _inherit = 'ya.opening.wizard'

    def action_debt_demo(self):
        guard(self)
        wb = load_workbook(TEMPLATE)
        out = BytesIO()
        try:
            now = datetime.combine(fields.Date.context_today(self),datetime.min.time())
            partner = self.env.user.partner_id
            for i, value in enumerate((self.env.company.name,now-timedelta(minutes=1),now,'Demo DEV'),5):
                wb['Mulai'].cell(i,3).value = value
            for i, (code,group,dr,cr) in enumerate([
                    ('1120010','Piutang',450000,0),('2110010','Utang',0,350000),
                    ('31100020','Lainnya',0,100000)],2):
                for k,x in enumerate([code,code,group,group,dr,cr],1):
                    wb['Neraca'].cell(i,k).value = x
            for sheet,prefix,code,amounts in [('Piutang','AR','1120010',[300000,150000]),
                                               ('Utang','AP','2110010',[250000,100000])]:
                for i,amount in enumerate(amounts,2):
                    line = ['ID:'+str(partner.id),partner.name,f'DEV-{prefix}-{i-1}','Faktur',
                            now-timedelta(days=15),now+timedelta(days=i),code,amount]
                    for k,x in enumerate(line,1):
                        wb[sheet].cell(i,k).value = x
            wb.save(out)
        finally:
            wb.close()
        demo = self.create({'filename':'demo-piutang-utang.xlsx','upload':base64.b64encode(out.getvalue())})
        return demo.action_preview()


class Opening(models.Model):
    _inherit = 'ya.opening.run'

    item_ids = fields.One2many('ya.opening.item','run_id')
    has_documents = fields.Boolean(compute='_has_documents')

    @api.depends('item_ids')
    def _has_documents(self):
        for run in self:
            run.has_documents = bool(run.item_ids)

    def _check_reference(self, pid, side, number):
        types = ['out_invoice','out_refund'] if side=='Piutang' else ['in_invoice','in_refund']
        partner = self.env['res.partner'].browse(pid).commercial_partner_id
        if self.env['account.move'].search_count([
                ('company_id','=',self.company_id.id),('commercial_partner_id','=',partner.id),
                ('move_type','in',types),('state','!=','cancel'),
                '|',('name','=ilike',number),('ref','=ilike',number)]):
            raise UserError(f'{side} {number} sudah tercatat sebagai faktur Odoo.')

    def _link_documents(self, move, documents):
        vals = []
        seen = set()
        for account,pid,label,due,amount,doc in documents:
            side,number,kind,issued = doc
            key = (side,self.env['res.partner'].browse(pid).commercial_partner_id.id,number.casefold())
            if key in seen:
                raise UserError('Nomor faktur ganda untuk partner ini: '+number)
            seen.add(key)
            line = move.line_ids.filtered(lambda l:l.partner_id.id==pid and l.account_id.id==account
                                          and l.name==label and l.date_maturity==due)
            if len(line)!=1 or Decimal(str(line.amount_residual))!=amount:
                raise UserError('Baris jurnal faktur tidak cocok: '+number)
            vals.append(dict(run_id=self.id,line_id=line.id,number=number,side=side,
                             kind=kind,issued=issued))
        if vals:
            self.env['ya.opening.item'].with_context({}).sudo().create(vals)

    def action_documents(self):
        guard(self)
        action = self.env['ir.actions.actions']._for_xml_id('ya_initial_balance.items')
        action['domain'] = [('run_id','=',self.id)]
        return action


class Item(models.Model):
    _name = 'ya.opening.item'
    _description = 'Saldo awal per faktur'
    _rec_name = 'number'
    _order = 'due, id'

    run_id = fields.Many2one('ya.opening.run',required=True,ondelete='restrict')
    company_id = fields.Many2one(related='run_id.company_id',store=True)
    line_id = fields.Many2one('account.move.line',required=True,ondelete='restrict')
    move_id = fields.Many2one(related='line_id.move_id',string='Jurnal pembukaan')
    account_id = fields.Many2one(related='line_id.account_id',string='Akun')
    partner_id = fields.Many2one(related='line_id.partner_id',string='Partner',store=True)
    number = fields.Char(required=True,string='No. faktur lama')
    side = fields.Selection([('Piutang','Piutang'),('Utang','Utang')],required=True,string='Kelompok')
    kind = fields.Char(required=True,string='Jenis')
    issued = fields.Date(required=True,string='Tanggal faktur')
    due = fields.Date(related='line_id.date_maturity',store=True,string='Jatuh tempo')
    original = fields.Float(compute='_amounts',store=True,digits=(20,2),string='Saldo awal Rp')
    remaining = fields.Float(compute='_amounts',store=True,digits=(20,2),string='Sisa Rp')
    status = fields.Selection([('open','Terbuka'),('partial','Sebagian'),('done','Lunas'),
                               ('reversed','Dibalik'),('review','Periksa jurnal')],
                              compute='_amounts',store=True,string='Status')
    receipts = fields.One2many('ya.opening.receipt','item_id')
    _one_line = models.Constraint('UNIQUE(line_id)','Baris jurnal sudah terkait faktur.')

    @api.depends('line_id.balance','line_id.amount_residual','line_id.parent_state','run_id.reversal_id')
    def _amounts(self):
        for item in self:
            sign = 1 if item.side=='Piutang' else -1
            item.original = sign*item.line_id.balance
            item.remaining = sign*item.line_id.amount_residual
            item.status = ('reversed' if item.run_id.reversal_id else
                           'review' if item.line_id.parent_state!='posted' else
                           'done' if not item.remaining else
                           'partial' if item.remaining!=item.original else 'open')

    def _available(self):
        guard(self)
        run = self.run_id
        if (self.company_id != self.env.company or run.posted_company_id!=self.env.company
                or self.move_id!=run.move_id or self.move_id.state!='posted'
                or self.move_id.reversal_move_ids or posted_hash(self.move_id)!=run.journal_hash
                or self.status not in ('open','partial') or not self.line_id.amount_residual):
            raise UserError('Faktur sudah lunas, dibalik atau jurnal berubah.')

    def action_pay(self):
        self._available()
        return dict(type='ir.actions.act_window',name='Pembayaran per faktur',target='new',
                    res_model='ya.opening.pay',views=[(False,'form')],
                    context={'default_item_id':self.id,'default_amount':abs(self.remaining)})


class Receipt(models.Model):
    _name = 'ya.opening.receipt'
    _description = 'Bukti pembayaran saldo awal'

    item_id = fields.Many2one('ya.opening.item',required=True,ondelete='restrict')
    company_id = fields.Many2one(related='item_id.company_id',store=True)
    payment_id = fields.Many2one('account.payment',required=True,ondelete='restrict',string='Pembayaran')
    move_id = fields.Many2one(related='payment_id.move_id',string='Jurnal')
    reference = fields.Char(required=True,string='No. bukti')
    date = fields.Date(related='payment_id.date')
    currency_id = fields.Many2one(related='payment_id.currency_id')
    amount = fields.Monetary(related='payment_id.amount',string='Nilai Rp')
    payment_state = fields.Selection(related='payment_id.state',string='Status pembayaran')
    payment_hash = fields.Char(required=True)
    cancelled_by = fields.Many2one('res.users',string='Dibatalkan oleh')
    cancelled_on = fields.Datetime()
    _one_reference = models.Constraint('UNIQUE(item_id,reference)','Bukti sudah dipakai pada faktur ini.')


    def action_cancel_receipt(self):
        guard(self)
        item = self.item_id
        run = item.run_id
        run._lock_run()
        pay = self.payment_id
        move = pay.move_id
        if (not move or self.cancelled_on or run.reversal_id or run.posted_company_id!=self.env.company
                or move.company_id!=self.env.company or run.move_id.state!='posted'
                or posted_hash(run.move_id)!=run.journal_hash or run.move_id.reversal_move_ids):
            raise UserError('Periksa status pembayaran dan jurnal pembukaan.')
        with self.env.cr.savepoint():
            self.env.cr.execute('SELECT id FROM account_move WHERE id=%s FOR UPDATE',[move.id])
            self.env.cr.execute('SELECT id FROM account_move_line WHERE move_id=ANY(%s) ORDER BY id FOR UPDATE',
                                [[move.id,run.move_id.id]])
            move.invalidate_recordset()
            pay.invalidate_recordset()
            (move.line_ids | item.line_id).invalidate_recordset()
            if (pay.state!='in_process' or pay.is_matched or move.state!='posted'
                    or move.reversal_move_ids or self.payment_hash!=posted_hash(move)
                    or move.date<=self.env.company._get_user_fiscal_lock_date(move.journal_id)):
                raise UserError('Pembayaran berubah, terkunci atau sudah dicocokkan dengan bank.')
            links = move.line_ids.matched_debit_ids | move.line_ids.matched_credit_ids
            if (len(links)!=1 or item.line_id not in (links.debit_move_id | links.credit_move_id)
                    or move.line_ids.statement_line_id or pay.reconciled_statement_line_ids
                    or self.env.company.currency_id.compare_amounts(links.amount,pay.amount)):
                raise UserError('Rekonsiliasi sudah berubah. Periksa pembayaran di Accounting.')
            target = abs(item.line_id.amount_residual)+pay.amount
            pay.action_cancel()
            if (move.state!='cancel' or pay.state!='canceled'
                    or self.env.company.currency_id.compare_amounts(abs(item.line_id.amount_residual),target)):
                raise UserError('Sisa faktur tidak pulih. Pembatalan ditolak.')
            self.sudo().write({'cancelled_by':self.env.uid,'cancelled_on':fields.Datetime.now()})
        return {'type':'ir.actions.client','tag':'reload'}


class Pay(models.TransientModel):
    _name = 'ya.opening.pay'
    _description = 'Pelunasan saldo awal'

    item_id = fields.Many2one('ya.opening.item',required=True)
    partner_id = fields.Many2one(related='item_id.partner_id')
    remaining = fields.Float(related='item_id.remaining',string='Sisa Rp')
    direction = fields.Char(compute='_direction',string='Arah')
    journal_id = fields.Many2one('account.journal',required=True,string='Jurnal kas atau bank')
    date = fields.Date(default=fields.Date.context_today,required=True,string='Tanggal bayar')
    amount = fields.Float(required=True,digits=(20,2),string='Jumlah bayar Rp')
    reference = fields.Char(required=True,string='No. bukti')

    @api.depends('item_id.line_id.amount_residual')
    def _direction(self):
        for w in self:
            w.direction = 'Terima uang' if w.item_id.line_id.amount_residual>0 else 'Bayar keluar'

    def action_apply(self):
        guard(self)
        item = self.item_id
        run = item.run_id
        run._lock_run()
        line = item.line_id
        self.env.cr.execute('SELECT id FROM account_move_line WHERE id=%s FOR UPDATE',[line.id])
        line.invalidate_recordset()
        item.invalidate_recordset()
        item._available()
        j = self.journal_id
        company = self.env.company
        cur = company.currency_id
        ref = (self.reference or '').strip().upper()
        if not ref or self.date < run.cutoff or self.date > fields.Date.context_today(self):
            raise UserError('Isi nomor bukti dan tanggal antara cut-off dan hari ini.')
        if j.type not in ('cash','bank') or j.company_id!=company or (j.currency_id and j.currency_id!=cur):
            raise UserError('Pilih jurnal kas atau bank IDR perusahaan aktif.')
        before = line.amount_residual
        if self.amount<=0 or cur.compare_amounts(self.amount,abs(before))>0:
            raise UserError('Pembayaran harus positif dan tidak melebihi sisa faktur.')
        direction = 'inbound' if before>0 else 'outbound'
        methods = j.inbound_payment_method_line_ids if before>0 else j.outbound_payment_method_line_ids
        method = methods.filtered(lambda m:m.code=='manual')[:1]
        if not method:
            raise UserError('Jurnal tidak memiliki metode manual.')
        if ref in item.receipts.mapped('reference'):
            raise UserError('Nomor bukti sudah dipakai di faktur ini.')
        try:
            with self.env.cr.savepoint():
                payment = self.env['account.payment'].with_context({},allowed_company_ids=[company.id]).create({
                    'partner_id':line.partner_id.id,'partner_type':'customer' if item.side=='Piutang' else 'supplier',
                    'journal_id':j.id,'payment_method_line_id':method.id,'payment_type':direction,
                    'date':self.date,'currency_id':cur.id,'amount':self.amount,
                    'destination_account_id':line.account_id.id,'memo':f'{item.number} / {ref}'})
                payment.action_post()
                move = payment.move_id
                other = move.line_ids.filtered(lambda l:l.account_id==line.account_id and l.partner_id==line.partner_id)
                paid = self.amount if before>0 else -self.amount
                if (move.state!='posted' or move.date!=self.date or len(other)!=1
                        or cur.compare_amounts(other.balance,-paid)):
                    raise UserError('Jurnal pembayaran tidak sesuai. Periksa akun perantara kas atau bank.')
                (line | other).reconcile()
                if not other.reconciled or cur.compare_amounts(line.amount_residual,before-paid):
                    raise UserError('Rekonsiliasi gagal. Pembayaran dibatalkan.')
                self.env['ya.opening.receipt'].with_context({}).sudo().create({
                    'item_id':item.id,'payment_id':payment.id,'reference':ref,'payment_hash':posted_hash(move)})
        except UniqueViolation as exc:
            raise UserError('Bukti pembayaran ganda.') from exc
        return dict(type='ir.actions.act_window',name='Saldo per faktur',res_model=item._name,
                    res_id=item.id,views=[(False,'form')],target='current')
