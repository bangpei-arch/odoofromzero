"""Demand-driven preparation queue; cron optional, no release or stock operations."""
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled, lock_ro_slot
from .pp1_native_sources import PP1SourceError
from .pp1_review_contract import read_locked_review
from .consolidation_cutoff_gate import current_clock

_TOKEN=object()
GROUP="ya_store_ro.group_ya_packing_admin"


class ConsolidationTimerQueue(models.Model):
    _name="ya.consolidation.timer.queue"
    _description="YA Antrean Konsolidasi PP1 / PP2"
    _order="delivery_date, slot, stage"
    _rec_name="delivery_date"

    delivery_date=fields.Date(required=True,index=True,readonly=True)
    slot=fields.Selection([("S1","S1"),("S2","S2"),("S3","S3")],required=True,readonly=True)
    stage=fields.Selection([("pp1","Pre Produksi 1"),("pp2","Pre Produksi 2")],required=True,readonly=True)
    state=fields.Selection([("ready","Siap Review"),("waiting","Open - Menunggu Closing"),
                            ("blocked","Perlu Perhatian"),("released","Produksi OK"),
                            ("expired","Expired - Gagal Produksi")],required=True,readonly=True)
    digest=fields.Char(readonly=True)
    sku_count=fields.Integer(readonly=True)
    note=fields.Char(readonly=True)
    prepared_at=fields.Datetime(readonly=True)
    batch_id=fields.Many2one("ya.packing.batch",readonly=True,ondelete="restrict")
    _unique_slot_stage=models.Constraint("UNIQUE(delivery_date,slot,stage)",
                                       "Antrean konsolidasi tanggal/slot/tahap harus unik.")

    @api.model_create_multi
    def create(self,vals_list):
        if not design_b_enabled(self.env) or self.env.context.get("_ya_timer_token") is not _TOKEN:
            raise UserError(_("Antrean dibuat oleh timer konsolidasi."))
        return super().create(vals_list)

    def write(self,vals):
        if not design_b_enabled(self.env) or self.env.context.get("_ya_timer_token") is not _TOKEN:
            raise UserError(_("Antrean diperbarui oleh timer konsolidasi."))
        if {"delivery_date","slot","stage"}.intersection(vals):
            raise UserError(_("Identitas antrean tidak boleh berubah."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_timer_history(self):
        raise UserError(_("Riwayat antrean tidak boleh dihapus."))

    @api.model
    def _cron_prepare_consolidation(self):
        if not design_b_enabled(self.env):
            return
        if not self.env.user.has_group(GROUP):
            raise UserError(_("User Scheduled Action harus Packing Admin."))
        self._refresh_demand_queue()

    def action_refresh_queue(self, stage=None):
        # List object buttons pass record IDs; server actions call an empty recordset.
        # Both entrypoints refresh the same global queue, irrespective of selection.
        if not design_b_enabled(self.env):
            raise UserError(_("Desain B belum diaktifkan untuk database ini."))
        if not self.env.user.has_group(GROUP):
            raise UserError(_("Hanya Packing Admin yang dapat membuka antrean produksi."))
        stage = stage or self.env.context.get("ya_queue_stage")
        if stage == "pp3":
            return self._late_so_queue()
        self._refresh_demand_queue()
        return self._queue_window(stage)

    def _queue_window(self, stage):
        action = self.env.ref("ya_sale_production_capacity.action_ya_consolidation_timer_queue").read()[0]
        if stage in ("pp1", "pp2"):
            number = stage[-1]
            action.update(name=f"Antrian P{number} to MO{number}",
                          domain=[("stage", "=", stage)],
                          context={"search_default_active_queue": 1, "ya_queue_stage": stage})
        return action

    def _late_so_queue(self):
        # Only review confirmed demand outside the frozen P2 ledger.
        # A reservation quantity is not an instruction to produce that quantity.
        finals = self.env["ya.sale.mo2.finalization"].search([
            ("ya_pp2_design_b_snapshot", "!=", False)])
        frozen = {}
        for final in finals:
            if final.sudo().p3_ids or final.batch_id.ya_pp1_design_b_snapshot["facts"]["company_id"] != self.env.company.id:
                continue
            facts = final._ya_pp2_frozen_facts()
            frozen[final.delivery_date, final.slot] = {
                row["ledger_id"] for row in facts["so_ledger_rows"]}
        ids = []
        if frozen:
            rows = self.env["ya.sale.capacity.reservation"].search([
                ("delivery_date", "in", list({day for day, slot in frozen})),
                ("order_id.state", "in", ["sale", "done"]),
                ("order_id.ya_is_capacity_so", "=", True),
                ("order_id.company_id", "=", self.env.company.id)])
            ids = [row.id for row in rows if (row.delivery_date, row.slot) in frozen
                   and row.id not in frozen[row.delivery_date, row.slot]]
        view = self.env.ref("ya_sale_production_capacity.view_ya_p3_queue_list")
        return dict(type="ir.actions.act_window", name="Antrian P3 to MO3",
                    res_model="ya.sale.capacity.reservation", view_mode="list",
                    views=[(view.id, "list")], domain=[("id", "in", ids)],
                    help="<p>Belum ada SO terkonfirmasi di luar P2.</p>")

    @api.model
    def _refresh_demand_queue(self):
        # Confirmed demand is the source, not published capacity or wall clock.
        # Include overdue obligations; completion is checked per slot below.
        keys=set()
        sources = ["ya.store.ro", "ya.package.store.ro"]
        if "ya.kitchen.buffer" in self.env:
            sources.append("ya.kitchen.buffer")
        for model in sources:
            rows=self.env[model].sudo().search([("state","=","confirmed")])
            keys.update((r.delivery_date,r.slot) for r in rows)
        orders=self.env["sale.order"].sudo().search([
            ("ya_is_capacity_so","=",True),("state","in",["sale","done"])])
        keys.update((r.ya_delivery_date,r.ya_slot) for r in orders)
        batches=self.env["ya.packing.batch"].sudo().search([("state","=","production_ok")])
        keys.update((r.delivery_date,r.slot) for r in batches if r.ya_pp1_design_b_snapshot)
        keys.update((r.delivery_date,r.slot) for r in self.sudo().search([
            ("state","in",["ready","waiting","blocked","expired"])]))
        for day,slot in sorted((d,s) for d,s in keys if d and s in ("S1","S2","S3")):
            with self.env.cr.savepoint():
                self._prepare_slot(day,slot)

    @api.model
    def _prepare_slot(self,day,slot):
        lock_ro_slot(self.env.cr,day,slot)
        self.env.invalidate_all()
        clock=current_clock(self.env,day,slot)
        Queue=self.sudo().with_context(_ya_timer_token=_TOKEN)
        Batch=self.env["ya.packing.batch"].sudo()
        batch=Batch.search([("delivery_date","=",day),("slot","=",slot)])
        final=self.env["ya.sale.mo2.finalization"].sudo().search([("batch_id","in",batch.ids)])
        if len(batch)>1:
            # Do not guess which batch is authoritative.
            for entry in Queue.search([("delivery_date","=",day),("slot","=",slot)]):
                entry._set_prepared(dict(state="blocked",digest=False,sku_count=0,
                                         note="Batch ganda; rekonsiliasi diperlukan.",batch_id=False))
            return
        for stage in ("pp1","pp2"):
            key=[("delivery_date","=",day),("slot","=",slot),("stage","=",stage)]
            entry=Queue.search(key)
            completed=bool(batch.ya_pp1_design_b_snapshot and batch.state=="production_ok") if stage=="pp1" else bool(final.ya_pp2_design_b_snapshot)
            if completed:
                vals=dict(state="released",digest=False,sku_count=0,
                          note="Produksi OK",batch_id=batch.id)
                if entry:
                    entry._set_prepared(vals)
                else:
                    Queue.create(dict(vals,delivery_date=day,slot=slot,stage=stage,
                                      prepared_at=fields.Datetime.now()))
                continue
            if batch and not batch.ya_pp1_design_b_snapshot and batch.state=="production_ok" and stage=="pp1":
                # Legacy production is already released, not a new Design B PP1.
                # Preserve its history; never fabricate a Design B snapshot.
                vals=dict(state="released",digest=False,sku_count=0,
                          note="PP1 legacy sudah release; bukan siklus Design B.",batch_id=batch.id)
                if entry:
                    entry._set_prepared(vals)
                else:
                    Queue.create(dict(vals,delivery_date=day,slot=slot,stage=stage,
                                      prepared_at=fields.Datetime.now()))
                continue
            if stage=="pp2" and not (batch.ya_pp1_design_b_snapshot and batch.state=="production_ok"):
                continue
            if clock["expired"]:
                vals=dict(state="expired",digest=False,sku_count=0,
                          note="Tanggal kirim terlewati; buat siklus baru.",batch_id=batch.id)
                if entry:
                    entry._set_prepared(vals)
                else:
                    Queue.create(dict(vals,delivery_date=day,slot=slot,stage=stage,
                                      prepared_at=fields.Datetime.now()))
                continue
            vals=dict(state="blocked",digest=False,sku_count=0,note=False,batch_id=batch.id)
            try:
                if stage=="pp1":
                    if batch:
                        raise UserError(_("Batch legacy membutuhkan rekonsiliasi."))
                    review=read_locked_review(self.env,day,slot,self.env.company)
                    if not any(r["forecast_mo1_qty"]>0 for r in review["facts"]["sku_forecasts"]):
                        raise UserError(_("Tidak ada output MO1 positif; review manual diperlukan."))
                else:
                    if not batch.ya_pp1_design_b_snapshot or batch.state!="production_ok":
                        raise UserError(_("Menunggu Produksi OK 1."))
                    review=batch._ya_read_pp2_design_b_review()
                closed=clock["ro_closed"] if stage=="pp1" else clock["so_closed"]
                vals.update(state="ready" if closed else "waiting",
                            digest=review["digest"],sku_count=len(review["facts"]["sku_forecasts"]),
                            note=("WARNING: Dispatch terlewat. " if clock["dispatch_passed"] else "")+("Closed - siap review. " if closed else "Open - menunggu Closing. ")+ "Hitung ulang saat operator membuka review.")
            except (PP1SourceError,UserError,ValueError) as exc:
                vals["note"]=str(exc)[:500]
            if entry:
                entry._set_prepared(vals)
            else:
                Queue.create(dict(vals,delivery_date=day,slot=slot,stage=stage,
                                  prepared_at=fields.Datetime.now()))

    def _set_prepared(self,vals):
        self.ensure_one()
        # Idempotent: identical refresh does not churn timestamps.
        if any((self[k].id if k=="batch_id" else self[k])!=v for k,v in vals.items()):
            self.write(dict(vals,prepared_at=fields.Datetime.now()))

    def action_open_review(self):
        self.ensure_one()
        if not design_b_enabled(self.env):
            raise UserError(_("Desain B belum diaktifkan untuk database ini."))
        if not self.env.user.has_group(GROUP):
            raise UserError(_("Hanya Packing Admin yang dapat membuka antrean produksi."))
        self.check_access("read")
        # Reconcile live status under the same slot fence before navigating.
        self._prepare_slot(self.delivery_date,self.slot)
        self.invalidate_recordset()
        if self.state not in ("ready","waiting"):
            return self._queue_window(self.stage)
        wizard=self.env["ya.consolidation.review.wizard"].create({
            "stage":self.stage,"delivery_date":self.delivery_date,"slot":self.slot})
        return wizard.action_review()
