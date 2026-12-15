"""Planning only. Quantities are whole units, never physical inventory."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

WIB = ZoneInfo("Asia/Jakarta")


def window_open(day, now, special=None):
    end = datetime.combine(day - timedelta(days=1), time(20), tzinfo=WIB)
    return now < end and (special is None or now < special)


def plan(so, mo1, mo2, output, maximum, package, stores, committed=0):
    if any(type(n) is not int or n < 0 for n in
           (so, mo1, mo2, output, maximum, package, stores, committed)):
        raise ValueError("Jumlah P3 harus bilangan bulat nonnegatif.")
    if not output or any(q % output for q in (mo1, mo2, maximum, committed)):
        raise ValueError("Periksa kelipatan resep pada P3.")
    native = mo1 + mo2
    total = max(native + committed, ((so + output - 1) // output) * output)
    if total > maximum:
        raise ValueError("Total produksi melebihi kapasitas. Kurangi pesanan atau ganti jadwal.")
    free = total - so
    return dict(forecast_ro_package_covered=min(free,package),
                forecast_ro_store_covered=min(stores,max(0,free-package)), mo3_qty=total-native, forecast_total_output=total,
                forecast_ro_package_shortage=max(0, package-free),
                forecast_ro_store_shortage=min(stores, max(0, package+stores-free)),
                theoretical_extra_not_automatically_allocated=max(0, free-package-stores))


def increment(so, new, mo1, mo2, output, maximum, package, stores, committed, keep):
    args = mo1, mo2, output, maximum, package, stores
    before = plan(so, *args, committed)
    protected = min(package+stores, before["forecast_total_output"]-so) if keep else 0
    target = plan(so+new+protected, *args, committed)
    return target["mo3_qty"] - committed


def reserve(row, current_so, loss=0):
    if not row:
        return 0
    used = current_so - row["confirmed_so_qty"]
    if used < 0 or loss < 0:
        raise ValueError("Jumlah SO atau hasil produksi perlu diperiksa.")
    return max(0, row["theoretical_extra_not_automatically_allocated"] - used - loss)
