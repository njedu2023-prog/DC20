"""No provider calls. Verify the time split, label arithmetic and portable model."""
from copy import deepcopy
from datetime import date, timedelta
import json
import unittest

import numpy as np
from scripts.dc20_exit import learn


def samples(n=42, side='full'):
    # Six settled positions per signal, one date shared by ranks, synthetic prices.
    today = date(2026, 1, 5)
    calendar = []
    while len(calendar) < n+3:
        if today.weekday() < 5:
            calendar.append(today.strftime('%Y%m%d'))
        today += timedelta(days=1)
    out=[]
    for i in range(n):
        d,t,u=calendar[i:i+3]
        for j in range(6):
            x=[.01*(j-k) for k in range(100)]
            x[14]=None
            out.append(dict(side=side, d=d, t=t, u=u, code=f'60000{j}.SH',rank=j+1,
                      stage=2+j%2, category='偏强' if j==2 else '普通', x=x,
                      close_fen=1000, entry_fen=1000, shares=9900, capacity='VERIFIED',
                      known=u, thresholds=[1099,1010,1003], base_fen=-44550,
                      combo_fen=-44550, fixed_fen=-54450, source='replay' if i<34 else 'forward'))
    return out


class TestLearn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=samples()
        cls.model,cls.report=learn.train('full',cls.rows)
        cls.next=samples(46)[-6]

    def test_walk_forward_and_accounting(self):
        r=self.report
        self.assertEqual(r['status'],'SHADOW_ONLY')
        self.assertTrue(r['folds'])
        for f in r['folds']:
            self.assertLess(f['known'],f['first_t'])
        self.assertEqual(r['walk_forward']['all']['n'],sum(f['test_n'] for f in r['folds']))
        for group in ['all','seat1','seat2']:
            summary=r['walk_forward'][group]
            self.assertEqual(summary['n'],sum(s['walk_forward'][group]['n']
                                              for s in r['by_source'].values()))
            self.assertGreater(summary['hits'],0)
            self.assertEqual(summary['vs_combo_fen'],summary['candidate_fen']-summary['combo_fen'])
            self.assertEqual(summary['vs_fixed_fen'],summary['candidate_fen']-summary['fixed_fen'])
        self.assertEqual(r['by_source']['forward']['rows'],48)
        self.assertIsNone(r['by_source']['forward']['walk_forward']['seat1']['ci95_vs_combo_fen'])
        self.assertTrue(json.dumps(r,allow_nan=False))

    def test_first_limit_only_fee_and_fallback(self):
        r=self.rows[0]
        net,hit=learn._net(r,[1099,1010,1003])
        self.assertTrue(hit)
        self.assertEqual(net,99*9900-44550)
        net,hit=learn._net(dict(r, thresholds=[1098,1010,1003]),[1099,1010,1003])
        self.assertTrue(hit)
        self.assertEqual(net,10*9900-44550)
        self.assertEqual(learn._net(dict(r,thresholds=[0]*3),[1099,1010,1003]),(-44550,False))

    def test_json_roundtrip_strong_and_unknown(self):
        m=json.loads(json.dumps(self.model,allow_nan=False))
        q=learn.predict(m,self.next)
        self.assertTrue(q['active'])
        self.assertEqual(q['prices_fen'][0],1099)
        self.assertGreater(q['edge_bp'],0)
        self.assertEqual(q,learn.predict(m,dict(self.next,thresholds=[0,0,0],base_fen=12345,
                         known='19990101',combo_fen=0,fixed_fen=-1,return_pct=-9)))
        for updates in [dict(category='偏强'),dict(capacity='UNKNOWN'),dict(state='NO_FILL')]:
            result=learn.predict(m,dict(self.next,**updates))
            self.assertFalse(result['active'])
            self.assertEqual(result['prices_fen'],[])
        m['weights']=m['weights'][::-1]
        with self.assertRaisesRegex(ValueError,'CHECKSUM'):
            learn.predict(m,self.next)

    def test_refuse_incomplete_or_leaking_inputs(self):
        with self.assertRaisesRegex(ValueError,'LABEL_NOT_KNOWN'):
            learn.predict(self.model,self.rows[-1])
        for updates in [dict(side='formal'),dict(known='20020101'),dict(x=[0]*99),
                        dict(x=[np.nan]*100),dict(source='future'),dict(thresholds=[2000]*3)]:
            with self.assertRaises(ValueError):
                learn.train('full',[dict(self.rows[0],**updates)])
        with self.assertRaisesRegex(ValueError,'EDITION'):
            learn.predict(self.model,dict(self.next,side='formal'))
        with self.assertRaisesRegex(ValueError,'DUPLICATE'):
            learn.train('full',[self.rows[0],self.rows[0]])

    def test_forward_uses_only_the_frozen_shadow(self):
        self.assertEqual(self.report['frozen_forward']['all']['n'],0)
        p=learn.predict(self.model,self.next)
        observation=dict(self.next,shadow=p)
        _,r=learn.train('full',[observation])
        self.assertEqual(r['walk_forward']['all']['n'],0)
        self.assertEqual(r['frozen_forward']['seat1']['n'],1)
        self.assertEqual(r['frozen_forward']['seat1']['hits'],1)
        self.assertEqual(r['frozen_forward']['model_counts'],{self.model['sha256']:1})
        with self.assertRaisesRegex(ValueError,'SHADOW_BINDING'):
            learn.train('full',[dict(observation,rank=2)])
        with self.assertRaisesRegex(ValueError,'SHADOW_PRICE'):
            learn.train('full',[dict(observation,shadow=dict(p,prices_fen=[999,998,997]))])
        with self.assertRaisesRegex(ValueError,'SHADOW_BINDING'):
            learn.train('full',[dict(observation,shadow=dict(p,known=self.next['t']))])

    def test_scarce_data(self):
        model,r=learn.train('formal',[])
        self.assertIsNone(model)
        self.assertEqual(r['status'],'INSUFFICIENT')
        model,r=learn.train('formal',[dict(x,state='PENDING') for x in samples(30,'formal')])
        self.assertIsNone(model)
        self.assertEqual(r['excluded']['incomplete'],180)
        model,r=learn.train('full',[dict(x,capacity='UNKNOWN') for x in self.rows])
        self.assertIsNone(model)
        self.assertEqual(r['excluded']['unverified_capacity'],252)

    def test_purge_delayed_labels_and_no_validation_contamination(self):
        data=deepcopy(self.rows)
        # An early signal's baseline is still held when the next fold starts.
        data[5]['known']=self.next['u']
        _,a=learn.train('full',data)
        self.assertEqual(a['folds'][0]['train_n'],self.report['folds'][0]['train_n']-1)
        data[5]['base_fen']-=1999900
        for row in data:
            if row['d']>=a['folds'][0]['start_d']:
                row['base_fen']+=100000
                row['thresholds']=[0,0,0]
        _,b=learn.train('full',data)
        self.assertEqual(a['folds'][0],b['folds'][0])
        self.assertNotEqual(a['model_sha256'],b['model_sha256'])

    def test_no_support_keeps_original_and_order_is_reproducible(self):
        rows=[dict(x,thresholds=[0,0,0]) for x in self.rows]
        m,r=learn.train('full',rows)
        self.assertEqual(learn.predict(m,self.next)['reason'],'LOW_SUPPORT')
        self.assertEqual(r['walk_forward']['all']['vs_base_fen'],0)
        rev,rep=learn.train('full',reversed(self.rows))
        self.assertEqual(rev,self.model)
        self.assertEqual(rep,self.report)


if __name__=='__main__':
    unittest.main()
