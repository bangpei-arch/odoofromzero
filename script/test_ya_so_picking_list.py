from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'addons'/'ya_so_picking_list'))
from layout import sheets


def order(ref,qty=2,ratio=2):
    part=dict(id=1,name='Tuna',source='Dapur',unit='Pcs',ratio=ratio,qty=ratio*qty)
    box=dict(id=2,name='Box',source='PCK',unit='Pcs',ratio=1,qty=qty)
    return dict(ref=ref,customer='QA',info='Alamat',items=[
        dict(id=1,name='Tuna',unit='Pcs',qty=3,package=False,changed=False,parts=[dict(part,qty=3,ratio=1)]),
        dict(id=3,name='Paket',unit='Box',qty=qty,package=True,changed=False,parts=[part,box])])


class TestPicking(unittest.TestCase):
    def test_no_double_count(self):
        pages=sheets([order('A'),order('B',3)],'all')
        self.assertEqual(len(pages),4)
        totals={r[1]:r[2:5] for k,r in pages[0]['rows'] if k=='line'}
        self.assertEqual(totals,{'Tuna':[6,10,16],'Box':[0,5,5]})
        self.assertEqual([r[4] for k,r in pages[1]['rows'] if k=='recipient'],[2,3])
        self.assertEqual([r[4] for k,r in pages[2]['rows']],[3,'',4,2])

    def test_recipe_and_warning(self):
        a,b=order('A'),order('B',ratio=1)
        a['items'][1]['changed']=True
        pages=sheets([a,b],'assembly')
        self.assertEqual([p['warning'] for p in pages],[True,False])

    def test_no_kit(self):
        o=order('A')
        o['items'].pop()
        self.assertFalse(sheets([o],'assembly'))
        self.assertEqual(len(sheets([o],'all')),2)

    def test_units(self):
        o=order('A',3,0.25)
        self.assertEqual(sheets([o],'assembly')[0]['rows'][0][1][4],0.75)


if __name__=='__main__':
    unittest.main()
