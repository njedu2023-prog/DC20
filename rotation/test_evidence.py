"""Run with python3 -B rotation/test_evidence.py. No network or writes."""
from datetime import date, timedelta
import gzip
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import evidence
from engine import dump, empty


SAMPLE = Path(__file__).resolve().parent.parent / 'sample' / 'state.json.gz'


def sample_days(n):
    state = empty()
    for i in reversed(range(n)):
        day = date(2026, 1, 1) + timedelta(days=i)
        d = day.strftime('%Y%m%d')
        state['days'][d] = dict(d=d, t=(day + timedelta(days=1)).strftime('%Y%m%d'),
                                stock=[dict(id='000001.SZ', name='甲')], sector=[])
    return state


class Evidence(unittest.TestCase):
    def test_separate_observations_and_allowlist(self):
        state = sample_days(2)
        old, current = (state['days'][d] for d in sorted(state['days']))
        stamp = '2026-01-02T21:10:00+08:00'
        old.update(forward=False, created=stamp, source={'token': 'private'},
                   stock=[dict(id='A', name='甲', industry='电池', rank=1, phase='回流·平量',
                               peer='待确认', base=0, y=0, confirmed=stamp, x=['private'],
                               ledger=dict(status='SETTLED', net_fen=0)),
                          dict(id='B', y=1, confirmed=stamp, ledger=dict(status='NO_FILL'))],
                   sector=[dict(id='电池', n=0, share=0, phase='退潮', route='延续观察',
                                base=.1, y=0, confirmed=stamp, three=dict(sustained=0))])
        current.update(forward=True, created=stamp,
                       models=dict(stock=dict(id='m', coef=['private']), other=dict(id='private')),
                       sector=[dict(id='软件开发', base=.2, score=0)],
                       ticks={'15:00': {'closing': 'private'}, '10:00': {'bars': 'private'},
                              '16:00': {'private': 1}},
                       review={'complete': False}, nightly={'matched': True})
        before = dump(state)
        out = evidence.history(state)
        self.assertEqual(dump(state), before)
        self.assertNotIn(b'private', dump(out))
        self.assertEqual(out[0]['stocks'][0],
                         ['A', '甲', '电池', 1, '回流·平量', '待确认', 0, None, 0, 'SETTLED', 0, stamp])
        self.assertEqual(out[0]['stocks'][1][8:], [1, 'NO_FILL', None, stamp])
        self.assertEqual(out[0]['sectors'][0], ['电池', 0, 0, '退潮', '延续观察', .1, None, 0, 0, stamp])
        self.assertIs(out[0]['forward'], False)
        self.assertIsNone(out[0]['review'])
        self.assertIsNone(out[0]['nightly'])
        self.assertEqual(out[0]['models'], {})
        self.assertEqual(out[1]['models'], {'stock': 'm'})
        self.assertIs(out[1]['forward'], True)
        self.assertEqual(out[1]['ticks'], ['10:00', '15:00'])
        self.assertIs(out[1]['review'], False)
        self.assertIs(out[1]['nightly'], True)
        self.assertEqual(out[1]['stocks'][0][2:], [None] * 10)
        self.assertEqual(out[1]['sectors'][0][5:], [.2, 0, None, None, None])

    def test_empty_and_size_limits_keep_complete_newest_days(self):
        self.assertEqual(evidence.history(empty()), [])
        state = sample_days(182)
        out = evidence.history(state)
        self.assertEqual([s['d'] for s in out], sorted(state['days'])[-180:])
        limit = len(dump(out[-2:]))
        for budget, n in [(limit, 2), (limit - 1, 1)]:
            with patch.object(evidence, 'MAX_BYTES', budget):
                self.assertEqual(evidence.history(state), out[-n:])

    def test_invalid_identity_and_day(self):
        with self.assertRaises(ValueError):
            evidence.history(dict(empty(), project='DC30'))
        state = sample_days(1)
        day = next(iter(state['days'].values()))
        day['t'] = day['d']
        with self.assertRaises(ValueError):
            evidence.history(state)

    @unittest.skipUnless(SAMPLE.is_file(), 'optional local 2026-12-31 archive')
    def test_december_archive_maturity(self):
        with gzip.open(SAMPLE) as f:
            state = json.load(f)
        out = evidence.history(state)
        self.assertEqual(len(out), 73)
        self.assertEqual([d['d'] for d in out if d['forward']], ['20261231'])
        self.assertEqual([d['d'] for d in out if d['models']], ['20261231'])
        self.assertTrue(all(r[7] is None for d in out[:-1] for r in d['stocks']))
        self.assertTrue(all(r[6] is None for d in out[:-1] for r in d['sectors']))
        stocks = [r for d in out for r in d['stocks']]
        self.assertEqual((len(stocks), sum(r[8] is not None for r in stocks)), (834, 826))
        self.assertEqual(sum(r[7] is not None for d in out for r in d['sectors']), 3429)
        self.assertEqual(out[-1]['stocks'][0][:6], ['003029.SZ', '吉大正元', '软件开发', 1, '回流·放量', '高潮'])
        self.assertEqual(out[-1]['stocks'][0][8:], [None] * 4)
        self.assertTrue(all(r[8] is None for d in out[-3:] for r in d['sectors']))
        self.assertTrue(all(r[8] is not None for r in out[-4]['sectors']))


if __name__ == '__main__':
    unittest.main()
