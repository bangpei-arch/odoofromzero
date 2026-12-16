import ast
from collections import Counter,defaultdict
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import unittest
from xml.etree import ElementTree

root=Path(__file__).resolve().parents[1]/'addons/ya_packing_surplus'
sys.path.insert(0,str(root))
from rules import split,validate,balances,check_stock

# Use the real aggregation routine with in-memory picking and quant records.
tree=ast.parse((root/'packing.py').read_text())
tree.body=[f for f in tree.body if isinstance(f,ast.FunctionDef) and f.name in ('stock_by_batch','batch_of')]
exec(compile(tree,'packing.py','exec'))
def qty(m,field='quantity'):
    return getattr(m,field)


class Records(list):
    def sudo(self):return self
    @property
    def ids(self):return [r.id for r in self]
    def search(self,domain):return self


class TestSurplus(unittest.TestCase):
    def test_no_ro(self):
        self.assertEqual(balances({1:15},{},{},{1:5}),{1:10})

    def test_odd(self):
        self.assertEqual(list(split({1:7},[7,8])),[(1,7,4),(1,8,3)])

    def test_add_store_override(self):
        self.assertEqual(validate({1:8},[7,8,9],[(1,7,2),(1,8,1),(1,9,5)]),
                         {7:{1:2},8:{1:1},9:{1:5}})

    def test_no_zero_transfer(self):
        self.assertEqual(validate({1:1},[7,8],split({1:1},[7,8])),{7:{1:1}})

    def test_mismatch(self):
        for n in (-1,1.1,0,4,5,float('nan')):
            with self.assertRaises(ValueError):
                validate({1:3},[7],[(1,7,n)])

    def test_foreign_or_duplicate(self):
        for rows in [[(1,8,3)],[(2,7,3)],[(1,7,1),(1,7,2)],[]]:
            with self.assertRaises(ValueError):validate({1:3},[7],rows)

    def test_no_duplicate(self):
        self.assertEqual(balances({1:15},{},{1:5},{1:10}),{})
        self.assertEqual(balances({1:15},{},{1:15},{}),{})

    def test_package_and_partial_dispatch(self):
        self.assertEqual(balances({1:12,2:2},{1:6},{1:4,2:2},{}),{1:2})

    def test_insufficient(self):
        with self.assertRaises(ValueError): balances({1:6},{1:3},{},{1:5})
        with self.assertRaises(ValueError): check_stock({1:4},{1:10},{1:7},{1:9})
        with self.assertRaises(ValueError): check_stock({1:4},{1:10},{},{1:11})

    def test_quantities_many_sizes(self):
        for size in range(1,11):
            stores=list(range(1,size+1))
            for quantity in range(1,80):
                rows=list(split({8:quantity},stores))
                parts=[q for p,w,q in rows]
                self.assertLessEqual(max(parts)-min(parts),1)
                self.assertEqual(sum(parts),quantity)
                validate({8:quantity},stores,rows)

    def test_two_slots_scrap_and_dispatch(self):
        rootloc=NS(id=10)
        def move(q,done=True):
            return NS(state='done' if done else 'assigned',location_id=rootloc,location_dest_id=rootloc,
                      scrap_id=False,product_id=NS(id=1),quantity=q,product_uom_qty=q)
        a,b=NS(id=1),NS(id=2)
        loss=move(2)
        loss.scrap_id=True
        incoming=[NS(ya_fg_batch_id=a,move_ids=[move(17),loss]),
                  NS(ya_fg_batch_id=b,move_ids=[move(12)])]
        transfer=NS(ya_sp_batch_id=a,state='assigned',move_ids=[move(10,False)])
        extra=[]
        picks=NS(sudo=lambda:NS(search=lambda dom:extra if 'ya_sp_batch_id' in str(dom) else incoming))
        do=NS(state='done',move_ids=[move(5)])
        release=NS(id=1,batch_id=a,assembly_ids=[])
        dist=NS(release_id=release,customer_ids=Records([do]),dispatch_ids=Records())
        Records.__or__=lambda self,other:self+other
        quant=NS(product_id=NS(id=1),quantity=22,reserved_quantity=0)
        class Env(dict):
            company=NS(id=1)
        env=Env({'stock.picking':picks,'ya.final.packing.release':Records([release]),
                 'ya.final.packing.distribution':Records([dist]),'stock.quant':Records([quant])})
        def result():return stock_by_batch(env,rootloc,[1])[1]
        self.assertEqual(result(),({1:10},False,None))
        quant.quantity=21
        self.assertTrue(result()[2])
        quant.quantity=22
        extra.append(transfer)
        quant.reserved_quantity=10
        self.assertEqual(result(),({},True,None))
        transfer.state='done'
        transfer.move_ids=[move(10)]
        quant.quantity=12
        quant.reserved_quantity=0
        self.assertEqual(result(),({},False,None))
        transfer.state='cancel'
        quant.quantity=22
        self.assertEqual(result(),({1:10},False,None))

    def test_structure(self):
        for f in root.glob('*.py'):compile(f.read_bytes(),str(f),'exec')
        arch=ElementTree.parse(root/'views.xml')
        methods={node.name for node in ast.walk(ast.parse((root/'packing.py').read_text())) if isinstance(node,ast.FunctionDef)}
        for b in arch.findall(".//button[@type='object']"): self.assertIn(b.attrib['name'],methods)


if __name__=='__main__':unittest.main()
