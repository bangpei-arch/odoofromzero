"""Standalone DEV source checks. No RPC or database connection."""
from datetime import date, datetime
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree

root = Path(__file__).resolve().parents[1] / "addons/ya_sale_production_capacity"
sys.path.insert(0, str(root/"models"))
from p3_rules import plan, increment, reserve, window_open, WIB
from mr_stage_rules import stage_quantity, DEFAULT_MODE
from mo2_finished_goods_rules import plan_mo2_finished_goods_handoff

class Production(unittest.TestCase):
    def test_no_double_rounding(self):
        self.assertEqual(increment(25, 5, 15, 15, 15, 60, 0, 0, 0, False), 0)
        self.assertEqual(increment(30, 1, 15, 15, 15, 60, 0, 0, 0, False), 15)
        self.assertEqual(increment(31, 14, 15, 15, 15, 60, 0, 0, 15, False), 0)
        self.assertEqual(increment(45, 1, 15, 15, 15, 60, 0, 0, 15, False), 15)

    def test_no_existing_production(self):
        self.assertEqual(increment(0,1,0,0,40,80,0,0,0,False),40)

    def test_so_only_and_keep_ro(self):
        args = (400,120,1000,0,250,1500,0,500,0)
        self.assertEqual(increment(*args, False),0)
        self.assertEqual(increment(*args, True),250)
        self.assertEqual(plan(520,1000,0,250,1500,0,500)["forecast_ro_store_shortage"],20)

    def test_max(self):
        for bad in (251,1.5,True,-1):
            with self.assertRaises(ValueError):
                plan(bad,250,0,250,250,0,0)

    def test_after_p3(self):
        row = dict(plan(840,1000,250,250,1750,100,500,250), confirmed_so_qty=840)
        self.assertEqual(reserve(row,840),60)
        self.assertEqual(reserve(row,880),20)
        self.assertEqual(reserve(row,880,5),15)
        self.assertEqual(reserve(row,900),0)
        self.assertEqual(reserve(None,0),0)
        self.assertEqual(row["mo3_qty"],250)
        self.assertEqual(reserve(dict(plan(520,1000,0,250,1500,0,500),confirmed_so_qty=520),520),0)

    def test_cutoff(self):
        day=date(2026,12,25)
        before=datetime(2026,12,24,19,59,59,tzinfo=WIB)
        self.assertTrue(window_open(day,before))
        self.assertFalse(window_open(day,before,before))
        self.assertFalse(window_open(day,datetime(2026,12,24,20,tzinfo=WIB)))

    def test_material(self):
        self.assertEqual(DEFAULT_MODE,dict(mr1="full",mr2="shortage",mr3="shortage"))
        for mode, stock, result in [("full",100,50), ("shortage",100,0), ("shortage",30,20)]:
            self.assertEqual(stage_quantity(mode,50,stock,0,0,0,0,0)["transfer"],result)

    def test_transfer(self):
        self.assertEqual(plan_mo2_finished_goods_handoff(15,[14],14,0)["transfer_qty"],14)
        with self.assertRaises(ValueError):
            plan_mo2_finished_goods_handoff(15,[15],15,1)

    def test_conservation(self):
        for mo1 in (0,10,20):
            for mo2 in (0,10,20):
                for so in range(51):
                    for package in (0,3,10):
                        for shop in (0,5,20):
                            r=plan(so,mo1,mo2,10,50,package,shop)
                            self.assertEqual(mo1+mo2+r["mo3_qty"],max(mo1+mo2,((so+9)//10)*10))
                            self.assertEqual(r["forecast_total_output"],so+r["forecast_ro_package_covered"]+
                                r["forecast_ro_store_covered"]+r["theoretical_extra_not_automatically_allocated"])

    def test_navigation(self):
        for xml in (root/"views").glob("*.xml"):
            ElementTree.parse(xml)
        tree=ElementTree.parse(root/"views/consolidation_timer_queue_views.xml")
        for n in (1,2,3):
            node=tree.find(f".//menuitem[@name='Antrian P{n} to MO{n}']")
            code=tree.find(f"""record[@id="{node.get('action')}"]/field[@name="code"]""")
            self.assertIn(f"action_refresh_queue('pp{n}')",code.text)

if __name__=="__main__":
    unittest.main()
