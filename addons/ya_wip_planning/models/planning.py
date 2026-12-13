"""Draft-only WIP planning snapshots; never create or change stock/MO."""
from collections import defaultdict
import math

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.ya_wip_management.models.maximum_stock import (
    checked_max, maximum_from_recipes, MAX_INTEGER, whole_recipe, recipe_stock_quantity,
)

_LOAD_TOKEN = object()
_CONFIRM_TOKEN = object()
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
    state = fields.Selection([("draft", "Draft"), ("confirmed", "Confirmed")], default="draft", required=True, readonly=True, index=True)
    confirmed_at = fields.Datetime(string="Waktu Confirm", readonly=True, copy=False)
    confirmed_by_id = fields.Many2one("res.users", string="Confirmed By", readonly=True, copy=False, ondelete="restrict")
    confirmed_materials = fields.Json(readonly=True, copy=False, help="Frozen gross BoM evidence for positive planning rows; not yet a stock request.")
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

    def _lock_draft(self):
        """Serialize all draft writes/line edits with confirmation.
        A no-op SQL UPDATE is a parent write fence, so a stale concurrent
        transaction cannot commit a line change behind confirmation.
        No business stock table is written.
        """
        self._guard_actor()
        self.check_access("write")
        if any(p.company_id != self.env.company for p in self):
            raise AccessError(_("Gunakan perusahaan aktif."))
        if not self:
            return
        self.flush_recordset(["state"])
        for pid in sorted(self.ids):
            self.env.cr.execute(
                "UPDATE ya_wip_planning SET write_date=write_date "
                "WHERE id=%s AND state='draft' RETURNING id", [pid])
            if not self.env.cr.fetchone():
                raise UserError(_("WIP Planning sudah Confirmed dan terkunci."))
        self.invalidate_recordset(["state"])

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
                        "selected_count": (False, None, 0),
                        "confirmed_at": (False, None, ""),
                        "confirmed_by_id": (False, None),
                        "confirmed_materials": (False, None, [])}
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
                confirmed_at=False, confirmed_by_id=False, confirmed_materials=False,
                name=self.env["ir.sequence"].next_by_code("ya.wip.planning") or "/"))
        return super().create(clean)

    def write(self, vals):
        self._lock_draft()
        if self.env.context.get("_ya_wip_confirm") is _CONFIRM_TOKEN:
            if set(vals) != {"state", "confirmed_at", "confirmed_by_id", "confirmed_materials"} or vals["state"] != "confirmed":
                raise ValidationError(_("Transisi Confirm tidak valid."))
            return super().write(vals)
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
        self._lock_draft()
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

    def action_confirm(self):
        self.ensure_one()
        self._lock_draft()
        self._check_header()
        if not self.snapshot_at:
            raise UserError(_("Reload Data WIP terlebih dahulu."))
        selected = self.line_ids.filtered(lambda l: l.recipe_count > 0)
        if not selected:
            raise ValidationError(_("Isi Jumlah Resep pada minimal satu SKU."))
        missing = selected.filtered(lambda l: not l.material_method)
        if missing:
            raise ValidationError(_("Pilih Metode Material untuk: %s") %
                                  ", ".join(missing.product_id.mapped("display_name")))
        C = self.env["ya.wip.maximum.stock"]
        configs = C.search([("company_id", "=", self.company_id.id),
            ("warehouse_id", "=", self.warehouse_id.id)])
        by_product = {c.product_id.id: c for c in configs}
        pairs, _stats = C._master_pairs(self.company_id)
        evidence = []
        for line in selected:
            label = line.product_id.display_name
            validate_planning_count(line.recipe_count, line.recipe_qty, line.maximum_stock, label)
            checked_material_method(line.material_method)
            cfg = by_product.get(line.product_id.id)
            bom = pairs.get((self.warehouse_id.id, line.product_id.id))
            if (not cfg or cfg.status != "ready" or not bom
                    or cfg.maximum_stock != line.maximum_stock
                    or cfg.uom_id != line.uom_id
                    or whole_recipe(recipe_stock_quantity(bom, line.product_id)) != line.recipe_qty):
                raise ValidationError(_("%s: Max/BoM/UoM berubah. Reload Data WIP dan isi kembali sebelum Confirm.") % label)
            # Native BoM explode accepts recipe multiples, handles phantom
            # kits and variant applicability; no MO/procurement is created.
            _boms, components = bom.explode(line.product_id, line.recipe_count,
                                           picking_type=bom.picking_type_id)
            totals = defaultdict(float)
            for component, data in components:
                material = component.product_id
                if (not material.uom_id or not component.product_uom_id
                        or not component.product_uom_id._has_common_reference(material.uom_id)):
                    raise ValidationError(_("%s: UoM material tidak kompatibel.") % material.display_name)
                qty = component.product_uom_id._compute_quantity(
                    data["qty"], material.uom_id, round=False)
                if not math.isfinite(qty) or qty < 0:
                    raise ValidationError(_("%s: kuantitas material tidak valid.") % material.display_name)
                if qty:
                    totals[(material.id, material.uom_id.id)] += qty
            if not totals:
                raise ValidationError(_("%s: tidak ada kebutuhan material positif dari BoM.") % label)
            if any(not math.isfinite(qty) for qty in totals.values()):
                raise ValidationError(_("Total material tidak valid."))
            evidence.append({
                "planning_line_id": line.id, "product_id": line.product_id.id,
                "uom_id": line.uom_id.id, "recipe_qty": line.recipe_qty,
                "recipe_count": line.recipe_count, "qty_make": line.qty_make,
                "maximum_stock": line.maximum_stock, "material_method": line.material_method,
                "bom_id": bom.id,
                "materials": [{"product_id": pid, "uom_id": uid, "gross_qty": qty}
                              for (pid, uid), qty in sorted(totals.items())],
            })
        # All validations and gross BoM evidence are complete. Remove only
        # unselected template rows while still draft, then lock atomically.
        # Keep the existing parent draft fence and internal deletion guard.
        with self.env.cr.savepoint():
            unselected = self.line_ids.filtered(lambda l: l.recipe_count == 0)
            if unselected:
                unselected.with_context(_ya_wip_draft_load=_LOAD_TOKEN).unlink()
            self.with_context(_ya_wip_confirm=_CONFIRM_TOKEN).write({
                "state": "confirmed", "confirmed_at": fields.Datetime.now(),
                "confirmed_by_id": self.env.uid, "confirmed_materials": evidence})
        return True

    def unlink(self):
        self._lock_draft()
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
        plans = self.env["ya.wip.planning"].browse([v["planning_id"] for v in vals_list])
        plans._lock_draft()
        for vals in vals_list:
            validate_planning_count(vals["recipe_count"], vals["recipe_qty"],
                                    vals["maximum_stock"], "WIP")
            vals["material_method"] = checked_material_method(vals.get("material_method"))
        return super().create(vals_list)

    def write(self, vals):
        self.check_access("write")
        self.planning_id._lock_draft()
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
        self.planning_id._lock_draft()
        if self.env.context.get("_ya_wip_draft_load") is not _LOAD_TOKEN:
            raise UserError(_("Gunakan Muat Ulang atau hapus dokumen Draft."))

