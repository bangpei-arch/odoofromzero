"""Preview or move BOM10707 to the existing PREMI operation in DEV."""

import os
import socket


if socket.gethostname().split('.')[0] != 'odoo19c':
    raise RuntimeError('STOP_WRONG_HOST')
if env.cr.dbname != 'erp-yussyakmal-mrp-test-RO_SO':
    raise RuntimeError('STOP_WRONG_DB')

APPLY = os.environ.get('YA_APPLY_BOM10707_PREMI') == '1'


def run():
    products = env['product.product'].sudo().with_context(active_test=False, lang='en_US')
    product = products.search([('default_code', '=', '10707')], limit=2)
    if (
        len(product) != 1 or not product.active or not product.name.startswith('Premik ')
        or product.categ_id.complete_name != 'All / Premix'
    ):
        raise RuntimeError('STOP_PREMIX_10707_METADATA_REVIEW')

    boms = env['mrp.bom'].sudo()
    bom = boms.browse(1592).exists()
    if (
        not bom or bom.code != 'BOM10707' or not bom.active or bom.type != 'normal'
        or bom.product_tmpl_id != product.product_tmpl_id or (bom.product_id and bom.product_id != product)
    ):
        raise RuntimeError('STOP_BOM10707_BASELINE')
    operation = bom.picking_type_id
    current = operation.warehouse_id
    company = current.company_id
    if (
        current.code not in ('ROTI', 'PREMI') or not company
        or operation.code != 'mrp_operation' or operation.company_id != company
        or (bom.company_id and bom.company_id != company)
        or (product.company_id and product.company_id != company)
    ):
        raise RuntimeError('STOP_BOM10707_OPERATION_BASELINE')

    premi = env['stock.warehouse'].sudo().search([
        ('code', '=', 'PREMI'), ('company_id', '=', company.id), ('active', '=', True),
    ], limit=2)
    if len(premi) != 1:
        raise RuntimeError('STOP_PREMI_WAREHOUSE_MAPPING')
    target = premi.manu_type_id
    if (
        not target or not target.active or target.code != 'mrp_operation'
        or target.warehouse_id != premi or target.company_id != company
        or not premi.view_location_id
        or any(not location or not location.active or location.usage != 'internal'
               or location.company_id != company or not location._child_of(premi.view_location_id)
               for location in (target.default_location_src_id, target.default_location_dest_id))
    ):
        raise RuntimeError('STOP_PREMI_MANUFACTURING_LOCATION_MAPPING')
    if operation == target:
        print('DEV_BOM10707_ALREADY_PREMI')
        return
    if current.code != 'ROTI':
        raise RuntimeError('STOP_BOM10707_UNEXPECTED_PREMI_OPERATION')

    production = env['mrp.production'].sudo()
    open_orders = production.search([
        ('bom_id', '=', bom.id), ('state', 'not in', ['done', 'cancel']),
    ], limit=10)
    if open_orders:
        print('BOM10707_OPEN_MOS:', open_orders.mapped('name'))
        raise RuntimeError('STOP_BOM10707_HAS_OPEN_MO')

    duplicate_domain = [
        ('id', '!=', bom.id), ('type', '=', 'normal'),
        ('product_tmpl_id', '=', product.product_tmpl_id.id),
        ('picking_type_id', '=', target.id),
        ('company_id', 'in', [False, company.id]),
    ]
    if bom.product_id:
        duplicate_domain += [('product_id', 'in', [False, product.id])]
    if boms.search_count(duplicate_domain):
        raise RuntimeError('STOP_BOM10707_PREMI_OPERATION_CONFLICT')

    print('BOM10707_PREVIEW:', current.code, '->', premi.code,
          'SOURCE:', target.default_location_src_id.complete_name,
          'DESTINATION:', target.default_location_dest_id.complete_name)
    if not APPLY:
        print('READ_ONLY_BOM10707_PREMI_READY')
        return

    with env.cr.savepoint():
        bom.with_company(company).write({'picking_type_id': target.id})
        env.flush_all()
        if bom.picking_type_id != target:
            raise RuntimeError('STOP_BOM10707_OPERATION_WRITE_NOT_VERIFIED')
    env.cr.commit()
    print('DEV_BOM10707_MOVED_TO_PREMI')


env.cr.rollback()
if not APPLY:
    env.cr.execute('SET TRANSACTION READ ONLY')
try:
    run()
finally:
    env.cr.rollback()
