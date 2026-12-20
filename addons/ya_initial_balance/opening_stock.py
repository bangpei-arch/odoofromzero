"""Opening movements on empty SKUs only. No direct quant edits or extra GL entries."""
import base64
from collections import defaultdict
from decimal import Decimal

from markupsafe import Markup
from odoo import fields, models
from odoo.exceptions import UserError

from .models import guard
from .posting import posted_hash
from .reader import parse, txt, money


class StockExample(models.TransientModel):
    _inherit = 'ya.opening.wizard'

    def action_stock_demo(self):
        guard(self)
        demo = self.create({'upload':base64.b64encode(self._sample_bytes('stock.xlsx')),
                            'filename':'stock.xlsx'})
        return demo.action_preview()


class StockOpening(models.Model):
    _inherit = 'ya.opening.run'

    stock_snapshot = fields.Json(copy=False)
    stock_report = fields.Html(copy=False)
    stock_by = fields.Many2one('res.users', string='Petugas stok')
    stock_on = fields.Datetime(string='Waktu masuk stok')
    stock_moves = fields.Many2many('stock.move','ya_opening_stock_rel','run_id','move_id',copy=False)
    return_moves = fields.Many2many('stock.move','ya_opening_return_rel','run_id','move_id',copy=False)

    def _stock_guard(self):
        guard(self)
        if not self.env.user.has_group('stock.group_stock_manager'):
            raise UserError('Posting fisik memerlukan akses Inventory Administrator dan Accounting Manager.')

    def _stock_rows(self):
        _, rows = parse(base64.b64decode(self.with_context(bin_size=False).source_file))
        result = []
        serials = set()
        for name,i,a in rows:
            if name != 'Stok' or not a[7]:
                continue
            code, path, lot = (txt(a[j]) for j in (0,3,4))
            p = self.env['product.product'].search([('default_code','=',code),
                ('company_id','in',[False,self.company_id.id])]).ensure_one()
            loc = self.env['stock.location'].search([('complete_name','=',path),('usage','=','internal'),
                ('company_id','=',self.company_id.id)]).ensure_one()
            inv = p.property_stock_inventory
            if (not inv or inv.usage!='inventory' or inv.valuation_account_id or loc.valuation_account_id
                    or not loc._should_be_valued() or inv._should_be_valued()):
                raise UserError(f'Stok {i}: periksa lokasi dan jurnal otomatis untuk {code}.')
            if p.categ_id.property_stock_valuation_account_id.code != txt(a[10]):
                raise UserError(f'Stok {i}: akun valuasi kategori {code} harus sesuai Excel.')
            qty, cost = Decimal(str(a[7])), Decimal(str(a[8]))
            amount = money(qty*cost)
            if amount <= 0 or qty % Decimal(str(p.uom_id.rounding)):
                raise UserError(f'Stok {i}: periksa biaya positif dan pembulatan satuan {code}.')
            if p.lot_valuated or a[5]:
                raise UserError(f'Stok {i}: valuasi per lot atau tanggal kedaluwarsa perlu konfigurasi terpisah.')
            if p.tracking=='serial':
                if (p.id,lot) in serials:
                    raise UserError(f'Stok {i}: nomor seri ganda.')
                serials.add((p.id,lot))
            result.append(dict(pid=p.id,sku=code,path=path,loc=loc.id,inv=inv.id,lot=lot,
                               qty=float(qty),cost=float(cost),amount=float(amount)))
        if not result:
            raise UserError('Tidak ada jumlah positif pada sheet Stok.')
        return result

    def _lock_products(self, rows):
        self._stock_guard()
        ids = sorted({r['pid'] for r in rows})
        cr = self.env.cr
        self.env.flush_all()
        cr.execute('SELECT id FROM product_product WHERE id=ANY(%s) ORDER BY id FOR UPDATE',[ids])
        cr.execute('SELECT id FROM stock_quant WHERE product_id=ANY(%s) ORDER BY id FOR UPDATE',[ids])
        products = self.env['product.product'].browse(ids)
        products.invalidate_recordset()
        return products

    def _inventory_state(self, products):
        domain = [('company_id','=',self.company_id.id),('product_id','in',products.ids)]
        quants = self.env['stock.quant'].search(domain+[('location_id.usage','in',['internal','transit'])])
        quants.invalidate_recordset()
        if any(q.reserved_quantity or q.inventory_quantity_set for q in quants):
            raise UserError('Ada reservasi atau opname berjalan. Stok tidak diubah.')
        quantities = defaultdict(float)
        for q in quants:
            if q.quantity:
                if q.package_id or q.owner_id:
                    raise UserError('Ada stok dalam kemasan atau milik pihak lain.')
                quantities[(q.product_id.id,q.location_id.id,q.lot_id.id)] += q.quantity
        return dict(quantities)

    def _stock_stamp(self, products):
        domain = [('company_id','=',self.company_id.id),('product_id','in',products.ids)]
        moves = self.env['stock.move'].search(domain+[('state','!=','cancel')],order='id')
        if any(m.state!='done' for m in moves):
            raise UserError('Ada mutasi terbuka untuk SKU ini. Periksa sebelum melanjutkan.')
        values = self.env['product.value'].search([('company_id','=',self.company_id.id),
                  '|',('product_id','in',products.ids),('move_id','in',moves.ids)],order='id')
        return [[m.id,str(m.write_date),m.quantity,m.value,m.location_id.id,m.location_dest_id.id] for m in moves] + [
            [v.id,str(v.write_date),v.value] for v in values]

    def _move_stock(self, rows, reverse=False):
        vals = []
        for row in rows:
            pid, qty = row['pid'],row['qty']
            p = self.env['product.product'].browse(pid)
            src,dst = (row['loc'],row['inv']) if reverse else (row['inv'],row['loc'])
            if reverse:
                if p.property_stock_inventory.id != dst:
                    raise UserError('Lokasi penyesuaian sudah berubah.')
            elif row['lot']:
                lots = self.env['stock.lot']
                lot = lots.search([('product_id','=',pid),('name','=',row['lot']),
                                   ('company_id','in',[False,self.company_id.id])])
                if not lot:
                    lot = lots.create({'product_id':pid,'name':row['lot'],'company_id':self.company_id.id})
                row['lot_id'] = lot.ensure_one().id
            common = dict(product_id=pid,location_id=src,location_dest_id=dst,company_id=self.company_id.id)
            vals.append(dict(common, product_uom=p.uom_id.id,product_uom_qty=qty,
                inventory_name=('Rollback ' if reverse else '')+self.move_id.ref,
                is_inventory=True,picked=True,state='confirmed',
                move_line_ids=[(0,0,dict(common,product_uom_id=p.uom_id.id,quantity=qty,
                                        lot_id=row.get('lot_id',False)))]))
        moves = self.env['stock.move'].create(vals)
        done = moves._action_done()
        if set(done.ids)!=set(moves.ids) or moves.account_move_id or any(m.state!='done' for m in moves):
            raise UserError('Mutasi tidak sesuai atau menghasilkan jurnal tambahan. Proses dibatalkan.')
        if reverse:
            for product in moves.product_id:
                total = sum(r['amount'] for r in rows if r['pid']==product.id)
                returned = sum(m.value for m in moves if m.product_id==product)
                if self.company_id.currency_id.compare_amounts(returned,total):
                    raise UserError('Selisih valuasi pembalik. Periksa HPP dan pembulatan.')
        else:
            self.env['product.value'].create([dict(move_id=m.id,value=row['amount'],
                description=self.move_id.ref) for m,row in zip(moves,rows)])
        for m,row in zip(moves,rows):
            if (m.account_move_id or m.product_id.id!=row['pid'] or m.quantity!=row['qty']
                    or (not reverse and (not m.is_in or self.company_id.currency_id.compare_amounts(m.value,row['amount'])))
                    or (reverse and not m.is_out)):
                raise UserError('Valuasi mutasi tidak sesuai. Proses dibatalkan.')
        return moves

    def _verify_stock(self, products, rows):
        current = self._inventory_state(products)
        expected = {(r['pid'],r['loc'],r.get('lot_id',False)):r['qty'] for r in rows}
        if current != expected or len(expected)!=len(rows):
            raise UserError('Jumlah fisik berubah atau tidak cocok dengan Excel.')
        products.invalidate_recordset()
        for p in products:
            amount = sum(r['amount'] for r in rows if r['pid']==p.id)
            if self.company_id.currency_id.compare_amounts(p.total_value,amount):
                raise UserError(f'Nilai total {p.default_code} berbeda dari Excel.')

    def action_post_stock(self):
        self._lock_run()
        self._stock_guard()
        if not self.active_day or self.stock_on or self.reversal_id:
            raise UserError('Stok sudah diposting atau simulasi tidak aktif.')
        run = self.with_context({},allowed_company_ids=[self.company_id.id])
        with self.env.cr.savepoint():
            if not run.move_id:
                run.action_post_opening()
            else:
                run._prepare_post()
            if (run.move_id.state!='posted' or posted_hash(run.move_id)!=run.journal_hash
                    or run.move_id.reversal_move_ids or run.posted_company_id!=run.company_id):
                raise UserError('Jurnal saldo awal tidak sesuai.')
            rows = run._stock_rows()
            products = run._lock_products(rows)
            if run._inventory_state(products):
                raise UserError('SKU sudah memiliki stok. Saldo awal hanya untuk SKU kosong di seluruh lokasi.')
            run._stock_stamp(products)
            before = {str(p.id):p.standard_price for p in products}
            for p in products:
                if p.cost_method=='standard':
                    costs = {r['cost'] for r in rows if r['pid']==p.id}
                    if len(costs)!=1:
                        raise UserError('Metode Standard memerlukan satu biaya per SKU.')
                    p.standard_price = costs.pop()
            moves = run._move_stock(rows)
            run._verify_stock(products,rows)
            for p in products:
                if p.cost_method in ('standard','average'):
                    currency = run.company_id.currency_id
                    undo_value = sum(currency.round(r['qty']*p.standard_price)
                                     for r in rows if r['pid']==p.id)
                    if currency.compare_amounts(undo_value,p.total_value):
                        raise UserError(f'Pembulatan HPP {p.default_code} tidak dapat dibalik persis.')
            snapshot = dict(rows=rows,before=before,after={str(p.id):p.standard_price for p in products},
                            stamp=run._stock_stamp(products))
            body = Markup('').join(Markup('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>') %
                    (r['sku'],r['path'],r['lot'],r['qty'],r['cost'],r['amount']) for r in rows)
            report = Markup('<table class="table"><thead><tr><th>SKU</th><th>Lokasi</th><th>Lot</th><th>Jumlah</th><th>HPP awal Rp</th><th>Nilai Rp</th></tr></thead><tbody>%s</tbody></table>') % body
            run.sudo().write({'stock_snapshot':snapshot,'stock_moves':[(6,0,moves.ids)],
                              'stock_on':fields.Datetime.now(),'stock_by':self.env.uid,'stock_report':report})
        return self._open_run()

    def _reverse_stock(self):
        self._stock_guard()
        snapshot = self.stock_snapshot
        rows = snapshot['rows']
        products = self._lock_products(rows)
        self._verify_stock(products,rows)
        if (self._stock_stamp(products)!=snapshot['stamp'] or self.return_moves
                or any(p.standard_price!=snapshot['after'][str(p.id)] for p in products)):
            raise UserError('Ada perubahan mutasi atau biaya setelah posting. Rollback diblokir.')
        returns = self._move_stock(rows,reverse=True)
        for p in products:
            original = snapshot['before'][str(p.id)]
            if p.standard_price!=original:
                p.standard_price = original
        self._verify_stock(products,[])
        if any(p.standard_price!=snapshot['before'][str(p.id)] for p in products):
            raise UserError('Biaya awal belum pulih.')
        self.sudo().write({'return_moves':[(6,0,returns.ids)]})
