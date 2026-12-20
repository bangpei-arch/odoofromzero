import base64
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
from zoneinfo import ZoneInfo

from odoo import fields, models
from odoo.exceptions import UserError
from odoo.addons.ya_store_ro.models.allocation_rules import allocate_capacity_prorata

from .portions import split, whole
from .printing import pdf_file, excel_file


class ProductionChecklist(models.TransientModel):
    _inherit = 'ya.mo.checklist'

    output = fields.Binary(attachment=False, readonly=True)
    filename = fields.Char(readonly=True)

    def _orders(self):
        domain = [('delivery_date','=',self.delivery_date)]
        if self.slot:
            domain.append(('slot','=',self.slot))
        base = [('company_id','=',self.company_id.id),
                ('state','in',['confirmed','progress','to_close','done'])]
        production = self.env['mrp.production']
        links = {}
        for wave, model in [('MO2','ya.sale.mo2.release.line'),('MO3','ya.p3.line')]:
            releases = self.env[model].sudo().search(
                [('finalization_id.'+k, op, v) for k, op, v in domain] +
                [('mo_id.company_id','=',self.company_id.id)])
            for rel in releases:
                if rel.mo_id.id in links:
                    raise UserError('Periksa duplikasi tautan MO.')
                links[rel.mo_id.id] = (wave, rel.finalization_id.batch_id)
        first = production.search(base + [('ya_packing_batch_line_id.batch_id.'+k, op, v)
                                          for k, op, v in domain])
        for mo in first:
            if mo.id in links:
                raise UserError('MO terhubung ke lebih dari satu tahap.')
            links[mo.id] = ('MO1', mo.sudo().ya_packing_batch_line_id.batch_id)
        grouped = defaultdict(list)
        for mo in production.search(base + [('id','in',list(links))]):
            wave, batch = links[mo.id]
            grouped[batch, mo.product_id].append((wave, mo))
        return grouped

    def _matrix(self):
        self.ensure_one()
        self.check_access('read')
        if self.company_id != self.env.company or not self.env.user.has_group('mrp.group_mrp_user'):
            raise UserError('Periksa perusahaan dan hak akses produksi.')
        wh = self.env['stock.warehouse'].search([('company_id','=',self.company_id.id)])
        stores = {w.id:w.code for w in wh if w.code.startswith('T_')}
        demands = {}
        pages = defaultdict(list)
        used = set()
        for (batch, product), orders in self._orders().items():
            orders.sort(key=lambda pair:(pair[0],pair[1].id))
            selected = [(i, wave, mo) for i,(wave,mo) in enumerate(orders)
                        if (mo.state == 'done') == self.history and (not self.wave or wave == self.wave)
                        and (not self.warehouse_id or mo.picking_type_id.warehouse_id == self.warehouse_id)]
            if not selected:
                continue
            if batch.id not in demands:
                facts = batch._ya_pp1_frozen_facts()
                if facts['company_id'] != self.company_id.id:
                    raise UserError('Perusahaan snapshot tidak sesuai.')
                demand = defaultdict(lambda: [0,defaultdict(int),defaultdict(int)])
                for field, idx in [('ro_package_kitchen_rows',1),('ordinary_ro_rows',2)]:
                    for row in facts[field]:
                        demand[row['product_id']][idx][row['store_id']] += row['qty']
                ledger = self.env['ya.sale.capacity.reservation'].sudo().search([
                    ('order_id.company_id','=',self.company_id.id),('delivery_date','=',batch.delivery_date),
                    ('slot','=',batch.slot),('order_id.ya_is_capacity_so','=',True),
                    ('order_id.state','in',['sale','done'])])
                for res in ledger:
                    demand[res.product_id.id][0] += res.qty_required
                demands[batch.id] = demand
            so, package, ordinary = demands[batch.id][product.id]
            used.update(package)
            used.update(ordinary)
            try:
                outputs = [whole(m.product_uom_id._compute_quantity(m.product_qty,product.uom_id,round=False))
                           for _,m in orders]
                parts = split(outputs, so, package, ordinary, allocate_capacity_prorata)
                recipes = {whole(m.bom_id.product_uom_id._compute_quantity(
                    m.bom_id.product_qty,product.uom_id,round=False)) for _,_,m in selected}
            except ValueError as exc:
                raise UserError(f'{product.display_name} · {exc}') from exc
            kitchen = selected[0][2].picking_type_id.warehouse_id
            if not kitchen or len(recipes)!=1 or any(m.picking_type_id.warehouse_id != kitchen for _,m in orders):
                raise UserError('Periksa dapur dan resep untuk ' + product.display_name)
            recipe = recipes.pop()
            prod = sales = buff = 0
            refs = []
            portions = defaultdict(int)
            for i,wave,mo in selected:
                s,alloc,b = parts[i]
                prod += outputs[i]
                sales += s
                buff += b
                for sid,q in alloc.items():
                    portions[sid] += q
                refs.append(f'{wave} {mo.name} x {outputs[i]}')
            if prod != sales + buff + sum(portions.values()):
                raise UserError('Periksa pembagian ' + product.display_name)
            shortage = max(0, so - sum(outputs))
            pages[batch.slot,kitchen.name].append((product.display_name,refs,prod,recipe,
                round(prod/recipe,3),dict(portions),sales,buff,shortage))
        if not pages:
            raise UserError('Tidak ada MO sesuai pilihan. Untuk MO selesai centang Riwayat.')
        for w in wh:
            if w.id in used:
                stores[w.id] = w.code
        if used - stores.keys():
            raise UserError('Toko pada RO tidak aktif atau tidak tersedia.')
        keys = sorted(stores,key=lambda k:stores[k])
        result = []
        for (slot,kitchen),items in sorted(pages.items()):
            rows = []
            notes = []
            for n,(sku,refs,prod,recipe,count,alloc,sales,buff,short) in enumerate(sorted(items),1):
                rows.append([n,sku+'\n'+' · '.join(refs),prod,recipe,count,
                             *[alloc.get(k,0) for k in keys],sales,buff,'',''])
                if short:
                    notes.append(f'No. {n} SO belum tercakup {short}')
            header = ['No','SKU / Produk','PROD','/Resep','Resep',*[stores[k] for k in keys],'SO','BUFF','Aktual','Cek']
            title = f"{self.delivery_date:%d/%m/%Y}   |   {slot}   |   {kitchen}   |   {self.wave or 'MO1 + MO2 + MO3'}"
            version = sha256(json.dumps([title,header,rows,notes,self.history]).encode()).hexdigest()[:8].upper()
            result.append(dict(title=title,header=header,rows=rows,version=version,notes=notes,history=self.history))
        return result

    def _download(self, ext):
        data = self._matrix()
        stamp = datetime.now(ZoneInfo('Asia/Jakarta')).strftime('%d/%m/%Y %H:%M WIB')
        payload = (pdf_file if ext=='pdf' else excel_file)(data,stamp)
        self.write(dict(output=base64.b64encode(payload),filename=f'Produksi-{self.delivery_date}-{self.slot or "Semua"}.{ext}'))
        return {'type':'ir.actions.act_url','url':f'/web/content/{self._name}/{self.id}/output/{self.filename}?download=true',
                'target':'self','close':True}

    def action_matrix_pdf(self):
        return self._download('pdf')

    def action_matrix_excel(self):
        return self._download('xlsx')
