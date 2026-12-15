"""Report-only snapshots; never create or update native business documents."""
from collections import defaultdict, Counter
from math import isfinite
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL, float_compare
from odoo.addons.ya_store_ro.models.date_labels import format_ymondd
from odoo.addons.ya_sale_production_capacity.models.final_packing_proposal_rules import source_digest
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled
from .integrated_ro_source import read_integrated_rows

_TOKEN = object()
_GROUPS = ("ya_store_ro.group_ya_packing_admin", "mrp.group_mrp_manager", "stock.group_stock_manager")


def _source_error():
    raise UserError(_("Integritas sumber DO/Receipt tidak valid. Hubungi administrator; laporan tidak dibuat."))


def _actual(picking):
    totals = defaultdict(float)
    picking.move_ids.check_access("read")
    for m in picking.move_ids:
        if m.state == "cancel":
            continue
        if m.state != "done" or m.picking_id != picking or m.company_id != picking.company_id:
            _source_error()
        if m.scrap_id:
            continue
        if m.location_id != picking.location_id or m.location_dest_id != picking.location_dest_id:
            _source_error()
        m.product_id.check_access("read")
        qty = m.product_uom._compute_quantity(m.quantity, m.product_id.uom_id, round=False)
        if not isfinite(qty) or qty < 0:
            _source_error()
        totals[m.product_id.id] += qty
    return dict(totals)


class StoreReceiptDifference(models.TransientModel):
    _name = "ya.store.receipt.difference"
    _description = "Evaluasi Pemenuhan RO Toko"
    _rec_name = "product_id"
    _order = "delivery_date desc, slot, store_id, product_id, id"
    _transient_max_hours = 4

    company_id = fields.Many2one("res.company", required=True, readonly=True)
    delivery_date = fields.Date(string="Tanggal Kirim", required=True, readonly=True)
    delivery_date_label = fields.Char(string="Tanggal Kirim", compute="_compute_delivery_date_label")
    slot = fields.Selection([("S1", "S1"), ("S2", "S2"), ("S3", "S3")], required=True, readonly=True)
    store_id = fields.Many2one("stock.warehouse", string="Toko", required=True, readonly=True)
    product_id = fields.Many2one("product.product", string="Produk", required=True, readonly=True)
    uom_id = fields.Many2one("uom.uom", string="Satuan", required=True, readonly=True)
    qty_ro = fields.Float(string="Qty RO", digits="Product Unit", readonly=True, aggregator="sum")
    qty_allocated = fields.Float(string="Qty Alokasi", digits="Product Unit", readonly=True, aggregator=None)
    allocation_known = fields.Boolean(readonly=True)
    sent_known = fields.Boolean(readonly=True)
    received_known = fields.Boolean(readonly=True)
    delta_ro = fields.Float(string="Selisih RO", digits="Product Unit", readonly=True, aggregator="sum")
    delta_distribution = fields.Float(string="Selisih Distribusi", digits="Product Unit", readonly=True, aggregator="sum")
    report_status = fields.Selection([
        ("BELUM_ALOKASI","Belum Alokasi"),
        ("BELUM_TERBIT_DO","Belum Terbit DO"),
        ("TIDAK_DIALOKASIKAN","Tidak Dialokasikan"),
        ("DO_BATAL","DO Batal"),
        ("BELUM_KIRIM","Belum Kirim"),
        ("RECEIPT_BATAL","Receipt Batal"),
        ("BELUM_TERIMA","Belum Terima"),
        ("SELESAI","Selesai"),
    ], string="Status", readonly=True)
    qty_sent = fields.Float(string="Qty Kirim", digits="Product Unit", readonly=True, aggregator="sum")
    qty_received = fields.Float(string="Qty Terima", digits="Product Unit", readonly=True, aggregator="sum")
    qty_difference = fields.Float(string="Selisih", digits="Product Unit", readonly=True, aggregator=None)
    dispatch_id = fields.Many2one("stock.picking", string="DO", readonly=True)
    receipt_id = fields.Many2one("stock.picking", string="Receipt", readonly=True)
    dispatch_done_at = fields.Datetime(string="Waktu Kirim Aktual", readonly=True)
    receipt_done_at = fields.Datetime(string="Waktu Terima Aktual", readonly=True)

    # The same row grain feeds List and native Pivot. Suppress quantities
    # when the group mixes different SKUs, UoMs, or companies; a partial
    # period is not a known actual total. Keep a genuine numeric zero.
    _ya_pivot_known = {
        "qty_ro": (),
        "qty_sent": ("sent_known",),
        "qty_received": ("received_known",),
        "delta_ro": ("sent_known",),
        "delta_distribution": ("sent_known", "received_known"),
    }

    def _read_group_select(self, aggregate_spec, query):
        expression = super()._read_group_select(aggregate_spec, query)
        field, sep, function = aggregate_spec.partition(":")
        if field not in self._ya_pivot_known or not sep:
            return expression
        if function != "sum":
            return expression
        conditions = [
            SQL("COUNT(DISTINCT %s) = 1", self._field_to_sql(self._table, name, query))
            for name in ("product_id", "uom_id", "company_id")
        ]
        conditions.extend(
            SQL("BOOL_AND(COALESCE(%s, FALSE))", self._field_to_sql(self._table, name, query))
            for name in self._ya_pivot_known[field]
        )
        return SQL("CASE WHEN %s THEN %s ELSE NULL END", SQL(" AND ").join(conditions), expression)

    @api.model
    @api.readonly
    def formatted_read_grouping_sets(self, domain, grouping_sets, aggregates=(), *, order=None):
        self._check_report_access()
        groups = super().formatted_read_grouping_sets(
            domain, grouping_sets, aggregates, order=order)
        # Odoo converts SQL NULL aggregates to Python False. Native pivot
        # displays a missing key as an empty cell and exports it blank.
        # Do not remove numeric 0 (False == 0, but False is not numeric 0).
        specs = {name + ":sum" for name in self._ya_pivot_known}
        for grouping in groups:
            for row in grouping:
                for spec in specs.intersection(row):
                    if row[spec] is False or row[spec] is None:
                        del row[spec]
        return groups

    @api.depends('delivery_date')
    def _compute_delivery_date_label(self):
        for row in self:
            row.delivery_date_label = format_ymondd(row.delivery_date)

    @api.model
    def _check_report_access(self):
        if (not design_b_enabled(self.env) or not self.env.user.has_group("stock.group_stock_user")
                or not any(self.env.user.has_group(g) for g in _GROUPS)):
            raise AccessError(_("Akses Reporting YA memerlukan role yang berwenang dan Inventory User."))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_report_access()
        if self.env.context.get("_ya_receipt_report_token") is not _TOKEN:
            raise AccessError(_("Data laporan hanya dapat dihasilkan dari dokumen native."))
        if any(v.get("company_id") != self.env.company.id for v in vals_list):
            raise AccessError(_("Company laporan tidak sesuai."))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_("Laporan tidak dapat diedit."))

    @api.model
    def _read_source_rows(self):
        self._check_report_access()
        company = self.env.company
        P = self.env["stock.picking"]
        W = self.env["stock.warehouse"]
        # Sudo only for protected release metadata and membership, as in
        # existing delivery navigation. Every native document is read as actor.
        distributions = self.env["ya.final.packing.distribution"].sudo().search([
            ("release_id.company_id", "=", company.id)])
        approved = {}
        customers = set(distributions.mapped("customer_ids").ids)
        for dist in distributions:
            for ident in dist.dispatch_ids.ids:
                if ident in approved or ident in customers:
                    _source_error()
                approved[ident] = dist
        visible = P.search([("id", "in", list(approved)),
                            ("company_id", "=", company.id)])
        pck = W.search([("code", "=", "PCK"), ("company_id", "=", company.id)])
        if visible and len(pck) != 1:
            _source_error()
        rows, counts = [], Counter()
        for dispatch in visible:
            counts["visible_dispatch"] += 1
            rel = approved[dispatch.id].release_id
            batch = rel.batch_id
            review = rel.review_id
            evidence = review.evidence or {}
            store = dispatch.ya_store_warehouse_id
            if (not batch or not batch.delivery_date or batch.slot not in ("S1", "S2", "S3")
                    or review.batch_id != batch or review.company_id != rel.company_id
                    or review.evidence_digest != rel.evidence_digest
                    or source_digest(evidence) != review.evidence_digest
                    or "demand" not in evidence or source_digest(evidence["demand"]) != review.source_digest
                    or rel.company_id.id != company.id or not store
                    or store.company_id != company or store == pck
                    or dispatch.ya_store_batch_id.id != batch.id
                    or dispatch.ya_store_stage != "dispatch" or dispatch.ya_source_dispatch_id
                    or dispatch.picking_type_id != pck.out_type_id
                    or dispatch.location_id != pck.lot_stock_id
                    or dispatch.location_dest_id.usage != "transit"
                    or dispatch.location_dest_id.name != "Inter-warehouse transit"
                    or (dispatch.location_dest_id.company_id and dispatch.location_dest_id.company_id != company)):
                _source_error()
            # Only use sudo for linked IDs so a hidden or anomalous receipt
            # cannot be misreported as a zero receipt.
            linked = P.sudo().search([("ya_source_dispatch_id", "=", dispatch.id)])
            if len(linked) > 1:
                _source_error()
            receipt = P.search([("id", "in", linked.ids), ("company_id", "=", company.id)])
            if linked and not receipt:
                counts["receipt_not_visible"] += 1
                continue
            if receipt and (receipt.ya_store_stage != "receipt"
                    or receipt.ya_store_batch_id.id != batch.id or receipt.ya_store_warehouse_id != store
                    or receipt.picking_type_id != store.in_type_id
                    or receipt.location_id != dispatch.location_dest_id
                    or receipt.location_dest_id != store.lot_stock_id):
                _source_error()
            if dispatch.state != "done":
                if receipt and receipt.state == "done":
                    _source_error()
                counts["dispatch_not_done"] += 1
                continue
            if not receipt:
                _source_error()
            if receipt.state != "done":
                counts["receipt_not_done"] += 1
                continue
            if not dispatch.date_done or not receipt.date_done or receipt.date_done < dispatch.date_done:
                _source_error()
            sent, received = _actual(dispatch), _actual(receipt)
            if not any(q > 0 for q in sent.values()):
                _source_error()
            counts["completed_pairs"] += 1
            for pid in sorted(set(sent) | set(received)):
                product = self.env["product.product"].browse(pid)
                product.check_access("read")
                a, b = sent.get(pid, 0.0), received.get(pid, 0.0)
                comparison = float_compare(a, b, precision_rounding=product.uom_id.rounding)
                if comparison < 0:
                    _source_error()
                if comparison == 0:
                    counts["exact_match_rows"] += 1
                    continue
                rows.append(dict(company_id=company.id, delivery_date=batch.delivery_date, slot=batch.slot,
                    store_id=store.id, product_id=pid, uom_id=product.uom_id.id,
                    qty_sent=a, qty_received=b, qty_difference=a-b,
                    dispatch_id=dispatch.id, receipt_id=receipt.id,
                    dispatch_done_at=dispatch.date_done, receipt_done_at=receipt.date_done))
        return rows, dict(counts)

    @api.model
    def _read_integrated_rows(self):
        self._check_report_access()
        return read_integrated_rows(self.env, _actual)

    @api.model
    def action_open_report(self):
        self._check_report_access()
        rows, _counts = self._read_integrated_rows()
        # A fresh per-user transient snapshot on every menu open. No native
        # business writes. Old snapshots expire by native transient vacuum.
        result = self.with_context(_ya_receipt_report_token=_TOKEN).create(rows) if rows else self.browse()
        action = self.env.ref("ya_capacity_reporting.action_store_receipt_difference").sudo().read()[0]
        action["domain"] = [("id", "in", result.ids)]
        return action

    def _open_native(self, field):
        self.ensure_one()
        self._check_report_access()
        self.check_access("read")
        if self.company_id != self.env.company:
            raise AccessError(_("Company laporan tidak sesuai."))
        doc = self[field]
        if not doc:
            raise UserError(_("Dokumen belum tersedia."))
        doc.check_access("read")
        return dict(type="ir.actions.act_window", name=doc.name, res_model="stock.picking",
                    res_id=doc.id, view_mode="form", target="current")

    def action_open_dispatch(self):
        return self._open_native("dispatch_id")

    def action_open_receipt(self):
        return self._open_native("receipt_id")
