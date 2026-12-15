from decimal import Decimal

SLOTS = [('S1', 'S1 - 05.00 WIB'), ('S2', 'S2 - 09.00 WIB'), ('S3', 'S3 - 11.00 WIB')]
WAVES = [(name, name) for name in ('MO1', 'MO2', 'MO3')]


def quantity(value):
    return format(value.normalize(), 'f').replace('.', ',')


def sheets(records):
    groups, seen = {}, {}
    for row in sorted(records, key=lambda r: (r['slot'], r['kitchen'], r['sku'],
                                              r['name'], r['wave'], r['ref'])):
        if row['id'] in seen:
            if seen[row['id']] != row:
                raise ValueError('Konflik data MO ' + row['ref'])
            continue
        seen[row['id']] = row
        sheet = groups.setdefault((row['slot'], row['warehouse']), {})
        line = sheet.setdefault((row['product'], row['unit_id']), dict(
            sku=row['sku'], name=row['name'], unit=row['unit'], total=Decimal(0), refs=[]))
        qty = Decimal(str(row['qty']))
        line['total'] += qty
        line['refs'].append(f"{row['wave']} · {row['ref']} × {quantity(qty)}")
    pages = []
    kitchens = {r['warehouse']: r['kitchen'] for r in seen.values()}
    for (slot, warehouse), items in groups.items():
        lines = list(items.values())
        for number, line in enumerate(lines, 1):
            line.update(number=number, qty=quantity(line.pop('total')))
        for start in range(0, len(lines), 10):
            pages.append(dict(slot=dict(SLOTS)[slot], kitchen=kitchens[warehouse],
                              lines=lines[start:start + 10], page=start // 10 + 1,
                              count=(len(lines) + 9) // 10))
    return pages
