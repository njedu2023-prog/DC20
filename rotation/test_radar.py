from copy import deepcopy
from datetime import datetime, timedelta
import unittest

import radar as r


def dt(i):
    return datetime(2026,10,1,18,tzinfo=r.CN)+timedelta(days=i)


def date(i):
    return dt(i).strftime('%Y%m%d')


def market(i):
    counts = dict(A=3, B=2, C=1, D=4)
    if i==1:
        counts = dict(B=3,C=2,D=2,E=6)
    if i==2:
        counts = dict(A=7)
    by = {k:[k+str(n) for n in range(m)] for k,m in counts.items()}
    return dict(by=by,all=[c for v in by.values() for c in v])


def inputs(i):
    d, t = date(i), date(i+1)
    names = list(market(i)['by'])
    frame = dict(d=d,t=t,targets=dict(sector=names), stock={}, forward=True,
                 sector={k:dict(phase='启动' if k=='E' else '潜伏', breadth=None,top=None,
                                height=None, added=1, continued=0) for k in 'ABCDE'})
    event = dict(d=d,t=t,stock=[],sector=[dict(id=k) for k in names],forward=True,
                 next3=[date(i+j) for j in range(1,4)],created=dt(i).isoformat(),inputs='s'+d)
    profit = dict(d=d,t=t,created=dt(i).isoformat(),forward=True,outcomes={})
    return frame,event,profit


def simulate(n, now=None, funds=None):
    store = {}
    frames, events, profit = zip(*(inputs(i) for i in range(n)))
    r.update(store,list(frames),{e['d']:e for e in events},
             {date(i):market(i) for i in range(-19,n)},funds or {},
             {e['d']:e for e in profit},'source',now or dt(n-1))
    return store


class RadarTests(unittest.TestCase):
    def test_market_outsider_three_day_label_and_replay(self):
        first = simulate(1)
        self.assertTrue(first['days'][date(0)]['forward'])
        self.assertIsNone(first['days'][date(0)]['actual']['top'])
        store = simulate(4)
        day = store['days'][date(0)]
        self.assertEqual(day['base']['top'],['D','A','B'])
        self.assertEqual(day['actual']['top'],['E','B','C'])
        self.assertEqual(day['actual']['start'],['E'])
        self.assertFalse(day['forward'])
        self.assertEqual(day['known']['hold'],date(3))
        self.assertEqual(day['actual']['hold'],['A'])
        self.assertIsNone(store['days'][date(1)]['actual']['hold'])
        self.assertEqual(day['picks']['top'],[])
        self.assertEqual(r.public(store)['scores']['history']['top']['days'],0)
        self.assertEqual(day['rows'],first['days'][date(0)]['rows'])

    def test_auction_cutoff_and_frozen_retry(self):
        now = dt(1).replace(hour=9,minute=15)
        self.assertFalse(simulate(1,now)['days'][date(0)]['forward'])
        store = simulate(1,now-timedelta(minutes=1))
        self.assertTrue(store['days'][date(0)]['forward'])
        _,event,profit = inputs(0)
        args = ([],{date(0):event},{},{},{date(0):profit},'new',now)
        before = deepcopy(store)
        r.update(store,*args)
        self.assertEqual(store,before)
        store['days'][date(0)]['base']['top'].reverse()
        with self.assertRaises(ValueError):
            r.update(store,*args)

    def test_backfilled_funds_do_not_change_ranks_or_labels(self):
        funds = dict(dates=[date(-1),date(0)],by={'A':dict(share=[4,5],turn=[10,20],net=[5,2])})
        day = simulate(1,funds=funds)['days'][date(0)]
        plain = simulate(1)['days'][date(0)]
        self.assertEqual(day['rows']['A']['money'],1)
        self.assertEqual(day['rows']['A']['flow'],2)
        self.assertEqual(day['id'],plain['id'])
        self.assertEqual(day['rows']['A']['x'],plain['rows']['A']['x'])
        self.assertIsNone(r.money_test(day))
        self.assertEqual(r.money_reference(funds,[date(-2),date(0)],'A'),(None,2))
        self.assertEqual(r.money_reference(funds,[date(0),date(1)],'A'),(None,None))
        with self.assertRaises(ValueError):
            f,e,_=inputs(0)
            f['sector']['A']['volume']=1
            r.features(e,f,{date(i):market(i) for i in range(-19,1)})

    def test_exclude_impossible_down_and_split_start(self):
        f,e,_=inputs(0)
        hist={date(i):market(i) for i in range(-19,1)}
        rows=r.features(e,f,hist)
        self.assertNotIn('down',rows['A']['eligible'])
        self.assertIn('fast',rows['A']['eligible'])
        self.assertIn('start',rows['B']['eligible'])
        hist[date(-1)]['by']['B']=['a','b','c']
        hist[date(-1)]['all'].append('c')
        self.assertIn('down',r.features(e,f,hist)['B']['eligible'])

    def test_temporal_split_and_unknowns(self):
        def signal(i):
            return dict(rows={'A':dict(eligible=['top'],x=[.7]),'B':dict(eligible=['top'],x=[-.7])},
                        actual=dict(top=['A']),known=dict(top=date(i+1)),unresolved={})
        days={date(i):signal(i) for i in range(22)}
        self.assertIsNone(r.fit(days,'top',date(19))[1])
        meta,model=r.fit(days,'top',date(20))
        self.assertEqual(meta['counts'],[20,20])
        self.assertGreater(r.rank_score([.7],model),r.rank_score([-.7],model))
        days[date(20)]['actual']['top']=['B']
        self.assertEqual(r.fit(days,'top',date(20)),(meta,model))
        days[date(19)]['unresolved']['top']=['B']
        self.assertEqual(r.fit(days,'top',date(20))[0]['counts'],[19,20])

    def test_coefficient_reproduces_across_platforms(self):
        # This feature exercises the last-bit difference between pow and multiplication.
        days = {date(i): dict(rows={'A':dict(eligible=['top'],x=[.301906]),
                                    'B':dict(eligible=['top'],x=[0.])},
                              actual=dict(top=['A']),known=dict(top=date(i+1)),unresolved={})
                for i in range(20)}
        _, weights = r.fit(days, 'top', date(20))
        self.assertEqual(weights, [(.15095299999999995, 2.012706666666666)])

    def test_tie_weights_and_unknown_reference(self):
        self.assertEqual(r.fractional(dict(A=4,B=3,C=1,D=1)),dict(A=1,B=1,C=.5,D=.5))
        x=dict(picks=dict(start=['A']),base=dict(start=['B']),ref20=dict(start=['C']),
               rows={'A':dict(eligible=['start'])},actual=dict(start=['A','outside']),unresolved={'start':['C']})
        self.assertEqual(r.aggregate([x],'start')['invalid'],1)
        x['unresolved']={}
        s=r.aggregate([x],'start')
        self.assertEqual((s['hit'],s['base'],s['actual'],s['covered']),(1,0,2,1))

    def test_review_requires_forward_improvement_against_both(self):
        days={}
        for i in range(60):
            days[i]=dict(forward=True,rows={'A':dict(eligible=r.TASKS)},unresolved={},
                         base={k:['B'] for k in r.TASKS},picks={k:['A'] for k in r.TASKS},
                         ref20={k:['A'] if k=='top' else ['B'] for k in r.TASKS},
                         actual={k:['A'] for k in r.TASKS})
        store=dict(days=days,reviews={k:[] for k in r.TASKS})
        days[0]['forward']=False
        r.review(store,'before')
        self.assertFalse(store['reviews']['top'])
        days[0]['forward']=True
        r.review(store,'after')
        r.review(store,'again')
        self.assertEqual(len(store['reviews']['top']),1)
        self.assertFalse(store['reviews']['top'][0]['passed'])
        self.assertTrue(store['reviews']['strong'][0]['passed'])

    def test_ablation_counts_unfilled_as_zero_without_using_unknown(self):
        model=dict(rank=2,sector=1,stock=-1,joint=-2)
        risk=dict(rows=[dict(code=k,rank=i+1) for i,k in enumerate('ABC')],
                  outcomes=dict(A=dict(status='SETTLED',net=-300),B=dict(status='NO_FILL',net=None),
                                C=dict(status='UNCHECKED',net=2000)))
        day=dict(risk=risk,ablation=dict(predictions=dict.fromkeys('ABC',model)))
        self.assertEqual(r.compare_earnings([day],False),
                         dict(days=1,n=2,fills=1,all=-300,rank=-300,sector=-300,stock=0,joint=0))


if __name__ == '__main__':
    unittest.main()
