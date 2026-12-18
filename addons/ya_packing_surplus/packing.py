"""Independent internal transfers after regular DO reservation, per delivery batch."""
from collections import Counter, defaultdict
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.addons.ya_store_ro.models.packing_lock import lock_ro_slot
from odoo.addons.ya_sale_production_capacity.models.closing_lifecycle import design_b_enabled
from odoo.addons.ya_sale_production_capacity.models.final_packing_proposal_rules import source_digest
from .rules import balances, check_stock, split, units, validate

ADMIN = 'ya_store_ro.group_ya_packing_admin'
TOKEN = object()
DEFAULTS = ('T_KD', 'T_SD')


def require(ok, message):
    if not ok:
        raise UserError(message)


def qty(move, field='quantity'):
    return move.product_uom._compute_quantity(move[field], move.product_id.uom_id, round=False)


def routes(env):
    pck = env['stock.warehouse'].search([('code', '=', 'PCK'), ('company_id', '=', env.company.id)])
    transit = env['stock.location'].search([('usage', '=', 'transit'),
        ('name', '=', 'Inter-warehouse transit'), ('company_id', 'in', [False, env.company.id])])
    require(len(pck) == len(transit) == 1 and pck.int_type_id and pck.lot_stock_id,
            'Periksa gudang PCK, tipe transfer internal dan lokasi transit.')
    return pck, transit


def valid_store(store, company):
    return (store.active and store.company_id == company and (store.code or '').startswith('T_')
            and store.lot_stock_id and store.in_type_id and store.in_type_id.code == 'incoming')


def batch_of(pick):
    return (pick.ya_fg_batch_id or pick.ya_mo2_fg_release_line_id.finalization_id.batch_id
            or pick.ya_mo3_fg_release_line_id.finalization_id.batch_id)


def historical_dispatch_totals(env, root, batch_ids, recorded_ids):
    """Read completed native store dispatches from pre-distribution batches.

    The immutable native batch link establishes attribution. A receipt or an
    open dispatch is never a second stock outflow from Packing.
    """
    totals = defaultdict(Counter)
    if not batch_ids:
        return totals
    company = env.company.id
    historical = env['stock.picking'].sudo().search([
        ('company_id', '=', company), ('state', '=', 'done'),
        ('ya_store_stage', '=', 'dispatch'), ('ya_store_batch_id', 'in', list(batch_ids)),
        ('id', 'not in', list(recorded_ids)), ('ya_source_dispatch_id', '=', False),
        ('ya_sp_batch_id', '=', False), ('ya_sp_source_id', '=', False)])
    if not historical:
        return totals
    packing = env['stock.warehouse'].sudo().search([
        ('company_id', '=', company), ('code', '=', 'PCK'), ('lot_stock_id', '=', root.id)])
    transit = env['stock.location'].sudo().search([
        ('usage', '=', 'transit'), ('name', '=', 'Inter-warehouse transit'),
        ('company_id', 'in', [False, company])])
    if len(packing) != 1 or len(transit) != 1 or not packing.out_type_id:
        return totals
    for pick in historical:
        store = pick.ya_store_warehouse_id
        if (not store or store.company_id.id != company or not (store.code or '').startswith('T_')
                or pick.picking_type_id != packing.out_type_id
                or pick.location_id != root or pick.location_dest_id != transit):
            continue
        moves = [m for m in pick.move_ids if m.state != 'cancel' and not m.scrap_id]
        if not moves or any(m.state != 'done' or m.company_id.id != company
                            or m.location_id != root or m.location_dest_id != transit for m in moves):
            continue
        try:
            amounts = Counter()
            for move in moves:
                amounts[move.product_id.id] += units(qty(move))
        except ValueError:
            continue
        totals[pick.ya_store_batch_id.id].update(amounts)
    return totals

def stock_by_batch(env, root, target_ids):
    """Account for actual finished receipts, linked scrap, package assembly and
    completed dispatches. Other batches protect stock even before DO reservation.
    Only company-scoped read aggregates use sudo. Transfers run as the operator.
    """
    company = env.company.id
    Picking = env['stock.picking'].sudo()
    received = defaultdict(Counter)
    used = defaultdict(Counter)
    sent = defaultdict(Counter)
    incoming = Picking.search([('state', '=', 'done'), ('company_id', '=', company),
        ('location_dest_id', '=', root.id), '|', '|', ('ya_fg_batch_id', '!=', False),
        ('ya_mo2_fg_release_line_id', '!=', False), ('ya_mo3_fg_release_line_id', '!=', False)])
    for pick in incoming:
        bid = batch_of(pick).id
        for move in pick.move_ids:
            if move.state != 'done':
                continue
            pid = move.product_id.id
            if move.scrap_id and move.location_id.id == root.id:
                received[bid][pid] -= qty(move)
            elif not move.scrap_id and move.location_dest_id.id == root.id:
                received[bid][pid] += qty(move)
    releases = env['ya.final.packing.release'].sudo().search([('company_id', '=', company)])
    for release in releases:
        bid = release.batch_id.id
        for mo in release.assembly_ids:
            for move in mo.move_raw_ids:
                pid = move.product_id.id
                if move.state == 'done' and move.location_id.id == root.id and pid in received[bid]:
                    used[bid][pid] += qty(move)
            for move in mo.move_finished_ids:
                if move.state == 'done' and move.location_dest_id.id == root.id and move.product_id == mo.product_id:
                    received[bid][move.product_id.id] += qty(move)
    distributions = env['ya.final.packing.distribution'].sudo().search([('release_id', 'in', releases.ids)])
    picks = defaultdict(list)
    for dist in distributions:
        picks[dist.release_id.batch_id.id].extend(dist.dispatch_ids | dist.customer_ids)
    extra = Picking.search([('company_id', '=', company), ('ya_sp_batch_id', '!=', False),
                            ('ya_sp_source_id', '=', False)])
    for p in extra:
        picks[p.ya_sp_batch_id.id].append(p)
    pending = defaultdict(Counter)
    waiting, issues = set(), {}
    for bid, deliveries in picks.items():
        for pick in deliveries:
            if pick.state == 'cancel':
                if not pick.ya_sp_batch_id:
                    issues[bid] = 'DO reguler dibatalkan. Periksa alokasi sebelum distribusi sisa.'
                continue
            if pick.state != 'done':
                waiting.add(bid)
                if pick.state != 'assigned':
                    issues[bid] = 'Selesaikan reservasi atau validasi pengiriman terlebih dahulu.'
            for m in pick.move_ids:
                if m.scrap_id or m.state == 'cancel':
                    continue
                if m.location_id.id != root.id:
                    issues[bid] = 'Lokasi asal pengiriman berbeda dari PCK.'
                    continue
                if m.state == 'done':
                    sent[bid][m.product_id.id] += qty(m)
                else:
                    if m.state != 'assigned' or abs(m.quantity - m.product_uom_qty) > 1e-7:
                        issues[bid] = 'Selesaikan reservasi atau validasi pengiriman terlebih dahulu.'
                    pending[bid][m.product_id.id] += qty(m, 'product_uom_qty')
    # Legacy store DOs have a native batch link but no Final Packing Distribution.
    # Account only for proven completed outflows, without making legacy batches
    # eligible for a new surplus transfer or counting a modern DO twice.
    distribution_batches = {dist.release_id.batch_id.id for dist in distributions}
    recorded_ids = {pick.id for deliveries in picks.values() for pick in deliveries}
    historical = historical_dispatch_totals(
        env, root, set(received) - distribution_batches, recorded_ids)
    for bid, amounts in historical.items():
        # Preserve protection when historical evidence exceeds the available
        # batch receipt. Never offset an unexplained deficit with another batch.
        if any(amount > received[bid][pid] - used[bid][pid] - sent[bid][pid] - pending[bid][pid]
               for pid, amount in amounts.items()):
            continue
        sent[bid].update(amounts)
    outstanding = Counter()
    for bid, items in received.items():
        for pid, amount in items.items():
            outstanding[pid] += max(0, amount - used[bid][pid] - sent[bid][pid])
    physical, reserved = Counter(), Counter()
    for q in env['stock.quant'].sudo().search([('company_id', '=', company), ('location_id', '=', root.id),
            ('product_id', 'in', list(outstanding)), ('lot_id', '=', False),
            ('package_id', '=', False), ('owner_id', '=', False)]):
        physical[q.product_id.id] += q.quantity
        reserved[q.product_id.id] += q.reserved_quantity
    result = {}
    for bid in target_ids:
        need = {}
        if bid not in picks or not received[bid]:
            issues[bid] = 'DO atau bukti penerimaan hasil produksi belum tersedia.'
        try:
            need = balances(received[bid], used[bid], sent[bid], pending[bid])
            check_stock(need, physical, reserved, outstanding)
        except ValueError as exc:
            issues[bid] = str(exc)
        result[bid] = (need, bid in waiting, issues.get(bid))
    return result


class Batch(models.Model):
    _inherit = 'ya.packing.batch'

    ya_sp_status = fields.Selection([('review','Periksa stok'), ('open','Sisa belum dibagi'),
        ('pending','Menunggu pengiriman'), ('done','Packing selesai')],
        compute='_compute_sp_status', groups=ADMIN)

    def _compute_sp_status(self):
        self.ya_sp_status = False
        ready = self.filtered(lambda b: b.ya_allocation_status == 'done')
        if not ready:
            return
        pck = self.env['stock.warehouse'].search([('code','=','PCK'),('company_id','=',self.env.company.id)])
        if len(pck) != 1:
            ready.ya_sp_status = 'review'
            return
        data = stock_by_batch(self.env, pck.lot_stock_id, ready.ids)
        for b in ready:
            need, waiting, issue = data[b.id]
            b.ya_sp_status = 'review' if issue else 'open' if need else 'pending' if waiting else 'done'

    def _sp_balance(self):
        self.ensure_one()
        require(design_b_enabled(self.env) and self.env.user.has_group(ADMIN), 'Khusus Admin Packing.')
        self.check_access('read')
        lock_ro_slot(self.env.cr, self.delivery_date, self.slot)
        self.env.invalidate_all()
        dist = self.env['ya.final.packing.distribution'].search([
            ('release_id.batch_id','=',self.id), ('release_id.company_id','=',self.env.company.id)])
        require(len(dist) == 1, 'Terbitkan DO reguler terlebih dahulu.')
        evidence = dist.release_id._verified_review()
        pck, transit = routes(self.env)
        supply = evidence['demand']['supply']
        require(supply['batch_id'] == self.id and supply['pck_id'] == pck.id,
                'Asal batch atau gudang Packing berubah.')
        need, waiting, issue = stock_by_batch(self.env, pck.lot_stock_id, self.ids)[self.id]
        require(not issue, issue)
        require(need, 'Semua stok sudah dialokasikan. Menunggu pengiriman.' if waiting else
                'Tidak ada sisa produk jadi pada jadwal ini.')
        return need, pck, transit

    def action_sp_open(self):
        need, pck, transit = self._sp_balance()
        defaults = self.env['stock.warehouse'].search([('company_id','=',self.env.company.id),
                                                     ('code','in',list(DEFAULTS))])
        wizard = self.env['ya.packing.surplus'].create(dict(batch_id=self.id,
            store_ids=[(6,0,defaults.ids)]))
        return wizard._fill(need)

    def action_sp_history(self):
        self.ensure_one()
        self.check_access('read')
        require(self.env.user.has_group(ADMIN), 'Khusus Admin Packing.')
        return dict(type='ir.actions.act_window', name='Transfer dan Penerimaan Sisa Packing',
                    res_model='stock.picking', view_mode='list,form',
                    domain=[('ya_sp_batch_id','=',self.id),('company_id','=',self.env.company.id)],
                    context={'create':False})


class Wizard(models.TransientModel):
    _name = 'ya.packing.surplus'
    _description = 'Distribusi Sisa Packing'

    current_company_id = fields.Many2one('res.company', default=lambda self:self.env.company, readonly=True)
    batch_id = fields.Many2one('ya.packing.batch', required=True, readonly=True)
    store_ids = fields.Many2many('stock.warehouse', string='Toko tujuan')
    line_ids = fields.One2many('ya.packing.surplus.line','wizard_id')
    digest = fields.Char(readonly=True)
    summary = fields.Text(readonly=True, string='Sisa per produk')

    def _stores(self):
        self.ensure_one()
        require(self.store_ids and all(valid_store(w, self.env.company) for w in self.store_ids),
                'Pilih gudang toko aktif berkode T_ dengan lokasi penerimaan yang valid.')
        return self.store_ids.sorted(key=lambda w: (DEFAULTS.index(w.code) if w.code in DEFAULTS else 2, w.code))

    def _fill(self, need):
        stores = self._stores()
        products = self.env['product.product'].browse(sorted(need))
        lines = [(0,0,dict(product_id=pid,store_id=wid,amount=q))
                 for pid,wid,q in split(need,stores.ids)]
        self.write(dict(digest=source_digest([self.batch_id.id,need,stores.ids]),
            summary='\n'.join('%s · %s %s' % (p.display_name,need[p.id],p.uom_id.name) for p in products),
            line_ids=[(5,0,0)]+lines))
        return dict(type='ir.actions.act_window',name='Distribusi Sisa Packing',
                    res_model=self._name, res_id=self.id, view_mode='form',target='new')

    def action_split(self):
        self.ensure_one()
        return self._fill(self.batch_id._sp_balance()[0])

    def action_transfer(self):
        self.ensure_one()
        self.check_access('write')
        batch = self.batch_id
        with self.env.cr.savepoint():
            need,pck,transit = batch._sp_balance()
            stores = self._stores()
            require(self.digest == source_digest([batch.id,need,stores.ids]),
                    'Toko atau saldo berubah. Klik Hitung Ulang.')
            try:
                orders = validate(need,stores.ids,[(l.product_id.id,l.store_id.id,l.amount)
                                                   for l in self.line_ids])
            except ValueError as exc:
                raise UserError(str(exc)) from exc
            origin = 'Kelebihan Packing / %s / %s' % (batch.delivery_date_label,batch.slot)
            for store in stores:
                if store.id not in orders:
                    continue
                pick = self.env['stock.picking']._sp_create(batch,store,pck.int_type_id,
                    pck.lot_stock_id,transit,orders[store.id],origin)
                pick.action_assign()
                require(pick.state == 'assigned','Reservasi tidak lengkap untuk '+store.display_name)
                pick._sp_check()
        return batch.action_sp_history()


class Line(models.TransientModel):
    _name = 'ya.packing.surplus.line'
    _description = 'Pembagian produk jadi ke toko'
    _order = 'id'

    wizard_id = fields.Many2one('ya.packing.surplus', required=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', required=True, readonly=True)
    store_id = fields.Many2one('stock.warehouse', required=True, readonly=True)
    amount = fields.Float(string='Qty Kirim', required=True)
    unit_id = fields.Many2one(related='product_id.uom_id')


class Picking(models.Model):
    _inherit = 'stock.picking'

    ya_sp_batch_id = fields.Many2one('ya.packing.batch', copy=False, readonly=True, index=True, ondelete='restrict')
    ya_sp_store_id = fields.Many2one('stock.warehouse', copy=False, readonly=True, ondelete='restrict')
    ya_sp_source_id = fields.Many2one('stock.picking', copy=False, readonly=True, ondelete='restrict')
    ya_sp_plan = fields.Json(copy=False, readonly=True)
    _one_sp_receipt = models.Constraint('UNIQUE(ya_sp_source_id)','Transfer sudah memiliki penerimaan toko.')

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_sp_internal') is not TOKEN:
            for key in ('ya_sp_batch_id','ya_sp_store_id','ya_sp_source_id','ya_sp_plan'):
                require(not self.env.context.get('default_'+key) and not any(v.get(key) for v in vals_list),
                        'Gunakan Distribusi Sisa Packing.')
        return super().create(vals_list)

    def write(self, vals):
        if {'ya_sp_batch_id','ya_sp_store_id','ya_sp_source_id','ya_sp_plan'}.intersection(vals):
            raise UserError('Identitas transfer sisa terkunci.')
        return super().write(vals)

    @api.model
    def _sp_create(self,batch,store,operation,src,dst,items,origin,source=None):
        require(operation and operation.warehouse_id.company_id == self.env.company, 'Tipe operasi tidak sesuai.')
        pick = self.with_context(_sp_internal=TOKEN).create(dict(
            ya_sp_batch_id=batch.id,ya_sp_store_id=store.id,ya_sp_source_id=source.id if source else False,
            ya_sp_plan={str(k):v for k,v in items.items()},company_id=self.env.company.id,
            picking_type_id=operation.id,location_id=src.id,location_dest_id=dst.id,
            origin=origin)).with_env(self.env)
        vals = []
        for pid,q in sorted(items.items()):
            product = self.env['product.product'].browse(pid)
            require(product.is_storable and product.tracking == 'none',
                    'Periksa satuan atau pelacakan '+product.display_name)
            vals.append(dict(picking_id=pick.id,company_id=pick.company_id.id,product_id=pid,
                product_uom=product.uom_id.id,product_uom_qty=q,location_id=src.id,location_dest_id=dst.id))
        self.env['stock.move'].create(vals)
        pick.action_confirm()
        return pick

    def _sp_check(self, allow_short=False):
        self.ensure_one()
        store = self.ya_sp_store_id
        require(self.company_id == self.env.company and valid_store(store,self.company_id),
                'Perusahaan atau toko transfer tidak sesuai.')
        # Shop users can validate their incoming operation without read access to PCK master data.
        pck,transit = routes(self.sudo().env)
        if self.ya_sp_source_id:
            src,dst,operation = transit,store.lot_stock_id,store.in_type_id
            parent = self.ya_sp_source_id.sudo()
            require(parent.state == 'done' and parent.ya_sp_store_id == store
                    and parent.ya_sp_plan == self.ya_sp_plan and parent.ya_sp_batch_id == self.ya_sp_batch_id,
                    'Periksa referensi pengiriman surplus.')
        else:
            src,dst,operation = pck.lot_stock_id,transit,pck.int_type_id
        require((self.location_id,self.location_dest_id,self.picking_type_id) == (src,dst,operation),
                'Rute transfer sisa berubah.')
        found = Counter()
        for m in self.move_ids:
            if allow_short and m.state == 'cancel':
                continue
            require(m.state != 'cancel' and m.product_uom == m.product_id.uom_id
                    and m.location_id == src and m.location_dest_id == dst and (m.move_line_ids or not m.quantity)
                    and all(l.location_id == src and l.location_dest_id == dst and not
                            (l.lot_id or l.owner_id or l.package_id or l.result_package_id) for l in m.move_line_ids)
                    and m.quantity >= 0 and m.quantity == round(m.quantity)
                    and (m.quantity <= m.product_uom_qty if allow_short else m.quantity == m.product_uom_qty > 0),
                    'Periksa qty, satuan dan lokasi transfer sisa.')
            found[str(m.product_id.id)] += m.quantity
        if allow_short:
            require(any(found.values()) and all(q <= self.ya_sp_plan.get(pid,-1) for pid,q in found.items()),
                    'Qty terima harus positif dan tidak melebihi pengiriman.')
        else:
            require(dict(found) == self.ya_sp_plan,'Jumlah produk berbeda dari pembagian surplus.')

    def action_cancel(self):
        require(not self.filtered('ya_sp_source_id'),
                'Penerimaan sisa sudah terkait pengiriman ke transit. Periksa qty terima di toko.')
        return super().action_cancel()

    def button_validate(self):
        if self.filtered('ya_sp_source_id'):
            require(len(self) == 1,'Validasi penerimaan sisa satu per satu.')
            self._sp_check(allow_short=True)
            return super(Picking,self.with_context(skip_backorder=True,cancel_backorder=True)).button_validate()
        return super().button_validate()

    def _action_done(self):
        picks = self.filtered('ya_sp_batch_id')
        if not picks:
            return super()._action_done()
        require(len(self) == 1,'Validasi transfer sisa satu per satu.')
        batch = self.ya_sp_batch_id.sudo()
        lock_ro_slot(self.env.cr,batch.delivery_date,batch.slot)
        incoming = bool(self.ya_sp_source_id)
        require(self.state not in ('cancel','done'),'Transfer sudah ditutup.')
        self._sp_check(allow_short=incoming)
        result = super(Picking,self.with_context(cancel_backorder=True))._action_done()
        require(self.state == 'done','Validasi transfer belum selesai.')
        self._sp_check(allow_short=incoming)
        if not self.ya_sp_source_id:
            store = self.ya_sp_store_id
            receipt = self._sp_create(batch,store,store.in_type_id,self.location_dest_id,
                store.lot_stock_id,{int(k):v for k,v in self.ya_sp_plan.items()},
                self.origin+' / '+self.name,self)
            receipt.action_assign()
            receipt._sp_check()
        return result
