"""Test the actual two guard hooks with stand-ins for the ORM, no stock writes."""
import ast
from pathlib import Path
from types import SimpleNamespace
class Obj(SimpleNamespace):
    def __getitem__(self,key): return getattr(self,key)
import unittest

path=Path(__file__).resolve().parents[1]/"addons/ya_sale_production_capacity/models/final_packing_distribution.py"
tree=ast.parse(path.read_text())
methods={f.name:f for f in ast.walk(tree) if isinstance(f,ast.FunctionDef)}
scope=dict(UserError=ValueError,_=lambda x:x,design_b_enabled=lambda env:True,
           lock_ro_slot=lambda *args:None)
exec(compile(ast.Module(body=[methods['_qty'],methods['_ya_check_approved_customer']],type_ignores=[]),str(path),'exec'),scope)
check=scope['_ya_check_approved_customer']

class Moves(list):
    def mapped(self,key):
        if key=='sale_line_id.order_id':
            return self.order
        return Obj(ids=[m.sale_line_id.id for m in self])

class Order(Obj):
    def __len__(self):return 1

class Pickings(list):
    pass

class Env(dict):
    cr=None
    def invalidate_all(self):pass

class Tests(unittest.TestCase):
    def setUp(self):
        partner=Obj(id=7,with_company=lambda c:Obj(property_stock_customer=8))
        order=Order(id=12,partner_shipping_id=partner,company_id=1)
        self.moves=Moves()
        self.moves.order=order
        rows=[]
        for i in (1,2):
            rows.append(dict(line_id=i,kind="SO",source_id=12,product_id=i,recipient_id=7,qty_allocated=30))
            line=Obj(picked=False,location_id=3,location_dest_id=8,lot_id=False,owner_id=False,package_id=False)
            self.moves.append(Obj(picked=False,state="assigned",sale_line_id=Obj(id=i),move_line_ids=[line],
                product_id=Obj(id=i,uom_id=1,display_name="SKU %s"%i),location_id=3,location_dest_id=8,
                product_uom=Obj(_compute_quantity=lambda q,u,round:q),
                product_uom_qty=30,quantity=30,_get_picked_quantity=lambda:30))
        evidence=dict(validated=dict(rows=rows),demand=dict(supply=dict(pck_id=2)))
        dist=Order(release_id=Obj(batch_id=Obj(delivery_date=1,slot="S1"),company_id=1,
                                  review_id=Obj(evidence=evidence)))
        self.p=Obj(name="DO",company_id=1,state="assigned",location_id=3,location_dest_id=8,partner_id=partner,
                   move_ids=self.moves,_ya_approved_distribution=lambda field:dist)
        self.p.sudo=lambda:self.p
        self.docs=Pickings([self.p])
        self.docs.env=Env({"stock.warehouse":Obj(sudo=lambda:Obj(browse=lambda key:Obj(lot_stock_id=3)))})
    def test_hooks(self):
        self.assertIn('require_picked=False',ast.unparse(methods['button_validate']))
        self.assertIn('self._ya_check_approved_customer()',ast.unparse(methods['_action_done']))
    def test_native_timing(self):
        check(self.docs,require_picked=False)
        self.assertFalse(any(m.picked for m in self.moves))
        with self.assertRaises(ValueError):check(self.docs)
        for m in self.moves:
            m.picked=True
            m.move_line_ids[0].picked=True
        check(self.docs)
    def test_partial(self):
        self.moves[0].picked=True
        with self.assertRaises(ValueError):check(self.docs,require_picked=False)
    def test_partial_detail(self):
        for m in self.moves:m.picked=True
        m._get_picked_quantity=lambda:29
        with self.assertRaises(ValueError):check(self.docs)
    def test_qty(self):
        for qty in (0,29,31):
            self.moves[0].quantity=qty
            with self.assertRaises(ValueError):check(self.docs,require_picked=False)
    def test_wrong_route(self):
        self.moves[0].move_line_ids[0].location_id=77
        with self.assertRaises(ValueError):check(self.docs,require_picked=False)
    def test_pending_stock(self):
        self.moves[0].state="confirmed"
        with self.assertRaises(ValueError):check(self.docs,require_picked=False)
    def test_other_delivery(self):
        self.p._ya_approved_distribution=lambda field:False
        check(self.docs)

if __name__=="__main__":unittest.main()
