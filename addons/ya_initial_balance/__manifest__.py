{
    'name': 'YA Initial Balance & Go Live',
    'version': '19.0.1.9.1',
    'pre_init_hook': 'check_database',
    'license': 'LGPL-3',
    'author': 'YA Bakery',
    'depends': ['account', 'stock_account', 'account_asset_management', 'ya_ready_stock', 'purchase_stock'],
    'external_dependencies': {'python': ['openpyxl']},
    'data': ['ir.model.access.csv', 'views.xml', 'open_items.xml', 'cash_bank.xml', 'advances.xml', 'assets.xml', 'market.xml', 'continuation.xml', 'final_review.xml'],
}
