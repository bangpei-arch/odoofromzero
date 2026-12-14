"""Read native Premix demand and distinct physical/unfinished supply."""

from collections import defaultdict
import math

from odoo import _
from odoo.exceptions import UserError
from odoo.tools import float_round


MO_ACTIVE = ('confirmed', 'progress', 'to_close')
MOVE_OPEN = ('waiting', 'confirmed', 'partially_available', 'assigned')


def warehouse_scope(env):
    warehouses = env['stock.warehouse'].search([('company_id', '=', env.company.id),
                                               ('code', 'in', ['CDC', 'PREMI'])])
    cdc = warehouses.filtered(lambda warehouse: warehouse.code == 'CDC')
    premi = warehouses.filtered(lambda warehouse: warehouse.code == 'PREMI')
    if len(cdc) != 1 or len(premi) != 1:
        raise UserError(_('Periksa konfigurasi gudang CDC dan PREMI pada perusahaan aktif.'))
    locations = cdc.lot_stock_id | premi.lot_stock_id
    operation = premi.manu_type_id
    premi_root = premi.view_location_id
    if (
        len(locations) != 2 or any(not loc.active or loc.usage != 'internal' or loc.company_id != env.company
                                  for loc in locations)
        or not premi_root or not premi_root.active or premi_root.company_id != env.company
        or not premi.lot_stock_id._child_of(premi_root)
        or cdc.lot_stock_id._child_of(premi_root) or premi_root._child_of(cdc.lot_stock_id)
        or not operation.active or operation.code != 'mrp_operation'
        or operation.warehouse_id != premi or operation.company_id != env.company
        or any(not loc or not loc.active or loc.usage != 'internal' or loc.company_id != env.company
               or not loc._child_of(premi_root)
               for loc in [operation.default_location_src_id, operation.default_location_dest_id])
    ):
        raise UserError(_('Periksa lokasi Stock CDC/PREMI dan lokasi Manufacturing PREMI.'))
    return cdc.lot_stock_id, premi_root, operation


def premix_recipes(env, operation):
    roots = env['product.category'].search([('complete_name', 'in', ['All / Premix', 'All / WIP Dapur'])])
    premix = roots.filtered(lambda category: category.complete_name == 'All / Premix')
    wip = roots.filtered(lambda category: category.complete_name == 'All / WIP Dapur')
    if len(premix) != 1 or len(wip) != 1:
        raise UserError(_('Periksa kategori master Premix dan WIP Dapur.'))
    products = env['product.product'].search([
        ('categ_id', 'child_of', premix.id), ('is_storable', '=', True),
        ('company_id', 'in', [False, env.company.id]),
    ], order='default_code, id')
    candidates = defaultdict(list)
    variants = products.grouped('product_tmpl_id')
    boms = env['mrp.bom'].search([
        ('type', '=', 'normal'), ('picking_type_id.warehouse_id', '=', operation.warehouse_id.id),
        ('picking_type_id.code', '=', 'mrp_operation'), ('picking_type_id.active', '=', True),
        ('picking_type_id.company_id', '=', env.company.id),
        ('company_id', 'in', [False, env.company.id]), ('product_tmpl_id', 'in', products.product_tmpl_id.ids),
    ])
    for bom in boms:
        picking_type = bom.picking_type_id
        if any(
            not loc or not loc.active or loc.usage != 'internal' or loc.company_id != env.company
            or not loc._child_of(operation.warehouse_id.view_location_id)
            for loc in (picking_type.default_location_src_id, picking_type.default_location_dest_id)
        ):
            continue
        options = variants[bom.product_tmpl_id]
        if bom.product_id:
            options &= bom.product_id
        for product in options:
            if (bom.product_qty > 0 and bom.product_uom_id
                    and bom.product_uom_id._has_common_reference(product.uom_id)):
                candidates[product.id].append(bom)
    pairs = {product: candidates[product.id][0] for product in products if len(candidates[product.id]) == 1}
    ambiguous = sum(len(matches) > 1 for matches in candidates.values())
    blocked_categories = set(env['product.category'].search([('id', 'child_of', roots.ids)]).ids)
    return pairs, len(products), ambiguous, blocked_categories


def _take_reserved(move, buckets):
    """Credit only native line quantities backed by physical stock and reservation."""
    remaining = max(0.0, move.product_qty)
    covered = 0.0
    for line in move.move_line_ids:
        if not remaining:
            break
        if line.state not in MOVE_OPEN or line.owner_id or line.product_id != move.product_id:
            continue
        key = line.product_id.id, line.location_id.id, line.lot_id.id, line.package_id.id
        qty = min(remaining, buckets.get(key, 0.0), max(0.0, line.quantity_product_uom))
        if qty:
            buckets[key] -= qty
            remaining -= qty
            covered += qty
    return covered


def premix_projection(env, products, cdc, premi, operation):
    ids = [product.id for product in products]
    locations = env['stock.location']
    cdc_ids = set(locations.search([('id', 'child_of', cdc.id), ('usage', '=', 'internal')]).ids)
    premi_ids = set(locations.search([('id', 'child_of', premi.id), ('usage', '=', 'internal')]).ids)
    groups = env['stock.quant']._read_group([
        ('company_id', '=', env.company.id), ('owner_id', '=', False),
        ('location_id.usage', '=', 'internal'), ('product_id', 'in', ids),
    ], ['product_id', 'location_id', 'lot_id', 'package_id'], ['quantity:sum', 'reserved_quantity:sum'])
    buckets = {}
    free_cdc = defaultdict(float)
    free_premi = defaultdict(float)
    for product, location, lot, package, on_hand, reserved in groups:
        key = product.id, location.id, lot.id, package.id
        buckets[key] = max(0.0, min(on_hand, reserved))
        if location.id in cdc_ids:
            free_cdc[product.id] += on_hand - reserved
        elif location.id in premi_ids:
            free_premi[product.id] += on_hand - reserved

    move_model = env['stock.move']
    common = [('company_id', '=', env.company.id), ('product_id', 'in', ids)]
    opened = common + [('state', 'in', list(MOVE_OPEN))]
    demand = defaultdict(float)
    covered = defaultdict(float)
    raw_moves = move_model.search(opened + [
        ('raw_material_production_id.state', 'in', list(MO_ACTIVE)),
    ], order='id')
    open_by_move = {}
    for move in raw_moves:
        demand[move.product_id.id] += max(0.0, move.product_qty)
        assigned = _take_reserved(move, buckets)
        covered[move.product_id.id] += assigned
        open_by_move[move.id] = max(0.0, move.product_qty - assigned)

    linked_available = {}
    for move in raw_moves:
        remaining = open_by_move[move.id]
        for incoming in move.move_orig_ids:
            if not remaining:
                break
            if (
                incoming.state not in MOVE_OPEN or incoming.product_id != move.product_id
                or incoming.company_id != env.company or incoming.picking_type_id.code != 'internal'
                or incoming.location_id.id not in cdc_ids | premi_ids
                or not incoming.location_dest_id._child_of(move.location_id)
            ):
                continue
            if incoming.id not in linked_available:
                linked_available[incoming.id] = _take_reserved(incoming, buckets)
            assigned = min(remaining, linked_available[incoming.id])
            linked_available[incoming.id] -= assigned
            remaining -= assigned
            covered[move.product_id.id] += assigned

    # A queued transfer is not additional supply. Credit only the physical PREMI
    # stock reserved for this route, which was omitted from free PREMI stock above.
    inbound_reserved = defaultdict(float)
    for move in move_model.search(opened + [
        ('picking_type_id.code', '=', 'internal'), ('location_id', 'in', list(premi_ids)),
        ('location_dest_id', 'in', list(cdc_ids)),
    ], order='id'):
        reserved = linked_available[move.id] if move.id in linked_available else _take_reserved(move, buckets)
        inbound_reserved[move.product_id.id] += reserved

    unfinished = defaultdict(float)
    for move in move_model.search(opened + [
        ('production_id.state', 'in', list(MO_ACTIVE)),
        ('production_id.picking_type_id.warehouse_id', '=', operation.warehouse_id.id),
        ('location_dest_id', 'in', list(premi_ids)), ('byproduct_id', '=', False),
    ]):
        if move.product_id == move.production_id.product_id:
            unfinished[move.product_id.id] += max(0.0, move.product_qty)

    # These drafts exist only after an operator has confirmed a Premix plan.
    for order in env['mrp.production'].search(common + [
        ('state', '=', 'draft'), ('ya_premix_planning_id.state', '=', 'confirmed'),
        ('location_dest_id', 'in', list(premi_ids)),
    ]):
        unfinished[order.product_id.id] += order.product_uom_id._compute_quantity(
            order.product_qty, order.product_id.uom_id, round=False,
        )

    result = {}
    for product in products:
        key = product.id
        cdc_qty = max(0.0, free_cdc[key])
        premi_qty = max(0.0, free_premi[key] + inbound_reserved[key])
        shortage = max(0.0, demand[key] - covered[key] - cdc_qty - premi_qty - unfinished[key])
        result[key] = {
            'qty_demand': demand[key], 'qty_covered': covered[key], 'qty_cdc': cdc_qty,
            'qty_premi': premi_qty, 'qty_open_production': unfinished[key],
            'qty_suggested': math.ceil(float_round(shortage, precision_digits=7)),
        }
    return result
