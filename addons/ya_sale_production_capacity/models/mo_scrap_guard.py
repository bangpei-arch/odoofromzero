"""Design B linked finished-goods scrap guard, using native stock.scrap.

No new stock model, schema, approval role, or changes to Fase1. Raw material
scrap and PCK scrap are not part of this kitchen FG posting extension.
"""
from odoo import api, models, _
from odoo.exceptions import UserError
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled, lock_ro_slot
from odoo.addons.ya_store_ro.models.date_labels import format_ymondd
from .pp1_native_sources import PP1SourceError
from .mo_scrap_native_source import read_mo_scrap_proof
from .mo_scrap_reconciliation_rules import units, ScrapReconciliationError

_POST_TOKEN=object()
_PROOF_FIELDS={"production_id","product_id","company_id","product_uom_id",
    "location_id","scrap_location_id","scrap_qty","move_ids","date_done","state",
    "lot_id","owner_id","package_id","picking_id","workorder_id","should_replenish",
    "scrap_reason_tag_ids","origin","name"}


def design_b_batch(mo, product):
    if not mo or not design_b_enabled(mo.env) or product!=mo.product_id:
        return mo.env["ya.packing.batch"].browse()
    mo=mo.sudo()
    batch=mo.ya_packing_batch_line_id.batch_id
    if not batch:
        line=mo.env["ya.sale.mo2.release.line"].search([("mo_id","=",mo.id)])
        if not line:
            line=mo.env["ya.p3.line"].search([("mo_id","=",mo.id)])
        if len(line)>1:
            raise UserError(_("Duplicate MO2 Scrap linkage."))
        batch=line.finalization_id.batch_id
    return batch if batch.ya_pp1_design_b_snapshot else batch.browse()


class DesignBFinishedScrap(models.Model):
    _inherit="stock.scrap"

    def _ya_design_b_fg_batch(self):
        self.ensure_one()
        return design_b_batch(self.production_id,self.product_id)

    @api.model_create_multi
    def create(self, vals_list):
        if not design_b_enabled(self.env):
            return super().create(vals_list)
        with self.env.cr.savepoint():
            scraps=super().create(vals_list)
            if design_b_enabled(self.env):
                for scrap in scraps:
                    if scrap._ya_design_b_fg_batch() and (scrap.state!="draft" or scrap.move_ids):
                        raise UserError(_("Create Scrap in Draft; use native Validate."))
            return scraps

    def write(self, vals):
        if design_b_enabled(self.env) and self.env.context.get("_ya_fg_scrap_post_token") is not _POST_TOKEN:
            if _PROOF_FIELDS.intersection(vals):
                for scrap in self:
                    mo=self.env["mrp.production"].browse(vals["production_id"]) if "production_id" in vals else scrap.production_id
                    product=self.env["product.product"].browse(vals["product_id"]) if "product_id" in vals else scrap.product_id
                    protected=scrap._ya_design_b_fg_batch() or design_b_batch(mo,product)
                    if protected and (scrap.state=="done" or {"state","date_done","move_ids"}.intersection(vals)):
                        raise UserError(_("Native Design B Scrap proof is immutable; use native Validate."))
        return super().write(vals)

    def do_scrap(self):
        if not design_b_enabled(self.env):
            return super().do_scrap()
        with self.env.cr.savepoint():
            for scrap in self:
                batch=scrap._ya_design_b_fg_batch()
                if not batch:
                    super(DesignBFinishedScrap,scrap).do_scrap()
                    continue
                scrap.check_access("write")
                if not self.env.user.has_group("stock.group_stock_user"):
                    raise UserError(_("Inventory User required for native Scrap."))
                lock_ro_slot(self.env.cr,batch.delivery_date,batch.slot)
                self.env.invalidate_all()
                batch=scrap._ya_design_b_fg_batch()
                mo=scrap.production_id
                product=scrap.product_id
                finals=self.env["ya.sale.mo2.finalization"].sudo().search([("batch_id","=",batch.id)])
                if (len(finals)!=1 or not finals.ya_pp2_design_b_snapshot
                        or batch.state!="production_ok" or mo.state!="done"
                        or scrap.state!="draft" or scrap.move_ids
                        or batch.ya_fg_transfer_ids or finals.line_ids.ya_mo2_fg_picking_ids or finals.p3_ids.line_ids.ya_mo2_fg_picking_ids
                        or batch.ya_store_delivery_ids or batch.ya_package_assembly_mo_ids
                        or batch.allocation_ids):
                    raise UserError(_("FG Scrap dapur hanya setelah MO Done dan sebelum transfer Packing."))
                pp2=finals._packing_facts()
                rows=[r for r in pp2["sku_forecasts"] if r["product_id"]==product.id]
                if len(rows)!=1:
                    raise UserError(_("MO Scrap outside frozen forecast."))
                fact=rows[0]
                if mo.ya_packing_batch_line_id:
                    if fact["mo1_id"]!=mo.id or mo.ya_packing_batch_line_id.batch_id!=batch:
                        raise UserError(_("MO1 Scrap linkage mismatch."))
                    planned=fact["preexisting_mo1_qty"]
                else:
                    line=finals.line_ids.filtered(lambda l:l.mo_id.id==mo.id)
                    if not line:
                        line=finals.p3_ids.line_ids.filtered(lambda l:l.mo_id.id==mo.id)
                    if len(line)!=1:
                        raise UserError(_("MO2 Scrap linkage mismatch."))
                    planned=line.qty_mo3 if line._name=="ya.p3.line" else line.qty_mo2
                company=mo.company_id
                location=mo.location_dest_id
                loss=self.env["stock.location"].sudo().search([
                    ("company_id","=",company.id),("usage","=","inventory"),("name","=","Scrap")])
                if (company!=self.env.company or scrap.company_id!=company
                        or len(loss)!=1 or scrap.scrap_location_id!=loss
                        or scrap.location_id!=location or scrap.picking_id or scrap.workorder_id
                        or scrap.should_replenish or scrap.lot_id or scrap.owner_id or scrap.package_id
                        or mo.bom_id.id!=fact["bom_id"]
                        or mo.picking_type_id.id!=fact["kitchen_route"]["picking_type_id"]
                        or location.id!=fact["kitchen_route"]["destination_id"]
                        or mo.location_src_id.id!=fact["kitchen_route"]["source_id"]):
                    raise UserError(_("Invalid FG Scrap route, company or replenishment."))
                excluded=set(x.strip() for x in (self.env["ir.config_parameter"].sudo().get_param(
                    "ya_finished_packing_transfer.exclude_sku_codes","11076") or "").split(",") if x.strip())
                if product.default_code in excluded:
                    raise UserError(_("WIP needs separate Scrap review."))
                try:
                    qty=units(scrap.product_uom_id._compute_quantity(
                        scrap.scrap_qty,product.uom_id,round=False),"FG Scrap Qty",positive=True)
                    proof=read_mo_scrap_proof(mo,planned,pending_scrap_id=scrap.id)
                except (PP1SourceError,ScrapReconciliationError) as exc:
                    raise UserError(str(exc)) from exc
                if qty>proof["net_entitlement"]:
                    raise UserError(_("Scrap exceeds remaining MO finished output."))
                # Serialize exact quants against native concurrent stock updates.
                self.env.flush_all()
                self.env.cr.execute("""SELECT id FROM stock_quant
                    WHERE company_id=%s AND location_id=%s AND product_id=%s
                      AND lot_id IS NULL AND owner_id IS NULL AND package_id IS NULL
                    ORDER BY id FOR UPDATE""",[company.id,location.id,product.id])
                ids=[r[0] for r in self.env.cr.fetchall()]
                quants=self.env["stock.quant"].sudo().browse(ids)
                quants.invalidate_recordset(["quantity","reserved_quantity"])
                physical=sum(quants.mapped("quantity"))
                reserved=sum(quants.mapped("reserved_quantity"))
                if reserved<0 or physical-reserved<qty-1e-7:
                    raise UserError(_("Stok bebas dapur tidak cukup untuk Scrap."))
                super(DesignBFinishedScrap,scrap.with_context(
                    _ya_fg_scrap_post_token=_POST_TOKEN)).do_scrap()
                self.env.invalidate_all()
                after=read_mo_scrap_proof(mo,planned)
                if (scrap.state!="done" or after["scrapped"]!=proof["scrapped"]+qty
                        or after["finished"]!=proof["finished"]):
                    raise UserError(_("Native Scrap reconciliation failed."))
                current=self.env["stock.quant"].sudo().search([
                    ("company_id","=",company.id),("location_id","=",location.id),
                    ("product_id","=",product.id),("lot_id","=",False),
                    ("owner_id","=",False),("package_id","=",False)])
                if (abs(sum(current.mapped("quantity"))-physical+qty)>1e-7
                        or abs(sum(current.mapped("reserved_quantity"))-reserved)>1e-7):
                    raise UserError(_("Native Scrap changed unexpected physical/reserved quantity."))
            return True


class DesignBManufacturingScrapAction(models.Model):
    _inherit="mrp.production"

    def button_scrap(self):
        self.ensure_one()
        action=super().button_scrap()
        if not design_b_enabled(self.env) or self.state!="done":
            return action
        self.check_access("read")
        batch=design_b_batch(self,self.product_id)
        if not batch:
            return action
        if not self.env.user.has_group("stock.group_stock_user"):
            raise UserError(_("Inventory User required for native Scrap."))
        finals=self.env["ya.sale.mo2.finalization"].sudo().search([("batch_id","=",batch.id)])
        if (len(finals)!=1 or not finals.ya_pp2_design_b_snapshot
                or batch.ya_fg_transfer_ids or finals.line_ids.ya_mo2_fg_picking_ids or finals.p3_ids.line_ids.ya_mo2_fg_picking_ids
                or batch.ya_store_delivery_ids or batch.ya_package_assembly_mo_ids
                or batch.allocation_ids):
            raise UserError(_("FG Scrap dapur hanya sebelum transfer Packing."))
        if self.company_id!=self.env.company:
            raise UserError(_("MO Scrap company mismatch."))
        loss=self.env["stock.location"].sudo().search([
            ("company_id","=",self.company_id.id),("usage","=","inventory"),("name","=","Scrap")])
        if len(loss)!=1:
            raise UserError(_("Exactly one dedicated Scrap location required."))
        # Native server action mrp.action_production_order_scrap already
        # invokes this method from the MO form. Preserve the native dialog.
        action["context"]=dict(action["context"],
            default_production_id=self.id,default_product_id=self.product_id.id,
            product_ids=self.product_id.ids,default_product_uom_id=self.product_id.uom_id.id,
            default_location_id=self.location_dest_id.id,default_scrap_location_id=loss.id,
            default_should_replenish=False,
            default_origin='%s / Pengiriman %s %s' % (
                self.picking_type_id.warehouse_id.code, format_ymondd(batch.delivery_date), batch.slot))
        return action
