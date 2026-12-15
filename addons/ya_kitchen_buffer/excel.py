"""Portable XLSX contract. Only Qty BD is input, never Excel-derived master data."""
from io import BytesIO
from zipfile import ZipFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill

HEADER = ("SKU", "Nama Produk", "UoM", "Max", "Qty BD")


def template(identity, catalog):
    book = Workbook()
    sheet = book.active
    sheet.title = "Buffer Dapur"
    sheet.append([identity])
    sheet.append(HEADER)
    for sku, details in catalog.items():
        sheet.append([sku, *details, 0])
        for cell in sheet[sheet.max_row][:3]:
            cell.data_type = "s"
        sheet.cell(sheet.max_row, 5).fill = PatternFill("solid", fgColor="FFF2CC")
    for cell in sheet[2]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="235169")
    for key, width in zip("ABCDE", (18, 54, 16, 16, 16)):
        sheet.column_dimensions[key].width = width
    sheet.freeze_panes = "B3"
    sheet.auto_filter.ref = "A2:E%d" % sheet.max_row
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def parse(data, identity, catalog):
    invalid = "Gunakan file XLSX dari dokumen BD ini."
    if len(data) > 10_000_000:
        raise ValueError("File Excel melebihi 10 MB.")
    try:
        with ZipFile(BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 50_000_000:
                raise ValueError(invalid)
        book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    except Exception as exc:
        raise ValueError(invalid) from exc
    try:
        sheet = book.active
        if len(book.sheetnames) != 1 or sheet.max_column != 5 or sheet.max_row > 10000:
            raise ValueError(invalid)
        rows = sheet.iter_rows(values_only=True)
        if next(rows, (None,))[0] != identity or next(rows, ()) != HEADER:
            raise ValueError(invalid)
        seen, result = set(), {}
        for number, row in enumerate(rows, 3):
            if all(v is None for v in row):
                continue
            sku, name, unit, maximum, qty = row
            sku = str(sku)
            if sku in seen or catalog.get(sku) != (name, unit, maximum):
                raise ValueError("Baris %s: SKU ganda atau data Planning berubah." % number)
            seen.add(sku)
            if qty is None:
                continue
            if type(qty) not in (int, float) or not 0 <= qty <= 2147483647 or int(qty) != qty:
                raise ValueError("Baris %s: Qty BD wajib bilangan bulat nonnegatif." % number)
            if qty:
                result[sku] = int(qty)
        if seen != set(catalog):
            raise ValueError("Daftar SKU berubah. Unduh template baru dan isi hanya Qty BD.")
        if not result:
            raise ValueError("Isi minimal satu Qty BD positif.")
        return result
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(invalid) from exc
    finally:
        book.close()
