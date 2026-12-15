"""Opt-in frozen component basis for one-batch Design B MO1/MO2 only.

No stock/valuation overrides, no quant writes, no change to MR/PP/packing.
The native OCA no-negative validator remains required. The posting gate
also protects existing reservations at the exact kitchen source.
"""
from collections import defaultdict
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled
from odoo.addons.ya_sale_production_capacity.models.mo_scrap_guard import design_b_batch

BASIS = [('plan', 'Qty Rencana MO'), ('actual', 'Qty Aktual Produksi')]
_QTY_TOKEN = object()
_SNAPSHOT_TOKEN = object()


class BomLine(models.Model):
    _inherit = 'mrp.bom.line'

    ya_consumption_basis = fields.Selection(
        BASIS, string='Dasar Konsumsi', default='actual', required=True,
        help='Qty Rencana MO: satu resep penuh; Qty Aktual Produksi: mengikuti output. '
             'Berlaku untuk MO Design B baru; tidak mengubah MO historis.')


class ComponentMove(models.Model):
    _inherit = 'stock.move'

    ya_consumption_basis = fields.Selection(BASIS, readonly=True, copy=False)
    ya_consumption_plan_qty = fields.Float(
        string='Frozen Component Plan', digits='Product Unit', readonly=True, copy=False)
    ya_consumption_plan_uom_id = fields.Many2one('uom.uom', readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        # Freeze from the master, never trust externally submitted snapshot fields.
        vals_list = [dict(v) for v in vals_list]
        for vals in vals_list:
            for key in ('ya_consumption_basis', 'ya_consumption_plan_qty', 'ya_consumption_plan_uom_id'):
                vals.pop(key, None)
            if not design_b_enabled(self.env) or not vals.get('raw_material_production_id') or not vals.get('bom_line_id'):
                continue
            line = self.env['mrp.bom.line'].browse(vals['bom_line_id'])
            vals.update(ya_consumption_basis=line.ya_consumption_basis,
                        ya_consumption_plan_qty=vals.get('product_uom_qty', 0),
                        ya_consumption_plan_uom_id=vals.get('product_uom') or line.product_uom_id.id)
        return super().create(vals_list)

    def write(self, vals):
        if (design_b_enabled(self.env) and
                {'ya_consumption_basis', 'ya_consumption_plan_qty', 'ya_consumption_plan_uom_id'}.intersection(vals)
                and self.env.context.get('_ya_basis_snapshot_token') is not _SNAPSHOT_TOKEN):
            raise UserError(_('Dasar konsumsi MO adalah snapshot, bukan input operator.'))
        return super().write(vals)

    def _ya_plan_basis_active(self):
        self.ensure_one()
        mo = self.raw_material_production_id
        return bool(self.ya_consumption_basis == 'plan' and mo and mo._ya_mixed_consumption_active())

    def _ya_basis_default_qty(self):
        self.ensure_one()
        mo = self.raw_material_production_id
        if not mo or mo.qty_producing <= 0:
            return 0.0
        if self.ya_consumption_basis == 'plan':
            return self.product_uom.round(self.ya_consumption_plan_qty)
        return self.product_uom.round(self.ya_consumption_plan_qty * mo.qty_producing / mo.product_qty)

    def _set_quantity_done(self, qty):
        self.ensure_one()
        # Only intercept the native automatic production calculation.
        # Native manual consumption and other inventory actions remain unchanged.
        if (self.env.context.get('_ya_mixed_qty_token') is _QTY_TOKEN
                and self._ya_plan_basis_active()):
            qty = self._ya_basis_default_qty()
        return super()._set_quantity_done(qty)

    @api.depends('raw_material_production_id.qty_producing',
                 'raw_material_production_id.qty_produced', 'product_uom_qty', 'product_uom',
                 'ya_consumption_basis', 'ya_consumption_plan_qty',
                 'ya_consumption_plan_uom_id')
    def _compute_should_consume_qty(self):
        super()._compute_should_consume_qty()
        for move in self:
            if move.state not in ('done', 'cancel') and move._ya_plan_basis_active():
                move.should_consume_qty = move._ya_basis_default_qty()

    @api.onchange('product_uom_qty', 'product_uom')
    def _onchange_product_uom_qty(self):
        planned = self.filtered(lambda m: m._ya_plan_basis_active())
        super(ComponentMove, self - planned)._onchange_product_uom_qty()
        for move in planned:
            if (move.state not in ('draft', 'cancel', 'done') and move.has_tracking == 'none'
                    and not (move.manual_consumption and move.picked)):
                move.quantity = move._ya_basis_default_qty()


class ManufacturingConsumption(models.Model):
    _inherit = 'mrp.production'

    def _ya_mixed_consumption_active(self):
        self.ensure_one()
        if not design_b_enabled(self.env) or not any(m.ya_consumption_basis == 'plan' for m in self.move_raw_ids):
            return False
        # Onchange pseudo-records need the persisted MO identity for MO2 links.
        native = self._origin if self._origin else self
        return bool(isinstance(native.id, int) and design_b_batch(native, native.product_id))

    def _ya_capture_existing_basis(self):
        """Explicit migration helper for approved, open, untouched single-batch test MOs.
        Private method; no UI/RPC action and no automatic historical adoption.
        """
        self.ensure_one()
        if (not design_b_enabled(self.env) or not self.env.user.has_group('mrp.group_mrp_manager')
                or self.state not in ('confirmed', 'progress', 'to_close')
                or not design_b_batch(self, self.product_id) or self.qty_produced
                or self.move_raw_ids.filtered(lambda m: m.state in ('done', 'cancel') or not m.bom_line_id
                                              or m.ya_consumption_basis)):
            raise UserError(_('MO existing tidak eligible untuk snapshot konsumsi.'))
        for m in self.move_raw_ids:
            m.with_context(_ya_basis_snapshot_token=_SNAPSHOT_TOKEN).write({
                'ya_consumption_basis': m.bom_line_id.ya_consumption_basis,
                'ya_consumption_plan_qty': m.product_uom_qty,
                'ya_consumption_plan_uom_id': m.product_uom.id,
            })
        self._ya_check_mixed_structure()

    def _ya_check_mixed_structure(self):
        self.ensure_one()
        if not self._ya_mixed_consumption_active():
            return
        if (self.bom_id.type != 'normal' or self.workorder_ids or self.move_byproduct_ids
                or self.product_id.tracking != 'none' or self.qty_produced
                or self.backorder_sequence > 1 or self.product_qty <= 0
                or self.move_raw_ids.filtered(lambda m: m.state == 'done')):
            raise UserError(_('Dasar konsumsi campuran hanya untuk satu batch resep utuh tanpa split, '
                              'workorder, produk tracking atau by-product.'))
        rows = [m for m in self.move_raw_ids if m.bom_line_id]
        expected = self._get_moves_raw_values()
        expected_ids = [v.get('bom_line_id') for v in expected]
        actual_ids = [m.bom_line_id.id for m in rows]
        if (not expected_ids or len(set(expected_ids)) != len(expected_ids)
                or sorted(expected_ids) != sorted(actual_ids)):
            raise UserError(_('Struktur komponen MO berbeda dari BoM; perlu review sebelum produksi.'))
        expected_by_line = {v['bom_line_id']: v for v in expected}
        for move in rows:
            v = expected_by_line[move.bom_line_id.id]
            if (not move.ya_consumption_basis or move.product_id.id != v['product_id']
                    or move.product_uom != move.ya_consumption_plan_uom_id
                    or move.product_uom.id != v['product_uom']
                    or move.product_id.tracking != 'none'
                    or move.product_uom.compare(move.product_uom_qty, move.ya_consumption_plan_qty)
                    or move.product_uom.compare(move.ya_consumption_plan_qty, v['product_uom_qty'])):
                raise UserError(_('Snapshot rencana komponen berubah atau tidak lengkap: %s') % move.product_id.display_name)

    def _set_qty_producing(self, pick_manual_consumption_moves=True):
        return super(ManufacturingConsumption, self.with_context(
            _ya_mixed_qty_token=_QTY_TOKEN))._set_qty_producing(pick_manual_consumption_moves)

    def _get_consumption_issues(self):
        mixed = self.filtered(lambda mo: mo._ya_mixed_consumption_active())
        issues = super(ManufacturingConsumption, self - mixed)._get_consumption_issues()
        if self.env.context.get('skip_consumption', False):
            return issues
        for mo in mixed:
            mo._ya_check_mixed_structure()
            if mo.consumption == 'flexible':
                continue
            expected, used = defaultdict(float), defaultdict(float)
            for move in mo.move_raw_ids:
                p = move.product_id
                if move.bom_line_id:
                    expected[p] += move.product_uom._compute_quantity(
                        move._ya_basis_default_qty(), p.uom_id, round=False)
                if move.picked and move.state != 'cancel':
                    used[p] += move.product_uom._compute_quantity(
                        move._get_picked_quantity(), p.uom_id, round=False)
            # Preserve native per-product warning/strict semantics.
            for p in sorted(set(expected) | set(used), key=lambda x: x.id):
                if p.uom_id.compare(used[p], expected[p]):
                    issues.append((mo, p, used[p], expected[p]))
        return issues

    def _split_productions(self, *args, **kwargs):
        if any(mo._ya_mixed_consumption_active() for mo in self):
            raise UserError(_('Satu resep dengan Yield Variance tidak boleh dipecah menjadi MO Backorder. '
                              'Pilih No Backorder untuk hasil final atau review rencana produksi.'))
        return super()._split_productions(*args, **kwargs)

    def _ya_mixed_source_stock_gate(self):
        """Return exact source keys after verifying physical and all other reservations.
        Native picked move lines are the sole consumption evidence. No quant edits.
        """
        need = defaultdict(float)
        for mo in self:
            mo._ya_check_mixed_structure()
            if mo.qty_producing <= 0:
                raise UserError(_('Hasil aktual harus lebih dari nol.'))
            for move in mo.move_raw_ids.filtered(lambda m: m.state not in ('done', 'cancel') and m.picked):
                if not move.product_id.is_storable:
                    continue
                for ml in move.move_line_ids.filtered('picked'):
                    if ml.product_uom_id.is_zero(ml.quantity):
                        continue
                    if (ml.location_id != mo.location_src_id or ml.location_id.usage != 'internal'
                            or ml.company_id != mo.company_id or ml.lot_id or ml.package_id or ml.owner_id
                            or ml.product_id != move.product_id or ml.product_id.tracking != 'none'
                            or ml.move_id._should_bypass_reservation(ml.location_id)):
                        raise UserError(_('Lokasi, tracking atau reservasi bahan perlu review: %s') % ml.product_id.display_name)
                    if (ml.product_id.allow_negative_stock or ml.product_id.categ_id.allow_negative_stock
                            or ml.location_id.allow_negative_stock):
                        raise UserError(_('Nonaktifkan pengecualian stok negatif untuk bahan: %s') % ml.product_id.display_name)
                    need[(ml.company_id.id, ml.location_id.id, ml.product_id.id)] += ml.quantity_product_uom
        if not callable(getattr(self.env['stock.quant'], 'check_negative_qty', None)):
            raise UserError(_('OCA stock_no_negative validator tidak aktif.'))
        self.env.flush_all()
        Quant = self.env['stock.quant'].sudo()
        Line = self.env['stock.move.line'].sudo()
        other_by_key = {}
        own_moves = self.move_raw_ids.ids
        for key in sorted(need):
            company_id, location_id, pid = key
            self.env.cr.execute("""SELECT id FROM stock_quant
                WHERE company_id=%s AND location_id=%s AND product_id=%s
                  AND lot_id IS NULL AND package_id IS NULL AND owner_id IS NULL
                ORDER BY id FOR UPDATE""", key)
            qs = Quant.browse([r[0] for r in self.env.cr.fetchall()])
            qs.invalidate_recordset(['quantity', 'reserved_quantity'])
            physical = sum(qs.mapped('quantity'))
            reserved = sum(qs.mapped('reserved_quantity'))
            p = self.env['product.product'].browse(pid)
            domain = [('company_id', '=', company_id), ('location_id', '=', location_id),
                      ('product_id', '=', pid), ('lot_id', '=', False),
                      ('package_id', '=', False), ('owner_id', '=', False),
                      ('state', 'not in', ['done', 'cancel'])]
            lines = Line.search(domain)
            lines.invalidate_recordset(['quantity_product_uom'])
            own = sum(lines.filtered(lambda l: l.move_id.id in own_moves).mapped('quantity_product_uom'))
            other = sum(lines.filtered(lambda l: l.move_id.id not in own_moves).mapped('quantity_product_uom'))
            if p.uom_id.compare(reserved, own + other) or p.uom_id.compare(own, need[key]) < 0:
                raise UserError(_('Reservasi bahan tidak konsisten; cek stok %s.') % p.display_name)
            if any(p.uom_id.compare(q.quantity, 0) < 0 for q in qs) or p.uom_id.compare(physical, need[key] + other) < 0:
                raise UserError(_('Stok bahan tidak cukup: %(product)s. Fisik %(physical)s, '
                                  'konsumsi %(need)s, reservasi lain %(other)s. Lakukan Internal Transfer tambahan.',
                                  product=p.display_name, physical=physical, need=need[key], other=other))
            other_by_key[key] = other
        return other_by_key

    def _ya_mixed_source_stock_after(self, keys):
        self.env.flush_all()
        Quant = self.env['stock.quant'].sudo()
        for (company_id, location_id, pid), other in keys.items():
            qs = Quant.search([('company_id', '=', company_id), ('location_id', '=', location_id),
                ('product_id', '=', pid), ('lot_id', '=', False),
                ('package_id', '=', False), ('owner_id', '=', False)])
            qs.invalidate_recordset(['quantity', 'reserved_quantity'])
            p = self.env['product.product'].browse(pid)
            physical = sum(qs.mapped('quantity'))
            reserved = sum(qs.mapped('reserved_quantity'))
            if (any(p.uom_id.compare(q.quantity, 0) < 0 for q in qs)
                    or p.uom_id.compare(physical, reserved) < 0
                    or p.uom_id.compare(reserved, other) < 0):
                raise UserError(_('Posting akan mengganggu stok atau reservasi bahan %s.') % p.display_name)

    def _post_inventory(self, *args, **kwargs):
        mixed = self.filtered(lambda mo: mo._ya_mixed_consumption_active())
        if not mixed:
            return super()._post_inventory(*args, **kwargs)
        # Closing slot lock first, then quant locks; preserve existing guard.
        self._ya_check_pp2_before_production()
        with self.env.cr.savepoint():
            keys = mixed._ya_mixed_source_stock_gate()
            result = super()._post_inventory(*args, **kwargs)
            mixed._ya_mixed_source_stock_after(keys)
            return result
