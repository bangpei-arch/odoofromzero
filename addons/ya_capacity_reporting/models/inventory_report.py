"""Temporary read-only material analysis; no business document mutations."""
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL
from odoo.addons.ya_store_ro.models.date_labels import format_ymondd
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled
from .inventory_source import read_inventory_rows

_TOKEN=object()
_GROUPS=("ya_store_ro.group_ya_packing_admin","mrp.group_mrp_manager","stock.group_stock_manager")

class InventoryMaterialReport(models.TransientModel):
    _name="ya.inventory.material.report"
    _description="Evaluasi Material Produksi"
    _rec_name="product_id"
    _order="delivery_date desc, slot, warehouse_id, product_id, stage, id"
    _transient_max_hours=4

    company_id=fields.Many2one("res.company",required=True,readonly=True)
    batch_id=fields.Many2one("ya.packing.batch",readonly=True,required=True)
    delivery_date=fields.Date(string="Tanggal Kirim",readonly=True,required=True)
    delivery_date_label=fields.Char(string="Tanggal Kirim",compute="_compute_delivery_date_label")
    slot=fields.Selection([("S1","S1"),("S2","S2"),("S3","S3")],readonly=True,required=True)
    stage=fields.Selection([("mr1","MR1"),("mr2","MR2")],string="Tahap",readonly=True,required=True)
    mode=fields.Selection([("full","Full Requirement"),("shortage","Shortage Requirement")],string="Metode",readonly=True)
    source_id=fields.Many2one("stock.warehouse",string="Gudang Asal",readonly=True,required=True)
    warehouse_id=fields.Many2one("stock.warehouse",string="Gudang Tujuan",readonly=True,required=True)
    product_id=fields.Many2one("product.product",string="Bahan",readonly=True,required=True)
    uom_id=fields.Many2one("uom.uom",string="Satuan",readonly=True,required=True)
    qty_required=fields.Float(string="Kebutuhan MO",digits="Product Unit",readonly=True,aggregator="sum")
    qty_requested=fields.Float(string="Permintaan Transfer",digits="Product Unit",readonly=True,aggregator="sum")
    qty_transferred=fields.Float(string="Aktual Transfer",digits="Product Unit",readonly=True,aggregator="sum")
    qty_consumed=fields.Float(string="Aktual Pakai",digits="Product Unit",readonly=True,aggregator="sum")
    delta_transfer=fields.Float(string="Selisih Transfer",digits="Product Unit",readonly=True,aggregator="sum")
    delta_consumption=fields.Float(string="Selisih Pakai vs Rencana",digits="Product Unit",readonly=True,aggregator="sum")
    transfer_known=fields.Boolean(readonly=True)
    consumption_known=fields.Boolean(readonly=True)
    transfer_status=fields.Selection([("zero","Tidak Perlu Transfer"),("done","Done"),("cancel","Batal"),("pending","Belum Transfer")],string="Status Transfer",readonly=True)
    consumption_status=fields.Selection([("done","Done"),("pending","Belum Selesai"),("review","Perlu Review")],string="Status MO",readonly=True)
    report_status=fields.Selection([("done","Selesai"),("transfer_pending","Belum Transfer"),("consumption_pending","Belum Selesai MO"),("review","Perlu Review")],string="Status",readonly=True)
    picking_id=fields.Many2one("stock.picking",string="Internal Transfer",readonly=True)
    mo_ids=fields.Many2many("mrp.production",string="MO",readonly=True)

    _ya_pivot_known = {
        "qty_required": (),
        "qty_requested": (),
        "qty_transferred": ("transfer_known",),
        "qty_consumed": ("consumption_known",),
        "delta_transfer": ("transfer_known",),
        "delta_consumption": ("consumption_known",),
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

    @api.depends("delivery_date")
    def _compute_delivery_date_label(self):
        for row in self:
            row.delivery_date_label=format_ymondd(row.delivery_date)

    @api.model
    def _check_report_access(self):
        if (not design_b_enabled(self.env) or not self.env.user.has_group("stock.group_stock_user")
                or not any(self.env.user.has_group(g) for g in _GROUPS)):
            raise AccessError(_("Akses laporan memerlukan role yang berwenang dan Inventory User."))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_report_access()
        if self.env.context.get("_ya_inventory_report_token") is not _TOKEN:
            raise AccessError(_("Data laporan hanya dapat dihasilkan dari dokumen native."))
        if any(v.get("company_id")!=self.env.company.id for v in vals_list):
            raise AccessError(_("Company laporan tidak sesuai."))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_("Laporan tidak dapat diedit."))

    @api.model
    def action_open_report(self):
        self._check_report_access()
        rows,counts=read_inventory_rows(self.env)
        result=self.with_context(_ya_inventory_report_token=_TOKEN).create(rows) if rows else self.browse()
        action=self.env.ref("ya_capacity_reporting.action_inventory_material_report").sudo().read()[0]
        action["domain"]=[("id","in",result.ids)]
        return action

    def _guard_row(self):
        self.ensure_one()
        self._check_report_access()
        self.check_access("read")
        if self.company_id!=self.env.company:
            raise AccessError(_("Company laporan tidak sesuai."))

    def action_open_transfer(self):
        self._guard_row()
        if not self.picking_id:
            raise UserError(_("Dokumen transfer belum tersedia."))
        self.picking_id.check_access("read")
        return dict(type="ir.actions.act_window",name=self.picking_id.name,res_model="stock.picking",
                    res_id=self.picking_id.id,view_mode="form",target="current")

    def action_open_mos(self):
        self._guard_row()
        self.mo_ids.check_access("read")
        return dict(type="ir.actions.act_window",name=_("MO terkait bahan"),res_model="mrp.production",
                    view_mode="list,form",domain=[("id","in",self.mo_ids.ids)],target="current",
                    context={"create":False})
