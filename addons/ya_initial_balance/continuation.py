"""Open legacy work. Never recreate completed quantities, historical invoices or payments."""
import base64
import hashlib
from datetime import timedelta
from io import BytesIO

from openpyxl import load_workbook
from odoo import Command, fields, models
from odoo.exceptions import UserError

from .models import guard
from .reader import TEMPLATE, DOC_KINDS, day, doc_key, parse, txt

TARGETS = {
    'SO':['sale.order'], 'PO':['purchase.order'], 'RO':['ya.store.ro'],
    'BD':['ya.kitchen.buffer'], 'BT':['ya.buffer.tambahan'],
    'DO':['stock.picking'], 'Transfer':['stock.picking'],
    'Retur':['ya.rs.return','stock.picking'], 'Refund':['ya.rs.return','account.move','ya.rs.operation'],
    'Settlement':['ya.rs.operation','ya.opening.market'],
    'Lainnya':['account.move','account.payment','stock.picking','sale.order','purchase.order'],
    **{k:['mrp.production'] for k in ('MO1','MO2','MO3')},
}


def choices(self):
    return [(m,self.env[m]._description) for m in sorted({v for ms in TARGETS.values() for v in ms})
            if m in self.env]


def open_form(rec):
    rec.ensure_one()
    if not rec.exists():
        raise UserError('Dokumen tidak tersedia.')
    rec.check_access('read')
    return dict(type='ir.actions.act_window',res_model=rec._name,res_id=rec.id,
                views=[(False,'form')],target='current',name=rec.display_name)


class ContinuationWizard(models.TransientModel):
    _inherit = 'ya.opening.wizard'

    def _lookup(self,kind,*args):
        if kind!='continuation_sku':
            return super()._lookup(kind,*args)
        sku,uom,qty=args
        p=self.env['product.product'].search([('default_code','=',sku),
                    ('company_id','in',[False,self.env.company.id])])
        if len(p)!=1 or p.uom_id.name.casefold()!=uom.casefold() or p.uom_id.round(float(qty))!=float(qty):
            raise ValueError('Periksa SKU, satuan dasar dan pembulatan jumlah '+sku)
        return p.id

    def action_continuation_demo(self):
        guard(self)
        wb=load_workbook(TEMPLATE)
        out=BytesIO()
        try:
            today=fields.Date.context_today(self)
            for i,v in enumerate([self.env.company.name,today-timedelta(days=1),today,'Demo Uji'],5):
                wb['Mulai'].cell(i,3).value=v
            wb['Mulai']['C5'].data_type='s'
            p=self.env['product.product'].search([('default_code','=','12379')]).ensure_one()
            partner='ID:'+str(self.env.user.partner_id.id)
            for i,(kind,unit,origin,dest,task) in enumerate([
                    ('SO',partner,'T_RSD','Customer','Tinjau pesanan B2B tersisa'),
                    ('PO',partner,'Supplier','T_RSD','Tinjau sisa pembelian'),
                    ('Transfer','Packing','T_RSD','T_SD','Periksa transfer tersisa'),
                    ('MO1','Dapur','Dapur','PCK','Tautkan MO yang sesuai'),
                    ('SO',partner,'PRODUKSI','Customer','Tinjau pesanan produksi')],2):
                row=[kind,'DEMO-'+kind+'-'+origin,unit,p.default_code,origin,dest,1,p.uom_id.name,
                     today+timedelta(days=1),'S1','Sebagian',None,task,'Demo Uji']
                for j,v in enumerate(row,1):
                    wb['Dokumen'].cell(i,j).value=v
            wb.save(out)
        finally:
            wb.close()
        return self.create(dict(filename='demo-dokumen.xlsx',upload=base64.b64encode(out.getvalue()))).action_preview()


class ContinuationRun(models.Model):
    _inherit='ya.opening.run'

    continuation_ids=fields.One2many('ya.opening.continuation','run_id')

    def action_continuations(self):
        guard(self)
        act=self.env['ir.actions.actions']._for_xml_id('ya_initial_balance.continuation_action')
        act['domain']=[('run_id','=',self.id)]
        return act

    def _import_continuations(self):
        guard(self)
        data=self.with_context(bin_size=False).source_file
        if hashlib.sha256(data).hexdigest()!=self.source_hash:
            raise UserError('File simulasi telah berubah.')
        _,rows=parse(base64.b64decode(data))
        groups={}
        for sheet,i,a in rows:
            if sheet!='Dokumen':
                continue
            t=list(map(txt,a))
            key=doc_key(t[0],t[1])
            vals=groups.setdefault(key,dict(run_id=self.id,company_id=self.company_id.id,
                active_key=key,kind=t[0],number=t[1],unit=t[2],last=t[10],ref=t[11],
                task=t[12],pic=t[13],line_ids=[]))
            pid=self.env['ya.opening.wizard']._lookup('continuation_sku',t[3],t[7],a[6]) if t[3] else False
            vals['line_ids'].append(Command.create(dict(row=i,product_id=pid,origin=t[4],destination=t[5],
                qty=a[6] or 0,uom=t[7],target_date=day(a[8]) if t[8] else False,slot=t[9])))
        if groups:
            model=self.env['ya.opening.continuation'].with_context({}).sudo()
            existing=model.search([('company_id','=',self.company_id.id),('active_key','in',list(groups))],limit=1)
            if existing:
                raise UserError('Dokumen masih aktif: '+existing.number)
            model.create(list(groups.values()))

    def _rollback_continuations(self):
        for doc in self.continuation_ids:
            doc._lock()
            if doc.state=='done':
                raise UserError('Periksa penyelesaian dahulu: '+doc.number)
            if doc.created_target:
                doc._cancel_draft()
            doc.sudo().write(dict(active_key=False,state='cancel',target_key=False))

    def action_rollback_documents(self):
        self._lock_run()
        if self.status!='imported' or self.move_id or not self.continuation_ids:
            raise UserError('Gunakan rollback saldo awal untuk file gabungan.')
        with self.env.cr.savepoint():
            self._rollback_continuations()
            self.sudo().write(dict(cancelled_by=self.env.uid,cancelled_on=fields.Datetime.now()))
        return self._open_run()


class ContinuationLine(models.Model):
    _name='ya.opening.continuation.line'
    _description='Sisa pekerjaan saat go live'
    _order='row'

    doc_id=fields.Many2one('ya.opening.continuation',required=True,ondelete='cascade')
    company_id=fields.Many2one(related='doc_id.company_id',store=True)
    row=fields.Integer(string='Baris Excel')
    product_id=fields.Many2one('product.product',string='SKU',ondelete='restrict')
    qty=fields.Float(string='Sisa',digits=(20,4))
    uom=fields.Char(string='Satuan')
    origin=fields.Char(string='Asal')
    destination=fields.Char(string='Tujuan')
    target_date=fields.Date(string='Target')
    slot=fields.Char(string='Jadwal')


class Continuation(models.Model):
    _name='ya.opening.continuation'
    _description='Dokumen terbuka saat go live'
    _rec_name='number'
    _order='id desc'

    run_id=fields.Many2one('ya.opening.run',required=True,ondelete='restrict',string='Impor')
    company_id=fields.Many2one('res.company',required=True)
    active_key=fields.Char(copy=False)
    kind=fields.Selection([(k,k) for k in DOC_KINDS],required=True,string='Jenis')
    number=fields.Char(required=True,string='No. lama')
    unit=fields.Char(string='Partner atau unit')
    last=fields.Char(string='Status lama')
    ref=fields.Char(string='DP / faktur lama')
    task=fields.Char(string='Tindakan di Odoo')
    pic=fields.Char(string='PIC')
    line_ids=fields.One2many('ya.opening.continuation.line','doc_id')
    state=fields.Selection([('open','Terbuka'),('linked','Ditautkan'),('done','Selesai'),
                            ('cancel','Dibatalkan')],default='open',required=True,string='Status')
    target=fields.Reference(selection=choices,string='Dokumen Odoo')
    target_key=fields.Char()
    created_target=fields.Boolean(string='Draft dari impor')
    handled_by=fields.Many2one('res.users',string='Ditangani oleh')
    handled_on=fields.Datetime(string='Waktu tindakan')
    _unique_doc=models.Constraint('unique(company_id,active_key)','Nomor lama sudah diimpor.')
    _unique_target=models.Constraint('unique(target_key)','Dokumen Odoo sudah ditautkan.')

    def _lock(self):
        guard(self)
        if self.company_id!=self.env.company:
            raise UserError('Pilih perusahaan asal.')
        self.env.cr.execute('SELECT id FROM ya_opening_continuation WHERE id=%s FOR UPDATE',[self.id])
        self.invalidate_recordset()
        if not self.active_key or self.state=='cancel':
            raise UserError('Impor sudah dibatalkan.')

    def _partner(self):
        try:
            return self.env['ya.opening.wizard']._lookup('partner_id',self.unit,'')
        except ValueError:
            try:
                return self.env['ya.opening.wizard']._lookup('partner_id','',self.unit)
            except ValueError as exc:
                raise UserError('Gunakan kode partner, ID:nomor atau nama unik.') from exc

    def action_finance(self):
        self._lock()
        p=self.env['res.partner'].browse(self._partner()).commercial_partner_id
        matches=[]
        for model in ('ya.opening.dp','ya.opening.item'):
            records=self.env[model].search([('company_id','=',self.company_id.id),
                ('run_id.posted_company_id','=',self.company_id.id),
                ('partner_id.commercial_partner_id','=',p.id)])
            for r in records:
                if r.number.casefold()!=self.ref.casefold():
                    continue
                if self.kind in ('SO','DO') and r.side not in ('Piutang','DPJual'):
                    continue
                if self.kind=='PO' and r.side not in ('Utang','DPBeli'):
                    continue
                matches.append(r)
        if len(matches)!=1:
            raise UserError('Referensi DP atau faktur tidak unik atau belum diposting untuk partner ini.')
        return open_form(matches[0])

    def _attach(self,rec,created=False):
        self._lock()
        if self.state!='open' or not rec or not rec.exists() or rec._name not in TARGETS[self.kind]:
            raise UserError('Periksa jenis, status dan dokumen yang dipilih.')
        rec.check_access('read')
        company=rec.company_id if 'company_id' in rec._fields else (
            rec.store_warehouse_id.company_id if rec._name=='ya.store.ro' else rec.planning_id.workcenter_id.company_id)
        if company!=self.company_id or getattr(rec,'state',False) in ('cancel','cancelled') or (rec._name=='ya.opening.market' and rec.status!='posted'):
            raise UserError('Dokumen dibatalkan atau berbeda perusahaan.')
        if self.kind in ('SO','PO') and rec.partner_id.commercial_partner_id!=self.env['res.partner'].browse(self._partner()).commercial_partner_id:
            raise UserError('Partner tidak sesuai.')
        products=self.line_ids.product_id
        if rec._name in ('sale.order','purchase.order'):
            actual=rec.order_line.product_id
        elif rec._name=='stock.picking':
            actual=rec.move_ids.product_id
            if self.kind in ('DO','Transfer') and rec.picking_type_id.code!=('internal' if self.kind=='Transfer' else 'outgoing'):
                raise UserError('Jenis transfer tidak sesuai.')
        elif rec._name=='ya.rs.operation':
            if rec.kind!=('settle' if self.kind=='Settlement' else 'refund'):
                raise UserError('Jenis operasi marketplace tidak sesuai.')
            actual=products
        elif rec._name=='mrp.production':
            actual=rec.product_id
        elif rec._name in ('ya.store.ro','ya.kitchen.buffer','ya.buffer.tambahan'):
            actual=rec.lines.product_id if self.kind=='BT' else rec.line_ids.product_id
        else:
            actual=products
        if products-actual:
            raise UserError('SKU sisa tidak ditemukan pada dokumen.')
        key=f'{rec._name},{rec.id}'
        if self.search_count([('target_key','=',key)]):
            raise UserError('Dokumen sudah ditautkan.')
        self.sudo().write(dict(target=key,target_key=key,created_target=created,state='linked',
                              handled_by=self.env.uid,handled_on=fields.Datetime.now()))

    def action_link(self):
        self._lock()
        return dict(type='ir.actions.act_window',res_model='ya.opening.link',views=[(False,'form')],
                    name='Tautkan dokumen yang sudah ada',target='new',context=dict(default_doc_id=self.id))

    def action_open_target(self):
        self._lock()
        if not self.target:
            raise UserError('Periksa dokumen tujuan.')
        return open_form(self.target)

    def _warehouse(self,code):
        wh=self.env['stock.warehouse'].search([('company_id','=',self.company_id.id),('code','=',code)])
        if len(wh)!=1:
            raise UserError('Gunakan kode gudang yang aktif: '+code)
        return wh

    def action_draft(self):
        self._lock()
        if self.state!='open' or self.kind not in ('SO','PO','Transfer') or self.ref:
            raise UserError('Tautkan dokumen yang ada. Jangan ulang transaksi dengan DP atau faktur.')
        lines=self.line_ids
        first=lines[0]
        if any((l.origin,l.destination,l.target_date,l.slot)!=(first.origin,first.destination,first.target_date,first.slot)
                or not l.product_id.active or l.product_id.uom_id.name.casefold()!=l.uom.casefold() for l in lines):
            raise UserError('Periksa rute, target, jadwal, SKU dan satuan.')
        model={'SO':'sale.order','PO':'purchase.order','Transfer':'stock.picking'}[self.kind]
        Obj=self.env[model].with_context({},allowed_company_ids=self.company_id.ids)
        ref={'SO':'client_order_ref','PO':'partner_ref','Transfer':'origin'}[self.kind]
        if Obj.search_count([('company_id','=',self.company_id.id),('state','!=','cancel'),
                '|','|',('name','=ilike',self.number),(ref,'=ilike',self.number),('origin','=ilike',self.number)]):
            raise UserError('Nomor sudah ada di Odoo. Tautkan dokumennya.')
        if self.kind=='SO' and Obj.search_count([('company_id','=',self.company_id.id),
                ('state','!=','cancel'),('rs_reference','=ilike',self.number)]):
            raise UserError('Nomor order Ready Stock sudah ada. Tautkan dokumennya.')
        vals=dict(company_id=self.company_id.id,origin=self.number)
        with self.env.cr.savepoint():
            if self.kind=='Transfer':
                src,dst=self._warehouse(first.origin),self._warehouse(first.destination)
                if not src.int_type_id or src==dst or any(not l.product_id.is_storable for l in lines):
                    raise UserError('Periksa gudang dan produk stok.')
                route=dict(location_id=src.lot_stock_id.id,location_dest_id=dst.lot_stock_id.id)
                vals.update(route,picking_type_id=src.int_type_id.id,
                    move_ids=[Command.create(dict(route,product_id=l.product_id.id,
                        product_uom_qty=l.qty,product_uom=l.product_id.uom_id.id)) for l in lines])
            else:
                vals.update(partner_id=self._partner())
                if self.kind=='SO':
                    vals.update(client_order_ref=self.number)
                    if first.origin=='T_RSD':
                        vals.update(rs_ready=True,rs_channel='b2b',ya_is_capacity_so=False)
                    elif first.origin.upper()=='PRODUKSI' and first.target_date and first.slot in ('S1','S2','S3'):
                        vals.update(ya_is_capacity_so=True,ya_delivery_date=first.target_date,ya_slot=first.slot)
                    else:
                        raise UserError('Asal SO harus T_RSD untuk B2B atau PRODUKSI dengan tanggal dan jadwal S1–S3.')
                else:
                    vals.update(partner_ref=self.number,picking_type_id=self._warehouse(first.destination).in_type_id.id)
                qty='product_qty' if self.kind=='PO' else 'product_uom_qty'
                vals['order_line']=[Command.create({'product_id':l.product_id.id,'product_uom_id':l.product_id.uom_id.id,
                                                     qty:l.qty}) for l in lines]
            rec=Obj.create(vals)
            if rec.state!='draft':
                raise UserError('Hanya draft diperbolehkan.')
            self._attach(rec,True)
        return open_form(rec)

    def _cancel_draft(self):
        rec=self.target.exists() if self.target else False
        if not rec:
            raise UserError('Dokumen hasil impor hilang. Periksa riwayat.')
        table={'SO':'sale_order','PO':'purchase_order','Transfer':'stock_picking'}[self.kind]
        self.env.cr.execute('SELECT id FROM '+table+' WHERE id=%s FOR UPDATE',[rec.id])
        rec.invalidate_recordset()
        if rec.state not in ('draft','cancel') or rec.origin!=self.number:
            raise UserError('Draft sudah diproses atau berubah. Periksa '+self.number)
        if self.kind!='Transfer' and (rec.invoice_ids or rec.picking_ids.filtered(lambda p:p.state!='cancel')):
            raise UserError('Ada faktur atau pengiriman terkait. Periksa '+self.number)
        if rec.state=='draft':
            if self.kind=='SO':
                rec._action_cancel()
            elif self.kind=='PO':
                rec.button_cancel()
            else:
                rec.action_cancel()
        if rec.state!='cancel':
            raise UserError('Pembatalan draft gagal.')

    def action_finish(self):
        self._lock()
        if self.state!='linked' or not self.target or not self.target.exists():
            raise UserError('Tautkan dokumen Odoo dahulu.')
        self.target.check_access('read')
        if getattr(self.target,'state',False) in ('draft','cancel','cancelled'):
            raise UserError('Periksa status dokumen sebelum menutup tindak lanjut.')
        self.sudo().write(dict(state='done',handled_by=self.env.uid,handled_on=fields.Datetime.now()))
        return {'type':'ir.actions.client','tag':'reload'}

    def action_reopen(self):
        self._lock()
        if self.state!='done':
            raise UserError('Periksa status tindak lanjut.')
        self.sudo().write(dict(state='linked',handled_by=self.env.uid,handled_on=fields.Datetime.now()))
        return {'type':'ir.actions.client','tag':'reload'}

    def action_detach(self):
        self._lock()
        if self.state!='linked' or self.created_target:
            raise UserError('Tidak dapat melepas draft impor.')
        self.sudo().write(dict(target=False,target_key=False,state='open',handled_by=self.env.uid,
                               handled_on=fields.Datetime.now()))
        return {'type':'ir.actions.client','tag':'reload'}


class Link(models.TransientModel):
    _name='ya.opening.link'
    _description='Tautkan transaksi yang sudah ada'
    doc_id=fields.Many2one('ya.opening.continuation',required=True,readonly=True,string='No. lama')
    target=fields.Reference(selection=choices,string='Transaksi Odoo',required=True)

    def action_apply(self):
        guard(self)
        self.doc_id._attach(self.target)
        return open_form(self.doc_id)
