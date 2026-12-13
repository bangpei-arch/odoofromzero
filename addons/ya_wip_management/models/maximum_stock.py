"""Isolated WIP maximum stock configuration; no stock or procurement actions."""
from collections import defaultdict
import math
from decimal import Decimal, InvalidOperation

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError

CATEGORY = "All / WIP Dapur"
MAX_INTEGER = 2147483647


def checked_max(value):
    # Zero is explicitly unconfigured in V1, never an active zero target.
    if isinstance(value, bool) or value is None:
        raise ValidationError(_("Maximum Stock harus bilangan bulat >= 0."))
    try:
        number = Decimal(str(value))
        if (not number.is_finite() or number < 0 or number > MAX_INTEGER
                or number != number.to_integral_value()):
            raise ValueError()
        return int(number)
    except (InvalidOperation, ValueError, OverflowError):
        raise ValidationError(_("Maximum Stock harus bilangan bulat 0 sampai 2147483647."))

def recipe_stock_quantity(bom, product):
    """Use native Odoo UoM conversion, without upward rounding."""
    if not bom or not bom.product_uom_id or not product.uom_id:
        return 0.0
    if not bom.product_uom_id._has_common_reference(product.uom_id):
        return 0.0
    qty = bom.product_uom_id._compute_quantity(
        bom.product_qty, product.uom_id, round=False)
    return qty if math.isfinite(qty) and qty > 0 else 0.0


def whole_recipe(qty):
    # Existing integer quantity SOP: do not round a genuinely fractional recipe.
    if not math.isfinite(qty) or qty <= 0 or qty > MAX_INTEGER:
        return 0
    nearest = round(qty)
    return nearest if nearest > 0 and abs(qty - nearest) <= 1e-7 else 0


def check_recipe_max(value, recipe, label):
    value = checked_max(value)
    if not value:
        return value
    batch = whole_recipe(recipe)
    if not batch:
        raise ValidationError(_("%s: hasil satu resep harus positif dan bulat dalam satuan stok; review BoM/UoM.") % label)
    if value % batch:
        lower = value // batch * batch
        upper = lower + batch
        examples = [str(x) for x in (lower, upper) if 0 < x <= MAX_INTEGER]
        raise ValidationError(_("%(product)s: Maximum Stock wajib kelipatan satu resep (%(batch)s). Contoh Max valid: %(examples)s.") % {
            "product": label, "batch": batch, "examples": " / ".join(examples) or "-"})
    return value

def maximum_from_recipes(count, recipe, label):
    count = checked_max(count)
    batch = whole_recipe(recipe)
    if not batch:
        raise ValidationError(_("%s: hasil satu resep tidak valid; review BoM/UoM.") % label)
    return checked_max(count * batch)


class WipMaximumStock(models.Model):
    _name = "ya.wip.maximum.stock"
    _description = "YA WIP Maximum Stock Configuration"
    _rec_name = "product_id"
    _order = "warehouse_id, product_id, id"
    _check_company_auto = True

    company_id = fields.Many2one("res.company", required=True, readonly=True,
                                  index=True, ondelete="restrict")
    warehouse_id = fields.Many2one("stock.warehouse", string="Dapur", required=True,
                                    readonly=True, check_company=True, index=True,
                                    ondelete="restrict")
    product_id = fields.Many2one("product.product", string="Produk WIP", required=True,
                                  readonly=True, check_company=True, index=True,
                                  ondelete="restrict")
    uom_id = fields.Many2one("uom.uom", string="Satuan", required=True,
                              readonly=True, ondelete="restrict")
    maximum_stock = fields.Integer(string="Maximum Stock", required=True, default=0)
    recipe_qty = fields.Integer(string="Qty 1 Resep", compute="_compute_status")
    recipe_count = fields.Integer(string="Jumlah Resep", compute="_compute_recipe_count",
                                   inverse="_inverse_recipe_count")
    status = fields.Selection([
        ("unset", "Belum Dikonfigurasi"), ("ready", "Terkonfigurasi"),
        ("review", "Review Master"), ("invalid_max", "Koreksi Max"),
    ], compute="_compute_status", string="Status")

    _unique_pair = models.Constraint(
        "UNIQUE(company_id, warehouse_id, product_id)",
        "Konfigurasi WIP untuk SKU dan dapur ini sudah ada.")
    _positive_max = models.Constraint(
        "CHECK(maximum_stock >= 0)", "Maximum Stock tidak boleh negatif.")

    @api.model
    def _master_pairs(self, company):
        """Resolve only explicit active normal BoM producer evidence.
        Generic template BoMs apply to active variants; ambiguous pair skipped.
        No sudo, no manufacturing, no procurement, no stock writes.
        """
        if company not in self.env.companies:
            raise AccessError(_("Perusahaan tidak diizinkan."))
        root = self.env["product.category"].search([("complete_name", "=", CATEGORY)])
        if len(root) != 1:
            raise UserError(_("Kategori WIP Dapur harus tersedia tepat satu."))
        products = self.env["product.product"].search([
            ("categ_id", "child_of", root.id),
            ("active", "=", True),
            ("company_id", "in", [False, company.id]),
        ])
        by_template = defaultdict(list)
        for product in products:
            if product.is_storable and product.uom_id:
                by_template[product.product_tmpl_id.id].append(product)
        boms = self.env["mrp.bom"].search([
            ("active", "=", True), ("type", "=", "normal"),
            ("company_id", "in", [False, company.id]),
            ("product_tmpl_id", "in", list(by_template)),
        ])
        candidates = defaultdict(list)
        for bom in boms:
            picking = bom.picking_type_id
            wh = picking.warehouse_id
            if (not wh or not wh.active or wh.company_id != company
                    or not picking.active or picking.code != "mrp_operation"
                    or picking.company_id != company
                    or not wh.lot_stock_id or wh.lot_stock_id.usage != "internal"
                    or not wh.lot_stock_id.active):
                continue
            for p in by_template[bom.product_tmpl_id.id]:
                if not bom.product_id or bom.product_id == p:
                    candidates[(wh.id, p.id)].append(bom)
        pairs = {}
        ambiguous = 0
        for key, matching in candidates.items():
            if len(matching) != 1:
                ambiguous += 1
                continue
            bom = matching[0]
            if bom.product_qty <= 0 or not bom.product_uom_id:
                continue
            pairs[key] = bom
        covered = {pid for _, pid in pairs}
        return pairs, {"products": len(products), "covered": len(covered),
                       "review": len(products) - len(covered),
                       "ambiguous_pairs": ambiguous}

    @api.depends("company_id", "warehouse_id", "product_id", "uom_id", "maximum_stock")
    @api.depends_context("uid", "company")
    def _compute_status(self):
        maps = {}
        for row in self:
            company = row.company_id
            if company not in maps:
                # A removed/renamed category is a review, not silent reclassification.
                try:
                    maps[company] = self._master_pairs(company)[0] if company else {}
                except UserError:
                    maps[company] = {}
            key = (row.warehouse_id.id, row.product_id.id)
            bom = maps[company].get(key)
            batch = whole_recipe(recipe_stock_quantity(bom, row.product_id))
            row.recipe_qty = batch
            if not bom or row.uom_id != row.product_id.uom_id or not batch:
                row.status = "review"
            elif row.maximum_stock and row.maximum_stock % batch:
                row.status = "invalid_max"
            else:
                row.status = "ready" if row.maximum_stock > 0 else "unset"

    @api.depends("maximum_stock", "recipe_qty", "status")
    def _compute_recipe_count(self):
        for row in self:
            batch = row.recipe_qty
            row.recipe_count = (row.maximum_stock // batch
                                if batch and row.status == "ready" else 0)

    def _inverse_recipe_count(self):
        # Normal create/write explicitly translates the input before calling ORM.
        # Keep inverse safe if invoked through another native ORM path.
        for row in self:
            row.write({"recipe_count": row.recipe_count})

    @api.onchange("recipe_count")
    def _onchange_recipe_count(self):
        for row in self:
            if row.recipe_qty and row.status != "review":
                row.maximum_stock = maximum_from_recipes(
                    row.recipe_count, row.recipe_qty, row.product_id.display_name)

    @api.model
    def _check_manager(self):
        if not self.env.user.has_group("mrp.group_mrp_manager"):
            raise AccessError(_("Hanya Manufacturing Manager boleh mengatur Maximum Stock."))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_manager()
        company = self.env.company
        pairs, _stats = self._master_pairs(company)
        clean = []
        for vals in vals_list:
            if set(vals) - {"company_id", "warehouse_id", "product_id", "uom_id", "maximum_stock", "recipe_count"}:
                raise ValidationError(_("Kolom konfigurasi tidak dikenal."))
            key = (vals.get("warehouse_id"), vals.get("product_id"))
            if key not in pairs or vals.get("company_id", company.id) != company.id:
                raise ValidationError(_("SKU/dapur bukan pasangan WIP valid pada perusahaan aktif."))
            p = self.env["product.product"].browse(key[1])
            if vals.get("uom_id", p.uom_id.id) != p.uom_id.id:
                raise ValidationError(_("Gunakan satuan stok produk."))
            recipe = recipe_stock_quantity(pairs[key], p)
            vals = dict(vals)
            if "recipe_count" in vals:
                computed = maximum_from_recipes(vals.pop("recipe_count"), recipe, p.display_name)
                if "maximum_stock" in vals and checked_max(vals["maximum_stock"]) != computed:
                    raise ValidationError(_("Jumlah Resep dan Maximum Stock tidak sesuai."))
                vals["maximum_stock"] = computed
            clean.append(dict(vals, company_id=company.id, uom_id=p.uom_id.id,
                              maximum_stock=check_recipe_max(vals.get("maximum_stock", 0),
                                  recipe, p.display_name)))
        return super().create(clean)

    def write(self, vals):
        self._check_manager()
        if set(vals) - {"maximum_stock", "recipe_count"}:
            raise ValidationError(_("Hanya Jumlah Resep / Maximum Stock yang boleh diubah."))
        if not vals:
            return True
        if any(r.company_id != self.env.company for r in self):
            raise AccessError(_("Pilih perusahaan konfigurasi terlebih dahulu."))
        self.check_access("write")
        pairs, _stats = self._master_pairs(self.env.company)
        # Validate all rows before writing any; multi-record recipe input can
        # produce different stock targets per SKU. Do not trust client previews.
        updates = {}
        for row in self:
            key = (row.warehouse_id.id, row.product_id.id)
            if key not in pairs or row.uom_id != row.product_id.uom_id:
                raise ValidationError(_("Master WIP berubah atau ambigu; review dahulu."))
            recipe = recipe_stock_quantity(pairs[key], row.product_id)
            if "recipe_count" in vals:
                value = maximum_from_recipes(vals["recipe_count"], recipe, row.product_id.display_name)
                if "maximum_stock" in vals and checked_max(vals["maximum_stock"]) != value:
                    raise ValidationError(_("Jumlah Resep dan Maximum Stock tidak sesuai. Muat ulang form."))
            else:
                value = check_recipe_max(vals["maximum_stock"], recipe, row.product_id.display_name)
            updates.setdefault(value, self.browse())
            updates[value] |= row
        for value, rows in updates.items():
            super(WipMaximumStock, rows).write({"maximum_stock": value})
        return True

    @api.ondelete(at_uninstall=False)
    def _unlink_except_uninstall(self):
        raise UserError(_("Konfigurasi WIP tidak boleh dihapus. Set Maximum Stock ke 0 bila belum dikonfigurasi."))

    @api.model
    def _sync_master(self):
        self._check_manager()
        company = self.env.company
        pairs, stats = self._master_pairs(company)
        existing = self.search([("company_id", "=", company.id)])
        keys = {(r.warehouse_id.id, r.product_id.id) for r in existing}
        vals = [{"warehouse_id": wid, "product_id": pid}
                for wid, pid in sorted(set(pairs) - keys)]
        if vals:
            self.create(vals)
        return dict(stats, created=len(vals), existing=len(existing),
                    stale=sum((r.warehouse_id.id, r.product_id.id) not in pairs
                              or r.uom_id != r.product_id.uom_id for r in existing))

    @api.model
    def action_load_master(self, *args, **kwargs):
        stats = self._sync_master()
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {
                "title": _("Master WIP"),
                "message": _("Baris baru: %(created)s; existing: %(existing)s; "
                             "SKU tanpa pasangan valid: %(review)s; pasangan ambigu: %(ambiguous_pairs)s; "
                             "baris lama perlu review: %(stale)s. Maximum Stock existing tidak diubah.") % stats,
                "type": "warning" if stats["review"] or stats["ambiguous_pairs"] or stats["stale"] else "success",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }
