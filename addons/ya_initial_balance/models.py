import base64
import hashlib
import json
from io import BytesIO
from openpyxl import load_workbook
from functools import lru_cache

from markupsafe import Markup
from psycopg2.errors import UniqueViolation
from odoo import api, fields, models
from odoo.exceptions import UserError, AccessError

from . import check_database
from .reader import TEMPLATE, parse, check, day, docs_only


def guard(obj):
    obj.ensure_one()
    check_database(obj.env)
    if not obj.env.user.has_group('account.group_account_manager'):
        raise AccessError('Simulasi hanya tersedia untuk Accounting Manager di DEV atau staging.')
    obj.check_access('read')
    if obj.env.company.currency_id.name != 'IDR':
        raise UserError('Simulasi ini khusus IDR.')


class OpeningRun(models.Model):
    _name = 'ya.opening.run'
    _description = 'Riwayat simulasi saldo awal'
    _order = 'id desc'
    _rec_name = 'filename'

    company_id = fields.Many2one('res.company', required=True)
    filename = fields.Char(required=True)
    cutoff = fields.Date(required=True)
    active_day = fields.Date()
    fingerprint = fields.Char(required=True)
    user_id = fields.Many2one('res.users', required=True)
    debit = fields.Float(digits=(20,2))
    credit = fields.Float(digits=(20,2))
    report = fields.Html()
    comments = fields.Text()
    cancelled_by = fields.Many2one('res.users')
    cancelled_on = fields.Datetime()
    _one_day = models.Constraint('UNIQUE(company_id,active_day)', 'Sudah ada simulasi aktif untuk tanggal cut-off ini.')

    def action_cancel(self):
        self._lock_run()
        if self.company_id != self.env.company or not self.active_day or self.move_id:
            raise UserError('Periksa perusahaan atau status simulasi.')
        self.sudo().write({'active_day':False,'cancelled_by':self.env.uid,'cancelled_on':fields.Datetime.now()})
        return {'type':'ir.actions.client','tag':'reload'}


class OpeningWizard(models.TransientModel):
    _name = 'ya.opening.wizard'
    _description = 'Initial Balance & Go Live'

    @api.depends('filename')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = rec.filename or 'Upload dan Simulasi'

    filename = fields.Char()
    upload = fields.Binary(attachment=False, string='File Excel')
    company_id = fields.Many2one('res.company', default=lambda s:s.env.company, readonly=True)
    state = fields.Selection([('new','Unggah'),('invalid','Perlu koreksi'),('valid','Simulasi seimbang'),
                              ('duplicate','Sudah terdaftar')], default='new')
    comments = fields.Text(string='Hasil pemeriksaan')
    report = fields.Html(string='Simulasi jurnal')
    fingerprint = fields.Char()
    preview_hash = fields.Char()
    sample = fields.Binary(attachment=False)

    @api.onchange('upload')
    def _reset(self):
        self.state = 'new'
        self.comments = self.report = self.fingerprint = False

    def _sample_bytes(self, file):
        if file == 'template.xlsx':
            return TEMPLATE.read_bytes()
        book = load_workbook(TEMPLATE.parent/file)
        try:
            book['Mulai']['C5'] = self.env.company.name
            book['Mulai']['C5'].data_type = 's'
            out = BytesIO()
            book.save(out)
            return out.getvalue()
        finally:
            book.close()

    def _download(self, file):
        guard(self)
        self.write({'sample':base64.b64encode(self._sample_bytes(file))})
        return {'type':'ir.actions.act_url','target':'self',
                'url':f'/web/content/{self._name}/{self.id}/sample/{file}?download=true'}

    def action_demo(self):
        guard(self)
        demo = self.create({'upload':base64.b64encode(self._sample_bytes('example.xlsx')),
                            'filename':'example.xlsx'})
        return demo.action_preview()

    def action_template(self):
        return self._download('template.xlsx')

    def action_example(self):
        return self._download('example.xlsx')

    def _lookup(self, kind, *args):
        company = self.env.company
        def one(model, domain, key):
            records = self.env[model].search(domain,limit=2)
            if len(records) != 1:
                raise ValueError(f'{key} tidak ditemukan atau tidak unik.')
            return records
        shared = [('company_id','in',[False,company.id])]
        if kind == 'account':
            code, group = args
            a = one('account.account',[('code','=',code),('company_ids','in',company.ids)],'Akun '+code)
            types = {'Piutang':['asset_receivable'],'Utang':['liability_payable'],
                     'Stok':['asset_current'],'DPJual':['liability_current','liability_non_current'],
                     'DPBeli':['asset_prepayments','asset_current'],'KasBank':['asset_cash','asset_current'],
                     'Marketplace':['asset_current','asset_cash'],'Aset bruto':['asset_fixed','asset_non_current'],
                     'Akum. penyusutan':['asset_fixed','asset_non_current']}
            if group in types and a.account_type not in types[group]:
                raise ValueError('Jenis akun tidak sesuai kelompok '+group)
            if group=='Lainnya' and a.account_type in ('asset_cash','asset_receivable','liability_payable','off_balance'):
                raise ValueError('Periksa kelompok akun dan rincian '+code)
            if a.currency_id and a.currency_id != company.currency_id:
                raise ValueError('Akun valuta asing harus ditinjau terpisah.')
            return a.name
        if kind in ('partner','partner_id'):
            code, name = args
            if not (code or name):
                raise ValueError('Isi kode atau nama partner.')
            key = ('ref','=',code) if code else ('name','=',name)
            if code.startswith('ID:') and code[3:].isdigit():
                key = ('id','=',int(code[3:]))
            p = one('res.partner',shared+[key],'Partner '+(code or name))
            if name and p.name != name:
                raise ValueError('Nama partner berbeda dari master.')
            if kind == 'partner_id':
                return p.id
            return f'{p.name} (ID:{p.id})'
        if kind == 'journal':
            j = one('account.journal',[('company_id','=',company.id),('code','=',args[0])],'Jurnal '+args[0])
            return self._cash_kind(j,*args[1:])
        p = one('product.product',shared+[('default_code','=',args[0])],'SKU '+args[0])
        if kind == 'sku':
            return
        sku,wh,path,lot,uom,qty,account = args
        loc = one('stock.location',[('company_id','=',company.id),('complete_name','=',path),
                                    ('usage','=','internal')],'Lokasi '+path)
        if loc.warehouse_id.code != wh or not p.is_storable or p.uom_id.name != uom:
            raise ValueError(f'Periksa gudang {wh}, jenis stok dan satuan {p.uom_id.name} untuk {sku}.')
        if (p.tracking!='none') != bool(lot) or (p.tracking=='serial' and qty!=1):
            raise ValueError('Periksa lot atau nomor seri dan jumlah.')
        acc = p.categ_id.property_stock_valuation_account_id
        if acc and acc.code != account:
            raise ValueError('Akun stok kategori berbeda: '+acc.code)

    def _compute_preview_data(self, entries=None, current_run=None):
        guard(self)
        if self.company_id != self.env.company:
            raise UserError('Buka ulang form untuk perusahaan aktif.')
        if not self.upload or (self.filename and not self.filename.lower().endswith('.xlsx')):
            raise UserError('Unggah file .xlsx terlebih dahulu.')
        try:
            meta,rows = parse(base64.b64decode(self.with_context(bin_size=False).upload,validate=True))
        except ValueError as exc:
            raise UserError('Periksa file Excel. '+str(exc)[:250]) from exc
        except Exception as exc:
            raise UserError('File XLSX rusak atau tidak dapat dibaca.') from exc
        try:
            errors,notes,lines,dr,cr = check(meta,rows,self.env.company.name,lru_cache(None)(self._lookup),entries)
        except ValueError as exc:
            raise UserError(str(exc)) from exc
        cutoff = day(meta[1])
        key = hashlib.sha256(json.dumps([str(cutoff),sorted((c,str(a.normalize()),l) for c,a,l in lines)],
                                        ensure_ascii=False).encode()).hexdigest()
        old = self.env['ya.opening.run'].search([('company_id','=',self.env.company.id),('active_day','=',cutoff)],limit=1)
        state = 'invalid' if errors else 'valid'
        report = False
        if not errors:
            if old and old != current_run and not docs_only(rows):
                state = 'duplicate'
                reason = 'Jurnal identik' if old.fingerprint == key else 'Cut-off sudah dipakai'
                notes.insert(0,f'{reason} pada simulasi #{old.id}. Periksa Riwayat sebelum mengganti.')
            body = Markup('').join(Markup('<tr><td>%s</td><td>%s</td><td class="text-end">%s</td><td class="text-end">%s</td></tr>') %
                                   (c,l,f'{max(a,0):,.2f}',f'{max(-a,0):,.2f}') for c,a,l in sorted(lines))
            report = Markup('<table class="table table-striped"><thead><tr><th>Akun</th><th>Rincian</th><th class="text-end">Debit Rp</th><th class="text-end">Kredit Rp</th></tr></thead><tbody>%s</tbody><tfoot><tr><th colspan="2">Total</th><th class="text-end">%s</th><th class="text-end">%s</th></tr></tfoot></table>') % (body,f'{dr:,.2f}',f'{cr:,.2f}')
            work = [a for name,_,a in rows if name=='Dokumen']
            if work:
                if docs_only(rows):
                    report = Markup('')
                detail = Markup('').join(
                    Markup('<tr>') + Markup('').join(Markup('<td>%s</td>') % (a[i] or '') for i in (0,1,2,3,6,7,11,12,13)) + Markup('</tr>')
                    for a in work)
                report += Markup('<h4>Dokumen terbuka · tanpa jurnal tambahan</h4><table class="table"><thead><tr><th>Jenis</th><th>No. lama</th><th>Partner / unit</th><th>SKU</th><th>Sisa</th><th>Satuan</th><th>DP / faktur</th><th>Tindakan</th><th>PIC</th></tr></thead><tbody>%s</tbody></table>') % detail
            stock = [a for name,_,a in rows if name == 'Stok' and a[7]]
            if stock:
                details = Markup('').join(
                    Markup('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>') %
                    (a[0],a[3],a[4] or '',a[7],a[6],a[8]) for a in stock)
                report += Markup('<h4>Stok awal sesuai Excel</h4><table class="table"><thead><tr><th>SKU</th><th>Lokasi</th><th>Lot</th><th>Jumlah</th><th>Satuan</th><th>HPP masuk Rp</th></tr></thead><tbody>%s</tbody></table>') % details
                notes.insert(0,'Posting fisik hanya untuk SKU kosong di semua lokasi. Stok dan reservasi diperiksa kembali saat posting.')
        summary = f'Cut-off {meta[1]} WIB | Mulai {meta[2]} WIB | PIC {meta[3]}\n{len(rows)} baris sumber, {len(errors)} kesalahan.'
        comments = '\n'.join([summary]+errors[:100]+notes[:50])
        return dict(state=state,comments=comments,report=report,fingerprint=key,preview_hash=hashlib.sha256(self.with_context(bin_size=False).upload).hexdigest()),cutoff,dr,cr

    def action_preview(self):
        data,_,_,_ = self._compute_preview_data()
        self.write(data)
        return {'type':'ir.actions.act_window','name':self._description,'res_model':self._name,
                'res_id':self.id,'views':[(False,'form')],'target':'current'}

    def action_register(self):
        data,cutoff,dr,cr = self._compute_preview_data()
        if self.state!='valid' or data['state']!='valid' or self.fingerprint!=data['fingerprint'] or self.preview_hash!=data['preview_hash']:
            raise UserError('Simulasi berubah, belum valid atau cut-off sudah terdaftar. Jalankan ulang validasi.')
        try:
            with self.env.cr.savepoint():
                run = self.env['ya.opening.run'].with_context({}).sudo().create({
                    'source_file':self.with_context(bin_size=False).upload, 'source_hash':data['preview_hash'],
                    'company_id':self.env.company.id, 'user_id':self.env.uid, 'filename':self.filename or 'saldo.xlsx',
                    'cutoff':cutoff, 'active_day':cutoff if dr else False, 'debit':float(dr), 'credit':float(cr),
                    'comments':data['comments'],'report':data['report'],'fingerprint':data['fingerprint']})
                if dr:
                    run.with_user(self.env.user)._init_checks()
                else:
                    run.with_user(self.env.user)._import_continuations()
        except UniqueViolation as exc:
            raise UserError('Simulasi cut-off atau nomor dokumen aktif sudah tersimpan.') from exc
        return {'type':'ir.actions.act_window','name':'Riwayat simulasi','res_model':run._name,
                'res_id':run.id,'views':[(False,'form')],'target':'current'}
