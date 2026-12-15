import ast
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree

root = Path(__file__).resolve().parents[1] / 'addons' / 'ya_mo_checklist'
sys.path.insert(0, str(root))
from grouping import sheets


def row(number=1, **changes):
    data = dict(id=number, ref=f'ASN/MO/{number:05d}', wave='MO1', slot='S1',
                warehouse=1, kitchen='ASN', product=1, sku='10040', name='Sosis',
                qty=250, unit_id=1, unit='Pcs')
    return dict(data, **changes)


class ChecklistTest(unittest.TestCase):
    def test_three_stages(self):
        line = sheets([row(3, wave='MO3', qty=1), row(), row(2, wave='MO2', qty=4)])[0]['lines'][0]
        self.assertEqual(line['qty'], '255')
        self.assertEqual([s[:3] for s in line['refs']], ['MO1', 'MO2', 'MO3'])

    def test_duplicate(self):
        self.assertEqual(sheets([row(), row()]), sheets([row()]))

    def test_conflict(self):
        with self.assertRaises(ValueError):
            sheets([row(), row(wave='MO3')])

    def test_schedule(self):
        self.assertEqual(len(sheets([row(), row(2, slot='S2'),
                                     row(3, warehouse=2, kitchen='PST')])), 3)

    def test_separate_units_and_products(self):
        self.assertEqual(len(sheets([row(), row(2, product=2),
                                    row(3, unit_id=2, unit='Kg')])[0]['lines']), 3)

    def test_decimal(self):
        self.assertEqual(sheets([row(qty=0.1), row(2, qty=0.2)])[0]['lines'][0]['qty'], '0,3')

    def test_pages(self):
        pages = sheets([row(i, product=i) for i in range(21)])
        self.assertEqual([len(p['lines']) for p in pages], [10, 10, 1])
        self.assertEqual(pages[-1]['lines'][0]['number'], 21)

    def test_source(self):
        for path in root.glob('*.py'):
            compile(path.read_bytes(), str(path), 'exec')
        for name in ast.literal_eval((root / '__manifest__.py').read_text())['data']:
            self.assertTrue((root / name).is_file())
        for node in ElementTree.parse(root / 'checklist.xml').iter():
            for key, value in node.attrib.items():
                if key in ('t-if', 't-out', 't-foreach') or key.startswith('t-att-'):
                    ast.parse(value, mode='eval')


if __name__ == '__main__':
    unittest.main()
