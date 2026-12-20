"""DEV and staging only. Persist the accounting preview, never change stock quantities."""
import hashlib
from collections import Counter
from decimal import Decimal

from psycopg2.errors import UniqueViolation

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from .models import guard


def signature(move, sign=1):
    return Counter((line.account_id.id, line.partner_id.id, Decimal(str(line.balance))*sign)
                   for line in move.line_ids)


def posted_hash(move):
    data = (move.company_id.id, move.journal_id.id, move.name, move.ref, str(move.date),
            sorted((line.id, line.account_id.id, line.partner_id.id, line.balance,
                    line.currency_id.id, line.amount_currency, str(line.date_maturity))
                   for line in move.line_ids))
    return hashlib.sha256(repr(data).encode()).hexdigest()


class OpeningPosting(models.Model):
    _inherit = 'ya.opening.run'

    source_file = fields.Binary(attachment=False, copy=False)
    source_hash = fields.Char(copy=False)
    journal_hash = fields.Char(copy=False)
    posted_company_id = fields.Many2one('res.company', copy=False)
    move_id = fields.Many2one('account.move', string='Jurnal pembukaan', ondelete='restrict', copy=False)
    reversal_id = fields.Many2one('account.move', string='Jurnal pembalik', ondelete='restrict', copy=False)
    posted_by = fields.Many2one('res.users', string='Diposting oleh')
    posted_on = fields.Datetime(string='Waktu posting')
    status = fields.Selection([('saved','Simulasi'),('posted','Diposting'),('cancel','Dibatalkan'),
                               ('reversed','Dibalik'),('imported','Dokumen diimpor')], compute='_status', string='Status')
    _one_opening = models.Constraint('UNIQUE(posted_company_id)', 'Sudah ada posting saldo awal aktif di perusahaan ini.')

    @api.depends('reversal_id','move_id','cancelled_on','debit')
    def _status(self):
        for run in self:
            run.status = ('reversed' if run.reversal_id else 'posted' if run.move_id
                          else 'cancel' if run.cancelled_on else 'imported' if not run.debit else 'saved')

    def _lock_run(self):
        guard(self)
        if self.company_id != self.env.company:
            raise UserError('Pilih perusahaan simulasi.')
        self.flush_recordset()
        self.env.cr.execute('SELECT id FROM ya_opening_run WHERE id=%s FOR UPDATE', [self.id])
        if not self.env.cr.fetchone():
            raise UserError('Simulasi tidak tersedia.')
        self.invalidate_recordset()

    def _prepare_post(self):
        if not self.source_file:
            raise UserError('Simulasi lama tidak menyimpan file. Batalkan dan validasi ulang Excel.')
        wizard = self.env['ya.opening.wizard'].with_context(bin_size=False).create({
            'company_id': self.company_id.id, 'filename': self.filename,
            'upload': self.with_context(bin_size=False).source_file})
        entries = []
        data, cutoff, dr, cr = wizard._compute_preview_data(entries, self)
        if (data['state'] != 'valid' or data['fingerprint'] != self.fingerprint
                or data['preview_hash'] != self.source_hash or self.cutoff != cutoff
                or float(dr) != self.debit or float(cr) != self.credit):
            raise UserError('Data atau master berubah. Validasi ulang.\n'+data['comments'])
        journal = self.env['account.journal'].search([
            ('company_id','=',self.company_id.id),('type','=','general'),('code','=','MISC')])
        if len(journal) != 1:
            raise UserError('Periksa jurnal umum MISC.')
        if cutoff <= self.company_id._get_user_fiscal_lock_date(journal):
            raise UserError('Tanggal cut-off dikunci.')
        lines, expected = [], Counter()
        accounts = {}
        documents, cash_rows, advances, assets, wallets = [], [], [], [], []
        for code,amount,label,partner,due,doc in entries:
            if code not in accounts:
                accounts[code] = self.env['account.account'].search([
                    ('company_ids','in',self.company_id.ids),('code','=',code)]).ensure_one()
            account = accounts[code]
            pid = wizard._lookup('partner_id',*partner) if partner else False
            if account.account_type in ('asset_receivable','liability_payable') and not (pid and due):
                raise UserError('Partner dan jatuh tempo wajib untuk '+code)
            if doc and doc[0] in ('DPJual','DPBeli'):
                advances.append((account.id,pid,label,amount,doc))
            elif doc and doc[0]=='KasBank':
                cash_rows.append((account.id,label,amount,doc))
            elif doc and doc[0]=='Marketplace':
                wallets.append((account,label,amount,doc))
            elif doc and doc[0]=='Aset':
                assets.append((account,amount,doc))
            elif doc:
                side,number,kind,issued = doc
                if not account.reconcile:
                    raise UserError('Akun harus bisa direkonsiliasi: '+code)
                self._check_reference(pid,side,number)
                documents.append((account.id,pid,label,due,amount,doc))
            expected[(account.id,pid,amount)] += 1
            lines.append(Command.create({
                'name':label, 'account_id':account.id, 'partner_id':pid, 'date_maturity':due or False,
                'debit':float(max(0,amount)), 'credit':float(max(0,-amount)), 'tax_ids':[Command.clear()]}))
        wizard.unlink()
        return {'journal_id':journal.id, 'date':cutoff, 'company_id':self.company_id.id,
                'move_type':'entry', 'ref':f'YA-OPEN/{self.company_id.id}/{self.id}',
                'line_ids':lines}, expected, documents, cash_rows, advances, assets, wallets

    def _open_run(self):
        return {'type':'ir.actions.act_window','res_model':self._name,'res_id':self.id,
                'views':[(False,'form')],'target':'current','name':'Saldo awal · '+self.env.cr.dbname}

    def action_post_opening(self):
        self._lock_run()
        if not self.active_day or self.move_id or self.cancelled_on:
            raise UserError('Simulasi sudah diposting atau tidak aktif.')
        if self.search_count([('posted_company_id','=',self.company_id.id)]):
            raise UserError('Sudah ada saldo awal aktif. Periksa Riwayat Simulasi.')
        for old in self.search([('company_id','=',self.company_id.id),('reversal_id','!=',False)]):
            if (old.move_id.state!='posted' or old.reversal_id.state!='posted'
                    or old.reversal_id.reversal_move_ids or signature(old.reversal_id,-1)!=signature(old.move_id)):
                raise UserError('Riwayat pembalikan sebelumnya berubah. Periksa jurnal sebelum posting.')
        native = self.company_id.account_opening_move_id
        if native and (native.state == 'posted' or native.line_ids):
            raise UserError('Periksa dahulu jurnal pembukaan bawaan Odoo.')
        try:
            with self.env.cr.savepoint():
                vals, expected, documents, cash_rows, advances, assets, wallets = self._prepare_post()
                conflicts = self._other_openings(expected)
                if conflicts:
                    raise UserError('Periksa kemungkinan jurnal pembukaan ganda: '+', '.join(conflicts[:10]))
                self._check_cash_basis(cash_rows)
                self.sudo().write({'posted_company_id':self.company_id.id})
                self.flush_recordset(['posted_company_id'])
                moves = self.env['account.move'].with_context({}, allowed_company_ids=[self.company_id.id])
                if moves.search_count([('company_id','=',self.company_id.id),('ref','=',vals['ref'])]):
                    raise UserError('Referensi jurnal sudah digunakan.')
                move = moves.create(vals)
                move.with_context(skip_asset_creation_on_post=True).action_post()
                if move.state != 'posted' or move.date != self.cutoff or signature(move) != expected:
                    raise UserError('Jurnal berbeda dari simulasi. Posting dibatalkan.')
                self.sudo().write({'move_id':move.id,'journal_hash':posted_hash(move),'posted_on':fields.Datetime.now(),'posted_by':self.env.uid})
                self._link_documents(move,documents)
                self._link_cash(move,cash_rows)
                self._link_advances(move,advances)
                self._link_assets(move,assets)
                self._link_wallets(move,wallets)
                self._import_continuations()
        except UniqueViolation as exc:
            raise UserError('Posting bersamaan atau referensi ganda. Periksa riwayat.') from exc
        return self._open_run()

    def action_rollback_opening(self):
        self._lock_run()
        move = self.move_id.with_context({}, allowed_company_ids=[self.company_id.id])
        if not move or self.reversal_id or self.posted_company_id != self.company_id:
            raise UserError('Tidak ada posting aktif yang bisa dibalik.')
        with self.env.cr.savepoint():
            self.env.cr.execute('SELECT id FROM account_move WHERE id=%s FOR UPDATE',[move.id])
            self.env.cr.execute('SELECT id FROM account_move_line WHERE move_id=%s ORDER BY id FOR UPDATE',[move.id])
            move.invalidate_recordset()
            move.line_ids.invalidate_recordset()
            if (move.state != 'posted' or move.company_id != self.company_id or move.date != self.cutoff
                    or posted_hash(move) != self.journal_hash
                    or move.ref != f'YA-OPEN/{self.company_id.id}/{self.id}' or move.reversal_move_ids):
                raise UserError('Periksa status, referensi dan pembalikan jurnal asli.')
            if self.cutoff <= self.company_id._get_user_fiscal_lock_date(move.journal_id):
                raise UserError('Periode terkunci. Hubungi Finance.')
            self._rollback_continuations()
            self._check_wallet_rollback()
            self._check_advance_rollback()
            self._archive_opening_assets()
            if any(l.matched_debit_ids or l.matched_credit_ids or l.statement_line_id for l in move.line_ids):
                raise UserError('Sudah ada rekonsiliasi atau mutasi bank. Pembalikan ditolak.')
            if any(row.checked_by for row in self.cash_ids):
                raise UserError('Batalkan pencocokan kas dan bank sebelum rollback.')
            if self.stock_on:
                self.with_context({},allowed_company_ids=[self.company_id.id])._reverse_stock()
            reverse = move._reverse_moves([{'date':self.cutoff,'ref':'ROLLBACK '+move.ref}],cancel=True)
            if (reverse.state!='posted' or reverse.date!=self.cutoff or reverse.reversed_entry_id != move
                    or signature(reverse,-1) != signature(move)):
                raise UserError('Jurnal pembalik tidak cocok. Transaksi dibatalkan.')
            self.sudo().write({'reversal_id':reverse.id,'posted_company_id':False,'active_day':False,
                               'cancelled_by':self.env.uid,'cancelled_on':fields.Datetime.now()})
        return self._open_run()
