"""List Premix BoMs configured for ROTI and their native production evidence."""

import json
import socket

from odoo.exceptions import UserError


if socket.gethostname().split('.')[0] != 'odoo19c':
    raise RuntimeError('STOP_WRONG_HOST')
if env.cr.dbname != 'erp-yussyakmal-mrp-test-RO_SO':
    raise RuntimeError('STOP_WRONG_DB')


def category_tree(label):
    categories = env['product.category'].sudo().with_context(active_test=False)
    root = categories.search([('complete_name', '=', label)])
    if len(root) != 1:
        raise RuntimeError(f'STOP_CATEGORY_MAPPING: {label} ({len(root)})')
    return set(categories.search([('id', 'child_of', root.id)]).ids)


def product_label(product):
    return {'sku': product.default_code or '', 'name': product.name, 'category': product.categ_id.complete_name}


def audit_roti(warehouse, premix_categories, wip_categories):
    company = warehouse.company_id
    products = env['product.product'].sudo().with_company(company).search([
        ('company_id', 'in', [False, company.id]),
        ('categ_id', 'in', sorted(premix_categories)),
        ('is_storable', '=', True),
    ])
    boms = env['mrp.bom'].sudo().with_company(company).search([
        ('company_id', 'in', [False, company.id]),
        ('type', '=', 'normal'),
        ('product_tmpl_id', 'in', products.product_tmpl_id.ids),
        ('picking_type_id.warehouse_id', '=', warehouse.id),
    ], order='id')
    posted = env['mrp.production'].sudo().with_company(company)._read_group([
        ('company_id', '=', company.id),
        ('state', '=', 'done'),
        ('bom_id', 'in', boms.ids),
        ('picking_type_id.warehouse_id', '=', warehouse.id),
    ], ['bom_id', 'product_id'], ['__count', 'date_finished:max'])
    history = {(bom.id, product.id): (count, str(date or '')) for bom, product, count, date in posted}
    variants_by_template = products.grouped('product_tmpl_id')
    count = 0
    found_products = set()
    for bom in boms:
        candidates = variants_by_template[bom.product_tmpl_id]
        if bom.product_id:
            candidates &= bom.product_id
        for product in candidates:
            direct = bom.bom_line_ids.filtered(lambda line: not line._skip_bom_line(product)).product_id
            flags = []
            try:
                _boms, lines = bom.explode(product, 1, picking_type=bom.picking_type_id)
                effective = direct | products.browse([line.product_id.id for line, _data in lines])
            except UserError as error:
                effective = direct
                flags.append(f'BOM_EXPLOSION_REVIEW: {error}')
            if any(component.categ_id.id in premix_categories for component in effective):
                flags.append('CONTAINS_PREMIX')
            if any(component.categ_id.id in wip_categories for component in effective):
                flags.append('CONTAINS_WIP_DAPUR')
            mo_count, last_finished = history.get((bom.id, product.id), (0, ''))
            data = {
                'bom_id': bom.id,
                'bom_reference': bom.code or '',
                'output': product_label(product),
                'operation_type': bom.picking_type_id.name,
                'operations': bom.operation_ids.mapped('name'),
                'components': [product_label(component) for component in effective.sorted('id')],
                'done_mo_in_roti': mo_count,
                'latest_done_utc': last_finished,
                'flags': flags,
            }
            print('ROTI_PREMIX_BOM:', json.dumps(data, ensure_ascii=False))
            count += 1
            found_products.add(product.id)
    print('ROTI_PREMIX_SUMMARY:', 'COMPANY:', company.id,
          'BOM_RECORDS:', len(boms), 'BOM_SKU_PAIRS:', count, 'UNIQUE_SKUS:', len(found_products))


env.cr.rollback()
env.cr.execute('SET TRANSACTION READ ONLY')
try:
    warehouses = env['stock.warehouse'].sudo()
    cdc_companies = warehouses.search([('code', '=', 'CDC')]).company_id
    roti_warehouses = warehouses.search([('code', '=', 'ROTI'), ('company_id', 'in', cdc_companies.ids)])
    if not cdc_companies or not roti_warehouses:
        raise RuntimeError('STOP_CDC_ROTI_WAREHOUSE_MAPPING')
    premix_categories = category_tree('All / Premix')
    wip_categories = category_tree('All / WIP Dapur')
    for warehouse in roti_warehouses:
        audit_roti(warehouse, premix_categories, wip_categories)
    print('READ_ONLY_PREMIX_ROTI_BOM_PASS')
finally:
    env.cr.rollback()
    print('NO_DB_WRITES_NO_CONFIG_CHANGE_NO_STOCK_MOVES')
