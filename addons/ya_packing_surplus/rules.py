"""Quantities in the product base UoM. Neither stock adjustments nor RO edits."""
from collections import Counter, defaultdict
from math import isfinite


def units(q):
    if not isfinite(q) or q < 0 or abs(q-round(q)) > 1e-7:
        raise ValueError('Qty produk jadi harus bilangan bulat dan tidak boleh negatif.')
    return int(round(q))


def balances(received, consumed, sent, pending):
    result = {}
    for pid in set(received) | set(consumed) | set(sent) | set(pending):
        left = units(received.get(pid, 0)) - units(consumed.get(pid, 0)) - units(sent.get(pid, 0))
        due = units(pending.get(pid, 0))
        if left < due:
            raise ValueError('Pengeluaran dan komitmen melebihi hasil bersih jadwal ini. Periksa mutasi produk #%s.' % pid)
        if left > due:
            result[pid] = left - due
    return result


def check_stock(need, physical, reserved, outstanding):
    for pid, qty in need.items():
        total = physical.get(pid, 0)
        if total < outstanding.get(pid, 0):
            raise ValueError('Stok fisik kurang untuk seluruh jadwal. Periksa saldo produk #%s.' % pid)
        if total - reserved.get(pid, 0) < qty:
            raise ValueError('Stok bebas produk #%s tidak cukup. Periksa reservasi.' % pid)


def split(need, stores):
    if not stores or len(stores) != len(set(stores)):
        raise ValueError('Pilih minimal satu toko dan hindari duplikasi.')
    for pid, qty in sorted(need.items()):
        base, rest = divmod(units(qty), len(stores))
        for i, wid in enumerate(stores):
            yield pid, wid, base + (i < rest)


def validate(need, stores, rows):
    if not need or not stores:
        raise ValueError('Tidak ada surplus atau toko tujuan.')
    totals = Counter()
    orders = defaultdict(dict)
    seen = set()
    for pid, wid, raw in rows:
        if pid not in need or wid not in stores or (pid, wid) in seen:
            raise ValueError('Produk atau toko tidak sesuai. Hitung ulang pembagian.')
        seen.add((pid, wid))
        q = units(raw)
        totals[pid] += q
        if q:
            orders[wid][pid] = q
    if seen != {(p, w) for p in need for w in stores}:
        raise ValueError('Daftar toko berubah. Klik Hitung Ulang.')
    for pid, qty in need.items():
        if totals[pid] != qty:
            raise ValueError('Produk #%s harus dibagi tepat %s, saat ini %s.' % (pid, qty, totals[pid]))
    return dict(orders)
