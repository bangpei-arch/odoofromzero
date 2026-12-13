from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare


_MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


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

        preview = self.env['ya.wip.material.preview'].create({
            'planning_id': self.id,
            'source_location_id': cdc.lot_stock_id.id,
            'line_ids': [fields.Command.create(values) for values in self._wip_material_quantities()],
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Material Requirement WIP'),
            'res_model': preview._name,
            'res_id': preview.id,
            'views': [(self.env.ref('ya_wip_material_preview.view_material_preview_form').id, 'form')],
            'target': 'new',
        }

    def _wip_material_quantities(self):
        self.ensure_one()
        company = self.company_id
        kitchen_stock = self.warehouse_id.lot_stock_id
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
            lines.append({
                'product_id': product_id,
                'uom_id': uom_id,
                'full_qty': full,
                'shortage_qty': shortage,
                'kitchen_stock_qty': available,
                'kitchen_qty': from_kitchen,
                'cdc_qty': full + (shortage - from_kitchen),
            })
        return lines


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

    def action_issue_wip_transfer(self):
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Gunakan akun dengan akses Inventory untuk membuat transfer.'))

        planning = self.planning_id
        planning.check_access('read')
        if planning.state != 'confirmed' or not planning.confirmed_materials:
            raise UserError(_('Gunakan WIP Planning Confirmed yang memiliki kebutuhan bahan.'))

        Picking = self.env['stock.picking'].with_company(planning.company_id)
        existing = Picking.search([('ya_wip_planning_id', '=', planning.id)], limit=1)
        if existing:
            return self._wip_transfer_action(existing)

        self._check_source_location()
        source = self.source_location_id
        destination = planning.warehouse_id.lot_stock_id
        warehouse = self.env['stock.warehouse'].search([
            ('company_id', '=', planning.company_id.id), ('lot_stock_id', '=', source.id),
        ], limit=2)
        if (
            len(warehouse) != 1
            or warehouse.int_type_id.code != 'internal'
            or not destination.active or destination.usage != 'internal'
            or destination.company_id != planning.company_id
            or source._child_of(destination) or destination._child_of(source)
        ):
            raise UserError(_('Periksa jenis Internal Transfer dan lokasi Stock sumber atau tujuan.'))

        quantities = planning._wip_material_quantities()
        preview_qty = {line.product_id.id: line.cdc_qty for line in self.line_ids}
        if set(preview_qty) != {row['product_id'] for row in quantities} or any(
            float_compare(preview_qty[row['product_id']], row['cdc_qty'], precision_digits=7)
            for row in quantities
        ):
            raise UserError(_('Kebutuhan transfer berubah. Buka ulang Material Requirement untuk melihat Qty terbaru.'))

        moves = []
        materials = {}
        for row in quantities:
            raw_qty = row['cdc_qty']
            qty = round(raw_qty)
            product = self.env['product.product'].browse(row['product_id'])
            if float_compare(raw_qty, qty, precision_digits=7):
                raise UserError(_('Qty transfer harus bulat dalam satuan stok. Periksa bahan: %s', product.display_name))
            if qty == 0:
                continue
            if not product.active or not product.is_storable:
                raise UserError(_('Bahan harus berupa produk stok aktif: %s', product.display_name))
            uom = product.uom_id
            if float_compare(qty, uom.round(qty), precision_digits=7):
                raise UserError(_('Qty transfer tidak sesuai kelipatan satuan stok: %s', product.display_name))
            materials[str(product.id)] = [uom.id, qty]
            moves.append(fields.Command.create({
                'product_id': product.id,
                'product_uom': uom.id,
                'product_uom_qty': qty,
                'location_id': source.id,
                'location_dest_id': destination.id,
                'company_id': planning.company_id.id,
                'procure_method': 'make_to_stock',
            }))

        if not moves:
            raise UserError(_('Semua Qty Minta ke Sumber adalah 0. Internal Transfer tidak diperlukan.'))

        # The unique planning reference prevents a concurrent second issue.
        # An incomplete native reservation rolls back both the picking and its reservations.
        with self.env.cr.savepoint():
            picking = Picking.create({
                'ya_wip_planning_id': planning.id,
                'ya_wip_request': {
                    'source_id': source.id,
                    'destination_id': destination.id,
                    'materials': materials,
                },
                'origin': self._wip_transfer_origin(warehouse, planning),
                'company_id': planning.company_id.id,
                'picking_type_id': warehouse.int_type_id.id,
                'location_id': source.id,
                'location_dest_id': destination.id,
                'move_type': 'one',
                'move_ids': moves,
            })
            picking.move_ids._action_confirm(merge=False, create_proc=False)
            picking.action_assign()
            picking._check_wip_requested_quantities()
            picking._check_wip_source_commitments()
        return self._wip_transfer_action(picking)

    def _wip_transfer_origin(self, source_warehouse, planning):
        reference = planning.name.removeprefix('WIP/')
        counter = f'{int(reference):02d}' if reference.isascii() and reference.isdecimal() else f'ID{planning.id}'
        date = planning.production_date
        date_label = f'{date.year:04d}-{_MONTHS[date.month - 1]}-{date.day:02d}'
        return f'WIP-{counter}-{source_warehouse.code}-{planning.warehouse_id.code}-{date_label}'

    def _wip_transfer_action(self, picking):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Internal Transfer WIP'),
            'res_model': 'stock.picking',
            'res_id': picking.id,
            'views': [(False, 'form')],
            'target': 'current',
        }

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
