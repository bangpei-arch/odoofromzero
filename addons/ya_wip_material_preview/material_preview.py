from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class WipPlanning(models.Model):
    _inherit = 'ya.wip.planning'

    def action_preview_material_requirement(self):
        self.ensure_one()
        self.check_access('read')
        if self.state != 'confirmed' or not self.confirmed_materials:
            raise UserError(_('Gunakan WIP Planning Confirmed yang memiliki kebutuhan bahan.'))

        company = self.company_id
        kitchen_stock = self.warehouse_id.lot_stock_id
        cdc = self.env['stock.warehouse'].sudo().search([
            ('company_id', '=', company.id), ('code', '=', 'CDC'),
        ], limit=2)
        if (len(cdc) != 1 or self.warehouse_id == cdc
                or cdc.lot_stock_id.usage != 'internal'
                or kitchen_stock.usage != 'internal'
                or cdc.lot_stock_id.company_id != company
                or kitchen_stock.company_id != company):
            raise UserError(_('Periksa lokasi stok CDC dan dapur di perusahaan ini.'))

        totals = defaultdict(lambda: defaultdict(float))
        for wip in self.confirmed_materials:
            for material in wip['materials']:
                key = material['product_id'], material['uom_id']
                totals[key][wip['material_method']] += material['gross_qty']

        product_ids = sorted({product_id for product_id, _uom_id in totals})
        products = self.env['product.product'].with_context(active_test=False).browse(product_ids).exists()
        by_id = {product.id: product for product in products}
        if any(product_id not in by_id or by_id[product_id].uom_id.id != uom_id
               for product_id, uom_id in totals):
            raise UserError(_('Produk atau satuan bahan berubah sejak WIP Planning dikonfirmasi.'))

        # Only physical, unreserved company stock in this kitchen is shown.
        # This estimate creates no allocation or reservation.
        quant_totals = self.env['stock.quant'].sudo()._read_group([
            ('company_id', '=', company.id),
            ('location_id', 'child_of', kitchen_stock.id),
            ('location_id.usage', '=', 'internal'),
            ('owner_id', '=', False),
            ('product_id', 'in', product_ids),
        ], ['product_id'], ['quantity:sum', 'reserved_quantity:sum'])
        free_stock = {
            product.id: max(0.0, quantity - reserved)
            for product, quantity, reserved in quant_totals
        }

        lines = []
        for (product_id, uom_id), demand in sorted(totals.items()):
            full = demand['full']
            shortage = demand['shortage']
            available = free_stock.get(product_id, 0.0)
            from_kitchen = min(shortage, available)
            lines.append(fields.Command.create({
                'product_id': product_id,
                'uom_id': uom_id,
                'full_qty': full,
                'shortage_qty': shortage,
                'kitchen_stock_qty': available,
                'kitchen_qty': from_kitchen,
                'cdc_qty': full + (shortage - from_kitchen),
            }))
        preview = self.env['ya.wip.material.preview'].create({
            'planning_id': self.id,
            'source_location_id': cdc.lot_stock_id.id,
            'line_ids': lines,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Material Requirement WIP'),
            'res_model': preview._name,
            'res_id': preview.id,
            'views': [(self.env.ref('ya_wip_material_preview.view_material_preview_form').id, 'form')],
            'target': 'new',
        }


class WipMaterialPreview(models.TransientModel):
    _name = 'ya.wip.material.preview'
    _description = 'WIP Material Requirement Preview'

    planning_id = fields.Many2one('ya.wip.planning', required=True, readonly=True, string='Source Document')
    production_date = fields.Date(related='planning_id.production_date', string='Tanggal Produksi')
    warehouse_id = fields.Many2one(related='planning_id.warehouse_id', string='Dapur Tujuan')
    source_location_id = fields.Many2one('stock.location', required=True, string='Lokasi Sumber')
    allowed_source_location_ids = fields.Many2many(
        'stock.location', compute='_compute_allowed_source_locations',
    )

    @api.depends('planning_id', 'planning_id.company_id', 'planning_id.warehouse_id')
    def _compute_allowed_source_locations(self):
        for preview in self:
            planning = preview.planning_id
            locations = self.env['stock.location']
            if planning:
                locations = self.env['stock.warehouse'].search([
                    ('company_id', '=', planning.company_id.id),
                    ('id', '!=', planning.warehouse_id.id),
                    ('lot_stock_id.usage', '=', 'internal'),
                    ('lot_stock_id.company_id', '=', planning.company_id.id),
                    ('lot_stock_id.active', '=', True),
                ]).lot_stock_id
                locations -= planning.warehouse_id.lot_stock_id
            preview.allowed_source_location_ids = locations

    @api.constrains('planning_id', 'source_location_id')
    def _check_source_location(self):
        for preview in self:
            if preview.source_location_id not in preview.allowed_source_location_ids:
                raise UserError(_('Pilih lokasi Stock gudang lain di perusahaan yang sama.'))

    def write(self, vals):
        if set(vals) - {'source_location_id'}:
            raise UserError(_('Hanya Lokasi Sumber yang dapat diubah.'))
        return super().write(vals)

    line_ids = fields.One2many('ya.wip.material.preview.line', 'preview_id', readonly=True, string='Bahan')


class WipMaterialPreviewLine(models.TransientModel):
    _name = 'ya.wip.material.preview.line'
    _description = 'WIP Material Requirement Preview Line'

    preview_id = fields.Many2one('ya.wip.material.preview', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', required=True, readonly=True, string='Bahan')
    uom_id = fields.Many2one('uom.uom', required=True, readonly=True, string='UoM')
    full_qty = fields.Float(string='Full', readonly=True, digits='Product Unit of Measure')
    shortage_qty = fields.Float(string='Shortage', readonly=True, digits='Product Unit of Measure')
    kitchen_stock_qty = fields.Float(string='Stok Bebas Dapur', readonly=True, digits='Product Unit of Measure')
    kitchen_qty = fields.Float(string='Pakai Stok Dapur', readonly=True, digits='Product Unit of Measure')
    cdc_qty = fields.Float(string='Qty Minta ke Sumber', readonly=True, digits='Product Unit of Measure')
