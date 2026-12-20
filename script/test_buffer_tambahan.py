"""Local planning regression, using the same calculation entry points as reviews."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"addons/ya_sale_production_capacity/models"))
from bt_rules import preview, apply_floor
from pp1_design_b_rules import plan_pp1
from mo2_owner_so_first_rules import plan_so_first_only
from p3_rules import plan


class TunaPastry(unittest.TestCase):
    def setUp(self):
        mo1 = plan_pp1(confirmed_so_qty=0, original_ro_package_qty=0, original_ro_store_qty=30,
                       bom_output=100, published_max=300, bd_qty=70)["forecast_mo1_qty"]
        self.assertEqual(mo1,100)
        self.row = plan_so_first_only(confirmed_so_qty=100, existing_mo1_output=mo1,
            existing_mo2_output=0, published_max=300,kitchen_bom_output=100,original_ro_store_qty=30)

    def test_p2(self):
        bt = preview(self.row,100)
        self.assertEqual(bt["before"],[100,200,100,0,0,0])
        self.assertEqual(bt["after"],[200,100,100,0,30,70])
        apply_floor(self.row,bt["after"][0])
        self.assertEqual(self.row["mo2_increment_due_to_so_only"],100)
        self.assertEqual(self.row["forecast_ro_store_covered"],30)
        self.assertEqual(preview(self.row,30)["after"][0],300)
        with self.assertRaises(ValueError):
            preview(self.row,101)

    def test_p3_only(self):
        bt = preview(self.row,30)
        p3 = plan(100,100,0,100,300,0,30,committed=bt["extra"])
        self.assertEqual((p3["mo3_qty"],p3["forecast_ro_store_covered"],
                          p3["theoretical_extra_not_automatically_allocated"]),(100,30,70))

    def test_without_bt(self):
        original = self.row.copy()
        apply_floor(self.row,0)
        self.assertEqual(self.row,original)
        self.assertEqual(self.row["forecast_ro_store_covered"],0)


if __name__ == "__main__":
    unittest.main()
