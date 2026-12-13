from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    ya_wip_planning_id = fields.Many2one(
        'ya.wip.planning', readonly=True, copy=False, ondelete='restrict', check_company=True,
    )
    ya_wip_buffer_transfer = fields.Boolean(readonly=True, copy=False, index=True)
    ya_wip_request = fields.Json(readonly=True, copy=False)
    _ya_wip_one_transfer = models.Constraint(
        'UNIQUE (ya_wip_planning_id)', 'WIP Planning ini sudah memiliki transfer.',
    )

    def write(self, vals):
        if {'ya_wip_planning_id', 'ya_wip_buffer_transfer', 'ya_wip_request'} & vals.keys():
            raise UserError(_('Referensi dan permintaan transfer WIP terkunci.'))
        return super().write(vals)

    def _check_wip_physical_stock(self):
        self.ensure_one()
        demand = defaultdict(float)
        lines = self.move_line_ids.filtered(lambda line: line.picked and line.quantity > 0)
        for line in lines:
            key = (line.product_id.id, line.location_id.id, line.lot_id.id, line.package_id.id)
            demand[key] += line.product_uom_id._compute_quantity(
                line.quantity, line.product_id.uom_id, round=False,
            )

        # A manual Qty edit can appear fully picked without enough physical stock.
        # Check the same locations, lots and packages used by the actual move lines.
        quants = self.env['stock.quant']._read_group([
            ('company_id', '=', self.company_id.id),
            ('owner_id', '=', False),
            ('product_id', 'in', lines.product_id.ids),
            ('location_id', 'in', lines.location_id.ids),
        ], ['product_id', 'location_id', 'lot_id', 'package_id'], ['quantity:sum'])
        stock = {
            (product.id, location.id, lot.id, package.id): quantity
            for product, location, lot, package, quantity in quants
        }
        blocked = {
            key[0] for key, quantity in demand.items()
            if float_compare(stock.get(key, 0.0), quantity, precision_digits=7) < 0
        }
        if blocked:
            products = lines.product_id.filtered(lambda product: product.id in blocked)
            raise UserError(_(
                'Stok fisik sumber belum cukup untuk mengirim semua bahan WIP. Periksa: %s',
                ', '.join(products.mapped('display_name')),
            ))

    def _check_wip_requested_quantities(self, require_picked=False):
        for picking in self.filtered(lambda picking: picking.ya_wip_planning_id or picking.ya_wip_buffer_transfer):
            request = picking.ya_wip_request or {}
            materials = request.get('materials', {})
            moves = picking.move_ids.filtered(lambda move: move.state != 'cancel')
            if (
                not materials
                or picking.location_id.id != request.get('source_id')
                or picking.location_dest_id.id != request.get('destination_id')
                or picking.picking_type_id.code != 'internal'
                or len(moves) != len(materials)
                or {str(move.product_id.id) for move in moves} != set(materials)
            ):
                raise UserError(_('Bahan atau lokasi transfer WIP berbeda dari permintaan.'))

            any_picked = require_picked or any(moves.mapped('picked'))
            incomplete = []
            for move in moves:
                uom_id, required = materials[str(move.product_id.id)]
                quantity = move.quantity
                if any_picked:
                    quantity = move._get_picked_quantity() if move.picked else 0
                if (
                    move.product_uom.id != uom_id
                    or float_compare(move.product_uom_qty, required, precision_digits=7)
                    or float_compare(quantity, required, precision_digits=7)
                    or move.location_id != picking.location_id
                    or move.location_dest_id != picking.location_dest_id
                    or any(
                        line.owner_id
                        or not line.location_id._child_of(picking.location_id)
                        or not line.location_dest_id._child_of(picking.location_dest_id)
                        for line in move.move_line_ids
                    )
                ):
                    incomplete.append(move.product_id.display_name)
            if incomplete:
                raise UserError(_(
                    'Transfer WIP harus dipenuhi penuh. Periksa bahan: %s',
                    ', '.join(incomplete),
                ))

    def _pre_action_done_hook(self):
        self._check_wip_requested_quantities()
        return super()._pre_action_done_hook()

    def _action_done(self):
        self._check_wip_requested_quantities(require_picked=True)
        for picking in self.filtered(lambda picking: picking.ya_wip_planning_id or picking.ya_wip_buffer_transfer):
            picking._check_wip_physical_stock()
        return super()._action_done()


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _skip_push(self):
        self.ensure_one()
        picking = self.picking_id
        return bool(picking.ya_wip_planning_id or picking.ya_wip_buffer_transfer) or super()._skip_push()
