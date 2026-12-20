from odoo import api, fields, models, Command
from odoo.exceptions import UserError


class Order(models.Model):
    _inherit = 'sale.order'

    def _action_cancel(self):
        for order in self.filtered('rs_ready'):
            if order.picking_ids.filtered(lambda p: p.state == 'done'):
                raise UserError('Barang sudah dikirim. Gunakan Retur RSD.')
            for inv in order.invoice_ids.filtered(lambda i: i.state == 'posted' and i.move_type == 'out_invoice'):
                credits = inv.reversal_move_ids.filtered(lambda m: m.state == 'posted')
                if sum(credits.mapped('amount_total')) != inv.amount_total:
                    raise UserError('Gunakan pembatalan RSD untuk membalik invoice atau DP.')
        return super()._action_cancel()


class Return(models.Model):
    _name = 'ya.rs.return'
    _description = 'Retur dan Pembatalan Ready Stock'
    _rec_name = 'order_id'
    _order = 'id desc'

    order_id = fields.Many2one('sale.order', required=True, ondelete='restrict', string='SO')
    company_id = fields.Many2one(related='order_id.company_id', store=True)
    channel = fields.Selection(related='order_id.rs_channel')
    kind = fields.Selection([('cancel','Pembatalan sebelum kirim'),('return','Retur barang diterima')],
                            required=True, default='return', string='Proses')
    line_id = fields.Many2one('sale.order.line', string='Baris produk', ondelete='restrict')
    available = fields.Float(related='line_id.qty_delivered', string='Terkirim neto saat ini')
    qty = fields.Float(string='Jumlah diterima', digits='Product Unit')
    reason = fields.Char(required=True, string='Alasan / nomor kasus')
    state = fields.Selection([('draft','Draft'),('done','Diproses')], default='draft', required=True, readonly=True)
    picking_id = fields.Many2one('stock.picking', readonly=True, ondelete='restrict', string='Penerimaan')
    credit_ids = fields.Many2many('account.move', readonly=True, string='Nota kredit')
    currency_id = fields.Many2one(related='order_id.currency_id')
    residual = fields.Monetary(compute='_due', string='Sisa refund')
    settlement_id = fields.Many2one('ya.rs.operation', readonly=True, ondelete='restrict', string='Settlement asal')
    reference = fields.Char(string='Ref. debit refund platform')
    refund_id = fields.Many2one('ya.rs.operation', readonly=True, ondelete='restrict', string='Debit saldo')

    @api.depends('credit_ids.amount_residual')
    def _due(self):
        for r in self:
            r.residual = sum(r.credit_ids.mapped('amount_residual'))

    @api.onchange('order_id','kind')
    def _clear(self):
        self.line_id = False
        self.qty = 0

    @api.model_create_multi
    def create(self, vals_list):
        for v in vals_list:
            v.update(state='draft', picking_id=False, credit_ids=[], settlement_id=False, refund_id=False, reference=False)
        return super().create(vals_list)

    def _lock(self):
        self.check_access('write')
        for r in self:
            self.env.cr.execute('UPDATE ya_rs_return SET write_date=now() WHERE id=%s', [r.id])

    def write(self, vals):
        self._lock()
        for r in self:
            allowed = {'order_id','kind','line_id','qty','reason'} if r.state == 'draft' else (
                {'reference'} if r.settlement_id and not r.refund_id else set())
            if set(vals) - allowed:
                raise UserError('Dokumen terkunci.')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _draft_only(self):
        self._lock()
        if any(r.state != 'draft' for r in self):
            raise UserError('Dokumen terkunci.')

    def _receive(self):
        line = self.line_id
        if not line or line.order_id != self.order_id or line.is_downpayment or line.display_type:
            raise UserError('Pilih baris barang dari SO tersebut.')
        unit = line.product_uom_id
        if not 0 < self.qty <= line.qty_delivered or unit.round(self.qty) != self.qty:
            raise UserError('Jumlah retur harus positif dan tidak melebihi kiriman neto.')
        loc = self.order_id.warehouse_id.lot_stock_id
        moves = line.move_ids.filtered(lambda m: m.state == 'done' and m.location_id == loc
                                      and m.location_dest_id.usage == 'customer')
        if len(moves) != 1 or moves.product_uom != unit or line.product_id.tracking != 'none':
            raise UserError('Retur ini memerlukan satu pengiriman tanpa lot/serial.')
        prior = moves.returned_move_ids.filtered(lambda m: m.state != 'cancel')
        if any(m.state != 'done' or m.product_uom != unit for m in prior) or sum(prior.mapped('quantity')) + self.qty > moves.quantity:
            raise UserError('Periksa retur terdahulu atau yang belum selesai.')
        do = moves.picking_id
        wiz = self.env['stock.return.picking'].with_context(active_model='stock.picking',active_ids=do.ids,active_id=do.id).create({})
        for row in wiz.product_return_moves:
            row.quantity = self.qty if row.move_id == moves else 0
            row.to_refund = True
        receipt = wiz._create_return()
        if len(receipt.move_ids) != 1 or receipt.location_dest_id != loc or receipt.move_ids.origin_returned_move_id != moves:
            raise UserError('Periksa tujuan penerimaan T_RSD.')
        receipt.move_ids.quantity = self.qty
        receipt.move_ids.picked = True
        receipt.with_context(skip_backorder=True).button_validate()
        if receipt.state != 'done' or receipt.move_ids.quantity != self.qty:
            raise UserError('Penerimaan belum selesai.')
        return receipt

    def _credit(self, inv):
        today = fields.Date.context_today(self)
        credit = inv._reverse_moves([dict(date=today, invoice_date=today, ref=self.reason)], cancel=False)
        if self.kind == 'return':
            item = credit.invoice_line_ids.filtered(lambda l: l.display_type == 'product' and l.sale_line_ids == self.line_id)
            if len(item) != 1 or item.product_uom_id != self.line_id.product_uom_id or self.qty > item.quantity:
                raise UserError('Baris invoice tidak cocok dengan barang retur.')
            credit.write({'invoice_line_ids': [Command.delete(l.id) for l in credit.invoice_line_ids - item]
                          + [Command.update(item.id, {'quantity':self.qty})]})
        if credit.amount_total <= 0:
            raise UserError('Periksa nilai nota kredit.')
        credit.action_post()
        if credit.state != 'posted':
            raise UserError('Nota kredit gagal diposting.')
        ar = (inv | credit).line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)
        if inv.amount_residual:
            ar.reconcile()
        return credit

    def action_process(self):
        self.ensure_one()
        self._lock()
        o = self.order_id
        if (self.state != 'draft' or not o.rs_ready or o.state != 'sale' or o.company_id != self.env.company
                or o.currency_id.name != 'IDR' or o.warehouse_id.code != 'T_RSD' or not self.reason.strip()):
            raise UserError('Periksa SO Ready Stock, alasan dan status.')
        self.env.cr.execute('UPDATE sale_order SET write_date=now() WHERE id=%s', [o.id])
        docs = o.invoice_ids.filtered(lambda i: i.state != 'cancel')
        if any(i.state != 'posted' or i.invoice_line_ids.sale_line_ids.order_id != o for i in docs):
            raise UserError('Selesaikan invoice draft atau periksa invoice gabungan.')
        invoices = docs.filtered(lambda i: i.move_type == 'out_invoice')
        previous = self.search([('order_id','=',o.id), ('state','=','done')])
        if docs - invoices - previous.credit_ids or invoices.reversal_move_ids.filtered(lambda m: m.state != 'cancel') - previous.credit_ids:
            raise UserError('Periksa nota kredit di luar proses RSD.')
        vals = {'state':'done'}
        if self.kind == 'cancel':
            if any(p.state == 'done' for p in o.picking_ids) or previous:
                raise UserError('Sudah dikirim. Gunakan retur.')
        else:
            final = invoices.filtered(lambda i: not i._is_downpayment())
            if len(final) > 1 or (invoices and not final):
                raise UserError('Periksa invoice final sebelum retur dengan DP.')
            invoices = final
            if not final and (self.qty != self.available or any(l != self.line_id and l.qty_delivered for l in o.order_line)):
                raise UserError("Posting invoice penuh dahulu sebelum retur sebagian.")
            if final and self.channel != 'b2b':
                op = self.env['ya.rs.operation'].search([('kind','=','settle'),('state','=','posted'),('invoice_ids','in',final.ids)])
                if op and final.amount_residual:
                    raise UserError('Periksa rekonsiliasi settlement.')
                vals['settlement_id'] = op.id
            vals['picking_id'] = self._receive().id
        credits = self.env['account.move']
        for inv in invoices:
            credits |= self._credit(inv)
        vals['credit_ids'] = [Command.set(credits.ids)]
        if self.kind == 'cancel':
            o._action_cancel()
        super().write(vals)

    def action_refund(self):
        self.ensure_one()
        self._lock()
        op = self.settlement_id
        credit = self.credit_ids
        if (not op or self.refund_id or not (self.reference or '').strip() or len(credit)!=1
                or credit.state != 'posted' or credit.amount_residual != credit.amount_total
                or self.company_id != self.env.company or op.move_id.state != 'posted'):
            raise UserError('Periksa settlement, referensi debit dan sisa nota kredit.')
        wallet = op.wallet_id
        self.env.cr.execute('UPDATE ya_rs_wallet SET revision=revision+1 WHERE id=%s', [wallet.id])
        ar = credit.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
        account = op._account('1120090')
        amount = self.residual
        today = fields.Date.context_today(self)
        move = self.env['account.move'].create(dict(journal_id=op.move_id.journal_id.id, date=today, ref=self.reference,
            line_ids=[Command.create(dict(account_id=ar.account_id.id, partner_id=ar.partner_id.id,
                                          debit=amount, date_maturity=today, name=credit.name)),
                      Command.create(dict(account_id=account.id, credit=amount, name=wallet.display_name))]))
        move.action_post()
        (ar | move.line_ids.filtered(lambda l: l.account_id == ar.account_id)).reconcile()
        if credit.amount_residual or move.state != 'posted':
            raise UserError('Refund belum cocok.')
        refund = self.env['ya.rs.operation'].create(dict(kind='refund',wallet_id=wallet.id,
            amount=amount,reference=self.reference,invoice_ids=[Command.set(credit.ids)]))
        refund._post_refund(move)
        super().write({'refund_id':refund.id})

    def action_open_credit(self):
        self.ensure_one()
        self.check_access('read')
        if not self.credit_ids:
            raise UserError('Belum ada nota kredit.')
        action = dict(type='ir.actions.act_window', name='Nota kredit RSD',
                      res_model='account.move', context={'create':False,'default_move_type':'out_refund'})
        if len(self.credit_ids) == 1:
            return dict(action, view_mode='form', res_id=self.credit_ids.id)
        return dict(action, view_mode='list,form', domain=[('id','in',self.credit_ids.ids)])


class OrderLine(models.Model):
    _inherit = 'sale.order.line'

    @api.depends('move_ids.state', 'move_ids.to_refund', 'qty_delivered', 'qty_invoiced',
                 'product_uom_qty', 'state', 'order_id.rs_ready')
    def _compute_qty_to_invoice(self):
        super()._compute_qty_to_invoice()
        for line in self:
            if (line.order_id.rs_ready and line.state == 'sale' and not line.is_downpayment
                    and line.product_id.invoice_policy == 'order' and line.move_ids.filtered(
                        lambda m: m.state == 'done' and m.origin_returned_move_id and m.to_refund
                        and m.location_id.usage == 'customer')):
                line.qty_to_invoice = line.qty_delivered - line.qty_invoiced
