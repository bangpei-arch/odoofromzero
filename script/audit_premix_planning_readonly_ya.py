"""Verify native Premix demand and supply references on DEV without writes."""

from collections import Counter, defaultdict
import socket


if socket.gethostname().split('.')[0] != 'odoo19c':
    raise RuntimeError('STOP_WRONG_HOST')
if env.cr.dbname != 'erp-yussyakmal-mrp-test-RO_SO':
    raise RuntimeError('STOP_WRONG_DB')

ACTIVE_MO = ('confirmed', 'progress', 'to_close')
OPEN_MOVE = ('waiting', 'confirmed', 'partially_available', 'assigned')


def audit_company(cdc, category):
    company = cdc.company_id
    stock = cdc.lot_stock_id
    if not stock or not stock.active or stock.usage != 'internal' or stock.company_id != company:
        print('STOP_CDC_STOCK_MAPPING:', company.id)
        return False
    product_model = env['product.product'].sudo().with_company(company)
    move_model = env['stock.move'].sudo().with_company(company)
    premix = product_model.search([
        ('categ_id', 'child_of', category.id),
        ('company_id', 'in', [False, company.id]),
        ('is_storable', '=', True),
    ])
    boms = env['mrp.bom'].sudo().with_company(company).search([
        ('type', '=', 'normal'),
        ('company_id', 'in', [False, company.id]),
        ('product_tmpl_id', 'in', premix.product_tmpl_id.ids),
    ])
    producers = boms.picking_type_id.warehouse_id.filtered(lambda warehouse: warehouse.company_id == company)
    producer_routes = [
        (wh.code, wh.lot_stock_id.complete_name,
         'stock overlaps CDC' if wh.lot_stock_id and (
             wh.lot_stock_id._child_of(stock) or stock._child_of(wh.lot_stock_id)
         ) else 'separate stock')
        for wh in producers
    ]
    print('PREMIX_MASTER:', company.id, 'CDC_STOCK:', stock.complete_name,
          'SKU_COUNT:', len(premix), 'NORMAL_BOMS:', len(boms), 'PRODUCERS:', producer_routes)
    native = [('company_id', '=', company.id), ('product_id', 'in', premix.ids)]
    open_moves = native + [('state', 'in', list(OPEN_MOVE))]
    demand = move_model.search(open_moves + [('raw_material_production_id.state', 'in', list(ACTIVE_MO))])
    output = move_model.search(open_moves + [
        ('production_id.state', 'in', list(ACTIVE_MO)), ('byproduct_id', '=', False),
    ]).filtered(lambda move: move.product_id == move.production_id.product_id)
    inbound = move_model.search(open_moves + [
        ('picking_type_id.code', '=', 'internal'),
        ('location_dest_id', 'child_of', stock.id),
        '!', ('location_id', 'child_of', stock.id),
    ])

    # A link into a still-open production order can describe the same incoming supply twice.
    # Show this evidence without counting unmatched transfers and open MO as additive.
    native_links = inbound.filtered(lambda move: bool(move.move_orig_ids.production_id))
    overlap = native_links.filtered(
        lambda move: bool(move.move_orig_ids.production_id & output.production_id),
    )
    print('PREMIX_DEMAND:', company.id, 'MO_COUNTS_BY_STATE:',
          sorted(Counter(demand.raw_material_production_id.mapped('state')).items()),
          'OPEN_RAW_MOVES:', len(demand))
    print('PREMIX_SUPPLY:', company.id, 'OPEN_MAIN_OUTPUT_MOVES:', len(output),
          'OPEN_CDC_INBOUND_MOVES:', len(inbound), 'INBOUND_WITH_NATIVE_MO_LINK:', len(native_links),
          'OVERLAP_WITH_OPEN_MO:', len(overlap))
    print('PREMIX_INBOUND_ROUTES:', company.id, sorted(Counter(
        (move.location_id.complete_name, move.location_dest_id.complete_name) for move in inbound
    ).items())[:10])

    sample = (premix.filtered(lambda product: product.default_code == '10690') | demand.product_id)[:5]
    quant_rows = env['stock.quant'].sudo().with_company(company)._read_group([
        ('company_id', '=', company.id), ('location_id', 'child_of', stock.id),
        ('location_id.usage', '=', 'internal'), ('owner_id', '=', False), ('product_id', 'in', sample.ids),
    ], ['product_id'], ['quantity:sum', 'reserved_quantity:sum'])
    balances = {product.id: (on_hand or 0, reserved or 0) for product, on_hand, reserved in quant_rows}
    raw_lines_cdc = defaultdict(float)
    raw_lines_elsewhere = defaultdict(float)
    for line in demand.move_line_ids.filtered(lambda line: line.product_id in sample):
        if line.state not in OPEN_MOVE:
            continue
        by_location = raw_lines_cdc if line.location_id._child_of(stock) else raw_lines_elsewhere
        by_location[line.product_id.id] += line.quantity_product_uom
    totals = []
    for moves in (demand, output, inbound, overlap):
        quantities = defaultdict(float)
        for move in moves:
            quantities[move.product_id.id] += move.product_qty
        totals.append(quantities)
    for product in sample:
        on_hand, reserved = balances.get(product.id, (0, 0))
        print('PREMIX_SKU:', product.default_code, product.uom_id.name,
              'MO_DEMAND:', totals[0][product.id], 'CDC_PHYSICAL:', on_hand, 'CDC_RESERVED:', reserved,
              'OPEN_RAW_LINE_QTY_AT_CDC:', raw_lines_cdc[product.id],
              'OPEN_RAW_LINE_QTY_OUTSIDE_CDC:', raw_lines_elsewhere[product.id],
              'OPEN_MO_OUTPUT:', totals[1][product.id], 'CDC_INBOUND:', totals[2][product.id],
              'INBOUND_LINKED_TO_OPEN_MO:', totals[3][product.id])

    posted_output = move_model.search(native + [
        ('state', '=', 'done'), ('production_id.state', '=', 'done'), ('byproduct_id', '=', False),
    ], order='date desc, id desc', limit=1)
    if posted_output and posted_output.product_id == posted_output.production_id.product_id:
        print('PREMIX_DONE_OUTPUT_SAMPLE:', posted_output.product_id.default_code,
              'MO_OPERATION:', posted_output.production_id.picking_type_id.warehouse_id.code,
              'FROM:', posted_output.location_id.complete_name,
              'TO:', posted_output.location_dest_id.complete_name)
    return True


env.cr.rollback()
env.cr.execute('SET TRANSACTION READ ONLY')
try:
    categories = env['product.category'].sudo().search([('complete_name', '=', 'All / Premix')])
    warehouses = env['stock.warehouse'].sudo().search([('code', '=', 'CDC')])
    if len(categories) != 1 or not warehouses:
        print('STOP_PREMIX_SCOPE:', 'CATEGORY_COUNT:', len(categories), 'CDC_COUNT:', len(warehouses))
    else:
        results = [audit_company(cdc, categories) for cdc in warehouses]
        if all(results):
            print('READ_ONLY_PREMIX_PLANNING_PASS')
finally:
    env.cr.rollback()
    print('NO_DB_WRITES_NO_CONFIG_CHANGE_NO_STOCK_MOVES')
