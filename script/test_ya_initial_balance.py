from pathlib import Path
import sys
import unittest
from copy import deepcopy
from datetime import datetime

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'addons'/'ya_initial_balance'))
import reader


class TestOpening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta,cls.rows = reader.parse((reader.TEMPLATE.parent/'example.xlsx').read_bytes())

    def preview(self,rows):
        return reader.check(self.meta,rows,'My Company',lambda k,*args:args[0])

    def test_sample(self):
        errors,_,lines,dr,cr = self.preview(self.rows)
        self.assertFalse(errors)
        self.assertEqual((dr,cr,sum(x[1] for x in lines)),(160000,160000,0))

    def test_invalid(self):
        for i,j,val in [(0,4,123),(1,5,-1),(2,8,None),(3,7,11),(3,10,'99999')]:
            rows = deepcopy(self.rows)
            rows[i][2][j]=val
            self.assertTrue(self.preview(rows)[0])
        self.assertTrue(self.preview(self.rows+[self.rows[-1]])[0])
        self.assertTrue(self.preview([])[0])

    def test_open_items(self):
        d = datetime(2026,12,1)
        rows = [('Neraca',2,[None,'AR','AR','Piutang',90,0]),
                ('Neraca',3,[None,'AP','AP','Utang',0,90]),
                ('Piutang',2,['customer','','inv','Faktur',d,d,'AR',100]),
                ('Piutang',3,['customer','','CN','Nota kredit',d,d,'AR',-10]),
                ('Utang',2,['vendor','','inv','Faktur',d,d,'AP',90])]
        entries = []
        errors,*_ = reader.check(self.meta,rows,'My Company',lambda k,*a:a[0],entries)
        self.assertFalse(errors,errors)
        self.assertEqual([e[1] for e in entries],[100,-10,-90])
        self.assertEqual(entries[-1][-1],('Utang','inv','Faktur',d.date()))
        dup = deepcopy(rows)
        dup[3][2][2]='INV'
        self.assertTrue(any('ganda' in e for e in self.preview(dup)[0]))
        for col,value in [(5,datetime(2025,1,1)),(7,0),(7,-100)]:
            invalid = deepcopy(rows)
            invalid[2][2][col]=value
            self.assertTrue(any('Piutang baris 2' in e for e in self.preview(invalid)[0]))

    def test_advances(self):
        dt = datetime(2026,12,1)
        rows = [('Neraca',2,[None,'DP1','Sales','DPJual',0,90]),
                ('Neraca',3,[None,'DP2','Purchase','DPBeli',90,0]),
                ('DPJual',2,['p','','D1',dt,'SO1','DP1',100,10]),
                ('DPBeli',2,['p','','D2',dt,'PO1','DP2',150,60])]
        entries = []
        errors,*_ = reader.check(self.meta,rows,'My Company',lambda k,*a:a[0],entries)
        self.assertFalse(errors,errors)
        self.assertEqual([e[1] for e in entries],[-90,90])
        self.assertEqual(entries[0][-1],('DPJual','D1',dt.date(),'SO1',100,10))
        for col,value in [(7,101),(7,-1),(2,''),(4,''),(3,datetime(2027,1,2))]:
            invalid = deepcopy(rows)
            invalid[2][2][col]=value
            self.assertTrue(any('DPJual baris 2' in e for e in self.preview(invalid)[0]))
        self.assertTrue(any('ganda' in e for e in self.preview(rows+[rows[2]])[0]))

    def test_assets(self):
        rows = [('Neraca',2,[None,'A','A','Aset bruto',120,0]),
                ('Neraca',3,[None,'D','D','Akum. penyusutan',0,40]),
                ('Neraca',4,[None,'E','E','Lainnya',0,80]),
                ('Aset',2,['O1','Oven','Dapur',datetime(2025,1,1),120,40,None,8,
                           'Garis Lurus','A','D',datetime(2027,1,31),'B'])]
        entries = []
        errors,*_ = reader.check(self.meta,rows,'My Company',lambda k,*a:a[0],entries)
        self.assertFalse(errors,errors)
        self.assertEqual([x[1] for x in entries],[-80,120,-40])
        self.assertEqual(entries[1][-1][5:7],(40,8))
        for col,value in [(5,121),(7,0),(7,1.5),(8,'lain'),(11,None),(11,datetime(2025,1,1)),(12,'')]:
            bad = deepcopy(rows)
            bad[-1][2][col]=value
            self.assertTrue(any('Aset baris' in e for e in self.preview(bad)[0]))
        self.assertTrue(any('ganda' in e for e in self.preview(rows+[rows[-1]])[0]))

    def test_marketplace(self):
        d=datetime(2026,12,1)
        rows=[('Neraca',2,[None,'1120090','Wallet','Marketplace',50,0]),
              ('Neraca',3,[None,'E','E','Lainnya',0,50]),
              ('Marketplace',2,['Shopee','T','ref','Di dompet',d,'1120090',30,'A',None]),
              ('Marketplace',3,['Tokopedia','T','ref','Di dompet',d,'1120090',20,'B',None])]
        entries=[]
        errors,*_=reader.check(self.meta,rows,'My Company',lambda k,*a:a[0],entries)
        self.assertFalse(errors,errors)
        self.assertEqual(entries[1][-1],('Marketplace','shopee','t','REF',d.date(),'A'))
        for col,value in [(0,'Tokopedia'),(3,'Dalam transfer'),(3,'Belum masuk dompet'),
                          (5,'E'),(6,-30),(7,''),(8,'BANK')]:
            bad=deepcopy(rows)
            bad[2][2][col]=value
            self.assertTrue(any('Marketplace baris' in e for e in self.preview(bad)[0]))

    def test_continuations(self):
        rows=[('Dokumen',i,[kind,'Old 1','T','SKU','A','B',1,'Unit',datetime(2026,12,30),
                'S1','Sebagian',None,'Tinjau','PIC']) for i,kind in enumerate(reader.DOC_KINDS,2)]
        errors,_,journal,dr,cr=self.preview(rows)
        self.assertFalse(errors,errors)
        self.assertEqual((journal,dr,cr),([],0,0))
        self.assertTrue(self.preview(rows+[rows[0]])[0])
        for col,value in [(0,'invalid'),(6,0),(6,-1),(7,''),(8,'salah'),(10,'done'),(13,'')]:
            bad=deepcopy(rows)
            bad[0][2][col]=value
            self.assertTrue(self.preview(bad)[0])
        extra=deepcopy(rows[0])
        extra[2][3]='SKU2'
        self.assertFalse(self.preview(rows+[extra])[0])
        extra[2][2]='Beda'
        self.assertTrue(self.preview(rows+[extra])[0])
        self.assertTrue(self.preview(rows+[('Neraca',2,['','A','X','Lainnya',10,0])])[0])
        self.assertEqual(self.preview(self.rows)[2:],self.preview(self.rows+rows)[2:])

    def test_final_comparison(self):
        rows=[('Neraca',2,['','A','','Stok',100,0]),('Neraca',3,['','B','','Utang',0,100])]
        opening={'A':100,'B':-100}
        exact=reader.reconcile_trial(rows,opening,opening)
        self.assertEqual([x[-2:] for x in exact],[(0,0),(0,0)])
        offset=reader.reconcile_trial(rows,opening,{'A':80,'B':-100,'C':20})
        self.assertEqual([x[-1] for x in offset],[-20,0,20])
        self.assertEqual(offset[-1][1],'Di luar Excel')
        doubled=reader.reconcile_trial(rows,{'A':200,'B':-200},opening)
        self.assertEqual([x[-2] for x in doubled],[100,-100])
        self.assertEqual(reader.reconcile_trial(rows,{},{}),[('A','Stok',100,0,0,-100,-100),
            ('B','Utang',-100,0,0,100,100)])

    def test_cash(self):
        rows = [('Neraca',2,[None,'K','Kas','KasBank',90,0]),
                ('Neraca',3,[None,'E','Modal','Lainnya',0,90]),
                ('KasBank',2,['K','T','Kas','CSH1','K1',100,-10,None,'Koreksi'])]
        def check(data):
            return reader.check(self.meta,data,'My Company',lambda k,*a:'cash' if k=='journal' else a[0])[0]
        self.assertFalse(check(rows))
        for pos,value in [(4,''),(8,''),(5,99),(6,None)]:
            invalid = deepcopy(rows)
            invalid[2][2][pos]=value
            self.assertTrue(check(invalid))
        for unit,proof in [('T','K2'),('Lain','K1')]:
            more = rows+[('KasBank',3,['K',unit,'Kas 2','CSH2',proof,0,0,None,''])]
            self.assertTrue(any('ganda' in e for e in check(more)))

    def test_all_groups(self):
        d=datetime(2026,12,1)
        rows = [('Neraca',i,[None,g,g,g,max(0,n),max(0,-n)]) for i,(g,n) in enumerate([
            ('Piutang',60),('Utang',-50),('DPJual',-40),('DPBeli',20),('KasBank',20),
            ('Marketplace',30),('Aset bruto',100),('Akum. penyusutan',-10),('Lainnya',-130)])]
        rows[5][2][1]='1120090'
        for g,x in [('Piutang',70),('Utang',50)]:
            rows.append((g,2,['p','','inv','Faktur',d,d,g,x]))
        rows.append(('Piutang',3,['p','','refund','Nota kredit',d,d,'Piutang',-10]))
        for g,x in [('DPJual',50),('DPBeli',30)]:
            rows.append((g,2,['p','','dp',d,'order',g,x,10]))
        rows += [('KasBank',2,['KasBank','T','B','BNK','KB1',30,-10,None,'Koreksi']),
                 ('Marketplace',2,['Shopee','T','abc','Di dompet',d,'1120090',30,'Laporan',None]),
                 ('Aset',2,['a','A','',d,100,10,None,12,'Linear','Aset bruto','Akum. penyusutan',datetime(2027,1,31),'B'])]
        errors,_,lines,dr,cr = self.preview(rows)
        self.assertFalse(errors,errors)
        self.assertEqual(sum(x[1] for x in lines),0)


if __name__=='__main__':
    unittest.main()
