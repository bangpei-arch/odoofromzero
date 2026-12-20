"""DEV opening assets. OCA initial lines never generate historical expenses."""
import base64
from calendar import monthrange
from copy import copy
from datetime import timedelta
from io import BytesIO

from dateutil.relativedelta import relativedelta
from openpyxl import load_workbook
from openpyxl.worksheet.table import TableColumn
from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from .models import guard
from .posting import posted_hash, signature
from .reader import TEMPLATE

_INTERNAL = object()


def internal(rec):
    return rec.with_context(ya_asset_internal=_INTERNAL)


def protected(rec):
    return rec.env.context.get('ya_asset_internal') is not _INTERNAL


def schedule(currency, balance, months, first):
    if not months:
        return
    end = first.day == monthrange(first.year, first.month)[1]
    previous = 0
    for i in range(months):
        when = first + relativedelta(months=i, day=31 if end else first.day)
        cumulative = currency.round(balance*(i+1)/months)
        yield when, currency.round(cumulative-previous)
        previous = cumulative


class AssetDemo(models.TransientModel):
    _inherit = 'ya.opening.wizard'

    def _sample_bytes(self, file):
        if file != 'template.xlsx':
            return super()._sample_bytes(file)
        return self._asset_book(False)

    def _asset_book(self, demo):
        wb = load_workbook(TEMPLATE)
        out = BytesIO()
        try:
            sheet = wb['Aset']
            title = 'Akun beban penyusutan'
            sheet['M1'] = title
            sheet.column_dimensions['M'].width = 29
            table = sheet.tables['YAAset']
            table.ref = 'A1:M301'
            if table.autoFilter:
                table.autoFilter.ref = table.ref
            table.tableColumns.append(TableColumn(id=13,name=title))
            for i in range(1,302):
                sheet[f'M{i}']._style = copy(sheet[f'K{i}']._style)
            if demo:
                today = fields.Date.context_today(self)
                first = today.replace(day=1)-timedelta(days=1)
                cutoff = first.replace(day=1)-timedelta(days=1)
                for i,v in enumerate([self.env.company.name,cutoff,cutoff+timedelta(days=1),'Demo aset DEV'],5):
                    wb['Mulai'].cell(i,3).value = v
                wb['Mulai']['C5'].data_type = 's'
                for i,(code,group,dr,cr) in enumerate([
                        ('1210015','Aset bruto',12000000,0),
                        ('1210016','Akum. penyusutan',0,4000000),
                        ('31510010','Lainnya',0,8000000)],2):
                    for j,v in enumerate([code,code,group,group,dr,cr],1):
                        wb['Neraca'].cell(i,j).value = v
                for j,v in enumerate(['DEV-OVEN-01','Oven demo','Dapur',
                                      first.replace(day=1)-relativedelta(months=4),
                                      12000000,4000000,None,8,'Garis Lurus',
                                      '1210015','1210016',first,'5121033'],1):
                    if v is not None:
                        sheet.cell(2,j).value = v
            wb.save(out)
            return out.getvalue()
        finally:
            wb.close()

    def action_asset_demo(self):
        guard(self)
        demo = self.create(dict(upload=base64.b64encode(self._asset_book(True)),filename='demo-aset.xlsx'))
        return demo.action_preview()

    def _lookup(self, kind, *args):
        if kind != 'asset':
            return super()._lookup(kind,*args)
        code, expense, cost, dep, months = args
        company = self.env.company
        a = self.env['account.account'].search([('code','=',expense),('company_ids','in',company.ids)])
        if (len(a)!=1 or a.account_type not in ('expense','expense_direct_cost','expense_depreciation')
                or a.currency_id and a.currency_id != company.currency_id):
            raise ValueError('Periksa akun beban penyusutan '+expense)
        cur = company.currency_id
        if any(cur.round(float(v))!=float(v) for v in (cost,dep)) or (months and float(cost-dep)<int(months)*cur.rounding):
            raise ValueError('Periksa pembulatan mata uang dan jumlah periode.')
        return a.id


class AssetRun(models.Model):
    _inherit = 'ya.opening.run'

    def action_assets(self):
        guard(self)
        action = self.env['ir.actions.actions']._for_xml_id('ya_initial_balance.asset_action')
        action['domain'] = [('ya_run_id','=',self.id)]
        return action

    def _assets(self):
        return self.env['account.asset'].with_context(active_test=False).search([('ya_run_id','=',self.id)])

    def _link_assets(self, move, assets):
        if not assets:
            return
        Asset = self.env['account.asset'].with_context({},allowed_company_ids=self.company_id.ids)
        existing = Asset.with_context(active_test=False).search([
            ('company_id','=',self.company_id.id),('code','!=',False)])
        codes = {a.code.strip().casefold() for a in existing if not a.ya_run_id or not a.ya_run_id.reversal_id}
        for gross,cost,doc in assets:
            _,code,name,location,purchased,dep,months,first,acc,expense = doc
            if code.casefold() in codes:
                raise UserError('Kode aset sudah terdaftar: '+code)
            def account(key):
                return Asset.env['account.account'].search([
                    ('company_ids','in',self.company_id.ids),('code','=',key)]).ensure_one()
            accumulated = account(acc)
            for acct,value in [(gross,cost),(accumulated,-dep)]:
                lines = move.line_ids.filtered(lambda l:l.account_id==acct and l.name==code)
                if (value and (len(lines)!=1 or lines.balance!=float(value))) or (not value and lines):
                    raise UserError('Rincian jurnal aset tidak sesuai '+code)
            # OCA sets a default on the GL account when creating the first profile.
            default = gross.asset_profile_id
            profile = Asset.env['account.asset.profile'].create(dict(
                name=f'YA-OPEN/{self.id}/{code}',company_id=self.company_id.id,
                account_asset_id=gross.id,account_depreciation_id=accumulated.id,
                account_expense_depreciation_id=account(expense).id,journal_id=move.journal_id.id,
                method='linear',method_time='number',method_number=months or 1,method_period='month'))
            if gross.asset_profile_id != default:
                gross.asset_profile_id = default
            asset = internal(Asset).create(dict(name=name,code=code,date_start=purchased,
                purchase_value=float(cost),salvage_value=0,profile_id=profile.id,
                company_id=self.company_id.id,ya_run_id=self.id,ya_location=location,ya_months=months))
            previous = False
            rows = [(self.cutoff,float(dep),True)] if dep else []
            rows.extend((d,v,False) for d,v in schedule(self.company_id.currency_id,float(cost-dep),months,first))
            for d,v,initial in rows:
                line = asset.env['account.asset.line'].create(dict(asset_id=asset.id,
                    name=f'YA-OPEN/{self.id}/{code}/{d}',type='depreciate',line_date=d,
                    amount=v,init_entry=initial,previous_id=previous))
                previous = line.id
            asset.validate()
            if (asset.value_depreciated!=float(dep) or self.company_id.currency_id.compare_amounts(
                    asset.value_residual,float(cost-dep)) or (asset.state=='close')!=bool(not months)):
                raise UserError('Nilai buku berbeda untuk '+code)

    def _archive_opening_assets(self):
        for asset in self._assets():
            if asset.depreciation_line_ids.move_id:
                raise UserError('Balik penyusutan terakhir dahulu pada '+asset.code)
            for m in asset.ya_moves:
                rev = m.reversal_move_ids
                if (len(rev)!=1 or rev.state!='posted' or rev.reversal_move_ids
                        or m.state!='posted' or signature(m)!=signature(rev,-1)):
                    raise UserError('Periksa jurnal penyusutan dan pembalikan '+asset.code)
            internal(asset).write(dict(active=False,state='removed',date_remove=self.cutoff))
            if not self.env["account.asset"].with_context(active_test=True).search_count([('profile_id','=',asset.profile_id.id)]):
                asset.profile_id.active = False


class OpeningAsset(models.Model):
    _inherit = 'account.asset'

    ya_run_id = fields.Many2one('ya.opening.run',readonly=True,copy=False,ondelete='restrict',index=True)
    ya_location = fields.Char(string='Lokasi awal',readonly=True)
    ya_months = fields.Integer(string='Sisa bulan awal',readonly=True)
    ya_moves = fields.Many2many('account.move','ya_open_asset_move_rel',copy=False,readonly=True)
    ya_next = fields.Date(compute='_next_date',string='Berikutnya')

    def _pending(self):
        return self.depreciation_line_ids.filtered(
            lambda l:l.type=='depreciate' and not l.init_entry and not l.move_id).sorted('line_date')

    @api.depends('depreciation_line_ids.move_id','depreciation_line_ids.line_date')
    def _next_date(self):
        for asset in self:
            asset.ya_next = asset._pending()[:1].line_date if asset.ya_run_id else False

    @api.model_create_multi
    def create(self, vals_list):
        if protected(self) and (self.env.context.get('default_ya_run_id') or any(v.get('ya_run_id') for v in vals_list)):
            raise UserError('Gunakan posting saldo awal.')
        return super().create(vals_list)

    def write(self, vals):
        if protected(self) and ('ya_run_id' in vals or self.ya_run_id and set(vals)-{'note','message_follower_ids'}):
            raise UserError('Data aset awal terkunci. Gunakan menu Aset Tetap Awal.')
        return super().write(vals)

    def _lock_opening(self):
        guard(self)
        run = self.ya_run_id
        if not run:
            raise UserError('Pilih aset saldo awal.')
        run._lock_run()
        self.invalidate_recordset()
        self.depreciation_line_ids.invalidate_recordset()
        if (not self.active or run.status!='posted' or run.move_id.state!='posted'
                or run.move_id.reversal_move_ids or posted_hash(run.move_id)!=run.journal_hash):
            raise UserError('Periksa jurnal pembukaan.')

    def action_next_depreciation(self):
        self._lock_opening()
        line = self._pending()[:1]
        if not line:
            raise UserError('Jadwal sudah selesai.')
        line.create_move()
        return {'type':'ir.actions.client','tag':'reload'}

    def action_reverse_last(self):
        self._lock_opening()
        line = self.depreciation_line_ids.filtered('move_id').sorted('line_date')[-1:]
        move = line.move_id
        if (not move or move not in self.ya_moves or move.state!='posted' or move.reversal_move_ids
                or move.date<=self.company_id._get_user_fiscal_lock_date(move.journal_id)):
            raise UserError('Tidak ada penyusutan aktif yang dapat dibalik pada periode terbuka.')
        with self.env.cr.savepoint():
            rev = move.with_context(allow_asset=True,skip_asset_creation_on_post=True)._reverse_moves(
                [dict(date=move.date,ref='ROLLBACK '+move.ref)],cancel=True)
            if rev.state!='posted' or rev.date!=move.date or signature(rev,-1)!=signature(move):
                raise UserError('Jurnal pembalik berbeda.')
            internal(line).with_context(unlink_from_asset=True).update_asset_line_after_unlink_move()
        return {'type':'ir.actions.client','tag':'reload'}


class OpeningLine(models.Model):
    _inherit = 'account.asset.line'

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if protected(self) and lines.asset_id.ya_run_id:
            raise UserError('Jadwal aset awal terkunci.')
        return lines

    def write(self, vals):
        if protected(self) and (self.asset_id.ya_run_id or vals.get('asset_id') and
                               self.env['account.asset'].browse(vals['asset_id']).ya_run_id):
            raise UserError('Gunakan Balik Penyusutan Terakhir.')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _protect_schedule(self):
        if self.asset_id.ya_run_id:
            raise UserError('Jadwal aset awal terkunci.')

    def unlink_move(self):
        if self.asset_id.ya_run_id:
            raise UserError('Gunakan Balik Penyusutan Terakhir.')
        return super().unlink_move()

    def create_move(self):
        if not self.asset_id.ya_run_id:
            return super().create_move()
        ids = []
        for line in self:
            asset = line.asset_id
            if not asset.ya_run_id:
                ids.extend(super(OpeningLine,line).create_move())
                continue
            asset._lock_opening()
            if (asset.state!='open' or line!=asset._pending()[:1]
                    or line.line_date>fields.Date.context_today(line)
                    or line.line_date<=asset.company_id._get_user_fiscal_lock_date(asset.profile_id.journal_id)):
                raise UserError('Pilih periode pertama yang belum diposting, jatuh tempo dan tidak dikunci.')
            with self.env.cr.savepoint():
                ids.extend(super(OpeningLine,internal(line).with_context(skip_asset_creation_on_post=True)).create_move())
                m = line.move_id
                p = asset.profile_id
                if (m.state!='posted' or m.date!=line.line_date or len(m.line_ids)!=2
                        or {l.account_id.id:l.balance for l in m.line_ids}!={
                        p.account_expense_depreciation_id.id:line.amount,p.account_depreciation_id.id:-line.amount}):
                    raise UserError('Jurnal penyusutan tidak sesuai.')
                internal(asset).write({'ya_moves':[Command.link(m.id)]})
        return ids


class OpeningProfile(models.Model):
    _inherit = 'account.asset.profile'

    def write(self, vals):
        if self.env['account.asset'].sudo().search_count([
                ('profile_id','in',self.ids),('ya_run_id','!=',False),('active','=',True)]):
            raise UserError('Profil aset saldo awal aktif terkunci.')
        return super().write(vals)
