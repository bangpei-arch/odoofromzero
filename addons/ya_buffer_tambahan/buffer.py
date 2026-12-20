from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot
from odoo.addons.ya_sale_production_capacity.models.consolidation_cutoff_gate import current_clock
from odoo.addons.ya_sale_production_capacity.models.pp2_native_sources import read_pp2_forecast
from odoo.addons.ya_sale_production_capacity.models.pp2_release_core import pp2_digest
from odoo.addons.ya_sale_production_capacity.models.bt_rules import preview


class Buffer(models.Model):
    _name = "ya.buffer.tambahan"
    _description = "Buffer Tambahan"
    _rec_name = "planning_id"

    planning_id = fields.Many2one("ya.production.planning", string="Planning dapur", required=True, ondelete="restrict")
    delivery_date = fields.Date(related="planning_id.delivery_date")
    slot = fields.Selection(related="planning_id.slot")
    workcenter_id = fields.Many2one(related="planning_id.workcenter_id")
    lines = fields.One2many("ya.buffer.tambahan.line", "doc_id", string="Produk")
    state = fields.Selection([("draft","Draft"), ("confirmed","Dikonfirmasi")], default="draft", readonly=True)
    stage = fields.Selection([("p2","P2 → MO2"), ("p3","P3 → MO3")], readonly=True)
    signature = fields.Char(readonly=True, copy=False)
    result = fields.Json(readonly=True, copy=False)
    display_result = fields.Text(string="Simulasi", readonly=True, copy=False)

    def _commitments(self, batch):
        docs = self.sudo().search([("state","=","confirmed"), ("planning_id.delivery_date","=",batch.delivery_date),
                                   ("planning_id.slot","=",batch.slot), ("planning_id.workcenter_id.company_id","=",self.env.company.id)])
        totals = {}
        for doc in docs:
            for item in doc.result:
                row = totals.setdefault(item["pid"], {"p2":0, "p3":0})
                if doc.stage == "p2":
                    row["p2"] = max(row["p2"], item["after"][0])
                else:
                    row["p3"] += item["extra"]
        return totals

    def _draft(self):
        self.ensure_one()
        self.check_access("write")
        lock_ro_slot(self.env.cr, self.delivery_date, self.slot)
        self.env.invalidate_all()
        if self.state != "draft" or self.workcenter_id.company_id != self.env.company:
            raise UserError("Periksa status BT dan perusahaan aktif.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if set(vals) - {"planning_id","lines"}:
                raise UserError("Gunakan Simulasi dan Konfirmasi BT.")
        return super().create([dict(v, state="draft", stage=False, signature=False, result=False, display_result=False) for v in vals_list])

    def write(self, vals):
        self._draft()
        if set(vals) - {"lines"}:
            raise UserError("Planning terkunci. Gunakan aksi BT.")
        return super().write(dict(vals, signature=False, display_result=False))

    def _simulate(self):
        self._draft()
        if not self.lines or self.planning_id.state != "published":
            raise UserError("Pilih Planning Published dan isi Qty BT.")
        domain = [("delivery_date","=",self.delivery_date), ("slot","=",self.slot)]
        batch = self.env["ya.packing.batch"].search(domain)
        if len(batch) != 1 or batch.state != "production_ok":
            raise UserError("Tunggu MO1 diterbitkan.")
        clock = current_clock(self.env, self.delivery_date, self.slot)
        final = self.env["ya.sale.mo2.finalization"].search([("batch_id","=",batch.id)])
        stage = "p3" if final else "p2"
        if not final and not clock["so_admission_allowed"]:
            raise UserError("P2 sudah ditutup. Tunggu Review P3 tersedia.")
        products = self.lines.product_id.ids
        try:
            facts = (final._p3_review(extra_products=products) if final else
                     read_pp2_forecast(batch, extra_products=products))
            rows = {r["product_id"]:r for r in facts["sku_forecasts"]}
            result = []
            for line in self.lines.sorted("id"):
                row = rows[line.product_id.id]
                if row["planning_line_id"] not in self.planning_id.line_ids.ids:
                    raise UserError("SKU berada di luar planning dapur.")
                result.append(dict(pid=line.product_id.id, bom=row["bom_output"], **preview(row,line.qty)))
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        return stage, result, pp2_digest([stage,facts,result])

    def action_preview(self):
        stage, result, signature = self._simulate()
        labels = ("Rencana produksi","Sisa Max","SO terpenuhi","RO Paket terpenuhi","RO toko terpenuhi","Sisa produksi")
        sections = []
        for item in result:
            product = self.env["product.product"].browse(item["pid"])
            sections.append("%s · diminta %s · tambahan produksi %s %s (%s batch × %s)\n%s" % (
                product.display_name, item["requested"], item["extra"], product.uom_id.name, item["extra"] // item["bom"], item["bom"],
                "\n".join("%s: %s → %s" % x for x in zip(labels,item["before"],item["after"]))))
        super().write(dict(stage=stage,result=result,signature=signature,display_result="\n\n".join(sections)))
        return True

    def _p3_source(self):
        self.ensure_one()
        self.check_access("read")
        if (self.state != "confirmed" or self.stage != "p3" or self.workcenter_id.company_id != self.env.company
                or not self.env.user.has_group("ya_store_ro.group_ya_packing_admin")):
            raise UserError("Pilih BT yang sudah dikonfirmasi untuk P3.")
        final = self.env["ya.sale.mo2.finalization"].search([
            ("delivery_date","=",self.delivery_date), ("slot","=",self.slot)])
        final.ensure_one()
        return final, final._p3_review()

    def action_review_p3(self):
        final, facts = self._p3_source()
        summary = ["%s · MO3 %s" % (self.env["product.product"].browse(r["product_id"]).display_name,
                                     r["mo3_qty"]) for r in facts["sku_forecasts"] if r["mo3_qty"]]
        wizard = self.env["ya.p3.review"].create(dict(bt_id=self.id, digest=pp2_digest(facts),
                                                       summary="\n".join(summary)))
        return dict(type="ir.actions.act_window", name="Tinjau P3", res_model=wizard._name,
                    res_id=wizard.id, view_mode="form", target="new")

    def action_confirm(self):
        stage, result, signature = self._simulate()
        if signature != self.signature:
            raise UserError("Jalankan kembali simulasi sebelum mengonfirmasi BT.")
        super().write(dict(state="confirmed",stage=stage,result=result))
        return True


class Line(models.Model):
    _name = "ya.buffer.tambahan.line"
    _description = "Produk Buffer Tambahan"

    doc_id = fields.Many2one("ya.buffer.tambahan", required=True, ondelete="cascade")
    product_id = fields.Many2one("product.product", required=True, string="SKU")
    uom_id = fields.Many2one(related="product_id.uom_id")
    qty = fields.Integer(string="Qty BT diminta", required=True)
    _unique = models.Constraint("UNIQUE(doc_id,product_id)", "SKU ganda.")
    _positive = models.Constraint("CHECK(qty > 0)", "Qty harus positif.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self.env["ya.buffer.tambahan"].browse(vals.get("doc_id"))._draft()
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) - {"product_id","qty"}:
            raise UserError("Dokumen asal terkunci.")
        for doc in self.doc_id:
            doc._draft()
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _only_draft(self):
        for doc in self.doc_id:
            doc._draft()


class Review(models.TransientModel):
    _inherit = "ya.p3.review"

    source_id = fields.Many2one(required=False)
    bt_id = fields.Many2one("ya.buffer.tambahan", readonly=True)
    _source = models.Constraint("CHECK ((source_id IS NULL) <> (bt_id IS NULL))", "Pilih satu sumber P3.")

    def _review_source(self):
        if self.bt_id:
            return self.bt_id._p3_source()
        return super()._review_source()
