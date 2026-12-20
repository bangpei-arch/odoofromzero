"""Planning quantities for a confirmed minimum output on a PP2 row."""
def preview(row, requested):
    batch = row["bom_output"]
    if type(requested) is not int or requested <= 0 or batch <= 0:
        raise ValueError("Qty BT dan hasil resep harus positif.")
    extra = ((requested + batch - 1) // batch) * batch
    before = row["forecast_total_output"]
    after = before + extra
    if after > row["published_max"]:
        raise ValueError("Tambahan satuan resep melebihi sisa Max.")
    def allocation(total):
        so = row["confirmed_so_qty"]
        package = min(row["original_ro_package_qty"], total - so)
        store = min(row["original_ro_store_qty"], total - so - package)
        return [total, row["published_max"]-total, so, package, store, total-so-package-store]
    return dict(requested=requested, extra=extra, before=allocation(before), after=allocation(after))


def apply_floor(row, floor):
    if not floor:
        return
    total = max(row["forecast_total_output"], floor)
    if total > row["published_max"] or total % row["bom_output"]:
        raise ValueError("Komitmen BT berbeda dari kapasitas atau resep.")
    free = total - row["confirmed_so_qty"]
    package = min(free, row["original_ro_package_qty"])
    store = min(free-package, row["original_ro_store_qty"])
    row.update(bt_floor=floor, so_only_increment=row["mo2_increment_due_to_so_only"],
               mo2_increment_due_to_so_only=total-row["preexisting_mo1_qty"],
               forecast_total_output=total, forecast_ro_package_covered=package,
               forecast_ro_store_covered=store, forecast_ro_package_shortage=row["original_ro_package_qty"]-package,
               forecast_ro_store_shortage=row["original_ro_store_qty"]-store,
               theoretical_extra_not_automatically_allocated=free-package-store)
