"""Narrow WIP Maximum Stock configuration check; DEV only, no writes.

Existing WIP/Premix categories are inspected separately, not reclassified.
No production, reservation, forecast, replenishment or FG workflow methods.
Run through odoo-bin shell on odoo19c only.
"""
import socket
from collections import Counter

assert socket.gethostname().split(".")[0] == "odoo19c", "STOP_WRONG_HOST"
assert env.cr.dbname == "erp-yussyakmal-mrp-test-RO_SO", "STOP_WRONG_DB"
env.cr.rollback()
env.cr.execute("SET TRANSACTION READ ONLY")
try:
    print("DATABASE:", env.cr.dbname)
    print("MODE: READ_ONLY_WIP_MAXIMUM_STOCK")
    categories = env["product.category"].sudo().search([])
    roots = {
        label: categories.filtered(lambda c: c.complete_name == label)
        for label in ("All / WIP Dapur", "All / Premix")
    }
    products = env["product.product"].sudo().with_context(active_test=True)
    boms = env["mrp.bom"].sudo().with_context(active_test=True)
    rules = env["stock.warehouse.orderpoint"].sudo().with_context(active_test=False)
    all_candidates = products.browse([])
    for label, root in roots.items():
        print("CATEGORY:", label, "ROOT_COUNT:", len(root))
        if len(root) != 1:
            continue
        candidates = products.search([("categ_id", "child_of", root.id)])
        all_candidates |= candidates
        found_boms = boms.search([
            ("product_tmpl_id", "in", candidates.product_tmpl_id.ids),
            ("type", "=", "normal"),
        ])
        kitchen_counts = Counter(
            (bom.picking_type_id.warehouse_id.code or "NO_WAREHOUSE")
            for bom in found_boms
        )
        print("CATEGORY_ACTIVE_SKUS:", label, len(candidates))
        print("CATEGORY_NORMAL_BOMS_BY_WAREHOUSE:", label, sorted(kitchen_counts.items()))
        print("NOTE: Premix is a separate candidate category, not automatically WIP.")
    print("EXISTING_MAX_FIELDS:")
    for model_name in ("product.product", "product.template", "stock.warehouse",
                       "stock.location", "stock.warehouse.orderpoint", "mrp.bom"):
        model = env[model_name]
        names = sorted(
            name for name, field in model._fields.items()
            if ("max" in name.lower() or "maximum" in name.lower())
            and field.type in ("float", "integer", "monetary")
        )
        print("MODEL:", model_name, "NUMERIC_MAX_FIELDS:", names)
    existing = rules.search([("product_id", "in", all_candidates.ids)]) if all_candidates else rules.browse([])
    print("EXISTING_WIP_CANDIDATE_ORDERPOINT_COUNT:", len(existing))
    print("ORDERPOINT_TRIGGER_COUNTS:", dict(Counter((r.trigger, r.active) for r in existing)))
    for rule in existing:
        print("ORDERPOINT:", rule.product_id.default_code,
              rule.location_id.complete_name, "COMPANY:", rule.company_id.id,
              "ACTIVE:", rule.active, "TRIGGER:", rule.trigger,
              "MIN:", rule.product_min_qty, "MAX:", rule.product_max_qty)
    meta = env["ir.model"].sudo().search([("model", "ilike", "wip")])
    print("EXISTING_WIP_NAMED_MODELS:", sorted(meta.mapped("model")))
    print("READ_ONLY_WIP_MAXIMUM_STOCK_PASS")
finally:
    env.cr.rollback()
    print("NO_DB_WRITES_NO_CONFIG_CHANGE_NO_STOCK_MOVES")
