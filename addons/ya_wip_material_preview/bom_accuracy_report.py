from collections import defaultdict
from datetime import datetime, time, timedelta
from hashlib import sha256
import json

from pytz import timezone, utc

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL, float_compare, float_round


_REPORT_TOKEN = object()
_QUANTITY_TOTALS = {'qty_plan:sum', 'qty_actual:sum', 'qty_variance:sum'}
_WEIGHTED_VARIANCE = 'variance_percent:avg'


def _wip_recipe_version(recipe):
    """Compare frozen recipes independently of the number of batches made."""
    count = recipe['recipe_count']
    components = sorted(
        (line['product_id'], line['uom_id'], float_round(line['gross_qty'] / count, precision_digits=7))
        for line in recipe['materials']
    )
    data = [recipe['bom_id'], recipe['uom_id'], recipe['recipe_qty'], components]
    return sha256(json.dumps(data, separators=(',', ':')).encode()).hexdigest()[:12]


def _wip_done_quantities(groups):
    outputs = defaultdict(float)
    inputs = defaultdict(lambda: defaultdict(float))
    for move, product, qty in groups:
        if not move or not product or not qty:
            continue
        if move.raw_material_production_id:
            inputs[move.raw_material_production_id.id][(product.id, product.uom_id.id)] += qty
        elif move.production_id and product == move.production_id.product_id and not move.byproduct_id:
            outputs[move.production_id.id] += qty
    return outputs, inputs


class WipBomAccuracyPeriod(models.TransientModel):
    _name = 'ya.wip.bom.accuracy.period'
    _description = 'Periode Akurasi BoM WIP'

    date_from = fields.Date(
        string='Dari Tanggal Selesai', required=True,
        default=lambda self: fields.Date.context_today(self) - timedelta(days=29),
    )
    date_to = fields.Date(string='Sampai Tanggal Selesai', required=True, default=fields.Date.context_today)

    def action_open_accuracy(self):
        self.ensure_one()
        self.check_access('read')
        report = self.env['ya.wip.bom.accuracy.report']
        report._check_wip_report_access()
        if self.date_from > self.date_to:
            raise UserError(_('Tanggal awal tidak boleh melebihi tanggal akhir.'))
        local_zone = timezone(self.env.context.get('tz') or self.env.user.tz or 'UTC')
        start = local_zone.localize(datetime.combine(self.date_from, time.min)).astimezone(utc)
        end = local_zone.localize(datetime.combine(self.date_to + timedelta(days=1), time.min)).astimezone(utc)
        rows, excluded = report._wip_accuracy_rows(start.replace(tzinfo=None), end.replace(tzinfo=None), local_zone)
        records = report.with_context(_ya_wip_report_token=_REPORT_TOKEN).create(rows) if rows else report.browse()
        action = self.env.ref('ya_wip_material_preview.action_wip_bom_accuracy_report').read()[0]
        action['domain'] = [('id', 'in', records.ids)]
        if excluded:
            action['name'] = _('Akurasi BoM WIP (%s MO di luar cakupan)', excluded)
        return action


class WipBomAccuracyReport(models.TransientModel):
    _name = 'ya.wip.bom.accuracy.report'
    _description = 'Akurasi BoM WIP'
    _rec_name = 'mo_id'
    _order = 'done_date desc, mo_id desc'
    _transient_max_hours = 4

    company_id = fields.Many2one('res.company', readonly=True, required=True)
    mo_id = fields.Many2one('mrp.production', string='MO', readonly=True, required=True)
    warehouse_id = fields.Many2one('stock.warehouse', string='Dapur', readonly=True, required=True)
    product_id = fields.Many2one('product.product', string='Produk WIP', readonly=True, required=True)
    bom_id = fields.Many2one('mrp.bom', string='BoM', readonly=True)
    recipe_version = fields.Char(string='Versi Resep', readonly=True, required=True)
    uom_id = fields.Many2one('uom.uom', string='UoM', readonly=True, required=True)
    done_date = fields.Date(string='Tanggal Selesai', readonly=True, required=True)
    qty_plan = fields.Float(string='Hasil Standar', digits='Product Unit', readonly=True, aggregator='sum')
    qty_actual = fields.Float(string='Hasil Aktual Bruto', digits='Product Unit', readonly=True, aggregator='sum')
    qty_variance = fields.Float(string='Selisih Hasil', digits='Product Unit', readonly=True, aggregator='sum')
    variance_percent = fields.Float(string='Selisih Hasil (%)', digits=(16, 2), readonly=True, aggregator='avg')
    ingredient_status = fields.Selection(
        [('match', 'Sesuai Resep'), ('different', 'Bahan Berbeda'), ('unknown', 'Data Bahan Belum Lengkap')],
        string='Pemakaian Bahan', readonly=True, required=True,
    )
    over_count = fields.Integer(string='MO Hasil Lebih', readonly=True, aggregator='sum')
    under_count = fields.Integer(string='MO Hasil Kurang', readonly=True, aggregator='sum')
    on_plan_count = fields.Integer(string='MO Tepat Rencana', readonly=True, aggregator='sum')

    @api.model
    def _check_wip_report_access(self):
        if not (self.env.user.has_group('mrp.group_mrp_user') and self.env.user.has_group('stock.group_stock_user')):
            raise AccessError(_('Gunakan akses Manufacturing dan Inventory untuk laporan ini.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_wip_report_access()
        if self.env.context.get('_ya_wip_report_token') is not _REPORT_TOKEN or any(
            vals.get('company_id') != self.env.company.id for vals in vals_list
        ):
            raise AccessError(_('Data laporan hanya dibuat dari MO WIP pada perusahaan aktif.'))
        return super().create(vals_list)

    @api.model
    def _wip_accuracy_rows(self, start, end, local_zone):
        company = self.env.company
        orders = self.env['mrp.production'].search([
            ('company_id', '=', company.id), ('state', '=', 'done'),
            ('ya_wip_planning_id', '!=', False),
            ('date_finished', '>=', start), ('date_finished', '<', end),
        ])
        eligible = orders.filtered(lambda order: not order.backorder_sequence)
        groups = self.env['stock.move.line']._read_group([
            ('company_id', '=', company.id), ('state', '=', 'done'),
            '|', ('move_id.production_id', 'in', eligible.ids), ('move_id.raw_material_production_id', 'in', eligible.ids),
        ], ['move_id', 'product_id'], ['quantity_product_uom:sum'])
        outputs, inputs = _wip_done_quantities(groups)
        rows = []
        for order in eligible:
            planning = order.ya_wip_planning_id
            recipe = next((row for row in (planning.confirmed_materials or [])
                           if row['product_id'] == order.product_id.id), None)
            actual = outputs.get(order.id, 0)
            if (
                planning.state != 'confirmed' or not recipe or not recipe['recipe_count']
                or not recipe['materials'] or recipe['qty_make'] <= 0 or actual <= 0
                or order.product_id.uom_id.id != recipe['uom_id']
            ):
                continue

            planned = recipe['qty_make']
            variance = actual - planned
            direction = float_compare(actual, planned, precision_digits=7)
            expected = {
                (line['product_id'], line['uom_id']): line['gross_qty'] for line in recipe['materials']
            }
            used = inputs.get(order.id, {})
            expected_units = {product_id: unit for product_id, unit in expected}
            if not used or any(
                product_id in expected_units and expected_units[product_id] != unit
                for product_id, unit in used
            ):
                status = 'unknown'
            elif any(float_compare(used.get(key, 0), expected.get(key, 0), precision_digits=7)
                     for key in used.keys() | expected.keys()):
                status = 'different'
            else:
                status = 'match'
            rows.append({
                'company_id': company.id, 'mo_id': order.id,
                'warehouse_id': planning.warehouse_id.id, 'product_id': order.product_id.id,
                'bom_id': order.bom_id.id if order.bom_id.id == recipe['bom_id'] else False,
                'recipe_version': _wip_recipe_version(recipe), 'uom_id': recipe['uom_id'],
                'done_date': utc.localize(order.date_finished).astimezone(local_zone).date(),
                'qty_plan': planned, 'qty_actual': actual, 'qty_variance': variance,
                'variance_percent': 100.0 * variance / planned, 'ingredient_status': status,
                'over_count': int(direction > 0), 'under_count': int(direction < 0),
                'on_plan_count': int(direction == 0),
            })
        return rows, len(orders) - len(rows)

    def _read_group_select(self, aggregate_spec, query):
        result = super()._read_group_select(aggregate_spec, query)
        if aggregate_spec not in _QUANTITY_TOTALS and aggregate_spec != _WEIGHTED_VARIANCE:
            return result

        def column(name):
            return self._field_to_sql(self._table, name, query)

        conditions = [
            SQL('COUNT(DISTINCT %s) = 1', column(name))
            for name in ('company_id', 'warehouse_id', 'product_id', 'uom_id', 'recipe_version')
        ]
        if aggregate_spec == _WEIGHTED_VARIANCE:
            result = SQL('100.0 * SUM(%s) / NULLIF(SUM(%s), 0)', column('qty_variance'), column('qty_plan'))
        return SQL('CASE WHEN %s THEN %s END', SQL(' AND ').join(conditions), result)

    @api.model
    @api.readonly
    def formatted_read_grouping_sets(self, domain, grouping_sets, aggregates=(), *, order=None):
        groups = super().formatted_read_grouping_sets(domain, grouping_sets, aggregates, order=order)
        guarded = _QUANTITY_TOTALS | {_WEIGHTED_VARIANCE}
        for grouping in groups:
            for row in grouping:
                for key in guarded.intersection(row):
                    if row[key] is False or row[key] is None:
                        del row[key]
        return groups

    def action_open_mo(self):
        self.ensure_one()
        self.check_access('read')
        self.mo_id.check_access('read')
        return {
            'type': 'ir.actions.act_window',
            'name': self.mo_id.name,
            'res_model': 'mrp.production',
            'res_id': self.mo_id.id,
            'views': [(False, 'form')],
            'target': 'current',
        }
