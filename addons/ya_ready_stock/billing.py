from odoo import api, fields, models
from odoo.exceptions import UserError


class ReadyOrder(models.Model):
    _inherit = 'sale.order'

    def _rs_b2b(self):
        return self.filtered(lambda order: order.rs_ready and order.rs_channel == 'b2b')

    def _create_invoices(self, final=False, grouped=False):
        market = self.filtered(lambda o: o.rs_ready and o.rs_channel in ('shopee','tokopedia'))
        if market:
            if market != self:
                raise UserError('Buat invoice marketplace terpisah dari jalur lain.')
            for o in market:
                if any(l.product_uom_id.compare(l.qty_delivered, l.product_uom_qty) < 0
                       for l in o.order_line if not l.display_type and not l.is_downpayment):
                    raise UserError('Selesaikan pengiriman marketplace sebelum invoice penuh.')
            return super()._create_invoices(final=final, grouped=True)
        orders = self._rs_b2b()
        if not orders:
            return super()._create_invoices(final=final, grouped=grouped)
        if orders != self:
            raise UserError('Buat invoice B2B Ready Stock terpisah dari jalur penjualan lainnya.')
        for order in orders:
            goods = order.order_line.filtered(lambda line: not line.display_type and not line.is_downpayment)
            if any(line.product_uom_id.compare(line.qty_delivered, line.product_uom_qty) < 0 for line in goods):
                raise UserError('Selesaikan pengiriman T_RSD sebelum invoice final. Untuk uang muka, pilih Down payment.')
            if order.invoice_ids.filtered(lambda inv: inv.state == 'draft'):
                raise UserError('Posting atau batalkan invoice draft sebelumnya terlebih dahulu.')
            if not final and order.invoice_ids.filtered(lambda inv: inv.state == 'posted' and inv._is_downpayment()):
                raise UserError('Aktifkan Deduct down payments untuk mengurangi uang muka.')
        return super()._create_invoices(final=final, grouped=True)


class ReadyAdvance(models.TransientModel):
    _inherit = 'sale.advance.payment.inv'

    def _prepare_down_payment_invoice_line_values(self, order, so_line, account):
        if order._rs_b2b() and not order.company_id.downpayment_account_id:
            account = self.env['account.account'].with_company(order.company_id).sudo().search([
                ('company_ids', 'in', order.company_id.ids), ('code', '=', '28110010'),
                ('account_type', '=', 'liability_current'),
            ])
            if len(account) != 1:
                raise UserError('Periksa akun Uang Muka Penjualan 28110010 untuk B2B.')
            if order.fiscal_position_id:
                account = order.fiscal_position_id.map_account(account)
        return super()._prepare_down_payment_invoice_line_values(order, so_line, account)

    def _create_invoices(self, sale_orders):
        if self.advance_payment_method != 'delivered' and any(
                o.rs_ready and o.rs_channel in ('shopee','tokopedia') for o in sale_orders):
            raise UserError('Gunakan invoice penuh untuk settlement marketplace.')
        if self.advance_payment_method == 'delivered' or not sale_orders._rs_b2b():
            return super()._create_invoices(sale_orders)
        sale_orders.ensure_one()
        order = sale_orders
        if order.state != 'sale' or order.invoice_ids.filtered(lambda inv: inv.state == 'draft'):
            raise UserError('Pastikan SO terkonfirmasi dan invoice draft sebelumnya sudah diproses.')
        with self.env.cr.savepoint():
            invoices = super()._create_invoices(sale_orders)
            billed = sum(order.invoice_ids.filtered(lambda inv: inv.state != 'cancel').mapped('amount_total_in_currency_signed'))
            if order.currency_id.compare_amounts(billed, order.amount_total) > 0:
                raise UserError('Total invoice termasuk DP melebihi nilai SO B2B.')
            return invoices


class ReadyInvoice(models.Model):
    _inherit = 'account.move'

    rs_invoice_kind = fields.Char(string='Jenis', compute='_compute_rs_invoice_kind')

    @api.depends('move_type', 'invoice_line_ids.is_downpayment')
    def _compute_rs_invoice_kind(self):
        for inv in self:
            if inv.move_type == 'out_refund':
                inv.rs_invoice_kind = 'Nota kredit'
            else:
                inv.rs_invoice_kind = 'DP' if inv._is_downpayment() else 'Penjualan'


class ReadyReceivable(models.Model):
    _inherit = 'account.move.line'

    rs_source = fields.Char(related='move_id.invoice_origin', string='SO')
    rs_invoice_kind = fields.Char(related='move_id.rs_invoice_kind', string='Jenis')
    rs_days_late = fields.Integer(string='Hari lewat tempo', compute='_compute_rs_days_late')

    @api.depends('date_maturity', 'reconciled')
    @api.depends_context('tz')
    def _compute_rs_days_late(self):
        today = fields.Date.context_today(self)
        for line in self:
            line.rs_days_late = (max(0, (today - line.date_maturity).days)
                                 if line.date_maturity and not line.reconciled else 0)
