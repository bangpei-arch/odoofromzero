"""Read-only Design B final Packing kitchen supply gate, clone only.

Receipts are bounded by the frozen batch identity and native DONE output.
Global free PCK stock is not automatically entitled to this slot.
No claim of complete package availability or recipient allocation.
"""
from collections import defaultdict

from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled
from .pp1_native_sources import require, whole
from .mo_scrap_native_source import read_mo_scrap_proof


def read_fg_picking_receipt(picking,wh,dest,company):
    """Read immutable native incoming moves separately from linked PCK loss.

    Odoo attaches a Scrap move to its source picking. It is an OUTBOUND
    PCK movement, not another kitchen receipt. Only fully proven linked
    Done scrap is accepted; unexpected moves still fail closed.
    """
    picking.ensure_one()
    require(picking.state=="done" and picking.company_id==company
            and picking.date_done and picking.picking_type_id==wh.int_type_id
            and picking.location_id==wh.lot_stock_id
            and picking.location_dest_id==dest,"Native PCK receipt not DONE or route mismatch")
    received=defaultdict(int)
    losses=defaultdict(int)
    loss_proofs=[]
    seen=set()
    for m in picking.move_ids:
        require(m.state=="done" and m.company_id==company and m.picking_id==picking,
                "Native receipt move incomplete")
        q=whole(m.product_uom._compute_quantity(m.quantity,m.product_id.uom_id,round=False),m.id)
        require(q>0,"Nonpositive native FG picking movement")
        pid=m.product_id.id
        if not m.scrap_id:
            require(m.location_id==wh.lot_stock_id and m.location_dest_id==dest,
                    "Native receipt move incomplete")
            received[pid]+=q
            continue
        s=m.scrap_id.sudo()
        require(s.id not in seen and s.state=="done" and s.date_done
                and s.date_done>=picking.date_done and s.picking_id==picking
                and s.company_id==company and s.product_id==m.product_id
                and s.location_id==dest and m.location_id==dest
                and s.scrap_location_id==m.location_dest_id
                and m.location_dest_id.usage=="inventory"
                and m.location_dest_id.company_id==company
                and m.location_dest_id.name=="Scrap"
                and not s.should_replenish and not s.lot_id and not s.owner_id and not s.package_id
                and s.move_ids.ids==[m.id] and bool(m.move_line_ids)
                and all(l.location_id==dest and l.location_dest_id==m.location_dest_id
                        and l.product_id==m.product_id and l.company_id==company
                        and not l.lot_id and not l.owner_id and not l.package_id
                        and not l.result_package_id for l in m.move_line_ids),
                "Invalid linked PCK Scrap proof")
        declared=s.product_uom_id._compute_quantity(s.scrap_qty,m.product_id.uom_id,round=False)
        require(abs(q-declared)<1e-7,"Linked PCK Scrap quantity mismatch")
        seen.add(s.id)
        losses[pid]+=q
        loss_proofs.append(dict(picking_id=picking.id,scrap_id=s.id,move_id=m.id,
                                product_id=pid,qty=q))
    require(bool(received),"No native incoming PCK receipt")
    require(all(pid in received and qty<=received[pid] for pid,qty in losses.items()),
            "Linked PCK Scrap exceeds original receipt")
    return dict(received),dict(losses),sorted(loss_proofs,key=lambda r:r["move_id"])


def read_final_packing_kitchen_supply(batch):
    batch.ensure_one()
    env = batch.env
    require(design_b_enabled(env), "Wrong database")
    require(env.user.has_group("ya_store_ro.group_ya_packing_admin"),
            "Packing Admin required")
    lock_ro_slot(env.cr,batch.delivery_date,batch.slot)
    env.invalidate_all()
    require(batch.state=="production_ok", "PP1 not released")
    pp1=batch._ya_pp1_frozen_facts()
    require(pp1["company_id"]==env.company.id,"Company mismatch")
    finals=env["ya.sale.mo2.finalization"].sudo().search([("batch_id","=",batch.id)])
    require(len(finals)==1,"PP2 must be finalized")
    final=finals[0]
    pp2=final._packing_facts()
    require(not (batch.ya_store_delivery_ids or batch.ya_package_assembly_mo_ids
                 or batch.allocation_ids),"Final Packing already started")
    pck=env["stock.warehouse"].sudo().search([
        ("code","=","PCK"),("company_id","=",env.company.id)])
    require(len(pck)==1 and pck.lot_stock_id.usage=="internal","Invalid PCK")
    dest=pck.lot_stock_id
    forecasts={r["product_id"]:r for r in pp2["sku_forecasts"]}
    require(len(forecasts)==len(pp2["sku_forecasts"]),"Duplicate PP2 SKU")
    excluded=set(x.strip() for x in (env["ir.config_parameter"].sudo().get_param(
        "ya_finished_packing_transfer.exclude_sku_codes","11076") or "").split(",") if x.strip())
    receipts=defaultdict(int)
    proofs=[]
    scrap_proofs=[]
    pck_losses=defaultdict(int)
    pck_loss_proofs=[]
    def output(mo,fact,qty,handoff):
        product=mo.product_id
        route=fact["kitchen_route"]
        require(product.id==fact["product_id"] and mo.state=="done"
                and mo.company_id==env.company and mo.bom_id.id==fact["bom_id"]
                and mo.picking_type_id.id==route["picking_type_id"]
                and mo.picking_type_id.warehouse_id.id==route["warehouse_id"]
                and mo.location_dest_id.id==route["destination_id"]
                and mo.location_src_id.id==route["source_id"],"Native MO not DONE or route mismatch")
        require(product.default_code not in excluded and product.tracking=="none",
                "WIP/tracked product needs separate Packing review")
        require(whole(mo.product_uom_id._compute_quantity(mo.product_qty,product.uom_id,round=False),mo.id)==qty,
                "Native MO planned quantity changed")
        moves=mo.move_finished_ids.filtered(lambda m:m.product_id==product)
        require(bool(moves) and all(m.state=="done" and m.location_dest_id==mo.location_dest_id
                for m in moves),"Native MO finished moves incomplete")
        actual=whole(sum(m.product_uom._compute_quantity(m.quantity,product.uom_id,round=False)
                    for m in moves),mo.id)
        # The frozen PP1/PP2 plan was checked above. Finished yield may
        # differ in either direction; receipt must match native Done output.
        # Stock availability/slot entitlement remains a separate hard gate.
        require(actual>0,"Native MO Done without positive finished output")
        proof=read_mo_scrap_proof(mo,qty,handoff)
        require(proof["finished"]==actual,"Native output proof mismatch")
        if proof["scrapped"] or proof["pck_scrap_proofs"]:
            # Canonical JSON-compatible evidence for the review digest.
            for key in ("kitchen_scrap_proofs","pck_scrap_proofs"):
                proof[key]=[list(p) for p in proof[key]]
            scrap_proofs.append(proof)
        return proof["net_entitlement"]
    def picking_qty(picking,wh):
        received,losses,evidence=read_fg_picking_receipt(picking,wh,dest,env.company)
        for pid,qty in losses.items():
            pck_losses[pid]+=qty
        pck_loss_proofs.extend(evidence)
        return received
    # Canonical MO1 picking is per batch/kitchen, not per MO.
    groups=defaultdict(dict)
    for row in batch.line_ids:
        pid=row.product_id.id
        fact=forecasts[pid]
        mo=row.mo_id
        require(mo.ya_packing_batch_line_id==row and fact["mo1_id"]==mo.id,
                "MO1 linkage mismatch")
        wh=mo.picking_type_id.warehouse_id
        handoff=batch.ya_fg_transfer_ids.filtered(lambda p:p.ya_fg_kitchen_id==wh)
        require(len(handoff)<=1,"Duplicate MO1 picking")
        qty=output(mo,fact,fact["preexisting_mo1_qty"],handoff)
        if qty:
            require(pid not in groups[wh.id],"Duplicate MO1 product")
            groups[wh.id][pid]=qty
    require(set(batch.line_ids.mapped("product_id").ids)==
            {pid for pid,f in forecasts.items() if f["preexisting_mo1_qty"]>0},
            "MO1 membership mismatch")
    require(len(batch.ya_fg_transfer_ids)==len(groups),"MO1 kitchen PCK receipts incomplete")
    seen=set()
    for picking in batch.ya_fg_transfer_ids:
        wh=picking.ya_fg_kitchen_id
        require(wh.id in groups and wh.id not in seen and not picking.ya_mo2_fg_release_line_id,
                "MO1 receipt linkage mismatch")
        seen.add(wh.id)
        actual=picking_qty(picking,wh)
        require(actual==groups[wh.id],"MO1 receipt differs from DONE output")
        for pid,qty in actual.items():
            receipts[pid]+=qty
            proofs.append(dict(wave="MO1",picking_id=picking.id,product_id=pid,qty=qty))
    for line in [*final.line_ids, *final.p3_ids.line_ids]:
        third=line._name=="ya.p3.line"
        link="ya_mo3_fg_release_line_id" if third else "ya_mo2_fg_release_line_id"
        pid=line.product_id.id
        fact=forecasts[pid]
        picking=line.ya_mo2_fg_picking_ids
        require(len(picking)<=1,"Duplicate MO2 picking")
        qty=output(line.mo_id,fact,line.qty_mo3 if third else line.qty_mo2,picking)
        if not qty:
            require(not picking,"Unexpected picking for zero MO2 net")
            continue
        require(len(picking)==1 and not picking.ya_fg_batch_id
                and picking[link]==line,"MO2 PCK receipt missing")
        require(picking_qty(picking,line.mo_id.picking_type_id.warehouse_id)=={pid:qty},
                "MO2 receipt differs from DONE output")
        receipts[pid]+=qty
        proofs.append(dict(wave="MO3" if third else "MO2",picking_id=picking.id,product_id=pid,qty=qty))
    require(bool(proofs),"No positive native PCK receipt; all-zero handoff not released")
    rows=[]
    for pid,fact in sorted(forecasts.items()):
        product=env["product.product"].sudo().browse(pid)
        quants=env["stock.quant"].sudo().search([
            ("company_id","=",env.company.id),("location_id","=",dest.id),
            ("product_id","=",pid),("lot_id","=",False),
            ("owner_id","=",False),("package_id","=",False)])
        physical=whole(sum(quants.mapped("quantity")),pid)
        reserved=whole(sum(quants.mapped("reserved_quantity")),pid)
        require(physical>=reserved,"Invalid PCK physical/reserved")
        free=physical-reserved
        # This is only an upper bound. A different slot may also have
        # prior claims on fungible unreserved units; no reservation here.
        # A linked PCK scrap belongs to the receipt it explicitly references.
        # Free stock already reflects the loss; apply independent ceilings,
        # never subtract it a second time from physical/free stock.
        remaining=receipts[pid]-pck_losses[pid]
        require(remaining>=0,"Negative remaining receipt")
        rows.append(dict(product_id=pid,sku=product.default_code,
                         mo1_mo2_received_qty=receipts[pid],pck_physical=physical,
                         pck_reserved=reserved,pck_free=free,
                         slot_supply_upper_bound=min(remaining,free),
                         confirmed_so_qty=fact["confirmed_so_qty"],
                         original_ro_package_qty=fact["original_ro_package_qty"],
                         original_ro_store_qty=fact["original_ro_store_qty"]))
        if pck_losses[pid]:
            rows[-1].update(pck_linked_scrapped_qty=pck_losses[pid],
                            remaining_receipt_qty=remaining)
    result=dict(batch_id=batch.id,finalization_id=final.id,
                delivery_date=str(batch.delivery_date),slot=batch.slot,pck_id=pck.id,
                rows=rows,receipt_proofs=sorted(proofs,key=lambda r:(r["wave"],r["picking_id"],r["product_id"])),
                preview_only=True,cross_slot_claims_not_reconciled=True,
                package_pck_components_not_verified=True,no_allocation_or_reservation=True)
    if scrap_proofs:
        result["scrap_proofs"]=sorted(scrap_proofs,key=lambda r:r["mo_id"])
    if pck_loss_proofs:
        result["pck_scrap_proofs"]=sorted(pck_loss_proofs,key=lambda r:r["move_id"])
    return result
