from odoo import _, api, fields, models
from odoo.addons.ya_wip_management.models.maximum_stock import CATEGORY
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tools import SQL, float_compare

from .material_preview import format_production_date


class WipBufferTransfer(models.TransientModel):
    _name = 'ya.wip.buffer.transfer'
    _description = 'Transfer Stok WIP'

    company_id = fields.Many2one(
        'res.company', required=True, readonly=True, default=lambda self: self.env.company,
    )
    source_warehouse_id = fields.Many2one('stock.warehouse', string='Gudang Asal', required=True)
    destination_warehouse_id = fields.Many2one('stock.warehouse', string='Gudang Tujuan', required=True)
    transfer_category_ids = fields.Many2many('product.category', compute='_compute_transfer_categories')
    line_ids = fields.One2many('ya.wip.buffer.transfer.line', 'wizard_id', string='Produk WIP')
    picking_id = fields.Many2one('stock.picking', readonly=True)

    @api.model
    def _wip_category(self):
        category = self.env['product.category'].search([('complete_name', '=', CATEGORY)])
        if len(category) != 1:
            raise UserError(_('Kategori WIP Dapur harus tersedia tepat satu.'))
        return category

    def _premix_transfer_category(self):
        self.ensure_one()
        if self.source_warehouse_id.code == 'PREMI' and self.destination_warehouse_id.code == 'CDC':
            return self._premix_category()
        return self.env['product.category']

    @api.model
    def _premix_category(self):
        categories = self.env['product.category']
        premix = categories.search([('complete_name', '=', 'All / Premix')])
        return premix if len(premix) == 1 else categories

    @api.depends('source_warehouse_id.code', 'destination_warehouse_id.code')
    def _compute_transfer_categories(self):
        for wizard in self:
            wizard.transfer_category_ids = wizard._wip_category() | wizard._premix_transfer_category()

    def action_create_transfer(self):
        self.ensure_one()
        self.check_access('write')
        if not self.env.user.has_group('stock.group_stock_user') or self.company_id not in self.env.companies:
            raise AccessError(_('Gunakan akses Inventory pada perusahaan transfer ini.'))

        # Serialize repeat clicks on this wizard even while the first picking is being created.
        self.env.cr.execute(SQL(
            'SELECT id FROM %s WHERE id = %s FOR UPDATE', SQL.identifier(self._table), self.id,
        ))
        self.invalidate_recordset(['picking_id'])
        if self.picking_id:
            return self._picking_action(self.picking_id)

        warehouse = self.source_warehouse_id
        destination_warehouse = self.destination_warehouse_id
        source = warehouse.lot_stock_id
        destination = destination_warehouse.lot_stock_id
        operation = warehouse.int_type_id
        if (
            not warehouse.active or not destination_warehouse.active
            or warehouse == destination_warehouse
            or warehouse.company_id != self.company_id or destination_warehouse.company_id != self.company_id
            or not operation.active or operation.code != 'internal'
            or operation.company_id != self.company_id or operation.warehouse_id != warehouse
            or any(not location.active or location.usage != 'internal'
                   or location.company_id != self.company_id for location in (source, destination))
            or source._child_of(destination) or destination._child_of(source)
        ):
            raise UserError(_('Pilih dua gudang aktif dengan lokasi Stock berbeda di perusahaan yang sama.'))

        premix_category = self._premix_transfer_category()
        transfer_categories = self._wip_category() | premix_category
        products = self.env['product.product'].search([
            ('id', 'in', self.line_ids.product_id.ids),
            ('categ_id', 'child_of', transfer_categories.ids),
            ('company_id', 'in', [False, self.company_id.id]),
            ('is_storable', '=', True),
        ])
        if not products or len(products) != len(self.line_ids):
            raise UserError(_('Isi satu baris per SKU stok aktif yang diizinkan untuk rute ini.'))

        request = {}
        moves = []
        for line in self.line_ids:
            product = line.product_id
            uom = product.uom_id
            qty = line.quantity
            if qty <= 0 or float_compare(qty, uom.round(qty), precision_digits=7):
                raise UserError(_('Isi Qty bulat positif dalam kelipatan satuan stok: %s', product.display_name))
            request[str(product.id)] = [uom.id, qty]
            moves.append(fields.Command.create({
                'product_id': product.id,
                'product_uom': uom.id,
                'product_uom_qty': qty,
                'location_id': source.id,
                'location_dest_id': destination.id,
                'company_id': self.company_id.id,
                'procure_method': 'make_to_stock',
            }))

        origin = self._transfer_origin(products, premix_category)
        with self.env.cr.savepoint():
            picking = self.env['stock.picking'].with_company(self.company_id).create({
                'ya_wip_buffer_transfer': True,
                'ya_wip_request': {'source_id': source.id, 'destination_id': destination.id, 'materials': request},
                'origin': origin,
                'company_id': self.company_id.id,
                'picking_type_id': operation.id,
                'location_id': source.id,
                'location_dest_id': destination.id,
                'move_type': 'one',
                'move_ids': moves,
            })
            picking.move_ids._action_confirm(merge=False, create_proc=False)
            self.picking_id = picking
        return self._picking_action(picking)

    def _transfer_origin(self, products, premix_category):
        route = f'{self.source_warehouse_id.code}-{self.destination_warehouse_id.code}'
        if premix_category and products.filtered_domain([('categ_id', 'child_of', premix_category.id)]):
            transfer_date = format_production_date(fields.Date.context_today(self))
            return f'PREMIX-{route}-{transfer_date}'
        return f'WIP-{route}'

    def _picking_action(self, picking):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Transfer Stok WIP'),
            'res_model': 'stock.picking',
            'res_id': picking.id,
            'views': [(False, 'form')],
            'target': 'current',
        }

    @api.model
    def action_wip_report(self, report):
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Gunakan akses Inventory untuk membuka laporan WIP.'))
        category_domain = [('product_id.categ_id', 'child_of', self._wip_category().id)]
        if report == 'stock':
            model, view, search_view = 'stock.quant', 'view_wip_report_stock', 'stock.quant_search_view'
            name = _('Stok WIP')
            domain = category_domain + [
                ('location_id.usage', '=', 'internal'), ('owner_id', '=', False), ('quantity', '!=', 0),
            ]
        elif report == 'moves':
            model, view, search_view = 'stock.move.line', 'view_wip_report_moves', 'stock.stock_move_line_view_search'
            name = _('Riwayat Pergerakan WIP')
            domain = category_domain + [('state', '=', 'done')]
        else:
            raise UserError(_('Laporan WIP tidak dikenal.'))
        return self._stock_report_action(name, model, view, search_view, domain)

    @api.model
    def action_premix_report(self, report):
        if not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_('Gunakan akses Inventory untuk membuka laporan Premix.'))
        premix = self._premix_category()
        if not premix:
            raise UserError(_('Kategori Premix harus tersedia tepat satu.'))

        company = self.env.company
        warehouses = self.env['stock.warehouse'].search([
            ('company_id', '=', company.id), ('code', 'in', ['PREMI', 'CDC']),
        ])
        stock_locations = {warehouse.code: warehouse.lot_stock_id for warehouse in warehouses}
        premi_stock = stock_locations.get('PREMI')
        cdc_stock = stock_locations.get('CDC')
        if not premi_stock or not cdc_stock or premi_stock == cdc_stock:
            raise UserError(_('Periksa lokasi Stock CDC dan PREMI pada perusahaan aktif.'))

        domain = Domain([
            ('company_id', '=', company.id), ('product_id.categ_id', 'child_of', premix.id),
        ])
        if report == 'stock':
            domain &= Domain([
                ('location_id', 'child_of', [premi_stock.id, cdc_stock.id]),
                ('location_id.usage', '=', 'internal'), ('owner_id', '=', False), ('quantity', '!=', 0),
            ])
            return self._stock_report_action(
                _('Stok Premix'), 'stock.quant', 'view_wip_report_stock', 'stock.quant_search_view', list(domain),
            )
        if report != 'moves':
            raise UserError(_('Laporan Premix tidak dikenal.'))

        production_receipt = Domain([
            ('location_id.usage', '=', 'production'),
            ('location_dest_id', 'child_of', premi_stock.id),
            ('move_id.production_id', '!=', False),
        ])
        transfer_to_cdc = Domain([
            ('location_id', 'child_of', premi_stock.id),
            ('location_dest_id', 'child_of', cdc_stock.id),
            ('picking_id.picking_type_id.code', '=', 'internal'),
        ])
        domain &= Domain('state', '=', 'done') & (production_receipt | transfer_to_cdc)
        return self._stock_report_action(
            _('Riwayat Pergerakan Premix'), 'stock.move.line', 'view_wip_report_moves',
            'stock.stock_move_line_view_search', list(domain),
        )

    def _stock_report_action(self, name, model, view, search_view, domain):
        search = self.env.ref(search_view)
        return {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': model,
            'views': [(self.env.ref(f'ya_wip_material_preview.{view}').id, 'list')],
            'search_view_id': [search.id, search.name],
            'domain': domain,
            'context': {'create': False, 'edit': False, 'delete': False},
        }


class WipBufferTransferLine(models.TransientModel):
    _name = 'ya.wip.buffer.transfer.line'
    _description = 'Baris Transfer Stok WIP'

    wizard_id = fields.Many2one('ya.wip.buffer.transfer', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='wizard_id.company_id')
    product_id = fields.Many2one('product.product', string='Produk', required=True)
    uom_id = fields.Many2one(related='product_id.uom_id', string='UoM')
    quantity = fields.Integer(string='Qty', required=True)
