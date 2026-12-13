"""Draft-only WIP planning snapshots; never create or change stock/MO."""
from collections import defaultdict
import math

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.ya_wip_management.models.maximum_stock import (
    checked_max, maximum_from_recipes, MAX_INTEGER,
)

_LOAD_TOKEN = object()
MATERIAL_METHODS = [("full", "Full Requirement"), ("shortage", "Shortage Requirement")]
MO_OPEN = ("confirmed", "progress", "to_close")
MOVE_OPEN = ("waiting", "confirmed", "partially_available", "assigned")


def signed_whole(value):
    if not math.isfinite(value) or abs(value) > MAX_INTEGER:
        raise ValidationError(_("Kuantitas di luar batas bilangan bulat."))
    nearest = round(value)
    if abs(value - nearest) > 1e-7:
        raise ValidationError(_("Kuantitas pecahan; review stok/UoM sebelum planning."))
    return nearest


def checked_material_method(value):
    if value is None or value is False or value == "":
        return False
    if value not in ("full", "shortage"):
        raise ValidationError(_("Pilih Full Requirement atau Shortage Requirement."))
    return value


def draft_recipe_count(value):
    # Native blank input is an unselected SKU, never an inferred production.
    if value is None or value is False or value == "":
        return 0
    return checked_max(value)


def validate_planning_count(value, recipe, maximum, label):
    """Max is a per-document production ceiling, not a replenishment target."""
    count = draft_recipe_count(value)
    qty = maximum_from_recipes(count, recipe, label)
    maximum = checked_max(maximum)
    if qty > maximum:
        raise ValidationError(_("%(product)s: maksimal %(count)s resep (Max %(max)s). Qty Buat %(qty)s melebihi Max.") % {
            "product": label, "count": maximum // recipe, "max": maximum, "qty": qty})
    return count


def propose_recipes(maximum, physical, outstanding, recipe):
    maximum = checked_max(maximum)
    outstanding = checked_max(outstanding)
    recipe = checked_max(recipe)
    if not recipe or maximum % recipe:
        raise ValidationError(_("Maximum Stock / satu resep tidak valid."))
    physical = signed_whole(physical)
    return min(MAX_INTEGER // recipe,
               max(0, maximum - physical - outstanding) // recipe)


class WipPlanning(models.Model):
    _name = "ya.wip.planning"
    _description = "YA WIP Planning (Draft)"
    _order = "production_date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="No. Planning", readonly=True, required=True,
                       default="/", copy=False, index=True)
    company_id = fields.Many2one("res.company", required=True, readonly=True,
                                  default=lambda self: self.env.company, index=True)
    warehouse_id = fields.Many2one("stock.warehouse", string="Dapur", required=True,
                                    check_company=True, ondelete="restrict", index=True)
    planning_date = fields.Date(string="Tanggal Planning", required=True,
                                default=fields.Date.context_today, readonly=True)
    production_date = fields.Date(string="Tanggal Produksi", required=True,
                                  default=fields.Date.context_today, index=True)
    state = fields.Selection([("draft", "Draft")], default="draft", required=True, readonly=True)
    snapshot_at = fields.Datetime(string="Data Stok per", readonly=True)
    review_note = fields.Text(string="Catatan Review", readonly=True)
    line_ids = fields.One2many("ya.wip.planning.line", "planning_id", copy=False)
    line_count = fields.Integer(compute="_compute_line_count", string="SKU Template")
    selected_count = fields.Integer(compute="_compute_line_count", string="SKU Dipilih")

    @api.depends("line_ids", "line_ids.recipe_count")
    def _compute_line_count(self):
        for plan in self:
            plan.line_count = len(plan.line_ids)
            plan.selected_count = len(plan.line_ids.filtered(lambda line: line.recipe_count > 0))

    @api.model
    def _guard_actor(self):
        if not self.env.user.has_group("mrp.group_mrp_user"):
            raise AccessError(_("Akses Manufacturing diperlukan."))

    @api.constrains("warehouse_id", "company_id", "production_date", "planning_date")
    def _check_header(self):
        for plan in self:
            if (plan.warehouse_id.company_id != plan.company_id
                    or not plan.warehouse_id.active):
                raise ValidationError(_("Dapur harus aktif dan sesuai perusahaan."))
            if plan.production_date < plan.planning_date:
                raise ValidationError(_("Tanggal Produksi tidak boleh sebelum Tanggal Planning."))

    @api.model_create_multi
    def create(self, vals_list):
        self._guard_actor()
        clean = []
        for vals in vals_list:
            # Native web_save includes the initial empty one2many commands
            # when creating a form, even if the list has create="false".
            # Accept empty initialization only; never accept client-made lines.
            vals = dict(vals)
            commands = vals.pop("line_ids", [])
            if commands not in (None, False, []) and not (
                isinstance(commands, (list, tuple))
                and all(isinstance(cmd, (list, tuple)) and len(cmd) == 3
                        and ((cmd[0] == 6 and cmd[1] == 0 and cmd[2] == [])
                             or (cmd[0] == 5 and cmd[1] == 0 and cmd[2] in (0, False)))
                        for cmd in commands)
            ):
                raise ValidationError(_("Baris SKU hanya dibuat melalui Muat Data WIP."))
            # Native initial readonly defaults are harmless only if empty or
            # equal to their server-owned defaults. Never trust supplied IDs,
            # dates or snapshot data as authoritative.
            defaults = {"name": (False, None, "", "/"),
                        "planning_date": (False, None, fields.Date.context_today(self),
                                          str(fields.Date.context_today(self))),
                        "state": (False, None, "draft"),
                        "snapshot_at": (False, None, ""),
                        "review_note": (False, None, ""),
                        "line_count": (False, None, 0),
                        "selected_count": (False, None, 0)}
            for key, accepted in defaults.items():
                if key in vals and vals[key] in accepted:
                    vals.pop(key)
            if set(vals) - {"warehouse_id", "production_date", "company_id"}:
                raise ValidationError(_("Kolom dokumen baru tidak dapat diisi: %s") %
                                      ", ".join(sorted(set(vals) - {"warehouse_id", "production_date", "company_id"})))
            if vals.get("company_id", self.env.company.id) != self.env.company.id:
                raise AccessError(_("Gunakan perusahaan aktif."))
            clean.append(dict(vals, company_id=self.env.company.id,
                planning_date=fields.Date.context_today(self), state="draft",
                snapshot_at=False, review_note=False, line_ids=[],
                name=self.env["ir.sequence"].next_by_code("ya.wip.planning") or "/"))
        return super().create(clean)

    def write(self, vals):
        self._guard_actor()
        self.check_access("write")
        if any(p.company_id != self.env.company for p in self):
            raise AccessError(_("Gunakan perusahaan aktif."))
        if self.env.context.get("_ya_wip_draft_load") is _LOAD_TOKEN:
            if set(vals) - {"snapshot_at", "review_note"}:
                raise ValidationError(_("Kolom snapshot tidak valid."))
            return super().write(vals)
        if set(vals) - {"warehouse_id", "production_date", "line_ids"}:
            raise ValidationError(_("Identitas planning dan snapshot tidak dapat diubah."))
        if {"warehouse_id", "production_date"} & set(vals) and any(p.snapshot_at for p in self):
            raise ValidationError(_("Setelah Muat Data, buat draft baru jika tanggal/dapur berubah."))
        for command in vals.get("line_ids", []):
            if (len(command) != 3 or command[0] != 1
                    or not isinstance(command[2], dict)
                    or set(command[2]) - {"recipe_count", "material_method"}):
                raise ValidationError(_("Hanya Jumlah Resep dan Metode Material yang dapat diedit."))
            if command[1] not in self.line_ids.ids:
                raise ValidationError(_("Baris bukan milik planning."))
        return super().write(vals)

    def action_load_data(self):
        """Load a manual WIP template with zero production selections.
        Stock and open WIP MO are reference facts, not automatic production.
        A reload deliberately clears counts; UI confirmation warns user.
        No source operational method called, only ORM read + draft rows.
        """
        self.ensure_one()
        self._guard_actor()
        self.check_access("write")
        if self.company_id != self.env.company:
            raise AccessError(_("Gunakan perusahaan aktif."))
        C = self.env["ya.wip.maximum.stock"]
        configs = C.search([("company_id", "=", self.company_id.id),
            ("warehouse_id", "=", self.warehouse_id.id), ("maximum_stock", ">", 0)])
        valid = configs.filtered(lambda r: r.status == "ready")
        notes = ["%s: %s" % (r.product_id.display_name, r.status)
                 for r in configs - valid]
        if not valid:
            raise UserError(_("Belum ada Maximum Stock valid untuk dapur ini."))
        stock = self.warehouse_id.lot_stock_id
        locations = self.env["stock.location"].search([
            ("id", "child_of", stock.id), ("usage", "=", "internal"),
            ("company_id", "=", self.company_id.id)])
        if stock not in locations:
            raise UserError(_("Lokasi stok dapur tidak valid."))
        product_ids = valid.product_id.ids
        physical = defaultdict(float)
        outstanding = defaultdict(float)
        invalid = {}
        quants = self.env["stock.quant"].search([
            ("company_id", "=", self.company_id.id),
            ("location_id", "in", locations.ids), ("product_id", "in", product_ids)])
        for q in quants:
            if q.owner_id and q.owner_id != self.company_id.partner_id and q.quantity:
                invalid[q.product_id.id] = "stok dengan pemilik pihak lain"
            physical[q.product_id.id] += q.quantity
        # Read open native finished moves only; no draft/done/cancel or scrap.
        # Count same WIP SKU and producing kitchen, direct receipt into stock.
        mos = self.env["mrp.production"].search([
            ("company_id", "=", self.company_id.id),
            ("product_id", "in", product_ids),
            ("picking_type_id.warehouse_id", "=", self.warehouse_id.id),
            ("state", "in", list(MO_OPEN))])
        for mo in mos:
            finished = mo.move_finished_ids.filtered(
                lambda m: m.product_id == mo.product_id and not m.scrap_id
                and m.state in MOVE_OPEN)
            if not finished:
                # An open MO with no remaining finished move needs review.
                invalid[mo.product_id.id] = "MO terbuka tanpa output tersisa yang jelas"
            for move in finished:
                if move.location_dest_id not in locations:
                    invalid[mo.product_id.id] = "output MO terbuka di luar stok dapur"
                    continue
                if not move.product_uom._has_common_reference(move.product_id.uom_id):
                    invalid[mo.product_id.id] = "UoM output MO tidak kompatibel"
                    continue
                outstanding[mo.product_id.id] += move.product_uom._compute_quantity(
                    move.product_uom_qty, move.product_id.uom_id, round=False)
        vals = []
        for cfg in valid:
            product = cfg.product_id
            if product.id in invalid:
                notes.append("%s: %s" % (product.display_name, invalid[product.id]))
                continue
            try:
                onhand = signed_whole(physical[product.id])
                pending = checked_max(signed_whole(outstanding[product.id]))
                # Validate positive max/recipe only. Do not preselect any quantity.
                if not cfg.recipe_qty or cfg.maximum_stock % cfg.recipe_qty:
                    raise ValidationError(_("Maximum Stock / satu resep tidak valid."))
            except ValidationError as exc:
                notes.append("%s: %s" % (product.display_name, exc))
                continue
            vals.append(dict(planning_id=self.id, product_id=product.id,
                uom_id=cfg.uom_id.id, physical_stock=onhand, maximum_stock=cfg.maximum_stock,
                recipe_qty=cfg.recipe_qty, open_mo_qty=pending,
                suggested_count=0, recipe_count=0, material_method=False))
        if not vals:
            raise UserError(_("Tidak ada baris siap planning.\n%s") % "\n".join(notes[:30]))
        # All new rows prepared before destructive replacement, same transaction.
        self.line_ids.with_context(_ya_wip_draft_load=_LOAD_TOKEN).unlink()
        self.env["ya.wip.planning.line"].with_context(_ya_wip_draft_load=_LOAD_TOKEN).create(vals)
        self.with_context(_ya_wip_draft_load=_LOAD_TOKEN).write({
            "snapshot_at": fields.Datetime.now(), "review_note": "\n".join(notes) or False})
        return {"type": "ir.actions.act_window", "res_model": self._name,
                "res_id": self.id, "view_mode": "form", "target": "current"}

    def unlink(self):
        self._guard_actor()
        if any(p.company_id != self.env.company for p in self):
            raise AccessError(_("Gunakan perusahaan aktif."))
        return super().unlink()


class WipPlanningLine(models.Model):
    _name = "ya.wip.planning.line"
    _description = "YA WIP Planning Draft SKU"
    _rec_name = "product_id"
    _order = "product_id, id"
    _check_company_auto = True

    planning_id = fields.Many2one("ya.wip.planning", required=True, ondelete="cascade",
                                   readonly=True, index=True)
    company_id = fields.Many2one(related="planning_id.company_id", store=True, index=True)
    product_id = fields.Many2one("product.product", string="Produk WIP", required=True,
                                 check_company=True, readonly=True, ondelete="restrict")
    uom_id = fields.Many2one("uom.uom", string="UoM", required=True, readonly=True,
                            ondelete="restrict")
    physical_stock = fields.Integer(string="Stok", readonly=True)
    maximum_stock = fields.Integer(string="Max", readonly=True)
    recipe_qty = fields.Integer(string="Qty 1 Resep", readonly=True)
    open_mo_qty = fields.Integer(string="MO Open", readonly=True)
    suggested_count = fields.Integer(string="Usulan Resep", readonly=True)
    recipe_count = fields.Integer(string="Jumlah Resep", required=True, default=0)
    material_method = fields.Selection(MATERIAL_METHODS, string="Metode Material",
                                       help="Full: seluruh kebutuhan material dari CDC/Stock. Shortage: gunakan stok dapur yang tersedia, minta hanya kekurangan. Draft boleh belum memilih; sebelum penerbitan harus dipilih.")
    qty_make = fields.Integer(string="Qty Buat", compute="_compute_qty_make")
    above_max = fields.Boolean(string="Di atas Max", compute="_compute_qty_make")
    _unique_product = models.Constraint("UNIQUE(planning_id,product_id)",
                                        "SKU hanya boleh satu kali per planning.")
    _nonnegative = models.Constraint(
        "CHECK(maximum_stock > 0 AND recipe_qty > 0 AND recipe_count >= 0 AND open_mo_qty >= 0)",
        "Kuantitas planning tidak valid.")

    @api.depends("recipe_count", "recipe_qty", "maximum_stock")
    def _compute_qty_make(self):
        for line in self:
            line.qty_make = maximum_from_recipes(line.recipe_count, line.recipe_qty,
                line.product_id.display_name) if line.recipe_qty else 0
            line.above_max = line.qty_make > line.maximum_stock

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get("_ya_wip_draft_load") is not _LOAD_TOKEN:
            raise AccessError(_("Gunakan Muat Data WIP."))
        for vals in vals_list:
            validate_planning_count(vals["recipe_count"], vals["recipe_qty"],
                                    vals["maximum_stock"], "WIP")
            vals["material_method"] = checked_material_method(vals.get("material_method"))
        return super().create(vals_list)

    def write(self, vals):
        self.check_access("write")
        if not self.env.user.has_group("mrp.group_mrp_user"):
            raise AccessError(_("Akses Manufacturing diperlukan."))
        if set(vals) - {"recipe_count", "material_method"}:
            raise ValidationError(_("Hanya Jumlah Resep dan Metode Material dapat diubah."))
        if not vals:
            return True
        clean = dict(vals)
        if "recipe_count" in clean:
            clean["recipe_count"] = draft_recipe_count(clean["recipe_count"])
        if "material_method" in clean:
            clean["material_method"] = checked_material_method(clean["material_method"])
        for line in self:
            if line.company_id != self.env.company:
                raise AccessError(_("Gunakan perusahaan aktif."))
            if "recipe_count" in clean:
                validate_planning_count(clean["recipe_count"], line.recipe_qty, line.maximum_stock,
                                        line.product_id.display_name)
        return super().write(clean)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_load(self):
        if self.env.context.get("_ya_wip_draft_load") is not _LOAD_TOKEN:
            raise UserError(_("Gunakan Muat Ulang atau hapus dokumen Draft."))

