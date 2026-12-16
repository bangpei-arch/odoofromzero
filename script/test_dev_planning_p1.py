"""Run without Odoo. Exercise the actual extension methods with a small ORM double."""
import ast
from datetime import date
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

path = Path(__file__).resolve().parents[1]/'addons/ya_sale_production_capacity/models/planning_p1_guard.py'
tree = ast.parse(path.read_text())
tree.body = [n for n in tree.body if not isinstance(n, ast.ImportFrom)]
day = date(2026, 12, 25)


class Base:
    def __init__(self, env, slot='S1'):
        self.env, self.slot, self.delivery_date, self.state = env, slot, day, 'draft'

    def ensure_one(self):
        return self

    def __iter__(self):
        return iter([self])

    def default_get(self, keys):
        return dict(delivery_date=day, slot=self.slot)

    def create(self, vals):
        self.env.saved.append(vals)
        return True

    write = create

    def action_publish(self):
        return self.write(dict(state='published'))

    def action_validate_preview(self):
        return True

    def action_save_draft(self):
        return self.create({})


def lock(env, d, s):
    env.locks.append((d,s))
    if env.closing:
        env.closed.add((d,s))


ctx = dict(api=NS(model_create_multi=lambda f:f), models=NS(Model=Base,TransientModel=Base),
           fields=NS(Date=NS(to_date=lambda d:date.fromisoformat(str(d)))),
           design_b_enabled=lambda env:env.enabled, lock_ro_slot=lock,
           current_clock=lambda env,d,s:dict(ro_closed=(d,s) in env.closed),
           UserError=ValueError, _=lambda msg:msg)
exec(compile(tree,str(path),'exec'),ctx)


class P1Test(unittest.TestCase):
    def setUp(self):
        e=self.env=NS(saved=[], closed={(day,'S1')}, locks=[], enabled=True, closing=False)
        e.cr=e
        self.plan=ctx['Planning'](e)
        self.wizard=ctx['PlanningImport'](e)

    def test_all_kitchens_and_defaults(self):
        for kitchen in ('ASN','GRG','PST'):
            with self.assertRaisesRegex(ValueError,'25/12/2026, jadwal S1'):
                self.plan.create([dict(kitchen_code=kitchen)])

    def test_publish_existing_and_rpc(self):
        with self.assertRaises(ValueError):
            self.plan.action_publish()
        with self.assertRaises(ValueError):
            self.plan.write({'state':'published'})
        self.assertFalse(self.env.saved)

    def test_move_or_replace(self):
        self.plan.slot='S2'
        with self.assertRaises(ValueError):
            self.plan.write(dict(slot='S1'))
        self.plan.slot='S1'
        with self.assertRaises(ValueError):
            self.plan.write(dict(line_ids=[(5,0,0)]))

    def test_preview_closed(self):
        with self.assertRaises(ValueError):
            self.wizard.action_validate_preview()
        self.assertFalse(self.env.locks)

    def test_close_after_preview(self):
        self.env.closed.clear()
        self.assertTrue(self.wizard.action_validate_preview())
        self.env.closed.add((day,'S1'))
        with self.assertRaises(ValueError):
            self.wizard.action_save_draft()
        self.assertFalse(self.env.saved)

    def test_close_on_lock(self):
        self.env.closed.clear()
        self.env.closing=True
        with self.assertRaises(ValueError):
            self.plan.action_publish()
        self.assertFalse(self.env.saved)

    def test_atomic_bulk_create(self):
        with self.assertRaises(ValueError):
            self.plan.create([dict(slot=s,delivery_date=str(day)) for s in ['S2','S1','S2']])
        self.assertEqual(self.env.locks,[(day,'S1'),(day,'S2')])
        self.assertFalse(self.env.saved)

    def test_other_slots_and_dates(self):
        self.assertTrue(self.plan.create([dict(delivery_date='2026-12-26',slot='S1')]))
        self.plan.slot='S2'
        self.assertTrue(self.plan.action_publish())

    def test_inactive_flow(self):
        self.env.enabled=False
        self.assertTrue(self.plan.action_publish())
        self.assertFalse(self.env.locks)


if __name__=='__main__':
    unittest.main()
