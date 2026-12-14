{
    'name': 'YA WIP Material Requirement',
    'version': '19.0.1.0.10',
    'category': 'Manufacturing',
    'summary': 'Material preparation, manufacturing, stock transfers and reports for WIP',
    'depends': ['ya_wip_planning'],
    'data': ['security/ir.model.access.csv', 'views/material_preview_views.xml', 'views/buffer_transfer_views.xml', 'views/bom_accuracy_report_views.xml', 'views/premix_planning_views.xml'],
    'installable': True,
    'license': 'LGPL-3',
}
