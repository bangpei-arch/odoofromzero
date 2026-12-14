"""Preview or apply the owner-approved metadata correction of one SKU in DEV."""

import os
import socket


if socket.gethostname().split('.')[0] != 'odoo19c':
    raise RuntimeError('STOP_WRONG_HOST')
if env.cr.dbname != 'erp-yussyakmal-mrp-test-RO_SO':
    raise RuntimeError('STOP_WRONG_DB')

APPLY = os.environ.get('YA_APPLY_WIP_10707') == '1'
OLD_CATEGORY = 'All / Premix'
NEW_CATEGORY = 'All / WIP Dapur'
POLICY_FIELDS = (
    'property_cost_method', 'property_valuation', 'property_stock_valuation_account_id',
    'property_stock_journal', 'property_price_difference_account_id',
    'property_stock_account_input_categ_id', 'property_stock_account_output_categ_id',
    'property_account_income_categ_id', 'property_account_expense_categ_id',
    'total_route_ids', 'removal_strategy_id', 'putaway_rule_ids',
)


def policy_value(category, field):
    value = category[field]
    if field in ('property_account_income_categ_id', 'property_account_expense_categ_id'):
        parent = category.parent_id
        while parent and not value:
            value = parent[field]
            parent = parent.parent_id
    if hasattr(value, 'ids'):
        return sorted(value.ids)
    return value


def run():
    products = env['product.product'].sudo().with_context(active_test=False, lang='en_US')
    product = products.search([('default_code', '=', '10707')], limit=2)
    if len(product) != 1 or not product.active:
        raise RuntimeError('STOP_SKU_10707_MISSING_DUPLICATE_OR_INACTIVE')
    template = product.product_tmpl_id
    if template.product_variant_ids != product:
        raise RuntimeError('STOP_PRODUCT_TEMPLATE_HAS_OTHER_VARIANTS')

    categories = env['product.category'].sudo().with_context(lang='en_US')
    old = categories.search([('complete_name', '=', OLD_CATEGORY)], limit=2)
    target = categories.search([('complete_name', '=', NEW_CATEGORY)], limit=2)
    if len(old) != 1 or len(target) != 1:
        raise RuntimeError('STOP_CATEGORY_MAPPING')

    bom = env['mrp.bom'].sudo().browse(1592).exists()
    if (
        not bom or bom.code != 'BOM10707' or bom.type != 'normal' or not bom.active
        or bom.product_tmpl_id != template or (bom.product_id and bom.product_id != product)
        or bom.picking_type_id.warehouse_id.code != 'ROTI'
    ):
        raise RuntimeError('STOP_BOM10707_BASELINE')
    old_name = template.name or ''
    if old_name.startswith('WIP ') and template.categ_id == target:
        print('WIP_10707_ALREADY_CORRECT')
        return
    if not old_name.startswith('Premik ') or template.categ_id != old:
        raise RuntimeError('STOP_UNEXPECTED_PRODUCT_METADATA')
    new_name = 'WIP ' + old_name.removeprefix('Premik ')

    companies = template.company_id or env['res.company'].sudo().search([])
    differences = []
    for company in companies:
        before = old.with_company(company)
        after = target.with_company(company)
        for field in POLICY_FIELDS:
            if field not in categories._fields:
                continue
            left = policy_value(before, field)
            right = policy_value(after, field)
            if left != right:
                differences.append((company.id, field, left, right))
        if 'cost_method' in template._fields and 'property_cost_method' in categories._fields:
            current_cost = template.with_company(company).cost_method
            if current_cost != after.property_cost_method:
                differences.append((company.id, 'effective_cost_method', current_cost, after.property_cost_method))

    print('WIP_10707_PREVIEW:', template.name, template.categ_id.complete_name,
          '->', new_name, target.complete_name, 'BOM:', bom.code, 'WAREHOUSE:', bom.picking_type_id.warehouse_id.code)
    for company_id, field, before, after in differences:
        print('WIP_10707_POLICY_DIFFERENCE:', company_id, field, before, after)
    if differences:
        raise RuntimeError('STOP_CATEGORY_POLICY_DIFFERENCE')
    if not APPLY:
        print('READ_ONLY_WIP_10707_READY')
        return

    move_model = env['stock.move'].sudo()
    move_domain = [('product_id', '=', product.id)]
    before_move_count = move_model.search_count(move_domain)
    quant_model = env['stock.quant'].sudo()
    quant_fields = ['quantity', 'reserved_quantity']
    before_quants = quant_model.search_read(move_domain, quant_fields, order='id')
    prices = [template.with_company(company).standard_price for company in companies]
    before_uom = product.uom_id
    with env.cr.savepoint():
        template.write({'name': new_name, 'categ_id': target.id})
        env.flush_all()
        if (
            template.name != new_name or template.categ_id != target or product.default_code != '10707'
            or product.uom_id != before_uom or move_model.search_count(move_domain) != before_move_count
            or quant_model.search_read(move_domain, quant_fields, order='id') != before_quants
            or [template.with_company(company).standard_price for company in companies] != prices
        ):
            raise RuntimeError('STOP_UNEXPECTED_CORRECTION_RESULT')
    env.cr.commit()
    print('DEV_WIP_10707_CORRECTED')


env.cr.rollback()
if not APPLY:
    env.cr.execute('SET TRANSACTION READ ONLY')
try:
    run()
finally:
    env.cr.rollback()
