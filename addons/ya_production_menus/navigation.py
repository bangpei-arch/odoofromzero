from odoo import api, fields, models
from odoo.exceptions import UserError

ADMIN = "ya_store_ro.group_ya_packing_admin"
CAP = "ya_sale_production_capacity."
PREFIX = "ya_production_menus."


class ProductionMenus(models.Model):
    _inherit = "ir.ui.menu"

    @api.model
    def ya_position_menus(self):
        if not self.env.su:
            raise UserError("Hanya untuk pemasangan modul.")
        # Keep existing XML IDs, actions and group memberships.
        ref = self.env.ref
        capacity = ref("ya_production_planning.menu_ya_capacity_root")
        root = capacity.parent_id
        config = ref("mrp.menu_mrp_configuration", raise_if_not_found=False)
        if not config or config.parent_id != root:
            config = self.with_context(lang="en_US").search([
                ("parent_id","=",root.id), ("name","=","Configuration")])
        if not root or len(config) != 1:
            raise UserError("Periksa menu Configuration pada Manufacturing.")
        report = ref("ya_capacity_reporting.menu_ya_reporting")
        report.write(dict(name="Report", parent_id=root.id, sequence=capacity.sequence+1))
        ref(CAP+"menu_ya_cutoff_settings").write(dict(parent_id=config.id, sequence=90))
        ref(CAP+"menu_ya_consolidation_review_wizard").write(dict(
            name="Review Manual Produksi", parent_id=config.id, sequence=91))
        for n, suffix in enumerate(("", "_p2", "_p3")):
            ref(CAP+"menu_ya_consolidation_timer_queue"+suffix).write(dict(sequence=51+n))
        ref("ya_packing_store_delivery.menu_ya_store_distribution_batches").write(dict(
            parent_id=ref("ya_workflow_navigation.menu_ya_after_production").id,
            name="DO Customer & Toko", sequence=30))


def packing_access(env):
    if not env.user.has_group(ADMIN):
        raise UserError("Akses khusus Admin Packing.")


class Packing(models.Model):
    _inherit = "ya.packing.batch"

    ya_allocation_status = fields.Selection([
        ("new","Siap Alokasi"), ("saved","Review Tersimpan"),
        ("released","Alokasi Final"), ("done","DO Terbit")], compute="_allocation_status", groups=ADMIN)

    def _allocation_status(self):
        domain = [("batch_id","in",self.ids),("company_id","=",self.env.company.id)]
        reviews = self.env["ya.final.packing.review"].search(domain)
        releases = self.env["ya.final.packing.release"].search(domain)
        issued = self.env["ya.final.packing.distribution"].search([("release_id","in",releases.ids)])
        saved, final, done = (set(rows.ids) for rows in
                              (reviews.batch_id, releases.batch_id, issued.release_id.batch_id))
        for batch in self:
            batch.ya_allocation_status = ("done" if batch.id in done else "released" if batch.id in final
                                         else "saved" if batch.id in saved else "new")

    @api.model
    def action_ya_allocation_queue(self):
        packing_access(self.env)
        action = self.action_ya_open_fg_display()
        if action.get("res_model") != self._name or not isinstance(action.get("domain"), list):
            raise UserError("Periksa konfigurasi alokasi produksi.")
        batches = self.search(action["domain"])
        # Reuse the same physical handoff gate as Post Produksi.
        ready = batches.filtered(lambda b: b.ya_fg_display_status == "transferred")
        view = self.env.ref(PREFIX+"allocation_list")
        return dict(name="Alokasi Packing & Penerbitan DO", type="ir.actions.act_window",
                    res_model=self._name, view_mode="list", views=[(view.id,"list")],
                    domain=[("id","in",ready.ids)], context={"create":False})

    def action_ya_continue_review(self):
        self.ensure_one()
        packing_access(self.env)
        self.check_access("read")
        domain = [("batch_id","=",self.id), ("company_id","=",self.env.company.id)]
        release = self.env["ya.final.packing.release"].search(domain, limit=1)
        review = release.review_id or self.env["ya.final.packing.review"].search(domain, order="id desc", limit=1)
        if not review:
            if self.ya_fg_display_status != "transferred":
                raise UserError("Selesaikan transfer ke Packing dahulu.")
            action = self.action_ya_final_packing_review()
            action["context"] = {"ya_direct_review":True}
            return action
        review.check_access("read")
        return dict(name="Review Alokasi", type="ir.actions.act_window",
                    res_model=review._name, view_mode="form", res_id=review.id, target="current")


class ReviewWizard(models.TransientModel):
    _inherit = "ya.final.packing.review.wizard"

    def action_save_review(self):
        result = super().action_save_review()
        if self.env.context.get("ya_direct_review"):
            return self.batch_id.action_ya_continue_review()
        return result

    def _reopen(self):
        result = super()._reopen()
        if self.env.context.get("ya_direct_review"):
            result["context"] = {"ya_direct_review":True}
        return result


class CustomerDelivery(models.Model):
    _inherit = "stock.picking"

    ya_pod_ids = fields.One2many("ya.delivery.proof","picking_id",groups=ADMIN)
    ya_pod_state = fields.Selection([("waiting","Menunggu POD"),("received","POD Diterima"),
                                     ("verified","POD Terverifikasi"),("issue","Bermasalah")],
                                    compute="_pod_state",groups=ADMIN)

    @api.depends("ya_pod_ids.state")
    def _pod_state(self):
        for picking in self:
            picking.ya_pod_state = picking.ya_pod_ids[:1].state or "waiting"

    @api.model
    def action_ya_pod_queue(self):
        packing_access(self.env)
        deliveries = self.env["ya.final.packing.distribution"].search([
            ("release_id.company_id","=",self.env.company.id)]).customer_ids
        view = self.env.ref(PREFIX+"pod_list")
        return dict(name="Monitoring POD Customer",type="ir.actions.act_window",
                    res_model=self._name,view_mode="list",views=[(view.id,"list")],
                    domain=[("id","in",deliveries.ids),("state","=","done"),
                            ("company_id","=",self.env.company.id)],context={"create":False})

    def _check_customer_delivery(self):
        self.ensure_one()
        packing_access(self.env)
        self.check_access("read")
        if (self.state != "done" or self.company_id != self.env.company or
                not self.env["ya.final.packing.distribution"].search_count([
                    ("release_id.company_id","=",self.env.company.id),("customer_ids","in",self.ids)])):
            raise UserError("POD hanya untuk DO Customer yang sudah divalidasi.")

    def action_ya_open_pod(self):
        self._check_customer_delivery()
        return dict(name="Bukti Terima Customer",type="ir.actions.act_window",
                    res_model="ya.delivery.proof",view_mode="form",target="new",
                    res_id=self.ya_pod_ids[:1].id or False,context={"default_picking_id":self.id})


class DeliveryProof(models.Model):
    _name = "ya.delivery.proof"
    _description = "Bukti terima DO Customer"
    _rec_name = "picking_id"

    picking_id = fields.Many2one("stock.picking",required=True,ondelete="restrict",index=True)
    receiver = fields.Char(required=True)
    photo = fields.Image(required=True,attachment=True,max_width=2400,max_height=2400)
    state = fields.Selection([("received","POD Diterima"),("verified","POD Terverifikasi"),
                              ("issue","Bermasalah")],required=True,default="received",readonly=True)
    _unique_delivery = models.Constraint("UNIQUE(picking_id)","POD sudah tercatat untuk DO ini.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.setdefault("picking_id",self.env.context.get("default_picking_id"))
            self.env["stock.picking"].browse(vals["picking_id"])._check_customer_delivery()
            vals["state"] = "received"
        return super().create(vals_list)

    def write(self, vals):
        for proof in self:
            proof.picking_id._check_customer_delivery()
            if "picking_id" in vals or proof.state == "verified":
                raise UserError("DO atau POD yang sudah diverifikasi terkunci.")
        if set(vals) - {"photo","receiver","state"}:
            raise UserError("Data bukti penerimaan tidak dapat diubah.")
        if {"photo","receiver"}.intersection(vals):
            vals = dict(vals,state="received")
        return super().write(vals)

    def action_verify(self):
        self.write({"state":"verified"})
        return {"type":"ir.actions.act_window_close"}

    def action_issue(self):
        self.write({"state":"issue"})
        return {"type":"ir.actions.act_window_close"}
