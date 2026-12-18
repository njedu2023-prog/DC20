import unittest
from unittest.mock import patch
import ceiling
import freeze
from test_freeze import case,clock,T,D


class CeilingTest(unittest.TestCase):
    def setUp(self):
        self.b=case()
        self.row=self.b['rows'][0]
        self.row.update(d_vol=1800000,t_vol=3110000,t_amount=3400000,d_amount=1920000,t_auction_vol=4412000)
        self.now=clock(T,'2203')

    def test_dates_and_missing_inputs(self):
        with patch.object(ceiling,'load',return_value=dict(ceiling.load(),cutoff=int(D))):
            with self.assertRaisesRegex(ValueError,'ceiling training'):
                freeze.assemble(self.b,self.now)
        self.row['t_vol']=None
        self.assertNotIn('ceiling',freeze.assemble(self.b,self.now)['rows'][0])

    def test_no_future(self):
        p=freeze.assemble(self.b,self.now)['rows'][0]
        self.assertEqual(p['ceiling']['source'],'flow')
        self.row.update(exit_max=9999,t1_high=9999,t1_close=10,known=99999999)
        self.assertEqual(p,freeze.assemble(self.b,self.now)['rows'][0])
        self.row['d_large_net']=None
        self.assertEqual(freeze.assemble(self.b,self.now)['rows'][0]['ceiling']['source'],'volume')

    def test_nested_predictions(self):
        for kind in ('volume','flow'):
            spec=ceiling.load()[kind]
            ids=ceiling.neighbors(ceiling.transform(self.row,spec,kind),spec)
            for top in (True,False):
                for close in (101,424,1831,46256):
                    quotes=[ceiling.quotes(close,spec,ids,j,top) for j in range(len(ceiling.WINDOWS))]
                    low,high=ceiling.bounds(close)
                    for j,(start,end) in enumerate(ceiling.WINDOWS):
                        p=[x or 0 for x in quotes[j]]
                        self.assertEqual(p,sorted(p,reverse=True))
                        for k,value in enumerate(p):
                            if value:self.assertTrue(low<=round(value*100)<=high)
                            self.assertLessEqual(value,quotes[1][k] or 0)
                            if end<=30:self.assertLessEqual(value,quotes[0][k] or 0)

    def test_empty_is_not_a_quote(self):
        self.assertIsNone(ceiling.fen(1234,-1))
        self.assertEqual(ceiling.fen(1000,0),901)
        self.assertEqual(ceiling.fen(1000,2000),1099)
