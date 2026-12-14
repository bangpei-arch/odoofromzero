from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL, float_compare

from .material_preview import format_production_date
from .premix_supply import premix_projection, premix_recipes, warehouse_scope


_PLANNING_TOKEN = object()
_PLAN_FIELDS = ('qty_demand', 'qty_covered', 'qty_cdc', 'qty_premi', 'qty_open_production', 'qty_suggested')


class PremixPlanningLock(models.Model):
    _name = 'ya.premix.planning.lock'
    _description = 'Premix Planning Confirmation Lock'
    _log_access = False

    company_id = fields.Many2one('res.company', required=True, ondelete='cascade')
    revision = fields.Integer(required=True, default=0)
    _unique_company = models.Constraint('UNIQUE (company_id)', 'Satu kunci Planning Premix per perusahaan.')


class PremixPlanning(models.Model):
    _name = 'ya.premix.planning'
    _description = 'Planning Premix'
    _order = 'production_date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='No. Planning', required=True, readonly=True, default='/', copy=False)
    company_id = fields.Many2one('res.company', required=True, readonly=True, default=lambda self: self.env.company)
    production_date = fields.Date(string='Tanggal Produksi', required=True, default=fields.Date.context_today)
    state = fields.Selection([('draft', 'Draft'), ('confirmed', 'Confirmed')], default='draft',
                             required=True, readonly=True, copy=False)
    snapshot_at = fields.Datetime(string='Data per', readonly=True, copy=False)
    review_note = fields.Char(readonly=True, copy=False)
    line_ids = fields.One2many('ya.premix.planning.line', 'planning_id', string='SKU Premix', copy=False)
    production_ids = fields.One2many('mrp.production', 'ya_premix_planning_id', readonly=True)
    template_count = fields.Integer(string='SKU Template', compute='_compute_template_count')

    @api.depends('line_ids')
    def _compute_template_count(self):
        for plan in self:
            plan.template_count = len(plan.line_ids)

    def _guard_actor(self):
        if not (self.env.user.has_group('mrp.group_mrp_user') and self.env.user.has_group('stock.group_stock_user')):
            raise AccessError(_('Planning Premix memerlukan akses Manufacturing dan Inventory.'))
        if any(plan.company_id != self.env.company for plan in self):
            raise AccessError(_('Buka Planning Premix di perusahaan aktifnya.'))

    def _lock_draft(self):
        self._guard_actor()
        self.check_access('write')
        for plan in self.sorted('id'):
            self.env.cr.execute(SQL(
                "UPDATE %s SET write_date = write_date WHERE id = %s AND state = 'draft' RETURNING id",
                SQL.identifier(self._table), plan.id,
            ))
            if not self.env.cr.fetchone():
                raise UserError(_('Planning Premix sudah Confirmed dan terkunci.'))
        self.invalidate_recordset(['state'])

    @api.model_create_multi
    def create(self, vals_list):
        self._guard_actor()
        defaults = {'name': (False, None, '/', ''), 'state': (False, None, 'draft'),
                    'snapshot_at': (False, None), 'template_count': (False, None, 0),
                    'review_note': (False, None, ''), 'company_id': (False, self.env.company.id)}
        clean = []
        for values in vals_list:
            vals = dict(values)
            lines = vals.pop('line_ids', []) or []
            if any(command not in ([5, 0, 0], [6, 0, []], (5, 0, 0), (6, 0, [])) for command in lines):
                raise UserError(_('Baris Premix dimuat lewat Muat Data Premix.'))
            for field, accepted in defaults.items():
                if field in vals and vals[field] in accepted:
                    vals.pop(field)
            if set(vals) - {'production_date'}:
                raise UserError(_('Hanya Tanggal Produksi yang dapat diisi pada draft baru.'))
            sequence = self.env['ir.sequence'].next_by_code('ya.premix.planning')
            if not sequence:
                raise UserError(_('Nomor Planning Premix belum tersedia.'))
            clean.append(dict(vals, name=sequence, state='draft', company_id=self.env.company.id,
                              line_ids=[], production_ids=[], snapshot_at=False))
        return super().create(clean)

    def write(self, vals):
        self._lock_draft()
        if self.env.context.get('_ya_premix_planning_token') is _PLANNING_TOKEN:
            return super().write(vals)
        if set(vals) - {'production_date', 'line_ids'}:
            raise UserError(_('Hanya Tanggal Produksi dan Qty Buat yang dapat diubah.'))
        for command in vals.get('line_ids', []):
            if (len(command) != 3 or command[0] != fields.Command.UPDATE
                    or command[1] not in self.line_ids.ids or not isinstance(command[2], dict)
                    or set(command[2]) - {'qty_make'}):
                raise UserError(_('Baris Premix hanya dapat diubah pada kolom Qty Buat.'))
        return super().write(vals)

    def unlink(self):
        self._lock_draft()
        return super().unlink()

    def _source_values(self):
        cdc, premi, operation = warehouse_scope(self.env)
        recipes, product_count, ambiguous, blocked_categories = premix_recipes(self.env, operation)
        data = premix_projection(self.env, recipes, cdc, premi, operation)
        return operation, recipes, data, product_count, ambiguous, blocked_categories

    def action_load_premix(self):
        self.ensure_one()
        self._lock_draft()
        _operation, recipes, data, product_count, ambiguous, _blocked_categories = self._source_values()
        existing = {line.product_id.id: line for line in self.line_ids}
        obsolete = self.line_ids.filtered(lambda line: line.product_id.id not in data)
        if obsolete.filtered(lambda line: line.qty_make > 0):
            raise UserError(_('Ada SKU yang tidak lagi punya BoM PREMI valid. Set Qty Buat ke 0 sebelum Muat Data.'))
        internal = self.with_context(_ya_premix_planning_token=_PLANNING_TOKEN)
        obsolete.with_env(internal.env).unlink()
        new_rows = []
        for product, bom in recipes.items():
            source = data[product.id]
            line = existing.get(product.id)
            quantity = line.qty_make if line and line.manual_qty else source['qty_suggested']
            values = dict(source, qty_make=quantity, bom_id=bom.id, uom_id=product.uom_id.id)
            if line:
                line.with_env(internal.env).write(values)
            else:
                new_rows.append(dict(values, product_id=product.id, planning_id=self.id, manual_qty=False))
        if new_rows:
            internal.env['ya.premix.planning.line'].create(new_rows)
        note = _(
            '%(eligible)s dari %(total)s SKU stok Premix memiliki satu BoM PREMI yang valid. '
            'BoM ganda: %(ambiguous)s. Tanpa BoM PREMI yang valid: %(missing)s.',
            eligible=len(recipes), total=product_count, ambiguous=ambiguous,
            missing=product_count - len(recipes) - ambiguous,
        )
        internal.write({'snapshot_at': fields.Datetime.now(), 'review_note': note})
        return self._reload_form()

    def _reload_form(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'views': [(False, 'form')], 'target': 'current'}

    def _lock_company_confirm(self):
        # A real write on this company row fences concurrent Odoo/PG snapshots.
        table = SQL.identifier(self.env['ya.premix.planning.lock']._table)
        self.env.cr.execute(SQL(
            'INSERT INTO %s (company_id, revision) VALUES (%s, 1) '
            'ON CONFLICT (company_id) DO UPDATE SET revision = %s.revision + 1',
            table, self.company_id.id, table,
        ))

    def action_confirm_premix(self):
        self.ensure_one()
        self._lock_draft()
        self._lock_company_confirm()
        if not self.snapshot_at:
            raise UserError(_('Muat Data Premix terlebih dahulu.'))
        _operation, recipes, data, _total, _ambiguous, blocked_categories = self._source_values()
        bom_ids = {product.id: bom.id for product, bom in recipes.items()}
        if set(data) != set(self.line_ids.product_id.ids) or any(
            line.bom_id.id != bom_ids[line.product_id.id] or line.uom_id != line.product_id.uom_id
            or any(float_compare(line[key], data[line.product_id.id][key], precision_digits=7)
                   for key in _PLAN_FIELDS)
            for line in self.line_ids
        ):
            raise UserError(_('Data kebutuhan atau pasokan Premix berubah. Klik Muat Data Premix, '
                              'review Qty Buat, lalu Confirm lagi. Koreksi Qty manual dipertahankan.'))
        selected = self.line_ids.filtered(lambda line: line.qty_make > 0)
        if not selected:
            raise UserError(_('Isi Qty Buat untuk minimal satu SKU Premix.'))
        origin = f'{self.name} / {format_production_date(self.production_date)}'
        values = []
        for line in selected:
            operation = line.bom_id.picking_type_id
            if float_compare(line.qty_make, line.uom_id.round(line.qty_make), precision_digits=7):
                raise UserError(_('Qty Buat tidak sesuai kelipatan satuan stok: %s', line.product_id.display_name))
            direct = line.bom_id.bom_line_ids.filtered(
                lambda bom_line: not bom_line._skip_bom_line(line.product_id),
            ).product_id
            _boms, exploded = line.bom_id.explode(line.product_id, 1, picking_type=operation)
            ingredients = direct | self.env['product.product'].browse(
                [component.product_id.id for component, _data in exploded],
            )
            if any(product.categ_id.id in blocked_categories for product in ingredients):
                raise UserError(_('BoM Premix memakai WIP Dapur atau Premix sebagai bahan: %s', line.product_id.display_name))
            values.append({
                'ya_premix_planning_id': self.id, 'origin': origin, 'state': 'draft',
                'company_id': self.company_id.id, 'product_id': line.product_id.id,
                'product_qty': line.qty_make, 'product_uom_id': line.uom_id.id, 'bom_id': line.bom_id.id,
                'picking_type_id': operation.id, 'location_src_id': operation.default_location_src_id.id,
                'location_dest_id': operation.default_location_dest_id.id,
            })
        with self.env.cr.savepoint():
            order_model = self.env['mrp.production'].with_context(
                {}, allowed_company_ids=[self.company_id.id], _ya_premix_planning_token=_PLANNING_TOKEN,
            )
            orders = order_model.create(values)
            if any(order.state != 'draft' for order in orders):
                raise UserError(_('MO hasil Planning Premix harus tetap Draft.'))
            self.with_context(_ya_premix_planning_token=_PLANNING_TOKEN).write({'state': 'confirmed'})
        return self._reload_form()

    def action_open_premix_drafts(self):
        self.ensure_one()
        self._guard_actor()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('MO Premix'), 'res_model': 'mrp.production',
                'domain': [('ya_premix_planning_id', '=', self.id)], 'views': [(False, 'list'), (False, 'form')],
                'context': {'create': False}, 'target': 'current'}


class PremixPlanningLine(models.Model):
    _name = 'ya.premix.planning.line'
    _description = 'Baris Planning Premix'
    _order = 'id'

    planning_id = fields.Many2one('ya.premix.planning', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='planning_id.company_id', store=True, readonly=True)
    product_id = fields.Many2one('product.product', string='Produk Premix', required=True, readonly=True)
    bom_id = fields.Many2one('mrp.bom', string='BoM', required=True, readonly=True)
    uom_id = fields.Many2one('uom.uom', string='UoM', required=True, readonly=True)
    qty_demand = fields.Float(string='Kebutuhan MO Aktif', digits=(16, 7), readonly=True)
    qty_covered = fields.Float(string='Sudah Dialokasikan ke MO', digits=(16, 7), readonly=True)
    qty_cdc = fields.Float(string='Stok Tersedia CDC', digits=(16, 7), readonly=True)
    qty_premi = fields.Float(string='Stok di PREMI untuk CDC', digits=(16, 7), readonly=True)
    qty_open_production = fields.Float(string='Pasokan MO Berjalan', digits=(16, 7), readonly=True)
    qty_suggested = fields.Integer(string='Usulan Qty Buat', readonly=True)
    qty_make = fields.Integer(string='Qty Buat', required=True)
    manual_qty = fields.Boolean(readonly=True)
    _unique_sku = models.Constraint('UNIQUE (planning_id, product_id)', 'Satu baris per SKU per planning.')
    _positive_qty = models.Constraint('CHECK (qty_make >= 0)', 'Qty Buat harus nol atau positif.')

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_ya_premix_planning_token') is not _PLANNING_TOKEN:
            raise AccessError(_('Baris hanya dapat dimuat oleh Planning Premix.'))
        return super().create(vals_list)

    def write(self, vals):
        self.planning_id._lock_draft()
        if self.env.context.get('_ya_premix_planning_token') is _PLANNING_TOKEN:
            return super().write(vals)
        if set(vals) != {'qty_make'}:
            raise AccessError(_('Hanya Qty Buat yang dapat diubah.'))
        for line in self:
            super(PremixPlanningLine, line).write(dict(vals, manual_qty=vals['qty_make'] != line.qty_suggested))
        return True

    def unlink(self):
        self.planning_id._lock_draft()
        if self.env.context.get('_ya_premix_planning_token') is not _PLANNING_TOKEN:
            raise AccessError(_('Baris hanya dapat diganti oleh Muat Data Premix.'))
        return super().unlink()


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    ya_premix_planning_id = fields.Many2one('ya.premix.planning', readonly=True, copy=False,
                                          check_company=True, ondelete='restrict')
    _ya_premix_mo_unique = models.Constraint(
        'UNIQUE (ya_premix_planning_id, product_id)', 'SKU ini sudah memiliki MO dari Planning Premix.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        if (self.env.context.get('_ya_premix_planning_token') is not _PLANNING_TOKEN
                and (any(vals.get('ya_premix_planning_id') for vals in vals_list)
                     or self.env.context.get('default_ya_premix_planning_id'))):
            raise AccessError(_('MO Planning Premix hanya dibuat saat Confirm Planning.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'ya_premix_planning_id' in vals:
            raise AccessError(_('Referensi Planning Premix terkunci.'))
        if self.env.context.get('_ya_premix_planning_token') is not _PLANNING_TOKEN:
            locked_fields = {'product_id', 'bom_id', 'product_uom_id', 'product_qty',
                             'picking_type_id', 'location_src_id', 'location_dest_id'} & vals.keys()
            if locked_fields:
                for order in self.filtered(lambda row: row.ya_premix_planning_id and row.state == 'draft'):
                    if any(vals[key] != (order[key] if key == 'product_qty' else order[key].id)
                           for key in locked_fields):
                        raise UserError(_('Qty Buat, BoM dan lokasi mengikuti Planning Premix Confirmed.'))
        return super().write(vals)
