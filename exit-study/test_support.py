"""No network, credentials, brokerage, or post-T inputs."""
import json
import unittest
from unittest.mock import patch
import pricing
import support
import freeze
from test_freeze import case,clock,T,D


class SupportTest(unittest.TestCase):
    def setUp(self):
        self.m = support.load()
        self.b = case()
        self.row = self.b['rows'][0]
        self.row.update(d_vol=1800000,t_vol=3110000,t_amount=3400000,d_amount=1920000,t_auction_vol=4412000)
        self.now = clock(T,'2203')

    def test_budget(self):
        self.assertEqual(support.units(757),13100)
        self.assertEqual(support.units(424),23400)

    def test_boundary(self):
        with patch.object(support,'load',return_value=dict(self.m,cutoff=int(D))):
            with self.assertRaisesRegex(ValueError,'support training'):
                freeze.assemble(self.b,self.now)

    def test_independence(self):
        old = pricing.make(self.row,json.loads((freeze.DIR/'price.json').read_bytes()))
        rec = freeze.assemble(self.b,self.now)
        self.assertEqual(len(rec['models']),3)
        plan, = rec['rows']
        self.assertEqual(old,{k:plan[k] for k in old})
        self.assertEqual(plan['support']['source'],'flow')
        self.assertEqual(plan['support']['use3'],bool(plan['c']))
        self.row.update(t1_low=-100,net=1234567,execution='ignore',known=0,vol=999999999)
        self.assertEqual(plan,freeze.assemble(self.b,self.now)['rows'][0])
        self.row['t_large_net']=None
        comp, = freeze.assemble(self.b,self.now)['rows']
        self.assertEqual(comp['support']['source'],'volume')
        self.assertEqual(old,{k:comp[k] for k in old})
        self.row['d_vol']=None
        self.assertNotIn('support',freeze.assemble(self.b,self.now)['rows'][0])

    def test_monotone_and_consistent(self):
        for kind in ('flow','volume'):
            _,p,r=support.scores(self.row,self.m[kind],kind)
            for a,b in support.WINDOWS:
                last,run=1.,min(b-a,10)
                for k in support.GRID:
                    i=support.location(a,b,k)
                    self.assertTrue(0<=p[i]<=last)
                    self.assertTrue(0<=r[i]<=run)
                    self.assertLessEqual(3*p[i],r[i]+.001)
                    if b-a<3:self.assertEqual(p[i],0)
                    last,run=p[i],r[i]

    def test_whole_price_menu(self):
        primary=json.loads((freeze.DIR/'price.json').read_bytes())
        _,p,r=support.scores(self.row,self.m['flow'],'flow')
        c=self.row['close']
        for action,*_ in primary['items']:
            a,b,k,e,x,y,z=action
            plan=dict(a=pricing.stamp(a),b=pricing.stamp(b),c=pricing.stamp(k) if k else None,
                      end=pricing.stamp(e) if e else None,p1=pricing.at_price(c,x)/100,
                      p2=pricing.at_price(c,y)/100,p3=pricing.at_price(c,z)/100 if k else None)
            obs=support.describe(c,plan,'flow',p,r)
            self.assertEqual(obs['use3'],bool(k))
            self.assertEqual([t['price'] for t in obs['legs']],[plan['p1'],plan['p2'],plan['p3'] or c/100])
            for leg in obs['legs']:
                self.assertEqual(leg['level'] is None, leg['levelMinutes'] is None)
                if leg['level'] is not None:
                    self.assertGreaterEqual(leg['levelProb'],50.)
                else:
                    self.assertIsNone(leg['levelProb'])
