from pathlib import Path
import sys
import unittest

addons = Path(__file__).resolve().parents[1] / 'addons'
sys.path[:0] = [str(addons/'ya_mo_checklist'),str(addons/'ya_store_ro'/'models')]
from portions import split
from allocation_rules import allocate_capacity_prorata as prorata


class Portions(unittest.TestCase):
    def test_owner_example(self):
        stores = {1:50,2:10,3:10,4:5,5:5,6:20}
        self.assertEqual(split([300],100,{},stores,prorata),[(100,stores,100)])

    def test_late_sale(self):
        self.assertEqual(split([100,100],100,{},{31:30},prorata),[(100,{},0),(0,{31:30},70)])

    def test_protection(self):
        self.assertEqual(split([10],12,{},{1:10},prorata),[(10,{},0)])
        self.assertEqual(split([10],2,{1:4},{2:10},prorata),[(2,{1:4,2:4},0)])
        with self.assertRaises(ValueError):
            split([5],2,{1:4},{},prorata)

    def test_wave_totals(self):
        for so in range(35):
            for qty in range(1,40):
                rows=split([10,15,5],so,{},{1:qty,2:9},prorata)
                self.assertEqual(sum(r[0] for r in rows),min(so,30))
                self.assertEqual(sum(r[2] for r in rows),max(0,30-so-qty-9))
                for prod,(sales,stores,buff) in zip([10,15,5],rows):
                    self.assertEqual(prod,sales+sum(stores.values())+buff)


if __name__ == '__main__':
    unittest.main()
