import base64
from collections import defaultdict
from datetime import datetime
from math import isclose
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

from . import check_database
from .layout import sheets
from .printing import render_pdf, render_excel


class SalesPickingList(models.TransientModel):
    _name = 'ya.so.pick'
    _description = 'Picking List Sales Order'

    company_id = fields.Many2one('res.company', default=lambda s: s.env.company, required=True, readonly=True)
    day = fields.Date('Tanggal Kirim', required=True)
    slot = fields.Selection([('S1','S1 - 05.00 WIB'),('S2','S2 - 09.00 WIB'),('S3','S3 - 11.00 WIB')],
                            string='Jadwal Kirim', required=True)
    partner_id = fields.Many2one('res.partner', string='Customer')
    order_id = fields.Many2one('sale.order', string='Sales Order')
    history = fields.Boolean('Riwayat pengiriman saja')
    mode = fields.Selection([('all','Lengkap · Rekap, Perakitan dan Detail SO'),
                             ('summary','Rekap kebutuhan'),('assembly','Checklist perakitan paket'),
                             ('detail','Detail per SO')], string='Jenis laporan', required=True, default='all')
    output = fields.Binary(attachment=False, readonly=True)

    @api.onchange('day','slot','partner_id','history')
    def _reset_order(self):
        self.order_id = False

    def _changed(self, product, row):
        boms = self.env['mrp.bom'].search([
            ('product_tmpl_id','=',product.product_tmpl_id.id),('product_id','in',[False,product.id]),
            ('type','=','normal'),('company_id','in',[False,self.company_id.id])])
        if len(boms) != 1 or boms.id != row['bom_id']:
            return True
        if not isclose(boms.product_uom_id._compute_quantity(boms.product_qty,product.uom_id,round=False),1):
            return True
        ratios = defaultdict(float)
        for line in boms.bom_line_ids:
            ratios[line.product_id.id] += line.product_uom_id._compute_quantity(
                line.product_qty,line.product_id.uom_id,round=False)
        expected = {p['product_id']:p['qty_per_package'] for p in row['components']}
        return set(ratios) != set(expected) or any(not isclose(ratios[k],v) for k,v in expected.items())

    def _order_data(self, order):
        if not order.ya_confirmed_demand_snapshot:
            raise UserError(f'{order.name} belum memiliki komposisi saat konfirmasi. Periksa SO lama ini.')
        facts = order._ya_verified_confirmed_demand()
        lines = {l.id:l for l in order.order_line
                 if not l.display_type and not l.is_downpayment and not l._is_global_discount()}
        if not lines or set(lines) != {r['line_id'] for r in facts['source_rows']}:
            raise UserError(f'Periksa perubahan baris {order.name}.')
        ledger = {r['product_id']:r for r in facts['ledger_rows']}
        kitchen = defaultdict(int)
        items = []
        for row in facts['source_rows']:
            line = lines[row['line_id']]
            product = line.product_id
            qty = line.product_uom_id._compute_quantity(line.product_uom_qty,product.uom_id,round=False)
            if (row['product_id'] != product.id or row['recipient_id'] != order.partner_shipping_id.id
                    or not isclose(qty,row['qty']) or row['qty'] <= 0 or not row['components']):
                raise UserError(f'Produk, jumlah atau penerima {order.name} berubah. Periksa SO.')
            pack = row['kind']=='SO_PAKET'
            parts = []
            for part in row['components']:
                pid = part['product_id']
                p = self.env['product.product'].browse(pid).exists()
                ratio = part.get('qty_per_package',1)
                if not p or ratio <= 0 or not isclose(part['qty'],ratio*row['qty']):
                    raise UserError(f'Komponen {order.name} tidak sesuai konfirmasi.')
                if part['source_kind']=='KITCHEN' and pid in ledger:
                    plan = self.env['ya.production.planning.line'].browse(ledger[pid]['planning_line_id'])
                    if not plan.exists() or plan.product_id != p:
                        raise UserError(f'Periksa sumber dapur {order.name}.')
                    source = 'Dapur '+plan.planning_id.workcenter_id.name
                    kitchen[pid] += part['qty']
                elif part['source_kind']=='PCK':
                    source = 'PCK'
                else:
                    raise UserError(f'Periksa sumber komponen {order.name}.')
                parts.append(dict(id=pid,name=p.display_name,source=source,ratio=ratio,
                                  qty=part['qty'],unit=p.uom_id.name))
            items.append(dict(id=product.id,name=product.display_name,qty=row['qty'],package=pack,
                              unit=product.uom_id.name,parts=parts,changed=pack and self._changed(product,row)))
        if dict(kitchen) != {k:r['qty_required'] for k,r in ledger.items()}:
            raise UserError(f'Kebutuhan dapur {order.name} berbeda dari reservasi.')
        partner = order.partner_shipping_id
        address = ', '.join(x for x in partner.contact_address.splitlines() if x.strip())
        note = html2plaintext(order.note or '').strip()
        info = 'Kirim ke '+partner.display_name + (' · '+address if address else '')
        if note:
            info += '\nCatatan: '+note
        return dict(ref=order.name,customer=order.partner_id.display_name,info=info,items=items)

    def _pages(self):
        self.ensure_one()
        check_database(self.env)
        self.check_access('read')
        if self.company_id != self.env.company or not self.env.user.has_group('ya_store_ro.group_ya_packing_admin'):
            raise UserError('Periksa perusahaan aktif dan akses Packing Admin.')
        domain = [('company_id','=',self.company_id.id),('ya_is_capacity_so','=',True),
                  ('ya_delivery_date','=',self.day),('ya_slot','=',self.slot),('state','in',['sale','done'])]
        if self.partner_id:
            domain.append(('partner_id','=',self.partner_id.id))
        if self.order_id:
            domain.append(('id','=',self.order_id.id))
        orders = self.env['sale.order'].search(domain,order='name,id')
        data = []
        for order in orders:
            if 'rs_ready' in order._fields and order.rs_ready:
                continue
            sent = any(p.state=='done' and p.picking_type_code=='outgoing' for p in order.picking_ids)
            if sent == self.history:
                data.append(self._order_data(order))
        if not data:
            raise UserError('Tidak ada SO produksi sesuai filter. Periksa tanggal, jadwal dan riwayat pengiriman.')
        result = sheets(data,self.mode)
        if not result:
            raise UserError('Tidak ada paket pada SO terpilih. Pilih rekap atau detail SO.')
        return result

    def _export(self, ext):
        pages = self._pages()
        label = f"{self.day:%d/%m/%Y}   |   {dict(self._fields['slot'].selection)[self.slot]}"
        if self.history:
            label += '   |   RIWAYAT - JANGAN AMBIL ULANG'
        stamp = datetime.now(ZoneInfo('Asia/Jakarta')).strftime('%d/%m/%Y %H:%M WIB')
        file = (render_pdf if ext=='pdf' else render_excel)(pages,label,stamp)
        self.write({'output':base64.b64encode(file)})
        name = f'Picking-SO-{self.day}-{self.slot}-{self.mode}.{ext}'
        return dict(type='ir.actions.act_url',target='self',close=True,
                    url=f'/web/content/{self._name}/{self.id}/output/{name}?download=true')

    def action_pdf(self):
        return self._export('pdf')

    def action_excel(self):
        return self._export('xlsx')
