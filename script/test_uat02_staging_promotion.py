"""Local tests for the staging promotion plan and rejection guards."""
import ast
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import promote_uat02_p1_bd_surplus as promotion


class TestStagingPromotion(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads(promotion.PLAN.read_text())

    def test_source_and_dependency_inventory(self):
        promotion.source_check(self.plan)
        after = promotion.expected_after(self.plan)
        self.assertEqual(len(self.plan['installed']), 122)
        self.assertEqual(len(after), 125)
        self.assertEqual(after[promotion.UPDATE], '19.0.1.23.0')
        for name in promotion.INSTALL:
            self.assertEqual(after[name], '19.0.1.0.0')
        for name in ('loyalty','pos_discount','pos_loyalty','pos_sale_loyalty','sale_loyalty'):
            self.assertEqual(after[name], self.plan['installed'][name])
        self.assertNotIn('ya_mo_checklist', after)
        self.assertNotIn('ya_pod_qr', after)

    def test_embedded_registry_probe_compiles(self):
        tree=ast.parse(Path(promotion.__file__).read_text())
        post=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="post_check")
        code=next(n.value.value for n in post.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="code" for t in n.targets))
        compile(code,"runtime_probe","exec")

    def test_reject_wrong_source_and_wrong_database(self):
        wrong = deepcopy(self.plan)
        wrong['candidate'][promotion.UPDATE]['__manifest__.py'] = 'bad'
        with self.assertRaisesRegex(RuntimeError, 'candidate fingerprint'):
            promotion.source_check(wrong)
        wrong = deepcopy(self.plan)
        wrong['db'] = 'erp-yussyakmal-01'
        with self.assertRaisesRegex(RuntimeError, 'baseline database/version'):
            promotion.source_check(wrong)

    def test_reject_other_host_without_remote_operation(self):
        with patch.object(promotion.os,'geteuid',return_value=0), \
             patch.object(promotion.socket,'gethostname',return_value='odoo19c'), \
             patch.object(promotion,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'host/root'):
                promotion.baseline_check(self.plan)
            run.assert_not_called()

    def test_staging_gate_uses_database_parameter_not_database_name(self):
        path = promotion.ROOT/'addons/ya_store_ro/models/packing_lock.py'
        tree=ast.parse(path.read_text())
        tree.body=[n for n in tree.body if isinstance(n,ast.Assign) or
                   isinstance(n,ast.FunctionDef) and n.name=='design_b_enabled']
        namespace={}
        exec(compile(tree,str(path),'exec'),namespace)
        for db in ('uat-02','uat-03-data','erp-yussyakmal-01'):
            for value,expected in ((None,False),('0',False),('1',True)):
                class Env:
                    cr=SimpleNamespace(dbname=db)
                    def __getitem__(self,key):
                        self.asserted_key=key
                        return SimpleNamespace(sudo=lambda:SimpleNamespace(get_param=lambda _:value))
                self.assertEqual(namespace['design_b_enabled'](Env()),expected)


if __name__=='__main__':
    unittest.main()
