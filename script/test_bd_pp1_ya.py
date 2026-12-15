"""No Odoo or DB needed. Run with the Odoo Python environment."""
from io import BytesIO
from itertools import product
from pathlib import Path
from runpy import run_path
from openpyxl import load_workbook

addons = Path(__file__).resolve().parents[1] / "addons"
rules = run_path(str(addons / "ya_sale_production_capacity/models/pp1_design_b_rules.py"))
xlsx = run_path(str(addons / "ya_kitchen_buffer/excel.py"))
plan = rules["plan_pp1"]
preview = rules["preview_before_pp1_release"]


def rejected(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError("Expected rejection")


def scenario(so, package, ordinary, bd, maximum=1500):
    return dict(confirmed_so_qty=so, original_ro_package_qty=package,
                original_ro_store_qty=ordinary, bd_qty=bd, published_max=maximum, bom_output=250)


def run():
    first = plan(**scenario(270, 100, 500, 100))
    assert (first["forecast_mo1_qty"], first["bd_included"], first["rounding_surplus"],
            first["forecast_unallocated_surplus"]) == (1000, 100, 30, 130)
    clipped = plan(**scenario(250, 0, 700, 200, 1000))
    assert (clipped["bd_requested"], clipped["bd_included"], clipped["forecast_mo1_qty"]) == (200, 50, 1000)
    assert plan(**scenario(500, 0, 500, 200, 1000))["bd_included"] == 0
    assert plan(**scenario(0, 0, 0, 1))["forecast_mo1_qty"] == 250
    rejected(plan, **scenario(1501, 0, 0, 1))
    for qty in (-1, 1.5, True, "5"):
        rejected(plan, **scenario(0, 0, 0, qty))
    count = 0
    for so, pkg, ro, bd in product(range(0, 1501, 50), (0, 100, 700), (0, 500, 999, 1500), (0, 1, 100, 1700)):
        kw = scenario(so, pkg, ro, bd)
        result = plan(**kw)
        expected = min(1500, ((so + pkg + ro + bd + 249) // 250) * 250)
        assert result["forecast_mo1_qty"] == expected
        assert result["forecast_ro_package_covered"] == min(pkg, 1500 - so)
        assert result["forecast_ro_store_covered"] == min(ro, max(0, 1500 - so - pkg))
        assert result.get("bd_included", 0) == min(bd, max(0, 1500 - so - pkg - ro))
        assert result["forecast_unallocated_surplus"] == max(0, expected - so - ro - pkg)
        if so < 1500:
            impact = preview(**kw, draft_so_qty=50, ro_closed=False)
            assert impact["before"] == result
            assert impact["after"] == plan(**scenario(so + 50, pkg, ro, bd))
        count += 1
    print("BD_PP1_QTY_PASS", count)
    identity = "BD / 2026-Dec-18 / S1 / ASN / 2"
    catalog = {"001": ("Sosis Lampung", "Pcs", 1500), "002": ("Tuna", "Pcs", 400)}
    sample = xlsx["template"](identity, catalog)
    read = xlsx["parse"]
    rejected(read, sample, identity, catalog)

    def fill(**cells):
        book = load_workbook(BytesIO(sample))
        for key, value in cells.items():
            book.active[key] = value
        data = BytesIO()
        book.save(data)
        return data.getvalue()

    data = fill(E3=100, E4=None)
    assert read(data, identity, catalog) == {"001": 100}
    assert read(fill(E3=2000, E4=40), identity, catalog) == {"001": 2000, "002": 40}
    rejected(read, data, identity + "2", catalog)
    for value in (-1, 1.5, True, "100", "=2+2", 2**31):
        rejected(read, fill(E3=value), identity, catalog)
    for change in (dict(A4="001"), dict(A4="404"), dict(D3=2000), dict(C3="kg")):
        rejected(read, fill(E3=1, **change), identity, catalog)
    rejected(read, b"not xlsx", identity, catalog)
    print("BD_XLSX_PASS")


if __name__ == "__main__":
    run()
