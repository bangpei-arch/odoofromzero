from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError

CHANNELS = [('b2b', 'B2B'), ('shopee', 'Shopee'), ('tokopedia', 'Tokopedia')]


class Pricelist(models.Model):
    _inherit = 'product.pricelist'

    rs_channel = fields.Selection(CHANNELS, copy=False)
    _unique_rs_price = models.Constraint('UNIQUE(company_id, rs_channel)', 'Pricelist channel sudah ada.')

    def _get_partner_pricelist_multi_search_domain_hook(self, company_id):
        return super()._get_partner_pricelist_multi_search_domain_hook(company_id) + [('rs_channel', '=', False)]


class Order(models.Model):
    _inherit = 'sale.order'

    rs_ready = fields.Boolean(string='Ready Stock', index=True)
    rs_channel = fields.Selection(CHANNELS, string='Channel')
    rs_account = fields.Char(string='Akun marketplace', copy=False)
    rs_reference = fields.Char(string='Nomor PO / Order', copy=False)
    rs_key = fields.Char(compute='_compute_rs_key', store=True)
    rs_price = fields.Many2one(related='pricelist_id', string='Pricelist channel')
    rs_stock = fields.Many2one(related='warehouse_id', string='Gudang')
    _unique_rs_order = models.Constraint(
        'UNIQUE(company_id, rs_channel, rs_key)', 'Nomor order marketplace sudah digunakan pada akun ini.')

    @api.depends('rs_channel', 'rs_account', 'rs_reference')
    def _compute_rs_key(self):
        for o in self:
            o.rs_key = False
            if o.rs_channel in ('shopee','tokopedia') and o.rs_reference:
                o.rs_key = repr(((o.rs_account or '').strip().casefold(), o.rs_reference.strip().casefold()))

    @api.model
    def _rs_defaults(self, company, channel):
        wh = self.env['stock.warehouse'].search([('company_id','=',company.id),('code','=','T_RSD')])
        price = self.env['product.pricelist'].search([('company_id','=',company.id),('rs_channel','=',channel)])
        if not channel or len(wh)!=1 or len(price)!=1 or price.currency_id != company.currency_id:
            raise UserError('Periksa gudang T_RSD dan pricelist aktif untuk channel ini.')
        return wh, price

    @api.depends('rs_ready','rs_channel','company_id','partner_id')
    def _compute_pricelist_id(self):
        super()._compute_pricelist_id()
        for o in self.filtered(lambda x:x.rs_ready and x.rs_channel and x.state in (False,'draft','sent')):
            o.pricelist_id = o._rs_defaults(o.company_id or self.env.company,o.rs_channel)[1]

    @api.depends('rs_ready','rs_channel','company_id','user_id')
    def _compute_warehouse_id(self):
        super()._compute_warehouse_id()
        for o in self.filtered(lambda x:x.rs_ready and x.rs_channel):
            o.warehouse_id = o._rs_defaults(o.company_id or self.env.company,o.rs_channel)[0]

    @api.model_create_multi
    def create(self, vals_list):
        for v in vals_list:
            if v.get('rs_ready',self.env.context.get('default_rs_ready')):
                channel = v.get('rs_channel') or self.env.context.get('default_rs_channel')
                wh, price = self._rs_defaults(self.env['res.company'].browse(v.get('company_id')) or self.env.company, channel)
                v.update(rs_ready=True, rs_channel=channel, warehouse_id=wh.id, pricelist_id=price.id)
        return super().create(vals_list)

    @api.constrains('rs_ready','rs_channel','warehouse_id','pricelist_id','ya_is_capacity_so','rs_reference','rs_account','company_id')
    def _check_rs(self):
        for o in self:
            if not o.rs_ready:
                if o.rs_channel or o.pricelist_id.rs_channel:
                    raise UserError('Gunakan menu Sales → Ready Stock untuk harga channel.')
                continue
            wh, price = o._rs_defaults(o.company_id,o.rs_channel)
            if o.ya_is_capacity_so or o.warehouse_id!=wh or o.pricelist_id!=price:
                raise UserError('SO Ready Stock harus memakai T_RSD dan pricelist sesuai channel.')
            if o.rs_channel!='b2b' and not all((v or '').strip() for v in (o.rs_reference,o.rs_account)):
                raise UserError('Isi akun marketplace dan nomor order.')

    def write(self, vals):
        for o in self:
            if 'rs_ready' in vals and bool(vals['rs_ready'])!=o.rs_ready:
                raise UserError('Jenis SO terkunci.')
            if not o.rs_ready:
                continue
            if o.state not in ('draft','sent') and (
                    set(vals) & {'order_line','rs_reference','rs_account','partner_id','warehouse_id','pricelist_id'}
                    or vals.get('rs_channel',o.rs_channel)!=o.rs_channel):
                raise UserError('SO Ready Stock sudah dikonfirmasi.')
            if 'rs_channel' in vals and vals['rs_channel']!=o.rs_channel:
                if o.order_line or len(self)>1:
                    raise UserError('Pilih channel sebelum menambah produk.')
                vals=dict(vals,pricelist_id=o._rs_defaults(o.company_id,vals['rs_channel'])[1].id)
        return super().write(vals)

    def action_confirm(self):
        ready=self.filtered('rs_ready')
        if not ready:
            return super().action_confirm()
        self.ensure_one()
        self._check_rs()
        if self.state not in ('draft','sent'):
            raise UserError('SO sudah diproses.')
        with self.env.cr.savepoint():
            need=defaultdict(float)
            for line in self.order_line.filtered(lambda l:not l.display_type):
                p=line.product_id
                if not p.is_storable or line.product_uom_id!=p.uom_id or line.product_uom_qty<=0 or line.route_ids:
                    raise UserError('Pilih produk stok, satuan dasar, qty positif dan rute standar T_RSD.')
                need[p]+=line.product_uom_qty
            if not need:
                raise UserError('Isi produk dahulu.')
            wh=self.warehouse_id
            for p,qty in need.items():
                free=self.env['stock.quant'].sudo()._get_available_quantity(p,wh.lot_stock_id)
                if p.uom_id.compare(free,qty)<0:
                    raise UserError(f'{p.display_name} · Stok bebas T_RSD {free:g}, diminta {qty:g}.')
            result=super().action_confirm()
            picks=self.picking_ids.filtered(lambda x:x.state!='cancel')
            if len(picks)!=1 or picks.picking_type_id!=wh.out_type_id or picks.location_id!=wh.lot_stock_id or picks.location_dest_id.usage!='customer':
                raise UserError('Periksa rute pengiriman langsung dari T_RSD.')
            picks.action_assign()
            reserved=defaultdict(float)
            for m in picks.move_ids:
                if m.state!='assigned' or m.move_orig_ids or m.location_id!=wh.lot_stock_id:
                    raise UserError('Reservasi T_RSD belum lengkap. Periksa stok dan rute produk.')
                reserved[m.product_id]+=m.product_uom._compute_quantity(m.quantity,m.product_id.uom_id)
            if set(need)!=set(reserved) or any(p.uom_id.compare(q,reserved[p]) for p,q in need.items()):
                raise UserError('Jumlah reservasi berbeda dari SO. Silakan periksa stok.')
            return result


class Line(models.Model):
    _inherit = 'sale.order.line'

    rs_free = fields.Float(string='Stok bebas RSD', compute='_rs_free', digits='Product Unit')

    @api.depends('product_id','order_id.warehouse_id','order_id.rs_ready')
    def _rs_free(self):
        for l in self:
            wh=l.order_id.warehouse_id
            l.rs_free = (self.env['stock.quant'].sudo()._get_available_quantity(l.product_id,wh.lot_stock_id)
                         if l.order_id.rs_ready and wh.code=='T_RSD' and l.product_id.is_storable else 0)

    def _rs_guard(self):
        if any(o.rs_ready and o.state=='sale' for o in self.order_id):
            raise UserError('Produk dan kuantitas SO Ready Stock terkonfirmasi terkunci.')

    @api.model_create_multi
    def create(self, vals_list):
        lines=super().create(vals_list)
        lines.filtered(lambda l:not l.is_downpayment)._rs_guard()
        return lines

    def write(self, vals):
        if set(vals) & {'product_id','product_uom_id','product_uom_qty','route_ids','order_id'}:
            self._rs_guard()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _rs_delete(self):
        self._rs_guard()
