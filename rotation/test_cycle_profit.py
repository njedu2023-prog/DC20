import unittest
from datetime import datetime
from copy import deepcopy
from unittest.mock import patch

import cycle_profit as cp
import run

D, T = '20261231', '20270104'
NOW = datetime.fromisoformat('2027-01-02T14:00:00+08:00')


def sample():
    row = dict(id='A', industry='K', rank=1, name='AA', phase='回流·放量', peer='退潮')
    event = dict(d=D, t=T, forward=True, inputs='frozen', stock=[row],
                 created='2026-12-31T21:00:00+08:00')
    frame = dict(d=D, t=T, forward=True, targets=dict(stock=['A']),
                 sector={'K': dict(phase='启动')}, stock={'A': dict(phase='分歧')})
    book = dict(asof=D, index={(D, 'A'): dict(state='PENDING', rank=1)})
    return [frame], {D: event}, book


def line(i, amount, flag='保留', base=1, estimate=2, status='SETTLED'):
    return [str(i), 'A', i, '减速', '加速', base, estimate, flag, 10, 10, status, amount, 'K']


class ProfitTest(unittest.TestCase):
    def test_no_retroactive_forward_and_no_refit(self):
        frames, events, book = sample()
        store = {}
        cp.update(store, frames, events, book, NOW, 'src')
        frozen = deepcopy(store)
        p = cp.public(store)
        self.assertTrue(p['forward'])
        self.assertEqual(p['days'][0]['rows'][0][3:8], ['启动', '分歧', None, None, '待积累'])
        self.assertIsNone(p['scores']['forward']['all']['maeModel'])
        events[D]['stock'][0].update(y=1, three=0, phase='变化')
        cp.update(store, [], events, book, NOW, 'late')
        self.assertEqual(store, frozen)
        late = {}
        cutoff = datetime.fromisoformat('2027-01-04T09:15:00+08:00')
        cp.update(late, frames, events, book, NOW, 'src', clock=lambda: cutoff)
        self.assertFalse(cp.public(late)['forward'])
        events[D]['forward'] = False
        replay = {}
        cp.update(replay, frames, events, book, NOW, 'src')
        self.assertFalse(cp.public(replay)['forward'])
        store['days'][D]['forecast'][0][6] = 1
        with self.assertRaises(ValueError):
            cp.update(store, [], events, book, NOW, 'src')

    def test_late_receipt_frozen_only_once(self):
        frames, events, book = sample()
        store = {}
        cp.update(store, frames, events, book, NOW, 'src')
        first = deepcopy(store['days'][D]['forecast'])
        d = '20270105'
        tm = datetime.fromisoformat('2027-01-05T20:00:00+08:00')
        events[d] = dict(d=d, t='20270106', stock=[], forward=True, inputs='b', created=tm.isoformat())
        f = dict(d=d, t='20270106', targets=dict(stock=[]), forward=True)
        book['asof'] = d
        cp.update(store, [f], events, book, tm, 'src2')
        events[D]['stock'][0]['ledger'] = dict(status='SETTLED', known=d, net_fen=1400)
        book['index'][D, 'A'].update(state='SETTLED', known_date=d, net_fen=1400, capacity='UNKNOWN')
        cp.update(store, [], events, book, tm, 'early')
        self.assertEqual(cp.public(store)['days'][0]['rows'][0][10:12], ['UNCHECKED', 1400])
        self.assertEqual(cp.fit(store['days'], '20270106', tm.isoformat())[1]['n'], 0)
        book['index'][D, 'A']['capacity'] = 'VERIFIED'
        tm = tm.replace(hour=21)
        cp.update(store, [], events, book, tm, 'late')
        self.assertEqual(store['days'][D]['forecast'], first)
        self.assertEqual(store['days'][D]['outcomes']['A']['source'], 'late')
        self.assertEqual(cp.fit(store['days'], d, tm.isoformat())[1]['n'], 0)
        self.assertEqual(cp.fit(store['days'], '20270106', tm.replace(hour=20).isoformat())[1]['n'], 0)
        self.assertEqual(cp.fit(store['days'], '20270106', tm.isoformat())[1]['n'], 1)
        book['index'][D, 'A']['state'] = 'PENDING'
        with self.assertRaises(ValueError):
            cp.update(store, [], events, book, tm, 'change')

    def test_context_support_day_weight_and_warmup(self):
        self.assertEqual([cp.band(r) for r in (1, 2, 3, 4, 10, 11, 12, None)], [1,2,3,4,4,11,11,None])
        days = {}
        for j in range(1, 21):
            day = dict(forecast=[], outcomes={})
            days['202610%02d' % j] = day
            for i in range(4 if j > 1 else 7):
                c = str(i)
                day['forecast'].append([c, 'a', i+4, '高潮', '分歧'])
                day['outcomes'][c] = dict(status='SETTLED', seen='a', known='20261101',
                                          net=40_000_000 if j == 1 else -100)
        stats, meta = cp.fit(days, D, 'b')
        self.assertEqual(meta['n'], 83)
        self.assertEqual(cp.predict(stats, 7, '高潮', '分歧'), [99905, 99905, '保留', 20, 83])
        self.assertEqual(cp.predict(stats, 7, '减速', '分歧')[2:], ['观察', 0, 0])
        self.assertEqual(cp.predict(stats, None, '高潮', '分歧')[2], '缺证')
        self.assertEqual(cp.predict(stats, 7, '待确认', '分歧')[2], '缺证')
        for outcome in days['20261020']['outcomes'].values():
            outcome['known'] = D
        stats, meta = cp.fit(days, D, 'b')
        self.assertEqual(cp.predict(stats, 7, '高潮', '分歧')[2], '待积累')
        before = meta['id']
        days['20261020']['outcomes']['0']['net'] = 300
        self.assertEqual(cp.fit(days, D, 'b')[1]['id'], before)

    def test_pair_coverage_skip_and_missed_profit(self):
        a = [line(1, -200, '回避', 1, -1), line(2, 80, '回避', -10, -20),
             line(3, None, status='NO_FILL'), line(4, None, status='UNKNOWN'),
             line(5, 999, status='UNCHECKED'), line(6, None, status='PENDING'),
             line(7, 400, '缺证', None, None)]
        b = [line(1, 300, '观察', -1, -2)]
        scores = cp.score([dict(rows=a), dict(rows=b)], ())
        self.assertEqual([scores[k] for k in ('n','dates','fills','skipped','avoided','missed')],
                         [4,2,3,2,1,1])
        self.assertEqual([scores[k] for k in ('rankAll','rankOnly','rankGated','filtered','exBest','exBestGated')],
                         [180,-200,100,300,200,0])
        self.assertEqual(scores['maeBase'], round(((201+90+1)/3+301)/2))
        self.assertEqual(cp.score([dict(rows=a)], (2,))['filtered'], 0)
        strict = cp.score([dict(rows=a), dict(rows=b)], (1,2), complete=True)
        self.assertEqual((strict['dates'], strict['n'], strict['filtered']), (1,2,0))

    def test_forward_review_requires_both_seats_and_robust_improvement(self):
        rows = [line(1, -50, '回避', 10, -10), line(2, 20)]
        def day(rows):
            return dict(forward=True, forecast=[r[:10]+r[-1:] for r in rows],
                        outcomes={r[0]:dict(status=r[10], net=r[11]) for r in rows})
        store = dict(days={i:day(rows) for i in range(1, 60)}, pairs=[], reviews=[])
        store['days'][0] = day([line(1, 100000, '回避', 10, -10, 'UNCHECKED'), line(2, 10)])
        store['days'][60] = day(rows[:1])
        store['days'][61] = dict(day(rows), forward=False)
        cp.record_checks(store, 'a')
        self.assertEqual(cp.review(store)['days'], 59)
        self.assertFalse(cp.review(store)['eligible'])
        store['days'][60] = day(rows)
        cp.record_checks(store, 'b')
        self.assertTrue(cp.review(store)['eligible'])
        frozen = deepcopy(store['reviews'])
        store['days'][0]['outcomes']['1']['status'] = 'SETTLED'
        cp.record_checks(store, 'c')
        self.assertEqual(cp.review(store)['days'], 61)
        self.assertEqual(store['pairs'][-1]['d'], 0)
        self.assertEqual(store['reviews'], frozen)
        self.assertEqual(cp.review(store)['next'], 80)
        self.assertFalse(cp.robust([0]*59+[100]))
        self.assertFalse(cp.robust([20]*30+[-5]*30))

    def test_failed_check_is_atomic(self):
        frames, events, book = sample()
        state = dict(days=events, profitStudy={})
        before = deepcopy(state)
        book['index'][D,'A']['rank'] = 2
        with patch.object(run, 'phase_frames', return_value=frames), patch.object(run,'nowcn',return_value=NOW):
            with self.assertRaises(ValueError):
                run.profit_update(state, None, book, 'src')
        self.assertEqual(before, state)


if __name__ == '__main__':
    unittest.main()
