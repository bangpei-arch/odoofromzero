"""Read-only accounting controls. Only checklist evidence is editable."""
import base64
import hashlib
from collections import Counter, defaultdict
from decimal import Decimal
from io import BytesIO

from markupsafe import Markup
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

from odoo import api, fields, models
from odoo.exceptions import UserError

from .models import guard
from .posting import posted_hash, signature
from .reader import TEMPLATE, check, day, parse, reconcile_trial, txt

STATES=[('todo','Belum'),('doing','Proses'),('blocked','Terhambat'),
        ('done','Selesai'),('na','Tidak berlaku')]
COLUMNS=['Akun','Kelompok','Excel','Jurnal awal','Buku Odoo','Selisih jurnal','Selisih buku']


def totals(rows,index):
    return (sum(max(0,r[index]) for r in rows),sum(max(0,-r[index]) for r in rows))


def table(headers,rows):
    cells=Markup('').join(Markup('<th>%s</th>') % h for h in headers)
    body=Markup('')
    for row in rows:
        body+=Markup('<tr>')+Markup('').join(Markup('<td>%s</td>') %
            (f'{v:,.2f}' if isinstance(v,(Decimal,int,float)) else v) for v in row)+Markup('</tr>')
    return Markup('<table class="table table-striped table-sm"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>') % (cells,body)


class Review(models.Model):
    _inherit='ya.opening.run'

    check_ids=fields.One2many('ya.opening.check','run_id')
    final_report=fields.Html(compute='_compute_final')
    final_status=fields.Selection([('hold','Belum siap'),('manual','Menunggu checklist'),
                                   ('ready','Kontrol lengkap di lingkungan uji')],compute='_compute_final',string='Kesiapan')
    final_progress=fields.Char(compute='_compute_final',string='Checklist prapeluncuran')

    def _init_checks(self):
        self._lock_run()
        if self.check_ids or not self.debit:
            return
        raw=base64.b64decode(self.with_context(bin_size=False).source_file)
        source=load_workbook(BytesIO(raw),read_only=True,keep_links=False)
        template=load_workbook(TEMPLATE,read_only=True)
        try:
            reference=list(template['Checklist'].iter_rows(min_row=2,max_row=19,max_col=2,values_only=True))
            source_rows=list(source['Checklist'].iter_rows(min_row=2,max_row=19,max_col=6,values_only=True))
            vals=[]
            for n,(phase,task) in enumerate(reference,2):
                row=source_rows[n-2] if n-2<len(source_rows) else ()
                # The uploaded checklist is a suggestion. It never signs off a control.
                same=tuple(row[:2])==(phase,task)
                hint=' / '.join(txt(x)[:500] for x in row[2:] if txt(x)) if same else 'Periksa format checklist Excel'
                vals.append(dict(run_id=self.id,seq=n,phase=phase,task=task,hint=hint,
                                 pic=txt(row[2])[:100] if same else False))
            self.env['ya.opening.check'].with_context({}).sudo().create(vals)
        finally:
            template.close()
            source.close()

    def action_final_review(self):
        guard(self)
        if not self.debit or self.status not in ('saved','posted'):
            raise UserError('Pilih simulasi neraca atau posting yang aktif.')
        self._init_checks()
        return dict(type='ir.actions.act_window',name='Rekonsiliasi Akhir dan Go Live',
            res_model=self._name,res_id=self.id,target='current',
            views=[(self.env.ref('ya_initial_balance.final_form').id,'form')])

    def _other_openings(self,expected):
        """Check reserved references at any date and equal journal contents at cut-off."""
        self.ensure_one()
        ignored=set(self.move_id.ids)
        for old in self.search([('company_id','=',self.company_id.id),('reversal_id','!=',False)]):
            m,rev=old.move_id,old.reversal_id
            if (m.state=='posted' and rev.state=='posted' and rev.reversed_entry_id==m
                    and not rev.reversal_move_ids and rev.date==m.date and signature(m)==signature(rev,-1)):
                ignored.update((m.id,rev.id))
        moves=self.env['account.move'].search([('company_id','=',self.company_id.id),
            ('state','in',['draft','posted']),('id','not in',list(ignored)),
            '|',('ref','=ilike','YA-OPEN/%'),'&',('move_type','=','entry'),('date','=',self.cutoff)])
        hits=[]
        for m in moves:
            if (m.ref or '').upper().startswith('YA-OPEN/') or (expected and signature(m)==expected):
                hits.append(f'{m.name or "/"} #{m.id} {m.ref or ""}')
        return hits

    def _stock_review(self,rows,issues):
        stock=[a for name,_,a in rows if name=='Stok' and a[7]]
        if not stock:
            return
        if not self.stock_on or not self.stock_snapshot:
            issues.append('Stok fisik belum diposting.')
            return
        recorded=self.stock_snapshot['rows']
        target=Counter((txt(a[0]),txt(a[3]),txt(a[4]),float(a[7]),float(a[8])) for a in stock)
        actual=Counter((r['sku'],r['path'],r['lot'],r['qty'],r['cost']) for r in recorded)
        if target!=actual or len(self.stock_moves)!=len(stock) or any(
                m.state!='done' or m.account_move_id for m in self.stock_moves):
            issues.append('Mutasi atau HPP pembukaan berbeda dari Excel.')
        try:
            self._verify_stock(self.env['product.product'].browse(sorted({r['pid'] for r in recorded})),recorded)
        except UserError as exc:
            issues.append('Stok saat pemeriksaan: '+str(exc))

    def _detail_review(self,rows,entries,issues):
        expected=Counter(e[-1][0] for e in entries if e[-1])
        for label,records,keys in [
                ('Faktur',self.item_ids,['Piutang','Utang']),('DP',self.dp_ids,['DPJual','DPBeli']),
                ('Kas dan bank',self.cash_ids,['KasBank']),('Marketplace',self.market_ids,['Marketplace'])]:
            if len(records)!=sum(expected[k] for k in keys) or records.line_id-self.move_id.line_ids:
                issues.append(label+' tidak sesuai rincian jurnal.')
        if any(c.state!='matched' for c in self.cash_ids):
            issues.append('Pemeriksaan kas atau rekonsiliasi bank belum lengkap.')
        assets=self._assets()
        if len(assets)!=expected['Aset'] or any(not a.active for a in assets):
            issues.append('Kartu aset awal belum lengkap.')
        if len(self.continuation_ids.line_ids)!=sum(1 for n,_,_ in rows if n=='Dokumen'):
            issues.append('Rincian dokumen terbuka berbeda dari Excel.')
        self._stock_review(rows,issues)

    def _final_data(self):
        guard(self)
        if self.company_id!=self.env.company or not self.debit or self.status not in ('saved','posted'):
            raise UserError('Pilih pembukaan aktif pada perusahaan saat ini.')
        data=self.with_context(bin_size=False).source_file
        if not data or hashlib.sha256(data).hexdigest()!=self.source_hash:
            raise UserError('Berkas berbeda dari simulasi. Periksa riwayat.')
        meta,rows=parse(base64.b64decode(data))
        issues=[]
        move=self.move_id
        company=self.company_id
        entries=[]
        wizard=self.env['ya.opening.wizard']
        errors,_,_,dr,cr=check(meta,rows,company.name,wizard._lookup,entries)
        if errors or day(meta[1])!=self.cutoff or float(dr)!=self.debit or float(cr)!=self.credit:
            issues.append('Validasi ulang Excel dan master. '+' / '.join(errors[:5]))
        if self.cutoff>fields.Date.context_today(self):
            issues.append('Tanggal cut-off belum tercapai.')
        if not move:
            issues.append('Simulasi belum diposting. Kolom jurnal awal masih nol.')
        elif (move.state!='posted' or move.date!=self.cutoff or move.company_id!=company
              or move.ref!=f'YA-OPEN/{company.id}/{self.id}' or move.reversal_move_ids
              or self.posted_company_id!=company or self.journal_hash!=posted_hash(move)):
            issues.append('Integritas jurnal pembukaan berubah.')
        if company.account_opening_move_id.line_ids:
            issues.append('Ada jurnal pembukaan bawaan Odoo.')
        accounts=self.env['account.account'].search([('company_ids','in',company.ids),
            ('code','in',list({code for code,*_ in entries}))])
        ids={a.code:a.id for a in accounts}
        expected=Counter()
        if not errors:
            for code,amount,label,partner,due,doc in entries:
                pid=wizard._lookup('partner_id',*partner) if partner else False
                expected[(ids.get(code),pid,amount)]+=1
            if move and signature(move)!=expected:
                issues.append('Akun, partner atau nilai per baris jurnal berbeda dari Excel.')
        conflicts=self._other_openings(expected)
        if conflicts:
            issues.append('Potensi jurnal ganda: '+', '.join(conflicts[:10]))
        domain=[('company_id','=',company.id),('date','<=',self.cutoff)]
        draft=self.env['account.move'].search_count(domain+[('state','=','draft')])
        if draft:
            issues.append(f'{draft} jurnal draft sampai cut-off. Tinjau dahulu.')
        ledger=defaultdict(Decimal)
        groups=self.env['account.move.line']._read_group(domain+[('parent_state','=','posted')],
                                ['account_id'],['balance:sum'])
        for account,amount in groups:
            if account:
                ledger[account.code]+=Decimal(str(amount or 0))
        opening=defaultdict(Decimal)
        if move.state=='posted':
            for line in move.line_ids.filtered('account_id'):
                opening[line.account_id.code]+=Decimal(str(line.balance))
        comparison=reconcile_trial(rows,opening,ledger)
        mismatches=[r for r in comparison if r[-1] or r[-2]]
        if mismatches:
            issues.append(f'{len(mismatches)} akun berbeda. Periksa jurnal awal dan buku sampai cut-off.')
        if move:
            self._detail_review(rows,entries,issues)
        if 'pos.session' in self.env:
            sessions=self.env['pos.session'].search_count([('company_id','=',company.id),('state','!=','closed')])
            if sessions:
                issues.append(f'{sessions} sesi POS belum ditutup saat pemeriksaan.')
        docs=self.env['ya.opening.continuation'].search_count([
            ('company_id','=',company.id),('state','=','open'),('run_id.cutoff','=',self.cutoff)])
        if docs:
            issues.append(f'{docs} dokumen pada cut-off ini belum ditautkan.')
        if 'demo' in self.filename.casefold() or self.filename in ('example.xlsx','stock.xlsx'):
            issues.append('Berkas contoh hanya untuk pengujian.')
        checks=self.check_ids.filtered(lambda c:c.seq<19)
        complete=len(checks.filtered(lambda c:c.state in ('done','na') and c.pic and c.proof and c.checked_by))
        state='hold' if issues else 'ready' if complete==17 else 'manual'
        return comparison,issues,complete,state

    @api.depends('check_ids.state','move_id','reversal_id','cancelled_on','stock_on')
    def _compute_final(self):
        for run in self:
            try:
                rows,issues,complete,state=run._final_data()
            except (UserError,ValueError) as exc:
                rows,issues,complete,state=[],[str(exc)],0,'hold'
            run.final_status=state
            run.final_progress=f'{complete} / 17'
            info=Markup('<p>Saldo bersih debit dikurangi kredit, IDR per %s. Selisih dihitung terhadap Excel.</p>') % str(run.cutoff)
            if issues:
                info+=Markup('<ul>')+Markup('').join(Markup('<li>%s</li>') % x for x in issues)+Markup('</ul>')
            else:
                info+=Markup('<p>Saldo sesuai dan pemeriksaan otomatis lulus. Periksa bukti persetujuan.</p>')
            if rows:
                info+=table(['Sumber','Debit','Kredit'],[(k,*totals(rows,i)) for k,i in
                            [('Excel',2),('Jurnal awal',3),('Buku Odoo',4)]])
                info+=table(COLUMNS,sorted(rows,key=lambda r:not (r[-1] or r[-2])))
            run.final_report=info

    def action_export_final(self):
        rows,issues,n,state=self._final_data()
        wb=Workbook()
        wb.remove(wb.active)
        def sheet(title,headers,values,widths):
            ws=wb.create_sheet(title)
            ws.freeze_panes='A2'
            for i,row in enumerate([headers]+list(values),1):
                for j,v in enumerate(row,1):
                    cell=ws.cell(i,j)
                    if isinstance(v,(Decimal,float,int)) and not isinstance(v,bool):
                        cell.value=float(v)
                        cell.number_format='#,##0.00;[Red](#,##0.00);0.00'
                    else:
                        cell.value=str(v or '')
                        cell.data_type='s'
                    if i==1:
                        cell.fill=PatternFill('solid',fgColor='174A57')
                        cell.font=Font(color='FFFFFF',bold=True)
                        ws.column_dimensions[cell.column_letter].width=widths[j-1]
            ws.auto_filter.ref=ws.dimensions
        sheet('Kontrol',['Pemeriksaan','Hasil'],[
            ('Perusahaan',self.company_id.name),('Berkas',self.filename),('Cut-off',self.cutoff),
            ('Waktu UTC',fields.Datetime.now()),('Jurnal',self.move_id.name),
            ('Kesiapan '+self.env.cr.dbname,dict(self._fields['final_status'].selection)[state]),
            ('Prapeluncuran',f'{n} / 17'),('Konvensi','Debit dikurangi kredit, IDR. Selisih terhadap Excel.')]
            +[('Perlu ditinjau',issue) for issue in issues],[27,110])
        sheet('Rekonsiliasi',COLUMNS,rows,[18,24,21,21,21,21,21])
        sheet('Checklist',['Tahap','Pemeriksaan','PIC','Target','Status','Bukti atau alasan','Pemeriksa','Waktu UTC'],
            [(c.phase,c.task,c.pic,c.target_date,dict(STATES)[c.state],c.proof,c.checked_by.name,c.checked_on)
             for c in self.check_ids],[18,95,24,16,18,55,24,25])
        out=BytesIO()
        wb.save(out)
        wb.close()
        export=self.env['ya.opening.wizard'].with_context({}).create({'sample':base64.b64encode(out.getvalue())})
        return dict(type='ir.actions.act_url',target='self',
                    url=f'/web/content/ya.opening.wizard/{export.id}/sample/rekonsiliasi-{self.cutoff}.xlsx?download=true')


class ReadinessCheck(models.Model):
    _name='ya.opening.check'
    _description='Checklist kesiapan go live'
    _order='seq'
    _rec_name='task'

    run_id=fields.Many2one('ya.opening.run',required=True,ondelete='cascade')
    company_id=fields.Many2one(related='run_id.company_id',store=True)
    seq=fields.Integer(required=True)
    phase=fields.Char(string='Tahap',required=True)
    task=fields.Text(string='Pemeriksaan',required=True)
    hint=fields.Text(string='Catatan Excel')
    pic=fields.Char(string='PIC')
    target_date=fields.Date(string='Target')
    state=fields.Selection(STATES,default='todo',required=True,string='Status')
    proof=fields.Text(string='Bukti atau alasan')
    checked_by=fields.Many2one('res.users',string='Pemeriksa')
    checked_on=fields.Datetime(string='Diperiksa')
    history=fields.Text(string='Riwayat UTC')
    _unique_seq=models.Constraint('unique(run_id,seq)','Butir pemeriksaan ganda.')

    def action_edit(self):
        guard(self)
        return dict(type='ir.actions.act_window',name='Perbarui pemeriksaan',
                    res_model='ya.opening.update',target='new',views=[(False,'form')],
                    context=dict(default_check_id=self.id,default_pic=self.pic,
                        default_target_date=self.target_date,default_state=self.state,default_proof=self.proof))


class UpdateCheck(models.TransientModel):
    _name='ya.opening.update'
    _description='Catatan pemeriksaan go live'

    check_id=fields.Many2one('ya.opening.check',required=True,readonly=True)
    phase=fields.Char(related='check_id.phase',string='Tahap')
    task=fields.Text(related='check_id.task',string='Pemeriksaan')
    hint=fields.Text(related='check_id.hint',string='Catatan Excel')
    history=fields.Text(related='check_id.history',string='Riwayat UTC')
    pic=fields.Char(string='PIC',required=True)
    target_date=fields.Date(string='Target')
    state=fields.Selection(STATES,required=True,string='Status')
    proof=fields.Text(string='Bukti atau alasan')

    def action_save(self):
        guard(self)
        c=self.check_id
        guard(c)
        run=c.run_id
        run._lock_run()
        if run.status not in ('saved','posted') or not (self.pic or '').strip():
            raise UserError('Periksa status pembukaan dan PIC.')
        if self.state in ('done','na','blocked') and not (self.proof or '').strip():
            raise UserError('Cantumkan bukti atau alasan.')
        if c.seq in (16,17,18) and self.state=='na':
            raise UserError('Cadangan, kontrol saldo dan persetujuan wajib ditinjau.')
        if c.seq in (17,18) and self.state=='done':
            _,issues,_,_=run._final_data()
            if issues:
                raise UserError('Selesaikan pemeriksaan otomatis dahulu. '+issues[0])
            if c.seq==18 and any(r.state not in ('done','na') for r in run.check_ids if r.seq<18):
                raise UserError('Lengkapi pemeriksaan prapeluncuran sebelum mencatat persetujuan.')
        now=fields.Datetime.now()
        line=f'{now} / {self.env.user.name} / {self.pic} / {dict(STATES)[self.state]} / {self.proof or "-"}'
        c.sudo().write(dict(pic=(self.pic or '').strip(),state=self.state,target_date=self.target_date,proof=(self.proof or '').strip(),
                            checked_by=self.env.uid,checked_on=now,history=(c.history or '')+line+'\n'))
        return run.action_final_review()
