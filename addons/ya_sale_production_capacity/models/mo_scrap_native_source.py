"""Read-only native proof adapter for Design B finished-goods scrap.

Not registered or called by the production runtime yet. This is a source
gate for subsequent atomic FG integration, not permission to post scrap.
"""
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled
from .pp1_native_sources import require, PP1SourceError
from .mo_scrap_reconciliation_rules import (
    ScrapReconciliationError, reconcile_mo, reconcile_kitchen_sku,
)


def read_mo_scrap_proof(mo, frozen_plan, handoff=None, pending_scrap_id=None):
    """Read native kitchen FG scrap with exact provenance, no stock writes.

    For an existing completed handoff, kitchen scrap must predate receipt.
    PCK loss is not deducted from historical receipt. PCK loss linked to an
    MO requires the existing completed picking and is not kitchen entitlement.
    Non-FG scraps are never used to reduce finished output.
    """
    mo.ensure_one()
    require(design_b_enabled(mo.env),"Wrong database")
    mo=mo.sudo()
    prod=mo.product_id
    wh=mo.picking_type_id.warehouse_id
    src=mo.location_dest_id
    company=mo.company_id
    require(mo.state=="done" and wh and src==wh.lot_stock_id
            and src.usage=="internal" and wh.company_id==company
            and prod.tracking=="none" and prod.is_storable,
            "Invalid native MO finished route: %s"%mo.name)
    planned=mo.product_uom_id._compute_quantity(mo.product_qty,prod.uom_id,round=False)
    require(abs(planned-frozen_plan)<1e-7,"Native MO planned quantity changed")
    finished=mo.move_finished_ids.filtered(lambda m:m.product_id==prod)
    require(bool(finished) and all(m.state=="done" and not m.scrap_id
        and m.production_id==mo and m.company_id==company
        and m.location_dest_id==src for m in finished),"Invalid native finished move")
    actual=sum(m.product_uom._compute_quantity(m.quantity,prod.uom_id,round=False)
               for m in finished)
    pck=mo.env["stock.warehouse"].search([("code","=","PCK"),("company_id","=",company.id)])
    require(len(pck)==1 and pck!=wh,"Invalid PCK")
    if handoff:
        handoff=handoff.sudo()
        handoff.ensure_one()
        require(handoff.state=="done" and handoff.date_done
                and handoff.company_id==company and handoff.location_id==src
                and handoff.location_dest_id==pck.lot_stock_id,
                "Invalid historical FG handoff")
    scraps=mo.env["stock.scrap"].search([("production_id","=",mo.id),("product_id","=",prod.id)])
    proofs=[]
    pck_proofs=[]
    # Detect unlinked stock.move scrap evidence; do not infer loss from
    # physical quantity, which may include other slots' output.
    linked_moves=mo.env["stock.move"].search([("production_id","=",mo.id),
        ("product_id","=",prod.id),("scrap_id","!=",False),("state","=","done")])
    require(set(linked_moves.ids)==set(scraps.filtered(lambda s:s.state=="done").move_ids.ids),
            "Unreconciled native FG scrap links")
    for scrap in scraps:
        # Posting preflight may ignore only the exact current empty Draft.
        if (pending_scrap_id==scrap.id and scrap.state=="draft" and not scrap.move_ids):
            continue
        require(scrap.state=="done","Pending FG scrap: complete or discard Draft before handoff")
        require(scrap.company_id==company and scrap.date_done and not scrap.should_replenish
                and not scrap.lot_id and not scrap.owner_id and not scrap.package_id
                and scrap.scrap_location_id.usage=="inventory"
                and scrap.scrap_location_id.company_id==company
                and scrap.scrap_location_id.name=="Scrap","Invalid native FG scrap identity/location")
        moves=scrap.move_ids
        require(len(moves)==1,"FG scrap requires exactly one native move")
        move=moves[0]
        require(move.state=="done" and move.scrap_id==scrap
                and move.production_id==mo and not move.raw_material_production_id
                and move.company_id==company and move.product_id==prod
                and move.location_id==scrap.location_id
                and move.location_dest_id==scrap.scrap_location_id
                and bool(move.move_line_ids)
                and all(l.location_id==move.location_id and l.location_dest_id==move.location_dest_id
                        and not l.lot_id and not l.owner_id and not l.package_id
                        and not l.result_package_id for l in move.move_line_ids),
                "Native FG scrap movement mismatch")
        qty=move.product_uom._compute_quantity(move.quantity,prod.uom_id,round=False)
        declared=scrap.product_uom_id._compute_quantity(scrap.scrap_qty,prod.uom_id,round=False)
        require(abs(qty-declared)<1e-7 and qty>0,"FG scrap quantity mismatch")
        if scrap.location_id==src:
            require(not scrap.picking_id and (not handoff or scrap.date_done<=handoff.date_done),
                    "Kitchen FG scrap after handoff or unexpected picking")
            require(mo.date_finished and scrap.date_done>=mo.date_finished,
                    "Kitchen FG scrap predates native completion")
            proofs.append((scrap.id,move.id,qty))
        elif scrap.location_id==pck.lot_stock_id:
            require(handoff and scrap.picking_id==handoff and scrap.date_done>=handoff.date_done,
                    "PCK scrap not linked to historical receipt")
            pck_proofs.append((scrap.id,move.id,qty))
        else:
            raise PP1SourceError("FG scrap at unrelated location")
    try:
        result=reconcile_mo(frozen_plan,actual,proofs)
    except ScrapReconciliationError as exc:
        raise PP1SourceError(str(exc)) from exc
    return dict(result,mo_id=mo.id,product_id=prod.id,kitchen_id=wh.id,
                company_id=company.id,kitchen_scrap_proofs=sorted(proofs),
                pck_scrap_proofs=sorted(pck_proofs))


def read_kitchen_scrap_entitlement(mo_rows, env):
    """Aggregate same SKU across waves, then compare against exact free stock."""
    require(design_b_enabled(env),"Wrong database")
    require(bool(mo_rows),"No native MO proof")
    first=mo_rows[0]
    key=(first["company_id"],first["kitchen_id"],first["product_id"])
    require(all((r["company_id"],r["kitchen_id"],r["product_id"])==key for r in mo_rows),
            "Mixed kitchen/company/SKU")
    proof_ids=[p[0] for r in mo_rows for p in r["kitchen_scrap_proofs"]]
    move_ids=[p[1] for r in mo_rows for p in r["kitchen_scrap_proofs"]]
    require(len(set(proof_ids))==len(proof_ids) and len(set(move_ids))==len(move_ids),
            "Duplicate scrap across MOs")
    wh=env["stock.warehouse"].sudo().browse(key[1])
    require(wh.company_id.id==key[0],"Kitchen company mismatch")
    quants=env["stock.quant"].sudo().search([
        ("company_id","=",key[0]),("location_id","=",wh.lot_stock_id.id),
        ("product_id","=",key[2]),("lot_id","=",False),
        ("owner_id","=",False),("package_id","=",False)])
    physical=sum(quants.mapped("quantity"))
    reserved=sum(quants.mapped("reserved_quantity"))
    try:
        return reconcile_kitchen_sku([(r["mo_id"],r) for r in mo_rows],physical,reserved)
    except ScrapReconciliationError as exc:
        raise PP1SourceError(str(exc)) from exc
