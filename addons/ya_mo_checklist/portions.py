"""Read-only projection. Never reserve stock or change the final packing proposal."""
from collections import defaultdict


def split(outputs, so, package, ordinary, prorata):
    if any(type(q) is not int or q < 0 for q in [*outputs, so, *package.values(), *ordinary.values()]):
        raise ValueError('Periksa jumlah produksi, SO dan RO dalam satuan utuh.')
    available = sum(outputs)
    protected = min(so, available)
    left = available - protected
    if 0 < left < sum(package.values()):
        raise ValueError('Komponen RO Paket kurang. Periksa pembagian paket di Packing.')
    # Determine the store totals once before slicing the checklist by wave.
    # Never distribute the rounding surplus at the kitchen.
    buckets = []
    for requests in (package, ordinary):
        _, result, _ = prorata(dict(requests), 1, min(sum(requests.values()), left))
        shares = {k: v['allocated'] for k, v in result.items()}
        buckets.append(shares)
        left -= sum(shares.values())
    rows = []
    for qty in outputs:
        take = min(protected, qty)
        protected -= take
        rest = qty - take
        stores = defaultdict(int)
        for shares in buckets:
            if not rest or not sum(shares.values()):
                continue
            _, result, _ = prorata(shares, 1, min(rest, sum(shares.values())))
            for key, item in result.items():
                n = item['allocated']
                stores[key] += n
                shares[key] -= n
                rest -= n
        rows.append((take, dict(stores), rest))
    return rows


def whole(value):
    if value <= 0 or abs(value-round(value)) > 1e-7:
        raise ValueError('Periksa satuan dasar atau output resep.')
    return int(round(value))
