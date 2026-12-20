{
    'name': 'YA Picking List Sales Order',
    'version': '19.0.1.0.1',
    'pre_init_hook': 'check_database',
    'author': 'YA Bakery',
    'license': 'LGPL-3',
    'depends': ['ya_sale_production_capacity'],
    'external_dependencies': {'python': ['reportlab', 'xlsxwriter']},
    'data': ['ir.model.access.csv', 'views.xml'],
}
