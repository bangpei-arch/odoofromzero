"""Planning admission shares the effective P1 clock and RO transaction fence."""
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot
from .closing_lifecycle import design_b_enabled
from .consolidation_cutoff_gate import current_clock


def _check_slots(env, pairs, *, preview=False):
    if not design_b_enabled(env):
        return
    keys = sorted({(fields.Date.to_date(day), slot) for day, slot in pairs if day and slot})
    if not preview:
        # Same order as Closing and the timer queue. One lock per date/slot,
        # never by kitchen. A competing close forces a fresh transaction.
        for day, slot in keys:
            lock_ro_slot(env.cr, day, slot)
    for day, slot in keys:
        if current_clock(env, day, slot)['ro_closed']:
            raise UserError(_(
                'P1 sudah ditutup untuk tanggal kirim %(day)s, jadwal %(slot)s. '
                'Semua dapur terkunci. Planning tidak bisa ditambahkan, diganti, '
                'atau dipublikasikan. Pilih tanggal atau jadwal yang masih terbuka.'
            ) % {'day': day.strftime('%d/%m/%Y'), 'slot': slot})


class Planning(models.Model):
    _inherit = 'ya.production.planning'

    @api.model_create_multi
    def create(self, vals_list):
        keys = ('delivery_date', 'slot')
        missing = [key for key in keys if any(key not in vals for vals in vals_list)]
        defaults = self.default_get(missing) if missing else {}
        _check_slots(self.env, ((v.get('delivery_date', defaults.get('delivery_date')),
                                 v.get('slot', defaults.get('slot'))) for v in vals_list))
        return super().create(vals_list)

    def write(self, vals):
        # Includes direct RPC publish and moving a draft onto a closed slot.
        if vals.get('state') == 'published' or {
            'delivery_date', 'slot', 'kitchen_code', 'workcenter_id', 'line_ids',
            'upload_filename', 'import_batch',
        }.intersection(vals):
            _check_slots(self.env, ((vals.get('delivery_date', p.delivery_date),
                                     vals.get('slot', p.slot)) for p in self))
        return super().write(vals)

    def action_publish(self):
        self.ensure_one()
        # Give the user the closure reason before BoM validation. The write
        # above repeats this check under the shared lock after validation.
        if self.state == 'draft':
            _check_slots(self.env, [(self.delivery_date, self.slot)], preview=True)
        return super().action_publish()


class PlanningImport(models.TransientModel):
    _inherit = 'ya.production.planning.import'

    def action_validate_preview(self):
        self.ensure_one()
        _check_slots(self.env, [(self.delivery_date, self.slot)], preview=True)
        return super().action_validate_preview()

    def action_save_draft(self):
        self.ensure_one()
        _check_slots(self.env, [(self.delivery_date, self.slot)])
        return super().action_save_draft()
