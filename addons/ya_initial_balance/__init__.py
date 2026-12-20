from odoo.exceptions import AccessError


def check_database(env):
    """Only the isolated DEV and staging database/role pairs may use this addon."""
    roles = {'uat-03-data': 'odoo_dev', 'uat-02': 'odoo_staging'}
    db = env.cr.dbname
    if db not in roles:
        raise AccessError('Database tidak diizinkan untuk modul ini.')
    env.cr.execute('SELECT current_database(), current_user')
    if env.cr.fetchone() != (db, roles[db]):
        raise AccessError('Database dan role PostgreSQL tidak sesuai.')


from . import models, posting, opening_stock, open_items, cash_bank, advances, assets, market, continuation, final_review
