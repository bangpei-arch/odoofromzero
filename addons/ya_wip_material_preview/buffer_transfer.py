from odoo import _, api, fields, models
from odoo.addons.ya_wip_management.models.maximum_stock import CATEGORY
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL, float_compare


class WipBufferTransfer(models.TransientModel):
    _name = 'ya.wip.buffer.transfer'
    _description = 'Transfer Stok WIP'

    company_id = fields.Many2one(
        'res.company', required=True, readonly=True, default=lambda self: self.env.company,
    )
    source_warehouse_id = fields.Many2one('stock.warehouse', string='Gudang Asal', required=True)
    destination_warehouse_id = fields.Many2one('stock.warehouse', string='Gudang Tujuan', required=True)
    wip_category_id = fields.Many2one('product.category', compute='_compute_wip_category')
    line_ids = fields.One2many('ya.wip.buffer.transfer.line', 'wizard_id', string='Produk WIP')
    picking_id = fields.Many2one('stock.picking', readonly=True)

    @api.model
    def _wip_category(self):
        category = self.env['product.category'].search([('complete_name', '=', CATEGORY)])
        if len(category) != 1:
            raise UserError(_('Kategori WIP Dapur harus tersedia tepat satu.'))
        return category

    def _compute_wip_category(self):
        self.wip_category_id = self._wip_category()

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

        products = self.env['product.product'].search([
            ('id', 'in', self.line_ids.product_id.ids),
            ('categ_id', 'child_of', self._wip_category().id),
            ('company_id', 'in', [False, self.company_id.id]),
            ('is_storable', '=', True),
        ])
        if not products or len(products) != len(self.line_ids):
            raise UserError(_('Isi satu baris per SKU stok WIP Dapur yang aktif.'))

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

        with self.env.cr.savepoint():
            picking = self.env['stock.picking'].with_company(self.company_id).create({
                'ya_wip_buffer_transfer': True,
                'ya_wip_request': {'source_id': source.id, 'destination_id': destination.id, 'materials': request},
                'origin': f'WIP-{warehouse.code}-{destination_warehouse.code}',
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
    wip_category_id = fields.Many2one(related='wizard_id.wip_category_id')
    product_id = fields.Many2one('product.product', string='Produk WIP', required=True)
    uom_id = fields.Many2one(related='product_id.uom_id', string='UoM')
    quantity = fields.Integer(string='Qty', required=True)
