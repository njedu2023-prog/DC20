"""No market access. Deterministic D snapshots and independently timed exits."""
from copy import deepcopy
from datetime import date, timedelta
import json
import unittest

import turn_risk as tr


STAMP = '2027-01-03T15:00:00+08:00'
LATER = '2027-01-04T15:00:00+08:00'


def day(i):
    return (date(2026, 3, 2) + timedelta(days=i + 2*(i//5))).strftime('%Y%m%d')


def sample(i):
    d, t = day(i), day(i+1)
    stocks, labels, outcomes = [], {}, {}
    for j in range(4):
        c = f'{j:06d}.SZ'
        group = '甲' if (j+i)%2 else '乙'
        stocks.append(dict(id=c, name=c[:6], industry=group, rank=j+1, x=[j//2, 0]))
        labels[c] = dict(phase='加速')
        outcomes[c] = dict(known=day(i+2), seen=STAMP, status='SETTLED',
                           net=-1200 if group == '甲' else 900)
    frame = dict(d=d, t=t, sector={k:dict(height=3) for k in '甲乙'}, stock=labels)
    event = dict(d=d, t=t, stock=stocks)
    profit = dict(d=d, t=t, outcomes=outcomes)
    groups = {k:dict(n=6, phase='分歧', down=.5 if k=='甲' else .3) for k in '甲乙'}
    return [d, frame, event, profit, groups, STAMP]


def build(n):
    store = dict(days={})
    for i in range(n):
        args = sample(i)
        risk = tr.freeze(store, *args)
        tr.settle(risk, args[3], STAMP)
        store['days'][args[0]] = dict(risk=risk, forward=False)
    return store


class LossStudy(unittest.TestCase):
    def test_no_future_role_and_seal(self):
        args = sample(0)
        store = dict(days={})
        a = tr.freeze(store, *args)
        args[3]['outcomes'] = {}
        args[2]['stock'][0].update(y=1, ledger={'net_fen':-100})
        self.assertEqual(tr.freeze(store, *args), a)
        self.assertEqual(a['rows'][0]['role'], '低于行业最高板')
        self.assertEqual(a['rows'][2]['role'], '达到行业最高板')
        args[2]['stock'][0]['x'][1] = 1
        args[4]['甲']['n'] = 1
        b = tr.freeze(store, *args)
        self.assertEqual(b['rows'][0]['role'], '位置待核')
        self.assertEqual(b['rows'][1]['role'], '行业唯一涨停')
        a['rows'][0]['score'] = 1.
        with self.assertRaises(ValueError):
            tr.settle(a, args[3], STAMP)
        args[4]['甲']['down'] = float('nan')
        with self.assertRaises(ValueError):
            tr.freeze(store, *args)

    def test_capacity_pending_late_and_exact_cutoff(self):
        args = sample(0)
        store = dict(days={})
        risk = tr.freeze(store, *args)
        store['days'][day(0)] = dict(risk=risk, forward=False)
        p = args[3]
        a,b,c,e = p['outcomes'].values()
        a.update(status='UNCHECKED')
        b.update(status='NO_FILL', known=day(1), net=None)
        c.update(seen=LATER)
        tr.settle(risk, p, STAMP)
        before = deepcopy(store)
        tr.settle(risk, p, STAMP)
        self.assertEqual(store, before)
        rows = tr.public(store)['days'][day(0)]
        self.assertEqual([r['status'] for r in rows], ['UNCHECKED','NO_FILL','PENDING','SETTLED'])
        self.assertIsNone(rows[0]['net'])
        self.assertEqual(tr.freeze(store, *sample(2))['model']['n'], 0)
        self.assertEqual(tr.freeze(store, *sample(3))['model']['n'], 1)
        a.update(status='SETTLED', seen=LATER)
        tr.settle(risk, p, LATER)
        self.assertEqual(tr.freeze(store, *sample(3))['model']['n'], 1)
        self.assertEqual(tr.freeze(store, *sample(3)[:-1], LATER)['model']['n'], 3)
        self.assertEqual(risk['rows'], before['days'][day(0)]['risk']['rows'])
        e.update(net=0)
        with self.assertRaises(ValueError):
            tr.settle(risk, p, LATER)

    def test_frozen_residuals_and_missing_down(self):
        store = build(40)
        warm = store['days'][day(21)]['risk']
        self.assertEqual(warm['model']['trainedDays'], 19)
        self.assertIsNone(warm['rows'][0]['base'])
        first = store['days'][day(22)]['risk']
        self.assertEqual(first['model']['n'], 80)
        self.assertIsNotNone(first['rows'][0]['noDown'])
        self.assertIsNone(first['rows'][0]['score'])
        args = sample(40)
        args[4]['乙']['down'] = None
        today = tr.freeze(store, *args)
        a,b = today['rows'][:2]
        self.assertIsNotNone(a['noDown'])
        self.assertIsNone(a['score'])
        self.assertGreater(b['score'], b['noDown'])
        self.assertEqual(b['flag'], '预警')
        store['days'][day(40)] = dict(risk=today, forward=True)
        tr.settle(today, args[3], STAMP)
        out = tr.public(json.loads(json.dumps(store)))
        self.assertEqual(out['forward']['all']['n'], 2)
        self.assertEqual(out['forward']['allOwn']['n'], 4)
        self.assertEqual(out['forward']['both']['n'], 1)
        self.assertEqual(out['forward']['bothOwn']['n'], 2)
        self.assertGreater(out['history']['all']['increment'], 0)
        self.assertLess(out['history']['all']['brier'], out['history']['all']['noDownBrier'])
        self.assertNotIn('seal', out['days'][day(1)][0])

    def test_paired_amounts_and_day_equal_brier(self):
        data = [('A', dict(base=.7,noDown=.4,score=.60,status='SETTLED',net=-900)),
                ('A', dict(base=.2,noDown=.8,score=.90,status='SETTLED',net=1200)),
                ('B', dict(base=.7,noDown=.9,score=.25,status='SETTLED',net=-50)),
                ('B', dict(base=.8,noDown=.8,score=.90,status='NO_FILL',net=None))]
        m = tr._summary(data)
        self.assertEqual((m['n'],m['flagged'],m['hits'],m['missed']), (3,2,1,1))
        self.assertEqual((m['avoided'],m['lost'],m['delta']), (900,1200,-300))
        self.assertEqual((m['baseDelta'],m['noDownDelta'],m['increment']), (950,-1150,850))
        self.assertEqual((m['precision'],m['recall']), (.5,.5))
        self.assertAlmostEqual(m['brier'], ((.4**2+.9**2)/2+.75**2)/2)
        self.assertIsNone(tr.public(dict(days={}))['forward']['both']['coverage'])


if __name__ == '__main__':
    unittest.main()
