"""Synthetic sessions only. No network or system-clock dependencies."""
from datetime import datetime, timedelta, timezone
import json
import unittest
import phase_learning as pl


def when(i):
    return datetime(2027, 1, 4, 20, tzinfo=pl.CN) + timedelta(days=i + 2 * (i // 5))


def frame(i, reverse=False):
    # Two alternating runs of two days. A binary feature distinguishes the
    # second day of a run; reverse its association to simulate model failure.
    rows = {str(j): dict(phase=pl.LABELS[(i // 2 + j // 4) % 2],
                         features=[float((i % 2) ^ reverse), 1.]) for j in range(8)}
    return dict(d=when(i).strftime('%Y%m%d'), t=when(i + 1).strftime('%Y%m%d'),
                forward=True, sector=rows, stock={},
                targets=dict(sector=list(rows), stock=[]))


class PhaseLearning(unittest.TestCase):
    def test_classification_counts_paired_rows_by_evidence_and_handles_ties(self):
        state = {}
        pl.update(state, [frame(i) for i in range(24)], when(23))
        day = state['days'][frame(20)['d']]
        day['sector']['0']['score'] = [.5,.5,0.,0.,0.,0.,0.]
        before = json.dumps(state)
        results = pl.classification(state)
        self.assertEqual(json.dumps(state),before)
        self.assertEqual(sum(results['sector']['forward']['actual']),0)
        h = results['sector']['history']
        self.assertEqual(sum(h['actual']),24)
        self.assertEqual(h['score']['tied'],1)
        self.assertEqual(sum(h['score']['chosen']),23)
        self.assertTrue(all(n<=t for n,t in zip(h['score']['hits'],h['actual'])))

    def test_calendar_cutoff_and_replay(self):
        first = frame(0)
        first['d'], first['t'] = '20261231', '20270104'
        cutoff = datetime(2027, 1, 4, 1, 15, tzinfo=timezone.utc)
        state = {}
        result = pl.update(state, [first], cutoff - timedelta(seconds=1))
        self.assertTrue(result['forward'])
        self.assertIsNone(result['sector']['0']['next'])
        result['sector']['0']['use'][0] = 1.
        self.assertFalse(pl.update({}, [first], cutoff)['forward'])
        saved = json.loads(json.dumps(state))
        first['forward'] = False
        first['sector']['0']['features'] = [100., -100.]
        out = pl.update(state, [first], cutoff)
        self.assertEqual(state, saved)
        self.assertTrue(out['forward'])
        self.assertAlmostEqual(sum(out['sector']['0']['use']), 1.)
        self.assertFalse(pl.update({}, [first], cutoff - timedelta(hours=1))['forward'])
        self.assertEqual(pl.update({}, [frame(0)], when(0) - timedelta(hours=6)), {})

    def test_exact_target_and_delisted_stock(self):
        a, b, c = frame(0), frame(1), frame(2)
        a['stock'] = {str(i): dict(phase=p, features=[i])
                      for i, p in enumerate(['潜伏', '分歧', '启动', '待确认', '高潮'])}
        a['targets']['stock'] = list(a['stock'])
        b['stock'] = {'0': dict(phase='启动', features=[1, 2, 3]),
                      '1': dict(phase='退潮'), '2': dict(phase='待确认')}
        state = {}
        self.assertEqual(set(pl.update(state, [a], when(0))['stock']), {'0','1','2','4'})
        pl.update(state, [c], when(2))
        self.assertNotIn('confirmed', state['days'][a['d']])
        old = state['days'][c['d']]['models']['stock']['id']
        pl.update(state, [a, b, c], when(3))
        self.assertEqual(state['days'][a['d']]['outcomes']['stock'], {'0': 0, '1': 4})
        self.assertEqual(old, state['days'][c['d']]['models']['stock']['id'])
        b['stock']['0']['phase'] = '退潮'
        f = pl.update(state, [a, b, c, frame(3)], when(3))
        self.assertEqual(state['days'][a['d']]['outcomes']['stock']['0'], 0)
        self.assertEqual(f['models']['stock']['n'], 2)
        self.assertEqual(f['models']['stock']['labels'], [1,0,0,0,1,0,0])
        self.assertEqual(f['models']['stock']['through'], a['d'])
        self.assertEqual(f['models']['sector']['trainedDays'], 2)

    def test_history_never_promotes_and_fits_only_mature_labels(self):
        state = {}
        batch = [frame(i) for i in range(85)]
        report = pl.update(state, batch, when(84))
        m = report['models']['sector']
        self.assertTrue(report['forward'])
        self.assertEqual((m['trainedDays'], m['n'], m['days']), (84, 672, 0))
        self.assertEqual((m['history']['days'], m['history']['n']), (64, 512))
        self.assertEqual(m['history']['labels'], [256,256,0,0,0,0,0])
        self.assertEqual(m['forward']['labels'], [0]*7)
        self.assertLess(m['history']['delta'], 0)
        self.assertFalse(m['active'])
        self.assertEqual(report['sector']['0']['use'], report['sector']['0']['base'])
        self.assertIsNotNone(report['sector']['0']['score'])
        self.assertEqual(report['models']['stock']['n'], 0)
        self.assertEqual(state['ledger']['sector']['reviews'], [])
        part = pl.update({}, batch[:21], when(84))
        self.assertEqual(part['sector'], pl._public(state['days'][batch[20]['d']])['sector'])
        self.assertIsNone(state['days'][batch[19]['d']]['sector']['0']['score'])
        self.assertEqual(pl.update(state, batch, when(89)), report)

    def test_true_forward_promotes_then_rolls_back(self):
        state = {}
        for i in range(101):
            report = pl.update(state, [frame(i, reverse=i >= 80)], when(i))
            m = report['models']['sector']
            self.assertEqual(m['days'], max(i - 20, 0))
            self.assertEqual(m['active'], 80 <= i < 100)
            row = report['sector']['0']
            self.assertEqual(row['use'], row['score' if m['active'] else 'base'])
            self.assertAlmostEqual(sum(row['use']), 1.)
        self.assertEqual([(r['days'], r['active']) for r in state['ledger']['sector']['reviews']],
                         [(60, True), (80, False)])
        self.assertEqual(report['models']['stock']['days'], 0)
        self.assertEqual(m['history']['n'], 0)

    def test_equal_days_missing_and_isolation(self):
        summary = pl._summarize([[1, 0., .5, '20261230', [1,0,0,0,0,0,0]],
                                 [1000, 1., .2, '20261231', [0,0,0,0,0,0,1000]]])
        self.assertEqual(summary, dict(days=2, n=1001, base=.5, score=.35, delta=-.15,
                                       labels=[1,0,0,0,0,0,1000]))
        current = frame(21)
        current['sector']['0']['features'] = [float('nan'), 1.]
        state = {}
        result = pl.update(state, [frame(i) for i in range(21)] + [current], when(21))
        self.assertIsNone(result['sector']['0']['score'])
        self.assertIsNotNone(result['sector']['1']['score'])
        json.dumps(state, allow_nan=False)
        other = dict(state, project='DC30')
        with self.assertRaises(ValueError):
            pl.update(other, [], when(22))
        with self.assertRaises(ValueError):
            pl.update({}, [frame(0)], datetime(2027, 1, 4, 20))
        with self.assertRaises(ValueError):
            pl.update({}, [frame(1), frame(0)], when(2))


if __name__ == '__main__':
    unittest.main()
