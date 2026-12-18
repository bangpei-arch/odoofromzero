import ast
from collections import Counter,defaultdict
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import unittest
from xml.etree import ElementTree

root=Path(__file__).resolve().parents[1]/'addons/ya_packing_surplus'
sys.path.insert(0,str(root))
from rules import split,validate,balances,check_stock,units

# Use the real aggregation routine with in-memory picking and quant records.
tree=ast.parse((root/'packing.py').read_text())
tree.body=[f for f in tree.body if isinstance(f,ast.FunctionDef) and f.name in ('stock_by_batch','batch_of','historical_dispatch_totals')]
exec(compile(tree,'packing.py','exec'))
def qty(m,field='quantity'):
    return getattr(m,field)


class Records(list):
    def sudo(self):return self
    @property
    def ids(self):return [r.id for r in self]
    def search(self,domain):return self
    def __or__(self,other):return self+other
    def __getattr__(self,name):
        if len(self)==1:return getattr(self[0],name)
        raise AttributeError(name)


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
        transfer=NS(id=4,ya_sp_batch_id=a,state='assigned',move_ids=[move(10,False)])
        extra=[]
        picks=NS(sudo=lambda:NS(search=lambda dom:[] if ('ya_store_stage','=','dispatch') in dom else extra if 'ya_sp_batch_id' in str(dom) else incoming))
        do=NS(id=3,state='done',move_ids=[move(5)])
        release=NS(id=1,batch_id=a,assembly_ids=[])
        dist=NS(release_id=release,customer_ids=Records([do]),dispatch_ids=Records())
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

    def legacy_fixture(self):
        # Quantities and batch identities from the UAT-03 read-only Tuna audit.
        rootloc = NS(id=10)
        company = NS(id=1)
        transit = Records([NS(id=20)])
        out_type = NS(id=30)
        store = NS(company_id=company, code='T_RAI')
        product = NS(id=2361)
        batches = {bid: NS(id=bid) for bid in (3,60,61,72,73,74,81,83,85)}

        def move(amount, state='done', src=rootloc, dest=transit):
            return NS(product_id=product, company_id=company, state=state,
                      scrap_id=False, location_id=src, location_dest_id=dest,
                      quantity=amount, product_uom_qty=amount)

        def picking(ident,bid,amount,state='done',stage='dispatch'):
            return NS(id=ident, company_id=company, state=state,
                      ya_store_stage=stage, ya_store_batch_id=batches[bid],
                      ya_store_warehouse_id=store, ya_source_dispatch_id=False,
                      ya_sp_batch_id=False, ya_sp_source_id=False,
                      location_id=rootloc, location_dest_id=transit,
                      picking_type_id=out_type, move_ids=[move(amount,state)])

        received = {3:40,60:40,61:40,72:40,73:40,74:85,81:40,83:119,85:40}
        incoming = [NS(ya_fg_batch_id=batches[bid],move_ids=[move(q,dest=rootloc)])
                    for bid,q in received.items()]
        completed = {61:38,72:16,73:40,83:119,85:2}
        pending = {60:1,61:2,72:24}
        releases,distributions = Records(),Records()
        legacy = [picking(20,3,10)]
        for bid in (60,61,72,73,81,83,85):
            release = NS(id=bid,batch_id=batches[bid],assembly_ids=[])
            releases.append(release)
            dispatches = Records()
            if bid in completed:
                dispatches.append(picking(100+bid,bid,completed[bid]))
            if bid in pending:
                dispatches.append(picking(200+bid,bid,pending[bid],'assigned'))
            distributions.append(NS(release_id=release,dispatch_ids=dispatches,customer_ids=Records()))

        class PickingRecords:
            def sudo(self):return self
            def search(self,domain):
                if ('ya_store_stage','=','dispatch') in domain:
                    def matches(p):
                        for field,op,value in domain:
                            actual=getattr(p,field)
                            actual=getattr(actual,'id',actual)
                            if ((op=='=' and actual!=value) or (op=='in' and actual not in value)
                                    or (op=='not in' and actual in value)):
                                return False
                        return True
                    return Records(p for p in legacy if matches(p))
                if ('ya_sp_batch_id','!=',False) in domain:return Records()
                return Records(incoming)

        class Env(dict):pass
        quant=NS(product_id=product,quantity=259,reserved_quantity=27)
        env=Env({'stock.picking':PickingRecords(),'ya.final.packing.release':releases,
                 'ya.final.packing.distribution':distributions,'stock.quant':Records([quant]),
                 'stock.warehouse':Records([NS(out_type_id=out_type)]),'stock.location':transit})
        env.company=company
        return NS(env=env,root=rootloc,legacy=legacy,picking=picking,quant=quant,
                  distributions=distributions,targets=[60,81,85])

    def test_historical_dispatch_reconciles_cross_slot_stock(self):
        f=self.legacy_fixture()
        def result():return stock_by_batch(f.env,f.root,f.targets)
        historic=f.legacy.pop()
        self.assertTrue(all(issue for _,_,issue in result().values()))
        f.legacy.append(historic)
        actual=result()
        self.assertEqual({bid:need for bid,(need,_,_) in actual.items()},
                         {60:{2361:39},81:{2361:40},85:{2361:38}})
        self.assertTrue(all(issue is None for _,_,issue in actual.values()))
        self.assertTrue(stock_by_batch(f.env,f.root,[3])[3][2])
        f.quant.quantity=258
        self.assertTrue(all(issue for _,_,issue in result().values()))
        f.quant.quantity=259
        f.quant.reserved_quantity=230
        self.assertTrue(all(issue for _,_,issue in result().values()))

    def test_historical_dispatch_ignores_open_receipt_and_current_distribution(self):
        f=self.legacy_fixture()
        # These documents must not reduce the protected total a second time.
        f.legacy += [f.picking(21,3,10,'assigned'),f.picking(22,3,10,stage='receipt'),
                     f.picking(23,3,10,'cancel'),f.picking(24,61,10)]
        current=f.distributions[1].dispatch_ids[0]
        f.legacy.append(current)
        f.quant.quantity=258
        self.assertTrue(all(issue for _,_,issue in stock_by_batch(f.env,f.root,f.targets).values()))
        f.quant.quantity=259
        self.assertTrue(all(issue is None for _,_,issue in stock_by_batch(f.env,f.root,f.targets).values()))

    def test_historical_dispatch_excludes_already_recorded_picking_ids(self):
        f=self.legacy_fixture()
        self.assertEqual(historical_dispatch_totals(f.env,f.root,{3},{20}),{})
        self.assertEqual(historical_dispatch_totals(f.env,f.root,{3},set()),{3:{2361:10}})

    def test_historical_dispatch_invalid_evidence_does_not_release_protection(self):
        for invalid in ('route','move_route','company','store_company','operation','over_receipt','partial','surplus','fractional','source_receipt'):
            with self.subTest(invalid=invalid):
                f=self.legacy_fixture()
                pick=f.legacy[0]
                if invalid=='route':pick.location_dest_id=f.root
                if invalid=='move_route':pick.move_ids[0].location_dest_id=f.root
                if invalid=='company':pick.company_id=NS(id=2)
                if invalid=='store_company':pick.ya_store_warehouse_id=NS(company_id=NS(id=2),code='T_RAI')
                if invalid=='operation':pick.picking_type_id=NS(id=99)
                if invalid=='over_receipt':f.legacy.append(f.picking(25,3,31))
                if invalid=='partial':pick.move_ids[0].state='assigned'
                if invalid=='surplus':pick.ya_sp_batch_id=NS(id=3)
                if invalid=='fractional':pick.move_ids[0].quantity=10.5
                if invalid=='source_receipt':pick.ya_source_dispatch_id=NS(id=12)
                actual=stock_by_batch(f.env,f.root,f.targets)
                self.assertTrue(all(issue for _,_,issue in actual.values()))

    def test_structure(self):
        for f in root.glob('*.py'):compile(f.read_bytes(),str(f),'exec')
        arch=ElementTree.parse(root/'views.xml')
        methods={node.name for node in ast.walk(ast.parse((root/'packing.py').read_text())) if isinstance(node,ast.FunctionDef)}
        for b in arch.findall(".//button[@type='object']"): self.assertIn(b.attrib['name'],methods)


if __name__=='__main__':unittest.main()
