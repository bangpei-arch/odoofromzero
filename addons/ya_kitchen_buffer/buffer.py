import base64

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.addons.ya_sale_production_capacity.models.consolidation_cutoff_gate import current_clock
from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot
from odoo.addons.ya_store_ro.models.date_labels import format_ymondd
from .excel import parse, template


def check_open(env, day, slot):
    lock_ro_slot(env.cr, day, slot)
    env.invalidate_all()
    if not current_clock(env, day, slot)["ro_admission_allowed"]:
        raise UserError("PP1 sudah ditutup atau jadwal kirim terlewati.")


class Buffer(models.Model):
    _name = "ya.kitchen.buffer"
    _description = "Buffer Dapur"
    _order = "delivery_date desc, slot, id desc"

    name = fields.Char(readonly=True, copy=False)
    company_id = fields.Many2one("res.company", required=True, readonly=True)
    delivery_date = fields.Date(string="Tanggal Kirim", required=True)
    slot = fields.Selection([(s, s) for s in ("S1", "S2", "S3")], required=True)
    workcenter_id = fields.Many2one("mrp.workcenter", string="Dapur", required=True)
    planning_id = fields.Many2one("ya.production.planning", readonly=True, required=True, ondelete="restrict")
    state = fields.Selection([("draft", "Draft"), ("confirmed", "Confirmed")],
                             default="draft", required=True, readonly=True)
    line_ids = fields.One2many("ya.kitchen.buffer.line", "buffer_id", readonly=True)
    confirmed_by = fields.Many2one("res.users", readonly=True)
    confirmed_at = fields.Datetime(readonly=True)
    _one_per_plan = models.Constraint("UNIQUE(planning_id)", "BD untuk Planning ini sudah ada. Buka dokumen tersebut.")

    @api.model_create_multi
    def create(self, vals_list):
        values = []
        for vals in vals_list:
            if set(vals) - {"delivery_date", "slot", "workcenter_id", "line_ids"} or vals.get("line_ids"):
                raise UserError("Isi tanggal kirim, slot dan dapur saja.")
            day = fields.Date.to_date(vals.get("delivery_date"))
            slot, wc = vals.get("slot"), vals.get("workcenter_id")
            if not day or slot not in ("S1", "S2", "S3") or not wc:
                raise UserError("Lengkapi tanggal, slot dan dapur.")
            check_open(self.env, day, slot)
            plan = self.env["ya.production.planning"].search([
                ("state", "=", "published"), ("delivery_date", "=", day),
                ("slot", "=", slot), ("workcenter_id", "=", wc)])
            if len(plan) != 1 or plan.workcenter_id.company_id != self.env.company:
                raise UserError("Pilih satu dapur dengan Planning Published di perusahaan aktif.")
            values.append(dict(delivery_date=day, slot=slot, workcenter_id=wc, planning_id=plan.id,
                               company_id=self.env.company.id, state="draft", line_ids=[],
                               confirmed_by=False, confirmed_at=False,
                               name="BD / %s / %s / %s" % (format_ymondd(day), slot, plan.kitchen_code)))
        return super().create(values)

    def write(self, vals):
        if vals:
            raise UserError("Gunakan Upload Excel atau Confirm BD.")
        return True

    def _draft(self):
        self.ensure_one()
        self.check_access("write")
        check_open(self.env, self.delivery_date, self.slot)
        plan = self.planning_id
        if (self.state != "draft" or self.company_id != self.env.company
                or plan.state != "published" or plan.delivery_date != self.delivery_date
                or plan.slot != self.slot or plan.workcenter_id != self.workcenter_id
                or self.workcenter_id.company_id != self.company_id):
            raise UserError("BD terkunci atau Planning berubah.")

    @api.ondelete(at_uninstall=False)
    def _only_draft(self):
        for doc in self:
            doc._draft()

    def _catalog(self):
        self.ensure_one()
        catalog, lines = {}, {}
        for line in self.planning_id.line_ids.sorted("reference"):
            product = line.product_id
            sku = product.default_code
            if not sku or sku != line.reference or sku in lines or product.uom_id != line.uom_id:
                raise UserError("Periksa SKU dan UoM pada Planning Published.")
            catalog[sku] = (product.name, line.uom_id.name, line.max_capacity)
            lines[sku] = line
        return catalog, lines

    def action_excel(self):
        self._draft()
        catalog, _ = self._catalog()
        wizard = self.env["ya.kitchen.buffer.upload"].create({
            "buffer_id": self.id, "filename": "BD-%s-%s-%s.xlsx" % (
                self.delivery_date, self.slot, self.planning_id.kitchen_code),
            "sample": base64.b64encode(template(self._identity(), catalog))})
        return dict(type="ir.actions.act_window", name="Excel Buffer Dapur",
                    res_model=wizard._name, res_id=wizard.id, view_mode="form", target="new")

    def _identity(self):
        return "%s / %s" % (self.name, self.planning_id.id)

    def action_confirm(self):
        self._draft()
        if not self.line_ids:
            raise UserError("Upload Excel sebelum Confirm BD.")
        _, current = self._catalog()
        for item in self.line_ids:
            line = current.get(item.product_id.default_code)
            if (not line or line != item.planning_line_id or item.uom_id != line.uom_id
                    or item.product_id != line.product_id or line.max_capacity != item.upload_max):
                raise UserError("Planning berubah. Upload kembali template terbaru.")
        super().write(dict(state="confirmed", confirmed_by=self.env.uid, confirmed_at=fields.Datetime.now()))
        return True


class BufferLine(models.Model):
    _name = "ya.kitchen.buffer.line"
    _description = "SKU Buffer Dapur"

    buffer_id = fields.Many2one("ya.kitchen.buffer", required=True, ondelete="cascade")
    planning_line_id = fields.Many2one("ya.production.planning.line", required=True, ondelete="restrict")
    product_id = fields.Many2one("product.product", required=True)
    uom_id = fields.Many2one("uom.uom", required=True)
    upload_max = fields.Integer(required=True)
    qty = fields.Integer(required=True)
    _one_sku = models.Constraint("UNIQUE(buffer_id, product_id)", "SKU BD ganda.")
    _positive = models.Constraint("CHECK(qty > 0)", "Qty BD harus positif.")


class Upload(models.TransientModel):
    _name = "ya.kitchen.buffer.upload"
    _description = "Excel Buffer Dapur"

    buffer_id = fields.Many2one("ya.kitchen.buffer", required=True, readonly=True, ondelete="cascade")
    filename = fields.Char(readonly=True)
    sample = fields.Binary(readonly=True, attachment=False)
    upload = fields.Binary(attachment=False)

    def action_apply(self):
        self.ensure_one()
        self.check_access("write")
        doc = self.buffer_id
        doc._draft()
        catalog, lines = doc._catalog()
        try:
            quantities = parse(base64.b64decode(self.with_context(bin_size=False).upload or b""),
                               doc._identity(), catalog)
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        # Lines are read-only for operators. Only replace this checked draft.
        with self.env.cr.savepoint():
            doc.line_ids.sudo().unlink()
            self.env["ya.kitchen.buffer.line"].sudo().create([
                dict(buffer_id=doc.id, planning_line_id=lines[sku].id,
                     product_id=lines[sku].product_id.id, uom_id=lines[sku].uom_id.id,
                     upload_max=lines[sku].max_capacity, qty=qty)
                for sku, qty in quantities.items()])
        return dict(type="ir.actions.act_window", res_model=doc._name, res_id=doc.id,
                    view_mode="form", target="current")


class ReviewLine(models.TransientModel):
    _inherit = "ya.consolidation.review.line"

    bd_requested = fields.Integer(readonly=True)
    bd_included = fields.Integer(readonly=True)
