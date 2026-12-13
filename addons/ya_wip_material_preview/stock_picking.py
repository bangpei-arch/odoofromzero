from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    ya_wip_planning_id = fields.Many2one(
        'ya.wip.planning', readonly=True, copy=False, ondelete='restrict', check_company=True,
    )
    ya_wip_request = fields.Json(readonly=True, copy=False)
    _ya_wip_one_transfer = models.Constraint(
        'UNIQUE (ya_wip_planning_id)', 'WIP Planning ini sudah memiliki transfer.',
    )

    def write(self, vals):
        if {'ya_wip_planning_id', 'ya_wip_request'} & vals.keys():
            raise UserError(_('Referensi dan permintaan transfer WIP terkunci.'))
        return super().write(vals)

    def _check_wip_source_commitments(self):
        self.ensure_one()
        products = self.move_ids.product_id
        source_domain = [
            ('company_id', '=', self.company_id.id),
            ('location_id', 'child_of', self.location_id.id),
            ('product_id', 'in', products.ids),
        ]
        stock = self.env['stock.quant']._read_group(
            source_domain + [('location_id.usage', '=', 'internal'), ('owner_id', '=', False)],
            ['product_id'], ['quantity:sum', 'reserved_quantity:sum'],
        )
        remaining = {product.id: quantity - reserved for product, quantity, reserved in stock}
        committed = defaultdict(float)
        pending = self.env['stock.move'].search(source_domain + [
            ('id', 'not in', self.move_ids.ids),
            ('state', 'in', ('waiting', 'confirmed', 'partially_available', 'assigned')),
        ])
        for move in pending:
            reserved = move.product_uom._compute_quantity(move.quantity, move.product_id.uom_id, round=False)
            committed[move.product_id.id] += max(0.0, move.product_qty - reserved)
        blocked = products.filtered(lambda product: float_compare(
            remaining.get(product.id, 0.0), committed[product.id], precision_digits=7,
        ) < 0)
        if blocked:
            raise UserError(_(
                'Stok sumber masih dibutuhkan untuk transfer atau produksi yang sudah menunggu: %s',
                ', '.join(blocked.mapped('display_name')),
            ))

    def _check_wip_requested_quantities(self, require_picked=False):
        for picking in self.filtered('ya_wip_planning_id'):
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
        return super()._action_done()


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _skip_push(self):
        self.ensure_one()
        return bool(self.picking_id.ya_wip_planning_id) or super()._skip_push()
