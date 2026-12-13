{
    'name': 'YA WIP Management',
    'version': '19.0.1.0.2',
    'category': 'Manufacturing',
    'summary': 'Independent kitchen WIP maximum stock configuration',
    'depends': ['mrp', 'stock'],
    'data': ['security/wip_security.xml', 'security/ir.model.access.csv',
             'views/wip_maximum_stock_views.xml'],
    'installable': True,
    'application': False,
    'auto_install': False,
    'license': 'LGPL-3',
}
