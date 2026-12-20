from odoo import api, fields, models, Command
from odoo.exceptions import UserError


class Wallet(models.Model):
    _name = 'ya.rs.wallet'
    _description = 'Saldo Marketplace'

    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    channel = fields.Selection([('shopee', 'Shopee'), ('tokopedia', 'Tokopedia')], required=True)
    name = fields.Char(required=True, string='Akun marketplace')
    revision = fields.Integer(default=0)
    operation_ids = fields.One2many('ya.rs.operation', 'wallet_id')
    balance = fields.Monetary(compute='_balances', string='Saldo tersedia')
    pending = fields.Monetary(compute='_balances', string='Dalam perjalanan')
    _unique = models.Constraint('UNIQUE(company_id, channel, name)', 'Akun sudah ada.')

    @api.depends('name', 'channel')
    def _compute_display_name(self):
        for w in self:
            w.display_name = f'{(w.channel or "").title()} / {w.name or ""}'

    @api.model_create_multi
    def create(self, vals_list):
        for v in vals_list:
            v['name'] = (v.get('name') or '').strip().casefold()
            if not v['name']:
                raise UserError('Isi nama akun sesuai SO.')
        return super().create(vals_list)

    def write(self, vals):
        raise UserError('Identitas akun permanen. Buat akun baru jika berbeda.')

    @api.depends('operation_ids.state', 'operation_ids.amount', 'operation_ids.kind')
    def _balances(self):
        for w in self:
            ops = w.operation_ids.filtered(lambda o: o.state != 'draft')
            w.balance = sum(o.amount if o.kind == 'settle' else -o.amount for o in ops)
            w.pending = sum(o.amount for o in ops if o.state == 'pending')


class Operation(models.Model):
    _name = 'ya.rs.operation'
    _description = 'Transaksi Marketplace'
    _order = 'date desc, id desc'
    _rec_name = 'reference'
    _check_company_auto = True

    wallet_id = fields.Many2one('ya.rs.wallet', required=True, ondelete='restrict')
    company_id = fields.Many2one(related='wallet_id.company_id', store=True)
    currency_id = fields.Many2one(related='wallet_id.currency_id')
    channel = fields.Selection(related='wallet_id.channel')
    balance = fields.Monetary(related='wallet_id.balance')
    kind = fields.Selection([('settle','Settlement'), ('pay','Pencairan'),('refund','Refund')], required=True)
    reference = fields.Char(required=True, string='Referensi marketplace', copy=False)
    date = fields.Date(required=True, default=fields.Date.context_today)
    amount = fields.Monetary(required=True, string='Nominal bersih sesuai laporan')
    invoice_ids = fields.Many2many('account.move', string='Invoice', check_company=True, copy=False)
    fee_ids = fields.One2many('ya.rs.fee', 'operation_id', copy=False)
    offset_ids = fields.Many2many('account.move', 'ya_rs_offset_rel', readonly=True, copy=False)
    gross = fields.Monetary(compute='_totals', string='Bruto')
    fees = fields.Monetary(compute='_totals', string='Total potongan')
    net = fields.Monetary(compute='_totals', string='Neto hitung')
    journal_id = fields.Many2one('account.journal', check_company=True, string='Bank tujuan')
    move_id = fields.Many2one('account.move', readonly=True, copy=False, ondelete='restrict')
    bank_id = fields.Many2one('account.bank.statement.line', check_company=True, string='Mutasi bank', copy=False, ondelete='restrict')
    state = fields.Selection([('draft','Draft'), ('posted','Diposting'), ('pending','Menunggu bank'),
                              ('matched','Terekonsiliasi')], required=True, default='draft', readonly=True, copy=False)
    _unique = models.Constraint('UNIQUE(wallet_id, kind, reference)', 'Referensi sudah dipakai.')
    _bank = models.Constraint('UNIQUE(bank_id)', 'Mutasi sudah dipakai.')

    @api.depends('state','offset_ids','invoice_ids.amount_residual', 'fee_ids.amount')
    def _totals(self):
        for o in self:
            o.gross = sum((i.amount_residual if o.state == 'draft' else i.amount_total - sum(i.reversal_move_ids.filtered(lambda c: c.state == 'posted' and c.id in o.offset_ids.ids).mapped('amount_total'))) for i in o.invoice_ids)
            o.fees = sum(o.fee_ids.mapped('amount'))
            o.net = o.gross - o.fees

    @api.model_create_multi
    def create(self, vals_list):
        for v in vals_list:
            v.update(state='draft', move_id=False, bank_id=False, offset_ids=[])
            v['reference'] = (v.get('reference') or '').strip().upper()
        return super().create(vals_list)

    @api.constrains('reference','kind','amount','date')
    def _valid(self):
        for o in self:
            if not o.reference or o.amount <= 0 or o.currency_id.name != 'IDR':
                raise UserError('Isi referensi dan nominal positif dalam IDR.')

    def _lock(self):
        self.check_access('write')
        for o in self:
            self.env.cr.execute('UPDATE ya_rs_operation SET write_date=now() WHERE id=%s', [o.id])

    def write(self, vals):
        self._lock()
        if 'reference' in vals:
            vals['reference'] = vals['reference'].strip().upper()
        for o in self:
            if (set(vals) & {'state','move_id','kind','company_id','offset_ids'} or
                    (o.state != 'draft' and not (o.state == 'pending' and set(vals) == {'bank_id'}))
                    or ('bank_id' in vals and vals['bank_id'] and o.state != 'pending')):
                raise UserError('Transaksi terkunci.')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _only_draft(self):
        self._lock()
        if any(o.state != 'draft' for o in self):
            raise UserError('Hanya draft boleh dihapus.')

    def _account(self, code):
        a = self.env['account.account'].search([('company_ids','in',self.company_id.ids), ('code','=',code)])
        if len(a) != 1 or not a.reconcile:
            raise UserError('Periksa akun rekonsiliasi ' + code)
        return a

    def _validate_invoice(self, inv):
        orders = inv.invoice_line_ids.sale_line_ids.order_id
        if (len(orders) != 1 or not orders.rs_ready or orders.rs_channel != self.channel
                or (orders.rs_account or '').strip().casefold() != self.wallet_id.name
                or orders.state != 'sale' or orders.warehouse_id.code != 'T_RSD'
                or not orders.picking_ids.filtered(lambda p: p.state == 'done' and p.picking_type_code == 'outgoing')
                or any(p.state not in ("done","cancel") for p in orders.picking_ids)
                or self.search_count([('invoice_ids','in',inv.ids), ('state','=','posted')])
                or orders.invoice_ids.filtered(lambda m: m.state != 'cancel' and m.move_type=='out_invoice') != inv
                or inv.company_id != self.company_id or inv.currency_id != self.currency_id
                or inv.state != 'posted' or inv.move_type != 'out_invoice' or inv.amount_total <= 0
                or inv.amount_residual <= 0 or inv.amount_total != orders.amount_total
                or inv.invoice_date > self.date or inv._is_downpayment()):
            raise UserError('Periksa akun, DO, tanggal dan invoice penuh yang belum dibayar untuk satu SO T_RSD.')
        offsets = self.env['ya.rs.return'].search([('order_id','=',orders.id),('state','=','done')]).credit_ids
        if (inv.amount_residual + sum(offsets.mapped('amount_total')) != inv.amount_total
                or any(c.amount_residual or c.state != 'posted' or c.reversed_entry_id != inv for c in offsets)):
            raise UserError('Periksa pengurang retur.')
        return inv.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable' and not l.reconciled)

    def _post_refund(self, move):
        super().write({'move_id':move.id, 'state':'posted'})
        self._match_wallet()

    def _match_wallet(self):
        account = self._account('1120090')
        lines = self.wallet_id.operation_ids.move_id.line_ids.filtered(lambda l: l.account_id == account and not l.reconciled)
        if any(l.amount_residual > 0 for l in lines) and any(l.amount_residual < 0 for l in lines):
            lines.reconcile()

    def action_post(self):
        self.ensure_one()
        self._lock()
        if self.kind == 'refund' or self.state != 'draft' or self.company_id != self.env.company or self.date > fields.Date.context_today(self):
            raise UserError('Periksa status, perusahaan dan tanggal.')
        w = self.wallet_id
        self.env.cr.execute('UPDATE ya_rs_wallet SET revision=revision+1 WHERE id=%s', [w.id])
        journal = self.env['account.journal'].search([('company_id','=',self.company_id.id),('code','=','MISC'),('type','=','general')])
        if len(journal) != 1 or w.operation_ids.filtered(lambda o: o.move_id and o.move_id.state != 'posted'):
            raise UserError('Periksa jurnal MISC dan riwayat posting.')
        wallet = self._account('1120090')
        memo = w.display_name + ' / ' + self.reference
        lines = []

        def add(account, value, label, **extra):
            lines.append(Command.create(dict(name=label, account_id=account.id,
                debit=max(value,0), credit=max(-value,0), **extra)))

        settle = self.kind == 'settle'
        pairs = []
        if settle:
            if not self.invoice_ids or self.net != self.amount or self.journal_id:
                raise UserError('Bruto dikurangi potongan harus sama dengan nominal laporan.')
            for inv in self.invoice_ids:
                terms = self._validate_invoice(inv)
                if not terms or sum(terms.mapped('amount_residual')) != inv.amount_residual:
                    raise UserError('Periksa piutang invoice.')
                for term in terms:
                    pairs.append((term, len(lines)))
                    add(term.account_id, -term.amount_residual, inv.name, partner_id=term.partner_id.id, date_maturity=self.date, sequence=len(lines)+1)
            for f in self.fee_ids:
                if f.amount <= 0 or f.account_id.account_type not in ('expense','expense_direct_cost'):
                    raise UserError('Pilih akun beban dan nominal potongan positif.')
                add(f.account_id, f.amount, f.name)
            add(wallet, self.amount, memo)
        else:
            if (self.invoice_ids or self.fee_ids or self.amount > w.balance or self.journal_id.type != 'bank'
                    or self.journal_id.currency_id not in (self.currency_id, self.env['res.currency'])
                    or any(o.move_id and o.date > self.date for o in w.operation_ids)):
                raise UserError('Periksa saldo, tanggal dan bank IDR. Potongan diisi pada settlement.')
            add(self._account('11120004'), self.amount, memo)
            add(wallet, -self.amount, memo)
        move = self.env['account.move'].create(dict(journal_id=journal.id, date=self.date, ref=memo, line_ids=lines))
        move.action_post()
        if move.state != 'posted' or move.date != self.date:
            raise UserError('Periksa periode posting.')
        for term, index in pairs:
            counterpart = move.line_ids.filtered(lambda l: l.account_id == term.account_id and l.sequence == index+1)
            counterpart.ensure_one()
            (term | counterpart).reconcile()
            if not term.reconciled:
                raise UserError('Piutang belum cocok.')
        offsets = self.invoice_ids.reversal_move_ids.filtered(lambda c: c.state == 'posted')
        super().write(dict(move_id=move.id, state='posted' if settle else 'pending', offset_ids=[Command.set(offsets.ids)]))
        self._match_wallet()

    def action_match(self):
        self.ensure_one()
        self._lock()
        b = self.bank_id
        if (self.state != 'pending' or not b or b.is_reconciled or b.journal_id != self.journal_id
                or b.amount != self.amount or b.date < self.date or b.move_id.state != 'posted'
                or b.foreign_currency_id or self.company_id != self.env.company or self.move_id.state != 'posted'):
            raise UserError('Pilih mutasi masuk yang belum dicocokkan dengan bank, tanggal dan nilai yang sesuai.')
        liquidity, suspense, other = b._seek_for_lines()
        pending = self._account('11120004')
        debit = self.move_id.line_ids.filtered(lambda l: l.account_id == pending)
        if len(liquidity)!=1 or len(suspense)!=1 or other or suspense.balance != -self.amount or debit.amount_residual != self.amount:
            raise UserError('Mutasi bank tidak utuh.')
        suspense.write({'account_id':pending.id})
        (debit | suspense).reconcile()
        if not debit.reconciled or not b.is_reconciled:
            raise UserError('Rekonsiliasi belum selesai.')
        super().write({'state':'matched'})


class Fee(models.Model):
    _name = 'ya.rs.fee'
    _description = 'Potongan Marketplace'
    _check_company_auto = True

    operation_id = fields.Many2one('ya.rs.operation', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='operation_id.company_id', store=True)
    currency_id = fields.Many2one(related='operation_id.currency_id')
    name = fields.Char(required=True, string='Jenis potongan')
    account_id = fields.Many2one('account.account', required=True, check_company=True, string='Akun beban')
    amount = fields.Monetary(required=True, string='Potongan')

    def _guard(self):
        ops = self.operation_id
        ops._lock()
        if any(o.state != 'draft' for o in ops):
            raise UserError('Potongan sudah diposting.')

    @api.model_create_multi
    def create(self, vals_list):
        fees = super().create(vals_list)
        fees._guard()
        return fees

    def write(self, vals):
        self._guard()
        if 'operation_id' in vals:
            raise UserError('Potongan tidak boleh dipindahkan.')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _check_delete(self):
        self._guard()
