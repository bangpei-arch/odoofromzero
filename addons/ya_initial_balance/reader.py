"""Read only source cells. Never evaluate imported formulas or trust cached totals."""
from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from zipfile import ZipFile
from pathlib import Path

from openpyxl import load_workbook

TEMPLATE = Path(__file__).parent / 'data' / 'template.xlsx'
SHEETS = ('Neraca','Stok','Piutang','Utang','KasBank','DPJual','DPBeli','Marketplace','Aset','Dokumen')
GROUPS = SHEETS[1:8] + ('Aset bruto','Akum. penyusutan','Lainnya')
DERIVED = {'Stok':9, 'KasBank':7, 'DPJual':8, 'DPBeli':8, 'Aset':6}
ZERO = Decimal(0)
DOC_KINDS = ('RO','SO','BD','BT','MO1','MO2','MO3','PO','DO','Transfer','Retur','Refund','Settlement','Lainnya')


def doc_key(kind,ref):
    return kind + ':' + ' '.join(ref.split()).casefold()


def docs_only(rows):
    return bool(rows) and all(name=='Dokumen' for name,_,_ in rows)



def txt(x):
    return str(x).strip() if x is not None else ''


def money(x):
    return x.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def number(x, signed=False, places=2):
    if type(x) not in (int, float) or abs(x) >= 10**15:
        raise ValueError('Isi angka, termasuk angka 0 bila nihil.')
    n = Decimal(str(x))
    if n < 0 and not signed:
        raise ValueError('Nilai negatif tidak diizinkan.')
    if n != n.quantize(Decimal(1).scaleb(-places)):
        raise ValueError(f'Maksimal {places} desimal.')
    return n


def day(x):
    if not isinstance(x, date):
        raise ValueError('Gunakan tanggal Excel.')
    return x.date() if isinstance(x, datetime) else x


def parse(raw):
    if len(raw) > 6_000_000:
        raise ValueError('Ukuran maksimum 6 MB.')
    with ZipFile(BytesIO(raw)) as z:
        if len(z.infolist()) > 250 or sum(i.file_size for i in z.infolist()) > 40_000_000:
            raise ValueError('Ukuran isi Excel melebihi batas.')
        if any('vbaproject' in n.lower() for n in z.namelist()):
            raise ValueError('Gunakan XLSX tanpa makro.')
    wb = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
    ref = load_workbook(TEMPLATE, read_only=True)
    try:
        if set(wb.sheetnames) != set(ref.sheetnames):
            raise ValueError('Gunakan 13 sheet sesuai template.')
        start = wb['Mulai']
        meta = [start['C'+str(i)].value for i in range(5,9)]
        rows = []
        for name in SHEETS:
            header = next(ref[name].values)
            if name == 'Aset' and wb[name]['M1'].value is not None:
                header = (*header, 'Akun beban penyusutan')
            ws = wb[name]
            ws.reset_dimensions()
            i = 0
            for i, cells in enumerate(ws.iter_rows(),1):
                if i > 10001 or len(cells) > 50:
                    raise ValueError(name+' terlalu besar.')
                if i == 1:
                    if tuple(c.value for c in cells[:len(header)]) != header:
                        raise ValueError(name+' baris 1 berbeda dari template.')
                    continue
                vals = [None]*len(header)
                for k,c in enumerate(cells):
                    if k == DERIVED.get(name) or not txt(c.value):
                        continue
                    if k >= len(header) or c.data_type in ('f','e') or len(txt(c.value)) > 500:
                        raise ValueError(f'{name} {c.coordinate} harus berisi nilai langsung sesuai template.')
                    vals[k] = c.value
                if any(x is not None for x in vals):
                    if i > {'Stok':3001,'Neraca':501}.get(name,301):
                        raise ValueError(f'{name} baris {i} melewati batas template.')
                    rows.append((name,i,vals))
            if not i:
                raise ValueError(name+" tidak memiliki header.")
        return meta, rows
    finally:
        ref.close()
        wb.close()


def check(meta, rows, company, lookup, entries=None):
    company_name, cutoff, opening, owner = meta
    if txt(company_name).casefold() != company.casefold():
        raise ValueError('Mulai C5 harus sesuai perusahaan aktif: '+company)
    day(cutoff)
    day(opening)
    cutoff = datetime.combine(cutoff,time.min) if type(cutoff) is date else cutoff
    opening = datetime.combine(opening,time.min) if type(opening) is date else opening
    if opening <= cutoff or not txt(owner) or txt(owner).startswith('='):
        raise ValueError('Mulai C6–C8 perlu waktu mulai sesudah cut-off dan nama PIC.')
    errors, notes, journal = [], [], []
    accounts, used, headers = {}, set(), {}
    detail = defaultdict(Decimal)
    debit = credit = ZERO

    def unique(*key):
        k = (name,)+tuple(txt(x).casefold() for x in key)
        if k in used:
            raise ValueError('Baris ganda: '+ ' / '.join(k[1:]))
        used.add(k)

    def add(code, amount, label, partner=None, due=None):
        journal.append((code,amount,label))
        if entries is not None:
            doc = (name,t[2],t[3],day(a[4])) if due else None
            if name == 'KasBank':
                doc = (name,t[1],t[2],t[3],t[4],a[5],a[6],t[8])
            if name in ('DPJual','DPBeli'):
                doc = (name,t[2],day(a[3]),t[4],a[6],a[7])
            if name == 'Marketplace':
                doc = (name,t[0].lower(),t[1].casefold(),t[2].upper(),day(a[4]),t[7])
            if name == 'Aset' and amount > 0:
                doc = (name,t[0],t[1],t[2],day(a[3]),dep,int(months),first,t[10],t[12])
            entries.append((code,amount,label,partner,due,doc))

    def post(code, group, amount, label, partner=None, due=None):
        if code not in accounts or accounts[code][0] != group:
            raise ValueError(f'Akun {code} harus ada di Neraca dengan kelompok {group}.')
        detail[code] += amount
        if amount:
            add(code,amount,label,partner,due)

    for name,i,a in rows:
        loc = f'{name} baris {i}'
        t = list(map(txt,a))

        def require(*indexes):
            for k in indexes:
                if not t[k]:
                    raise ValueError('Isi kolom '+chr(65+k)+'.')

        def past(k):
            if day(a[k]) > day(cutoff):
                raise ValueError('Tanggal dokumen melewati cut-off.')

        try:
            if name == 'Neraca':
                require(1,3)
                code,group = t[1],t[3]
                if group not in GROUPS:
                    raise ValueError('Kelompok tidak dikenal.')
                dr,cr = number(a[4]),number(a[5])
                if dr and cr:
                    raise ValueError('Isi satu sisi saja dan nol pada sisi lain.')
                title = lookup('account',code,group)
                unique(code)
                accounts[code] = group,dr-cr,title
                debit += dr
                credit += cr
                if group == 'Lainnya' and dr != cr:
                    add(code,dr-cr,title)
            elif name == 'Stok':
                require(0,2,3,6,10)
                qty,cost = number(a[7],places=4),number(a[8],places=4)
                if qty and not cost:
                    notes.append(loc+' biaya nol, periksa HPP.')
                if a[5] and day(a[5]) <= day(cutoff):
                    notes.append(loc+' lot kedaluwarsa, periksa status.')
                lookup('stock',t[0],t[2],t[3],t[4],t[6],qty,t[10])
                unique(t[0],t[3],t[4])
                post(t[10],name,money(qty*cost),' / '.join([t[0],t[3],t[4]]).strip(' /'))
            elif name in ('Piutang','Utang','DPJual','DPBeli'):
                if name in ('Piutang','Utang') and t[3]=='Nihil' and number(a[7])==0:
                    continue
                require(2)
                partner = lookup('partner',t[0],t[1])
                unique(partner,t[2])
                label = f'{partner} / {t[2]}'
                if name in ('Piutang','Utang'):
                    require(3,6)
                    past(4)
                    if day(a[5]) < day(a[4]):
                        raise ValueError('Jatuh tempo sebelum faktur.')
                    val = number(a[7],True)
                    if not val:
                        raise ValueError('Hanya faktur terbuka dengan sisa. Gunakan Nihil untuk saldo nol.')
                    if t[3] not in ('Faktur','Nota kredit') or (val<0) != (t[3]=='Nota kredit'):
                        raise ValueError('Faktur positif, nota kredit negatif.')
                    post(t[6],name,val if name=='Piutang' else -val,label+' / '+str(day(a[5])),(t[0],t[1]),day(a[5]))
                else:
                    require(4,5)
                    past(3)
                    val = number(a[6])-number(a[7])
                    if val < 0:
                        raise ValueError('DP terpakai melebihi nilai awal.')
                    post(t[5],name,-val if name=='DPJual' else val,label+' / '+t[4],(t[0],t[1]))
            elif name == 'KasBank':
                require(0,1,2,3,4)
                physical,adjust = number(a[5],True),number(a[6],True)
                if adjust:
                    require(8)
                amount = physical+adjust
                mode = lookup('journal',t[3],t[0],physical,amount)
                unique('bukti',t[4])
                if mode == 'cash':
                    unique('kas',t[0],t[1])
                elif mode == 'bank':
                    unique('bank',t[0])
                if amount:
                    post(t[0],name,amount,' / '.join(t[1:5]))
                elif physical or adjust:
                    raise ValueError('Saldo bersih nol dengan koreksi perlu ditinjau.')
                elif t[0] not in accounts or accounts[t[0]][0]!=name:
                    raise ValueError('Periksa akun nihil di Neraca.')
            elif name == 'Marketplace':
                require(0,1,2,3,5)
                past(4)
                val = number(a[6],True)
                if t[0] not in ('Shopee','Tokopedia') or t[3] not in ('Di dompet','Belum masuk dompet','Dalam transfer','Nihil') or (val and t[3]!='Di dompet'):
                    raise ValueError('Periksa platform dan tahap. Hanya saldo di dompet boleh bernilai.')
                unique(t[0],t[1],t[2].upper())
                if val:
                    require(7)
                    if val < 0 or t[8] or t[5]!='1120090':
                        raise ValueError('Saldo dompet wajib positif, akun 1120090 dan referensi bank kosong.')
                    lookup('wallet',t[0].lower(),t[1].casefold(),t[2].upper(),val)
                    notes.append(' / '.join(t[:3])+f' — saldo neto Rp {val:,}. Langsung ke pencairan, tanpa settlement ulang.')
                post(t[5],name,val,' / '.join(t[:3]))
            elif name == 'Aset':
                require(0,1,9,10)
                past(3)
                unique(t[0])
                cost,dep = number(a[4]),number(a[5])
                if not cost or dep > cost or len(t[0]) > 32 or t[9]==t[10]:
                    raise ValueError('Periksa kode (maks. 32), akun, harga dan akumulasi.')
                if len(t)<13 or not t[12]:
                    raise ValueError('Unduh template terbaru dan isi M, akun beban penyusutan.')
                months = number(a[7],places=0)
                if t[8].casefold() not in ('linear','garis lurus','straight line'):
                    raise ValueError('Gunakan Garis Lurus, nilai residu akhir nol.')
                first = day(a[11]) if t[11] else None
                if cost == dep:
                    if months or first:
                        raise ValueError('Aset habis harus 0 bulan dan tanggal berikutnya kosong.')
                elif not (1 <= months <= 600 and first and first > day(cutoff)):
                    raise ValueError('Isi 1–600 bulan dan tanggal pertama setelah cut-off.')
                lookup('asset',t[0],t[12],cost,dep,months)
                notes.append(f'{t[0]} {t[1]} — nilai buku Rp {cost-dep:,}, {months} bulan mulai {first or "-"}, beban {t[12]}.')
                post(t[9],'Aset bruto',cost,t[0])
                post(t[10],'Akum. penyusutan',-dep,t[0])
            else:
                require(0,1,2,10,12,13)
                if t[0] not in DOC_KINDS or len(t[1])>100:
                    raise ValueError('Periksa jenis dan nomor lama (maks. 100 karakter).')
                if t[10].casefold() in ('batal','dibatalkan','cancel','cancelled','selesai','done','closed','lunas'):
                    raise ValueError('Hanya untuk transaksi yang masih terbuka.')
                if t[0] not in ('Settlement','Refund','Lainnya') or t[3] or t[6] or t[7]:
                    require(3,6,7)
                    qty = number(a[6],places=4)
                    if not qty:
                        raise ValueError('Masukkan hanya sisa positif.')
                    lookup('continuation_sku',t[3],t[7],qty)
                if t[8]:
                    day(a[8])
                if t[0]=='Transfer' and (not t[4] or not t[5] or t[4].casefold()==t[5].casefold()):
                    raise ValueError('Isi asal dan tujuan yang berbeda.')
                key = doc_key(t[0],t[1])
                header = tuple(x.casefold() for x in (t[2],t[10],t[11],t[12],t[13]))
                if headers.setdefault(key,header)!=header:
                    raise ValueError('Partner, status, referensi, tindakan dan PIC harus sama per dokumen.')
                unique(key,t[3],t[4],t[5])
                notes.append(loc+' '+t[0]+' '+t[1]+' / '+t[3]+' '+t[6]+' '+t[7]+' / '+t[12]+' — tanpa jurnal.')
        except ValueError as exc:
            errors.append(loc+' — '+str(exc))
    if docs_only(rows):
        notes.insert(0,'Hanya Dokumen. Simpan untuk impor tanpa jurnal atau mutasi stok.')
    elif not debit or debit != credit:
        errors.append(f'Neraca harus terisi dan seimbang. Debit {debit:,}, kredit {credit:,}.')
    for code,(group,target,title) in accounts.items():
        if group != 'Lainnya' and detail[code] != target:
            errors.append(f'{group} {code} — rincian {detail[code]:,}, neraca {target:,} (debit dikurangi kredit).')
    for k in ('Checklist','Kontrol'):
        notes.append(k+' perlu diperiksa manual oleh Finance.')
    return errors, notes, journal, debit, credit


def reconcile_trial(rows, opening, ledger):
    """Signed debit less credit, including accounts missing from the workbook."""
    targets = {txt(a[1]): (txt(a[3]), number(a[4])-number(a[5]))
               for name,_,a in rows if name=='Neraca'}
    result = []
    for code in sorted(set(targets) | set(opening) | set(ledger)):
        group,target = targets.get(code,('Di luar Excel',ZERO))
        posted = money(Decimal(str(opening.get(code,0))))
        actual = money(Decimal(str(ledger.get(code,0))))
        if code in targets or posted or actual:
            result.append((code,group,target,posted,actual,posted-target,actual-target))
    return result
