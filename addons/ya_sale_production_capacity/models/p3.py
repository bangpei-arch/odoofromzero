"""One explicit P3 review per slot. Preserve PP1 and PP2 snapshots verbatim."""
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.addons.ya_store_ro.models.date_labels import format_ymondd
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled, lock_ro_slot
from . import consolidation_cutoff_gate as gate
from .p3_rules import plan, window_open, reserve
from .pp2_native_sources import read_pp2_forecast
from .pp2_release_core import pp2_digest

ADMIN = "ya_store_ro.group_ya_packing_admin"
TOKEN = object()


def available(final, clock):
    if not final or not final.ya_pp2_design_b_snapshot:
        return False
    batch = final.batch_id
    return (batch.state == "production_ok" and not clock["dispatch_passed"]
            and not (batch.ya_fg_transfer_ids or final.line_ids.ya_mo2_fg_picking_ids
                     or final.p3_ids.line_ids.ya_mo2_fg_picking_ids
                     or batch.ya_package_assembly_mo_ids or batch.ya_store_delivery_ids
                     or batch.allocation_ids)
            and window_open(batch.delivery_date, gate.utc_now(),
                            clock["so_cutoff"] if clock["special_cutoff_id"] else None))


class P2(models.Model):
    _inherit = "ya.sale.mo2.finalization"

    p3_ids = fields.One2many("ya.p3.release", "pp2_id", readonly=True)

    def _packing_facts(self):
        facts = self._ya_pp2_frozen_facts()
        if self.sudo().p3_ids:
            return self.sudo()._after_p3()
        return facts

    def _p3_losses(self, product):
        from .mo_scrap_native_source import read_mo_scrap_proof
        loss = 0
        for lines, key in ((self.batch_id.line_ids, "qty_production"), (self.line_ids, "qty_mo2"),
                           (self.p3_ids.line_ids, "qty_mo3")):
            for line in lines.filtered(lambda l: l.product_id == product):
                mo = line.mo_id
                if mo.state in ("cancel", "draft") or mo.product_qty != line[key]:
                    raise UserError("Periksa jumlah dan status produksi sebelum menerima SO.")
                if mo.state == "done":
                    try:
                        proof = read_mo_scrap_proof(mo, line[key])
                    except ValueError as exc:
                        raise UserError(str(exc)) from exc
                    loss += max(0, line[key] - proof["net_entitlement"])
        return loss

    def _after_p3(self):
        # Never edit the released snapshot. Append verified reserve-only sales
        # for allocation and delivery, without reopening the production queue.
        frozen = self.p3_ids._verified()
        ledger = {r["ledger_id"]: r for r in frozen["so_ledger_rows"]}
        rows = self.env["ya.sale.capacity.reservation"].sudo().search([
            ("delivery_date", "=", self.delivery_date), ("slot", "=", self.slot)])
        sku = {r["product_id"]: dict(r) for r in frozen["sku_forecasts"]}
        extras = []
        for r in rows:
            item = dict(ledger_id=r.id, order_id=r.order_id.id, planning_line_id=r.planning_line_id.id,
                        product_id=r.product_id.id, qty=r.qty_required)
            if r.id in ledger:
                if ledger.pop(r.id) != item:
                    raise UserError("Data reservasi P3 berbeda dari bukti terbit.")
                continue
            base = sku.get(r.product_id.id)
            if (not base or not r.p3_reserve_only or r.p3_increment
                    or base["planning_line_id"] != r.planning_line_id.id
                    or r.qty_required > base["theoretical_extra_not_automatically_allocated"]):
                raise UserError("Pesanan setelah P3 melebihi cadangan.")
            r.order_id._ya_verified_confirmed_demand()
            base["confirmed_so_qty"] += r.qty_required
            base["theoretical_extra_not_automatically_allocated"] -= r.qty_required
            extras.append(item)
        if ledger:
            raise UserError("Ada reservasi P3 yang hilang.")
        return dict(frozen, sku_forecasts=list(sku.values()),
                    so_ledger_rows=frozen["so_ledger_rows"] + sorted(extras, key=lambda r:r["ledger_id"]))

    def _p3_review(self, sales=False, extra_products=()):

        self.ensure_one()
        batch = self.batch_id
        lock_ro_slot(self.env.cr, batch.delivery_date, batch.slot)
        self.env.invalidate_all()
        clock = gate.current_clock(self.env, batch.delivery_date, batch.slot)
        if not available(self, clock):
            raise UserError("P3 sudah ditutup, sudah terbit, atau proses Packing sudah dimulai.")
        if batch.ya_pp1_design_b_snapshot["facts"]["company_id"] != self.env.company.id:
            raise UserError("Perusahaan berbeda dari batch produksi.")
        if self.p3_ids:
            if not sales:
                raise UserError("P3 sudah diterbitkan.")
            return self._after_p3()
        old = self._ya_pp2_frozen_facts()
        for line in self.line_ids:
            mo = line.mo_id
            if (mo.state in ("cancel","draft") or mo.product_qty != line.qty_mo2
                    or mo.product_uom_id != line.product_id.uom_id or mo.company_id != self.env.company
                    or mo.bom_id != line.planning_line_id._capacity_bom()):
                raise UserError("Periksa MO2 sebelum melanjutkan P3.")
        try:
            facts = read_pp2_forecast(batch, sales_preview=sales, p3_final=self, extra_products=extra_products)
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        ledger = {r["ledger_id"]: r for r in facts["so_ledger_rows"]}
        for row in old["so_ledger_rows"]:
            if ledger.pop(row["ledger_id"], None) != row:
                raise UserError("Reservasi SO yang dikunci pada P2 telah berubah.")
        committed = defaultdict(int)
        for row in self.env["ya.sale.capacity.reservation"].sudo().browse(sorted(ledger)):
            row.order_id._ya_verified_confirmed_demand()
            committed[row.product_id.id] += row.p3_increment
        if "ya.buffer.tambahan" in self.env:
            for pid, amounts in self.env["ya.buffer.tambahan"]._commitments(batch).items():
                committed[pid] += amounts["p3"]
        facts["late_ids"] = sorted(ledger)
        facts["pp2_digest"] = self.ya_pp2_design_b_snapshot["digest"]
        prior = {r["product_id"]: r for r in old["sku_forecasts"]}
        for row in facts["sku_forecasts"]:
            pid = row["product_id"]
            base = prior.pop(pid, {})
            if base and any(row[k] != base[k] for k in (
                    "planning_line_id", "bom_id", "bom_output", "kitchen_route",
                    "kitchen_bom_components", "published_max", "preexisting_mo1_qty", "mo1_id")):
                raise UserError("Rute, kapasitas, atau resep berbeda dari P2.")
            mo2 = base.get("mo2_increment_due_to_so_only", 0)
            row["mo2_increment_due_to_so_only"] = mo2
            row["preexisting_mo2_qty"] = mo2
            row["late_p3_qty"] = row["confirmed_so_qty"] - base.get("confirmed_so_qty", 0)
            try:
                row.update(plan(row["confirmed_so_qty"], row["preexisting_mo1_qty"], mo2,
                                row["bom_output"], row["published_max"], row["original_ro_package_qty"],
                                row["original_ro_store_qty"], committed[pid]))
            except ValueError as exc:
                raise UserError(str(exc)) from exc
            if row["mo3_qty"] != committed[pid]:
                raise UserError("Komitmen P3 belum mencukupi. Periksa pesanan tambahan.")
        if prior:
            raise UserError("Produk yang sudah dikunci pada P2 tidak ditemukan.")
        facts["forecast_only"] = False
        facts["cutoff_not_verified"] = False
        return facts


class Reservation(models.Model):
    _inherit = "ya.sale.capacity.reservation"

    p3_reserve_only = fields.Boolean(readonly=True, copy=False)
    p3_increment = fields.Integer(readonly=True, copy=False)

    def _review_slot(self):
        self.ensure_one()
        self.check_access("read")
        if not design_b_enabled(self.env) or not self.env.user.has_group(ADMIN):
            raise UserError("Hanya Admin Packing yang dapat meninjau P3.")
        lock_ro_slot(self.env.cr, self.delivery_date, self.slot)
        self.env.invalidate_all()
        final = self.env["ya.sale.mo2.finalization"].search([
            ("delivery_date", "=", self.delivery_date), ("slot", "=", self.slot)])
        if len(final) != 1:
            raise UserError("Periksa hasil P2 pada tanggal dan slot ini.")
        facts = final._p3_review()
        if self.id not in facts["late_ids"]:
            raise UserError("Pesanan ini tidak termasuk antrean P3.")
        return final, facts

    def action_review_p3(self):
        final, facts = self._review_slot()
        lines = ["%s / %s • Semua SO tambahan di slot ini" % (format_ymondd(self.delivery_date), self.slot)]
        for r in facts["sku_forecasts"]:
            if r["late_p3_qty"] or r["mo3_qty"]:
                product = self.env["product.product"].browse(r["product_id"])
                lines.append("%s\nSO tambahan %s • Total SO %s • Max %s\nMO1 %s + MO2 %s + MO3 %s • Resep %s\nKekurangan RO Paket %s • RO Toko %s" %
                             (product.display_name, r["late_p3_qty"], r["confirmed_so_qty"], r["published_max"],
                              r["preexisting_mo1_qty"], r["preexisting_mo2_qty"], r["mo3_qty"], r["bom_output"],
                              r["forecast_ro_package_shortage"], r["forecast_ro_store_shortage"]))
        if not any(r["mo3_qty"] for r in facts["sku_forecasts"]):
            lines.append("Produksi yang direncanakan cukup. Tidak ada MO3 atau MR3 baru.")
        wiz = self.env["ya.p3.review"].create(dict(source_id=self.id, digest=pp2_digest(facts),
                                                    summary="\n\n".join(lines)))
        return dict(type="ir.actions.act_window", name="Tinjau P3", res_model=wiz._name,
                    res_id=wiz.id, view_mode="form", target="new")


class Review(models.TransientModel):
    _name = "ya.p3.review"
    _description = "Tinjau P3"

    source_id = fields.Many2one("ya.sale.capacity.reservation", required=True, readonly=True)
    digest = fields.Char(required=True, readonly=True)
    summary = fields.Text(readonly=True)

    def _review_source(self):
        return self.source_id._review_slot()

    def action_release(self):
        self.ensure_one()
        self.check_access("read")
        with self.env.cr.savepoint():
            final, facts = self._review_source()
            if self.digest != pp2_digest(facts):
                raise UserError("Pesanan atau rencana berubah. Tinjau P3 kembali.")
            release = self.env["ya.p3.release"].sudo().with_context(_p3=TOKEN).create(
                dict(pp2_id=final.id, facts=facts, digest=self.digest, actor_id=self.env.uid))
            for row in facts["sku_forecasts"]:
                qty = row["mo3_qty"]
                if not qty:
                    continue
                route = row["kitchen_route"]
                product = self.env["product.product"].browse(row["product_id"])
                mo = self.env["mrp.production"].create(dict(
                    product_id=product.id, product_qty=qty, product_uom_id=product.uom_id.id,
                    bom_id=row["bom_id"], picking_type_id=route["picking_type_id"],
                    location_src_id=route["source_id"], location_dest_id=route["destination_id"],
                    company_id=self.env.company.id, date_start=fields.Datetime.now(),
                    origin="MO3 / %s / %s" % (format_ymondd(final.delivery_date), final.slot)))
                mo.action_confirm()
                if mo.state != "confirmed" or mo.workorder_ids or mo.ya_packing_batch_line_id:
                    raise UserError("MO3 gagal dikonfirmasi. Penerbitan dibatalkan.")
                self.env["ya.p3.line"].sudo().with_context(_p3=TOKEN).create(dict(
                    finalization_id=release.id, planning_line_id=row["planning_line_id"],
                    product_id=product.id, mo_id=mo.id, qty_mo3=qty))
            release._verified()
            ids = release.line_ids.mo_id.ids
            if ids:
                return dict(type="ir.actions.act_window", name="MO3", res_model="mrp.production",
                            view_mode="list,form", domain=[("id", "in", ids)], context={"create": False})
            return dict(type="ir.actions.client", tag="reload")


class Frozen(models.AbstractModel):
    _name = "ya.p3.frozen"
    _description = "Bukti penerbitan P3"

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su or self.env.context.get("_p3") is not TOKEN:
            raise UserError("Gunakan antrean P3.")
        return super().create(vals_list)

    def write(self, vals):
        raise UserError("Bukti P3 terkunci.")

    @api.ondelete(at_uninstall=False)
    def _protect_p3(self):
        raise UserError("Bukti P3 tidak boleh dihapus.")


class Release(models.Model):
    _name = "ya.p3.release"
    _inherit = "ya.p3.frozen"
    _description = "Penerbitan P3"
    _rec_name = "pp2_id"

    pp2_id = fields.Many2one("ya.sale.mo2.finalization", required=True, ondelete="restrict")
    batch_id = fields.Many2one(related="pp2_id.batch_id")
    delivery_date = fields.Date(related="pp2_id.delivery_date")
    slot = fields.Selection(related="pp2_id.slot")
    company_id = fields.Many2one("res.company", required=True, default=lambda self:self.env.company)
    actor_id = fields.Many2one("res.users", required=True)
    line_ids = fields.One2many("ya.p3.line", "finalization_id")
    facts = fields.Json(required=True)
    digest = fields.Char(required=True)
    _one = models.Constraint("UNIQUE(pp2_id)", "P3 sudah terbit untuk slot ini.")

    def _verified(self):
        self.ensure_one()
        self.pp2_id._ya_pp2_frozen_facts()
        if (pp2_digest(self.facts) != self.digest or
                self.facts["pp2_digest"] != self.pp2_id.ya_pp2_design_b_snapshot["digest"]):
            raise UserError("Bukti penerbitan P3 tidak sesuai P2.")
        expected = {r["planning_line_id"]: r for r in self.facts["sku_forecasts"] if r["mo3_qty"]}
        for line in self.line_ids:
            r = expected.pop(line.planning_line_id.id, None)
            mo = line.mo_id
            if (not r or r["product_id"] != line.product_id.id or line.qty_mo3 != r["mo3_qty"]
                    or mo.product_id != line.product_id or mo.product_qty != line.qty_mo3
                    or mo.product_uom_id != mo.product_id.uom_id or mo.bom_id.id != r["bom_id"]
                    or mo.company_id != self.env.company or mo.state in ("draft", "cancel")
                    or mo.picking_type_id.id != r["kitchen_route"]["picking_type_id"]
                    or mo.location_src_id.id != r["kitchen_route"]["source_id"]
                    or mo.location_dest_id.id != r["kitchen_route"]["destination_id"]):
                raise UserError("MO3 berbeda dari hasil P3.")
        if expected:
            raise UserError("MO3 belum lengkap.")
        return self.facts


class Line(models.Model):
    _name = "ya.p3.line"
    _inherit = "ya.p3.frozen"
    _description = "Produksi tambahan MO3"
    _rec_name = "mo_id"

    finalization_id = fields.Many2one("ya.p3.release", required=True, ondelete="restrict")
    planning_line_id = fields.Many2one("ya.production.planning.line", required=True, ondelete="restrict")
    product_id = fields.Many2one("product.product", required=True, ondelete="restrict")
    mo_id = fields.Many2one("mrp.production", required=True, ondelete="restrict")
    qty_mo3 = fields.Integer(required=True)
    _one = models.Constraint("UNIQUE(finalization_id,planning_line_id)", "MO3 sudah terbit untuk SKU ini.")
    _mo = models.Constraint("UNIQUE(mo_id)", "MO3 sudah terhubung.")
    _positive = models.Constraint("CHECK(qty_mo3>0)", "Jumlah MO3 harus positif.")

    def _create_mr3(self):
        from .mo2_material_wave import _create_material
        return _create_material(self, True)

    def _ya_mr2_pickings(self):
        self.ensure_one()
        return self.env["stock.picking"].search([
            ("ya_mr3_release_id","=",self.finalization_id.id),
            ("ya_mr2_kitchen_id","=",self.mo_id.picking_type_id.warehouse_id.id)])

    ya_mo2_fg_picking_ids = fields.One2many("stock.picking", "ya_mo3_fg_release_line_id", readonly=True)

    def _create_fg3(self):
        from .mo2_finished_goods_wave import _create_fg
        return _create_fg(self, True)
