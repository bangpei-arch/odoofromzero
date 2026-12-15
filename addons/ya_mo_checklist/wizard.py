from datetime import datetime
from zoneinfo import ZoneInfo

from odoo import fields, models
from odoo.exceptions import UserError

from .grouping import SLOTS, WAVES, sheets


class Checklist(models.TransientModel):
    _name = 'ya.mo.checklist'
    _description = 'Checklist MO per Dapur'

    delivery_date = fields.Date('Tanggal Kirim', required=True)
    slot = fields.Selection(SLOTS, string='Jadwal Kirim')
    warehouse_id = fields.Many2one('stock.warehouse', string='Dapur',
                                   domain="[('company_id', '=', company_id)]")
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company,
                                 required=True, readonly=True)
    wave = fields.Selection(WAVES, string='Tahap')
    history = fields.Boolean('Riwayat MO selesai saja')

    def _pages(self):
        self.ensure_one()
        self.check_access('read')
        if self.company_id != self.env.company:
            raise UserError('Buka kembali checklist untuk perusahaan aktif.')
        states = ['done'] if self.history else ['confirmed', 'progress', 'to_close']
        common = [('company_id', '=', self.company_id.id), ('state', 'in', states)]
        if self.warehouse_id:
            common.append(('picking_type_id.warehouse_id', '=', self.warehouse_id.id))
        Production = self.env['mrp.production']
        rows = []
        for wave, link in [('MO1', None), ('MO2', 'ya.sale.mo2.release.line'),
                           ('MO3', 'ya.p3.line')]:
            if self.wave and self.wave != wave:
                continue
            prefix = 'finalization_id.' if link else 'ya_packing_batch_line_id.batch_id.'
            schedule = [(prefix + 'delivery_date', '=', self.delivery_date)]
            if self.slot:
                schedule.append((prefix + 'slot', '=', self.slot))
            if link:
                # Read only release keys with elevated rights. MO rules still apply.
                releases = self.env[link].sudo().search(schedule + [
                    ('mo_id.company_id', '=', self.company_id.id)])
                slots = {}
                for rel in releases:
                    slot = rel.finalization_id.slot
                    if slots.setdefault(rel.mo_id.id, slot) != slot:
                        raise UserError('Ada MO yang terhubung ke dua jadwal kirim.')
                orders = Production.search(common + [('id', 'in', list(slots))])
            else:
                orders = Production.search(common + schedule)
            for mo in orders:
                wh = mo.picking_type_id.warehouse_id
                slot = slots[mo.id] if link else mo.sudo().ya_packing_batch_line_id.batch_id.slot
                if not wh or slot not in dict(SLOTS):
                    raise UserError('Periksa dapur dan jadwal kirim untuk ' + mo.name)
                product = mo.product_id
                rows.append(dict(id=mo.id, ref=mo.name, wave=wave, slot=slot,
                                 warehouse=wh.id, kitchen=wh.name, product=product.id,
                                 sku=product.default_code or '—',
                                 name=product.with_context(display_default_code=False).display_name,
                                 qty=mo.product_qty, unit_id=mo.product_uom_id.id,
                                 unit=mo.product_uom_id.name))
        if not rows:
            raise UserError('Tidak ada MO sesuai pilihan. Untuk MO yang sudah selesai, pilih riwayat.')
        try:
            return sheets(rows)
        except ValueError as exc:
            raise UserError(str(exc)) from exc

    def action_print(self):
        self._pages()
        return self.env.ref('ya_mo_checklist.print_checklist').report_action(self)


class ChecklistReport(models.AbstractModel):
    _name = 'report.ya_mo_checklist.report_checklist'
    _description = 'Cetak Checklist MO'

    def _get_report_values(self, docids, data=None):
        wizard = self.env['ya.mo.checklist'].browse(docids).exists()
        return dict(doc_ids=docids, doc_model=wizard._name, docs=wizard,
                    pages=wizard._pages(), printed=datetime.now(
                        ZoneInfo('Asia/Jakarta')).strftime('%d/%m/%Y %H.%M WIB'))
