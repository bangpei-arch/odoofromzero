"""Build the three views of the same confirmed demand without stock writes."""
from collections import defaultdict
from decimal import Decimal


def number(value):
    value = Decimal(str(value))
    return int(value) if value == int(value) else float(value)


def sheets(orders, mode):
    totals = defaultdict(lambda: [Decimal(0), Decimal(0)])
    kits = {}
    details = []
    warnings = set()
    for order in orders:
        rows = []
        for n, item in enumerate(order['items'], 1):
            pack = item['package']
            qty = item['qty']
            if pack:
                rows.append(('kit', [n, item['name'], qty, '', '', item['unit'], '', '']))
                key = (item['id'], tuple((p['id'], p['source'], str(p['ratio'])) for p in item['parts']))
                kit = kits.setdefault(key, dict(item=item, qty=0, recipients=defaultdict(int), changed=False))
                kit['qty'] += qty
                kit['recipients'][order['ref'], order['customer']] += qty
                if item['changed']:
                    kit['changed'] = True
                    warnings.add(item['name'])
            for part in item['parts']:
                key = (part['source'], part['name'], part['unit'], part['id'])
                totals[key][int(pack)] += Decimal(str(part['qty']))
                rows.append(('part' if pack else 'line', [
                    '' if pack else n, part['name'], '' if pack else qty,
                    number(part['ratio']) if pack else '', number(part['qty']), part['unit'], '', '']))
        details.append(dict(title='Detail SO   /   '+order['ref'], subtitle=order['customer'],
            info=order['info'], rows=rows, widths=[5,38,10,10,11,9,10,7],
            headers=['No','SKU / Produk','Pesanan','Isi/paket','Ambil','Satuan','Aktual','Cek'],
            warning=any(i['changed'] for i in order['items'])))
    pages = []
    if mode in ('all','summary'):
        rows = []
        last = None
        for n, ((source, name, unit, pid), (direct, packed)) in enumerate(sorted(totals.items()),1):
            if source != last:
                rows.append(('group', [source]))
                last = source
            rows.append(('line',[n,name,number(direct),number(packed),number(direct+packed),unit,'','']))
        pages.append(dict(title='Rekap pengambilan SO',subtitle=f'{len(orders)} SO   /   {len(totals)} SKU',
            info='Ambil sesuai kolom Total. Komponen paket sudah termasuk dalam total.',
            rows=rows, widths=[5,36,11,12,10,9,10,7],
            headers=['No','SKU / Produk','Langsung','Komponen','Total','Satuan','Aktual','Cek'],
            warning=bool(warnings)))
    if mode in ('all','assembly'):
        for kit in kits.values():
            item = kit['item']
            qty = kit['qty']
            rows = []
            for n, p in enumerate(item['parts'],1):
                rows.append(('line',[n,p['name'],p['source'],number(p['ratio']),
                                      number(Decimal(str(p['ratio']))*qty),p['unit'],'','']))
            rows.append(('group',['Pembagian paket jadi per SO']))
            for (ref, customer), units in kit['recipients'].items():
                rows.append(('recipient',['',ref+'   /   '+customer,'Paket jadi','',units,item['unit'],'','']))
            pages.append(dict(title='Checklist perakitan paket',subtitle=item['name'],
                info=f"Target rakit {qty} {item['unit']}   /   Periksa isi, jumlah dan kemasan sebelum serah terima.",
                rows=rows,widths=[5,30,18,10,10,9,11,7],
                headers=['No','Komponen / Tujuan','Sumber','Isi/paket','Total','Satuan','Aktual','Cek'],
                warning=kit['changed']))
    if mode in ('all','detail'):
        pages.extend(details)
    return pages
