"""Advisory, non-stored quotation display. No booking or SQL fence writes.

Uses the same kitchen expansion as Confirm, including Paket components.
Numbers are a snapshot, refreshed on field changes or browser reload.
"""
from collections import defaultdict
from markupsafe import Markup
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled
from .pp1_native_sources import read_pp1_sources, require
from .consolidation_cutoff_gate import current_clock
from .pp1_design_b_rules import plan_pp1
from .mo2_owner_so_first_rules import plan_so_first_only


def note(text, kind="info"):
    return Markup('<div class="alert alert-{} py-2 mb-2" role="alert">{}</div>').format(kind,text)


def table(headers, rows):
    head=Markup("").join(Markup('<th scope="col">{}</th>').format(h) for h in headers)
    body=Markup("").join(Markup("<tr>{}</tr>").format(Markup("").join(
        Markup('<td class="{}">{}</td>').format(
            "text-danger fw-bold" if headers[i]=="Status" and v in ("Melebihi Max","Ditutup")
            else "text-success fw-bold" if headers[i]=="Status" and v=="Tanpa tambah produksi"
            else "text-warning fw-bold" if headers[i]=="Status" and v=="Tambah produksi"
            else "text-end" if isinstance(v,(int,float)) else "",v)
        for i,v in enumerate(row))) for row in rows)
    return Markup('<div class="table-responsive"><table class="table table-sm table-bordered align-middle mb-2"><thead><tr>{}</tr></thead><tbody>{}</tbody></table></div>').format(head,body)


class SaleOrderCapacityDisplay(models.Model):
    _inherit="sale.order"

    ya_capacity_display=fields.Html(string="Kapasitas Produksi",compute="_compute_ya_capacity_display",
        compute_sudo=False,readonly=True,store=False)

    @api.depends("ya_is_capacity_so","state","ya_delivery_date","ya_slot","company_id",
                 "order_line.product_id","order_line.product_uom_qty","order_line.product_uom_id",
                 "order_line.display_type","order_line.is_downpayment","order_line.name")
    def _compute_ya_capacity_display(self):
        for order in self:
            order.ya_capacity_display=False
            if (not design_b_enabled(order.env) or not order.ya_is_capacity_so
                    or order.state not in ("draft","sent")
                    or not order.env.user.has_group("sales_team.group_sale_salesman")):
                continue
            if not order.ya_delivery_date or not order.ya_slot:
                order.ya_capacity_display=note("Pilih Tanggal Kirim dan Slot Kirim terlebih dahulu.")
                continue
            if not order.order_line.filtered(lambda l:l.product_id and not l.display_type and not l.is_downpayment and not l._is_global_discount()):
                order.ya_capacity_display=note("Pilih produk dan masukkan Qty untuk melihat kapasitas.")
                continue
            try:
                order.ya_capacity_display=order._ya_draft_capacity_display()
            except (UserError,ValueError) as exc:
                order.ya_capacity_display=note(str(exc),"warning")

    def _ya_draft_capacity_display(self):
        self.ensure_one()
        require(self.company_id==self.env.company,"Periksa perusahaan Sales Order.")
        day,slot=self.ya_delivery_date,self.ya_slot
        clock=current_clock(self.env,day,slot)
        domain=[("delivery_date","=",day),("slot","=",slot)]
        preview=self._ya_prepare_capacity_confirm_readonly(day,slot,display_only=True)
        ledger=self.env["ya.sale.capacity.reservation"].sudo().search(domain)
        confirmed=self.env["sale.order"].sudo().search([
            ("ya_is_capacity_so","=",True),("ya_delivery_date","=",day),
            ("ya_slot","=",slot),("state","in",["sale","done"])])
        require(set(confirmed.ids)==set(ledger.mapped("order_id").ids),
                "Data SO dan reservasi tidak cocok; perlu rekonsiliasi.")
        used=defaultdict(int)
        for r in ledger:
            require(r.order_id.company_id==self.company_id and r.qty_required>0
                    and r.product_id==r.planning_line_id.product_id
                    and r.planning_line_id.planning_id.state=="published"
                    and r.planning_line_id.planning_id.delivery_date==day
                    and r.planning_line_id.planning_id.slot==slot,
                    "Data reservasi kapasitas tidak konsisten.")
            used[r.planning_line_id.id]+=r.qty_required
        batch=self.env["ya.packing.batch"].sudo().search(domain)
        require(len(batch)<=1,"Batch Packing ganda; perlu rekonsiliasi.")
        p3base={}
        reserve_only=False
        closed=not clock["so_admission_allowed"]
        if batch:
            require(batch.ya_pp1_design_b_snapshot and batch.state=="production_ok",
                    "Batch lama belum direkonsiliasi dengan Fase 2.")
            facts=batch._ya_pp1_frozen_facts()
            require(facts["company_id"]==self.company_id.id,"Perusahaan batch tidak cocok.")
            final=self.env["ya.sale.mo2.finalization"].sudo().search([("batch_id","=",batch.id)])
            if final:
                from .p3 import available as p3_open
                from .p3_rules import plan, reserve
                closed=not p3_open(final,clock)
                reserve_only=bool(final.p3_ids)
                if not closed:
                    # Advisory draft reads must not advance the slot transaction fence.
                    released=final._packing_facts()
                    p3base={r["product_id"]:dict(r) for r in released["sku_forecasts"]}
                    if not reserve_only:
                        for row in p3base.values():
                            row["preexisting_mo2_qty"]=row["mo2_increment_due_to_so_only"]
                        for entry in ledger:
                            target=p3base.setdefault(entry.product_id.id,{})
                            target["mo3_qty"]=target.get("mo3_qty",0)+entry.p3_increment
            closed=closed or bool(batch.ya_store_delivery_ids or batch.ya_package_assembly_mo_ids or batch.ya_fg_transfer_ids)
        else:
            facts=read_pp1_sources(self.env,day,slot,self.company_id)
        base={r["product_id"]:r for r in facts["sku_forecasts"]}
        show_bd=any(base.get(item["product_id"],{}).get("bd_requested",0) for item in preview["capacity"])
        rows=[]
        allocation_rows=[]
        for r in preview["capacity"]:
            product=self.env["product.product"].browse(r["product_id"])
            prior=used[r["planning_line_id"]]
            maximum=r["published_max"]
            draft=r["new_qty"]
            remaining=maximum-prior-draft
            ro=base.get(product.id,{})
            pkg=ro.get("original_ro_package_qty",0)
            store=ro.get("original_ro_store_qty",0)
            common=dict(original_ro_package_qty=pkg,original_ro_store_qty=store,
                        published_max=maximum)
            # Reuse the existing SO-first forecast; never subtract raw RO
            # from the available SO quantity or add RO twice.
            if batch:
                qty1=ro.get("forecast_mo1_qty",0)
                native=batch.line_ids.filtered(lambda line:line.product_id==product)
                require(len(native)==int(qty1>0),"MO1 tidak sesuai snapshot; perlu rekonsiliasi.")
                if native:
                    mo=native.mo_id
                    require(mo and mo.state not in ("draft","cancel") and mo.product_id==product
                            and abs(mo.product_uom_id._compute_quantity(
                                mo.product_qty,product.uom_id,round=False)-qty1)<1e-9,
                            "MO1 berubah atau dibatalkan; perlu rekonsiliasi.")
                def forecast(so):
                    if final and not closed:
                        prev=p3base.get(product.id,{})
                        return plan(so,qty1,prev.get("preexisting_mo2_qty",0),r["bom_output"],
                                    maximum,pkg,store,prev.get("mo3_qty",0))
                    return plan_so_first_only(confirmed_so_qty=so,existing_mo1_output=qty1,
                        existing_mo2_output=0,kitchen_bom_output=r["bom_output"],**common)
                output_key="forecast_total_output"
                surplus_key="theoretical_extra_not_automatically_allocated"
            else:
                def forecast(so):
                    return plan_pp1(confirmed_so_qty=so,bom_output=r["bom_output"],
                                    bd_qty=ro.get("bd_requested",0),**common)
                output_key="forecast_mo1_qty"
                surplus_key="forecast_unallocated_surplus"
            before=forecast(prior)
            out=before[output_key]
            pkg_before=before["forecast_ro_package_covered"]
            store_before=before["forecast_ro_store_covered"]
            surplus=before[surplus_key]
            available=maximum-prior
            require(available==maximum-out+pkg_before+store_before+surplus,
                    "Komponen kapasitas tidak seimbang.")
            if reserve_only and not closed:
                available=reserve(p3base.get(product.id),prior,final._p3_losses(product))
                remaining=available-draft
            # An invalid/closed draft must not show a fabricated after-allocation.
            after=forecast(prior+draft) if not closed and remaining>=0 else None
            status=("Ditutup" if closed else "Cadangan kurang" if reserve_only and remaining<0 else "Melebihi Max" if remaining<0 else
                    "Tanpa tambah produksi" if after[output_key]==out else "Tambah produksi")
            label=product.display_name+" ("+product.uom_id.name+")"
            rows.append((label,maximum,prior,store_before,
                         0 if closed else available,draft,remaining if not closed else "—",status))
            def transition(key):
                return "%s → %s"%(before[key],after[key]) if after is not None else "%s → —"%before[key]
            details=(label,transition(output_key),maximum-out,
                     pkg,transition("forecast_ro_package_covered"),store,
                     transition("forecast_ro_store_covered"))
            if show_bd:
                if batch:
                    # Historical PP1 contribution is already in MO1, never add it again.
                    details+=(ro.get("bd_included",0),)
                else:
                    # Other SKUs in a mixed quotation may have no BD at all.
                    for projection in (before,after):
                        if projection is not None:
                            projection.setdefault("bd_included",0)
                            projection.setdefault("rounding_surplus",projection[surplus_key])
                    details+=(transition("bd_included"),transition("rounding_surplus"))
            allocation_rows.append(details+(transition(surplus_key),))
        result=note("SO dapat mengambil sisa jatah RO tanpa menambah produksi. "
                    "Tersedia SO = sisa kapasitas produksi + sisa jatah RO Paket + sisa jatah RO Toko + surplus. "
                    "Angka adalah proyeksi per SKU, bukan stok fisik.")
        if show_bd:
            result=note("Tersedia SO = sisa kapasitas produksi + jatah RO Paket dan RO Toko + total cadangan. "
                        + ("BD saat PP1 sudah masuk MO1. Total cadangan menunjukkan sisa proyeksi saat ini."
                           if batch else "Total cadangan = BD masuk MO1 + surplus pembulatan resep.")
                        + " Semua angka merupakan proyeksi.")
        if reserve_only:
            result=note("P3 sudah terbit. Tersedia SO hanya mencakup cadangan tanpa produksi tambahan.")
        if clock["special_cutoff_id"]:
            result+=note("Special Cutoff berlaku untuk tanggal dan slot ini.")
        if not clock["ro_closed"]:
            result+=note("RO belum ditutup; permintaan masih dapat bertambah.")
        if closed:
            result+=note("Penerimaan SO untuk jadwal ini telah ditutup. Jatah dan produksi di bawah adalah proyeksi historis, bukan stok yang bisa dijual.","warning")
        result+=table(("SKU / Nama Produk","Planning Max","SO Confirmed","Sisa Jatah RO Toko",
            "Tersedia SO","SO Ini","Sisa SO Setelah","Status"),rows)
        result+=Markup("<h5>Rincian Kapasitas dan Jatah RO</h5>")
        headers=("SKU / Nama Produk","Produksi sebelum → sesudah","Sisa Kapasitas Produksi",
                 "Permintaan RO Paket","Jatah RO Paket sebelum → sesudah","Permintaan RO Toko",
                 "Jatah RO Toko sebelum → sesudah")
        if show_bd:
            headers+=(("BD saat PP1",) if batch else ("BD masuk MO1 (awal → akhir)", "Surplus resep (awal → akhir)"))
        result+=table(headers+(("Total cadangan (awal → akhir)" if show_bd else "Surplus sebelum → sesudah"),),
                      allocation_rows)
        if preview["package_qty"]:
            result+=note("Paket dihitung berdasarkan kebutuhan komponen dapur; stok komponen PCK belum diverifikasi.")
        return result
