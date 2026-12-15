"""Navigation only: native MO Scrap action and existing posting guards remain authoritative."""
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.addons.ya_store_ro.models.packing_lock import design_b_enabled
from odoo.addons.ya_sale_production_capacity.models.pp1_native_sources import PP1SourceError
from odoo.addons.ya_sale_production_capacity.models.mo_scrap_guard import design_b_batch
from odoo.addons.ya_sale_production_capacity.models.mo_scrap_native_source import read_mo_scrap_proof
from odoo.addons.ya_sale_production_capacity.models.mo_scrap_reconciliation_rules import ScrapReconciliationError


class ManufacturingScrapNavigation(models.Model):
    _inherit = 'mrp.production'

    ya_scrap_nav_day = fields.Date(compute='_compute_ya_scrap_nav')
    ya_scrap_nav_slot = fields.Char(compute='_compute_ya_scrap_nav')
    ya_scrap_nav_wave = fields.Char(compute='_compute_ya_scrap_nav')
    ya_scrap_nav_kitchen = fields.Char(compute='_compute_ya_scrap_nav')
    ya_scrap_nav_actual = fields.Integer(compute='_compute_ya_scrap_nav')
    ya_scrap_nav_loss = fields.Integer(compute='_compute_ya_scrap_nav')
    ya_scrap_nav_net = fields.Integer(compute='_compute_ya_scrap_nav')
    ya_scrap_nav_uom = fields.Many2one('uom.uom', compute='_compute_ya_scrap_nav')
    ya_scrap_nav_status = fields.Selection([
        ('ready', 'Siap Scrap'), ('review', 'Perlu Review'),
        ('empty', 'Netto Habis'), ('closed', 'Tidak Eligible'),
    ], compute='_compute_ya_scrap_nav')

    @api.model
    def _ya_scrap_nav_allowed(self):
        return (design_b_enabled(self.env)
                and self.env.user.has_group('mrp.group_mrp_user')
                and self.env.user.has_group('stock.group_stock_user'))

    @api.model
    def _ya_scrap_nav_open_final(self, batch):
        Final = self.env['ya.sale.mo2.finalization'].sudo()
        if (not batch or batch.state != 'production_ok'
                or not batch.ya_pp1_design_b_snapshot
                or batch.ya_pp1_design_b_snapshot.get('facts', {}).get('company_id') != self.env.company.id
                or batch.ya_fg_transfer_ids or batch.ya_store_delivery_ids
                or batch.ya_package_assembly_mo_ids or batch.allocation_ids):
            return Final.browse()
        final = Final.search([('batch_id', '=', batch.id)])
        if (len(final) != 1 or not final.ya_pp2_design_b_snapshot
                or final.line_ids.ya_mo2_fg_picking_ids):
            return Final.browse()
        return final

    def _ya_scrap_nav_facts(self):
        self.ensure_one()
        if (not self._ya_scrap_nav_allowed() or self.company_id != self.env.company
                or self.state != 'done'):
            return None
        self.check_access('read')
        batch = design_b_batch(self, self.product_id)
        final = self._ya_scrap_nav_open_final(batch)
        if not final:
            return None
        excluded = set(x.strip() for x in (self.env['ir.config_parameter'].sudo().get_param(
            'ya_finished_packing_transfer.exclude_sku_codes', '11076') or '').split(',') if x.strip())
        if self.product_id.default_code in excluded or self.product_id.tracking != 'none' or not self.product_id.is_storable:
            return None
        native = self.sudo()
        wave = 'MO1' if native.ya_packing_batch_line_id else 'MO2'
        info = dict(day=batch.delivery_date, slot=batch.slot, wave=wave,
                    kitchen=self.picking_type_id.warehouse_id.name,
                    uom=self.product_id.uom_id, status='review', actual=0, loss=0, net=0)
        try:
            pp2 = final._ya_pp2_frozen_facts()
            facts = [r for r in pp2['sku_forecasts'] if r['product_id'] == self.product_id.id]
            if len(facts) != 1:
                return info
            fact = facts[0]
            if wave == 'MO1':
                if fact['mo1_id'] != self.id or native.ya_packing_batch_line_id.batch_id != batch:
                    return info
                planned = fact['preexisting_mo1_qty']
            else:
                line = final.line_ids.filtered(lambda l: l.mo_id.id == self.id)
                if len(line) != 1:
                    return info
                planned = line.qty_mo2
            route = fact['kitchen_route']
            if (self.bom_id.id != fact['bom_id']
                    or self.picking_type_id.id != route['picking_type_id']
                    or self.location_src_id.id != route['source_id']
                    or self.location_dest_id.id != route['destination_id']):
                return info
            proof = read_mo_scrap_proof(native, planned)
            info.update(actual=proof['finished'], loss=proof['scrapped'],
                        net=proof['net_entitlement'],
                        status='ready' if proof['net_entitlement'] else 'empty')
        except (PP1SourceError, ScrapReconciliationError, UserError):
            # An unresolved native Draft or inconsistent proof must not offer a new Scrap.
            return info
        return info

    @api.depends_context('uid', 'company')
    def _compute_ya_scrap_nav(self):
        for mo in self:
            fact = mo._ya_scrap_nav_facts() or {}
            mo.ya_scrap_nav_day = fact.get('day', False)
            mo.ya_scrap_nav_slot = fact.get('slot', False)
            mo.ya_scrap_nav_wave = fact.get('wave', False)
            mo.ya_scrap_nav_kitchen = fact.get('kitchen', False)
            mo.ya_scrap_nav_actual = fact.get('actual', 0)
            mo.ya_scrap_nav_loss = fact.get('loss', 0)
            mo.ya_scrap_nav_net = fact.get('net', 0)
            mo.ya_scrap_nav_uom = fact.get('uom', False)
            mo.ya_scrap_nav_status = fact.get('status', 'closed')

    @api.model
    def action_ya_open_scrap_production(self):
        if not self._ya_scrap_nav_allowed():
            raise AccessError(_('Manufacturing User dan Inventory User diperlukan untuk Scrap Produksi.'))
        batches = self.env['ya.packing.batch'].sudo().search([
            ('state', '=', 'production_ok'), ('ya_pp1_design_b_snapshot', '!=', False)])
        ids = set()
        for batch in batches:
            final = self._ya_scrap_nav_open_final(batch)
            if final:
                ids.update(batch.line_ids.mapped('mo_id').ids)
                ids.update(final.line_ids.mapped('mo_id').ids)
        # Actual MO access is evaluated as the current user, never sudo.
        visible = self.search([('id', 'in', sorted(ids)),
                               ('state', '=', 'done'), ('company_id', '=', self.env.company.id)])
        eligible = visible.filtered(lambda mo: bool(mo._ya_scrap_nav_facts()))
        action = self.env.ref('ya_mo_scrap_navigation.action_scrap_production').sudo().read()[0]
        action['domain'] = [('id', 'in', eligible.ids)]
        return action

    def action_ya_scrap_from_list(self):
        self.ensure_one()
        if not self._ya_scrap_nav_allowed():
            raise AccessError(_('Manufacturing User dan Inventory User diperlukan.'))
        self.check_access('read')
        fact = self._ya_scrap_nav_facts()
        if not fact or fact['status'] != 'ready':
            raise UserError(_('MO tidak eligible untuk Scrap baru. Refresh daftar atau periksa Scrap existing.'))
        # Native button and native stock.scrap.do_scrap revalidate the transaction.
        return self.button_scrap()
