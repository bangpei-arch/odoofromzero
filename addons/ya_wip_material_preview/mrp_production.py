from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .material_preview import format_production_date


_WIP_RECIPE_TOKEN = object()


class WipPlanning(models.Model):
    _inherit = 'ya.wip.planning'

    def action_open_wip_manufacturing(self):
        self.ensure_one()
        self.check_access('read')
        if self.state != 'confirmed' or not self.confirmed_materials:
            raise UserError(_('Gunakan WIP Planning Confirmed yang memiliki Qty Buat.'))

        production_model = self.env['mrp.production'].with_company(self.company_id)
        orders = production_model.search([('ya_wip_planning_id', '=', self.id)])
        if not orders:
            transfer = self._wip_material_transfer()
            if transfer:
                if transfer.state != 'done':
                    raise UserError(_('Selesaikan Internal Transfer bahan WIP terlebih dahulu.'))
            elif any(
                float_compare(line['cdc_qty'], 0, precision_digits=7) > 0
                for line in self._wip_material_quantities()
            ):
                raise UserError(_('Buat dan selesaikan Internal Transfer bahan WIP terlebih dahulu.'))

            values = [self._wip_manufacturing_values(row) for row in self.confirmed_materials]
            with self.env.cr.savepoint():
                orders = production_model.create(values)
                orders._check_wip_manufacturing_snapshot()
        action = {
            'type': 'ir.actions.act_window',
            'name': _('Manufacturing Order WIP'),
            'res_model': 'mrp.production',
        }
        if len(orders) == 1:
            return dict(action, res_id=orders.id, views=[(False, 'form')])
        return dict(action, domain=[('id', 'in', orders.ids)], views=[(False, 'list'), (False, 'form')])

    def _wip_material_transfer(self):
        return self.env['stock.picking'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('ya_wip_planning_id', '=', self.id),
        ], limit=1)

    def _wip_manufacturing_values(self, row):
        product = self.env['product.product'].browse(row['product_id']).exists()
        bom = self.env['mrp.bom'].browse(row['bom_id']).exists()
        if (
            not product.active or not product.is_storable
            or product.uom_id.id != row['uom_id']
            or not bom.active or bom.type != 'normal'
            or bom.product_tmpl_id != product.product_tmpl_id
            or (bom.product_id and bom.product_id != product)
            or (bom.company_id and bom.company_id != self.company_id)
            or not bom.product_uom_id._has_common_reference(product.uom_id)
            or float_compare(
                bom.product_uom_id._compute_quantity(bom.product_qty, product.uom_id, round=False),
                row['recipe_qty'], precision_digits=7,
            )
        ):
            raise UserError(_('Produk, BoM, atau satuan resep berubah sejak Planning Confirmed.'))

        kitchen = self.warehouse_id
        operation = bom.picking_type_id
        source = operation.default_location_src_id or kitchen.lot_stock_id
        destination = operation.default_location_dest_id or kitchen.lot_stock_id
        if (
            operation.code != 'mrp_operation' or operation.warehouse_id != kitchen
            or operation.company_id != self.company_id
            or any(
                not location.active or location.usage != 'internal'
                or location.company_id != self.company_id
                or not location._child_of(kitchen.lot_stock_id)
                for location in (source, destination)
            )
        ):
            raise UserError(_('Periksa operasi Manufacturing dan lokasi dapur pada BoM: %s', bom.display_name))

        return {
            'ya_wip_planning_id': self.id,
            'state': 'draft',
            'origin': f'{self.name} / {format_production_date(self.production_date)}',
            'company_id': self.company_id.id,
            'product_id': product.id,
            'product_qty': row['qty_make'],
            'product_uom_id': row['uom_id'],
            'bom_id': bom.id,
            'picking_type_id': operation.id,
            'location_src_id': source.id,
            'location_dest_id': destination.id,
        }


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    ya_wip_planning_id = fields.Many2one(
        'ya.wip.planning', readonly=True, copy=False, ondelete='restrict', check_company=True,
    )
    ya_wip_production_date = fields.Date(related='ya_wip_planning_id.production_date')
    ya_wip_planned_qty = fields.Float(
        string='Qty Rencana WIP', compute='_compute_ya_wip_planned_qty', digits='Product Unit',
    )
    _ya_wip_one_order_per_product = models.Constraint(
        'UNIQUE (ya_wip_planning_id, product_id)', 'SKU ini sudah memiliki MO pada WIP Planning tersebut.',
    )

    def write(self, vals):
        if 'ya_wip_planning_id' in vals:
            raise UserError(_('Referensi WIP Planning pada MO terkunci.'))
        return super().write(vals)

    @api.depends('ya_wip_planning_id.confirmed_materials', 'product_id')
    def _compute_ya_wip_planned_qty(self):
        for order in self:
            rows = order.ya_wip_planning_id.confirmed_materials or []
            order.ya_wip_planned_qty = next(
                (row['qty_make'] for row in rows if row['product_id'] == order.product_id.id), 0,
            )

    def _check_wip_manufacturing_snapshot(self):
        for order in self.filtered('ya_wip_planning_id'):
            planning = order.ya_wip_planning_id
            rows = planning.confirmed_materials or []
            row = next((row for row in rows if row['product_id'] == order.product_id.id), None)
            if planning.state != 'confirmed' or not row:
                raise UserError(_('SKU MO tidak ada dalam WIP Planning Confirmed.'))
            expected = planning._wip_manufacturing_values(row)
            if (
                order.product_uom_id.id != expected['product_uom_id']
                or order.bom_id.id != expected['bom_id']
                or order.picking_type_id.id != expected['picking_type_id']
                or order.location_src_id.id != expected['location_src_id']
                or order.location_dest_id.id != expected['location_dest_id']
            ):
                raise UserError(_('BoM, satuan, operasi, atau lokasi MO berbeda dari WIP Planning Confirmed.'))
            if float_compare(order.product_qty, expected['product_qty'], precision_digits=7):
                raise UserError(_(
                    'Qty Rencana WIP harus %(planned)s %(unit)s. Kembalikan Qty Rencana ke jumlah itu, '
                    'klik Confirm, lalu isi Qty Hasil Aktual.',
                    planned=expected['product_qty'], unit=order.product_uom_id.display_name,
                ))

            order._check_wip_planned_components(row)

    def _check_wip_planned_components(self, row):
        self.ensure_one()
        required = {
            (material['product_id'], material['uom_id']): material['gross_qty']
            for material in row['materials']
        }
        planned = defaultdict(float)
        for move in self.move_raw_ids.filtered(lambda move: move.state != 'cancel'):
            if move.location_id != self.location_src_id:
                raise UserError(_('Lokasi bahan MO WIP berbeda dari lokasi sumber dapur.'))
            product_uom = move.product_id.uom_id
            quantity = move.product_uom._compute_quantity(move.product_uom_qty, product_uom, round=False)
            if quantity:
                planned[(move.product_id.id, product_uom.id)] += quantity
        if planned.keys() != required.keys() or any(
            float_compare(planned[key], required[key], precision_digits=7) for key in required
        ):
            raise UserError(_('Kebutuhan bahan MO berubah dari BoM saat WIP Planning dikonfirmasi: %s',
                              self.product_id.display_name))

    def _wip_over_yield_recipe(self):
        self.ensure_one()
        if not self.ya_wip_planning_id or self.qty_produced:
            return None

        for row in self.ya_wip_planning_id.confirmed_materials or []:
            if row['product_id'] != self.product_id.id:
                continue
            planned_uom = self.env['uom.uom'].browse(row['uom_id'])
            planned = planned_uom._compute_quantity(row['qty_make'], self.product_uom_id, round=False)
            if float_compare(self.qty_producing, planned, precision_digits=7) > 0:
                return row
        return None

    def _set_qty_producing(self, pick_manual_consumption_moves=True):
        self.ensure_one()
        if self.state not in ('confirmed', 'progress', 'to_close'):
            return super()._set_qty_producing(pick_manual_consumption_moves)
        recipe = self._wip_over_yield_recipe()
        if not recipe:
            return super()._set_qty_producing(pick_manual_consumption_moves)
        self._check_wip_planned_components(recipe)
        order = self.with_context(_ya_wip_recipe_quantity=_WIP_RECIPE_TOKEN)
        return super(MrpProduction, order)._set_qty_producing(pick_manual_consumption_moves)

    def _get_consumption_issues(self):
        wip_recipes = [(order, order._wip_over_yield_recipe()) for order in self]
        over_yield = self.browse([order.id for order, recipe in wip_recipes if recipe])
        issues = super(MrpProduction, self - over_yield)._get_consumption_issues()
        for order, recipe in wip_recipes:
            if not recipe:
                continue
            order._check_wip_planned_components(recipe)
            if self.env.context.get('skip_consumption') or order.consumption == 'flexible':
                continue

            expected = {
                item['product_id']: item['gross_qty'] for item in recipe['materials']
            }
            used = defaultdict(float)
            for move in order.move_raw_ids.filtered(lambda move: move.picked and move.state != 'cancel'):
                product = move.product_id
                used[product.id] += move.product_uom._compute_quantity(
                    move._get_picked_quantity(), product.uom_id, round=False,
                )
            for product in self.env['product.product'].browse(sorted(expected.keys() | used.keys())):
                if product.uom_id.compare(used[product.id], expected.get(product.id, 0.0)):
                    issues.append((order, product, used[product.id], expected.get(product.id, 0.0)))
        return issues

    def action_confirm(self):
        wip_drafts = self.filtered(lambda order: order.ya_wip_planning_id and order.state == 'draft')
        wip_drafts._check_wip_manufacturing_snapshot()
        return super().action_confirm()


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _set_quantity_done(self, qty):
        self.ensure_one()
        order = self.raw_material_production_id
        if (
            self.env.context.get('_ya_wip_recipe_quantity') is _WIP_RECIPE_TOKEN
            and order and order._wip_over_yield_recipe()
        ):
            # Keep any lower native cap from tracked component availability.
            qty = min(qty, self.product_uom.round(self.product_uom_qty))
        return super()._set_quantity_done(qty)

    @api.depends(
        'raw_material_production_id.qty_producing', 'raw_material_production_id.qty_produced',
        'raw_material_production_id.ya_wip_planning_id',
        'raw_material_production_id.product_uom_id', 'product_uom_qty', 'product_uom', 'state',
    )
    def _compute_should_consume_qty(self):
        super()._compute_should_consume_qty()
        for move in self:
            order = move.raw_material_production_id
            if move.state not in ('done', 'cancel') and move.product_uom and order and order._wip_over_yield_recipe():
                move.should_consume_qty = move.product_uom.round(move.product_uom_qty)
