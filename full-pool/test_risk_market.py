"""Offline sidecar checks. Optionally pass FULL_POOL_WORK to replay the staged inputs."""
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory

from risk_market import build_market, features, clock_time, ARCHIVE

SEED = Path(__file__).with_name('risk-market.json')
ROOT = os.environ.get('FULL_POOL_WORK')


class RiskMarketTest(unittest.TestCase):
    def test_ratios_dates_and_missing_values(self):
        self.assertEqual(clock_time('92500.0'), '09:25:00')
        self.assertIsNone(clock_time('96042'))
        self.assertIsNone(clock_time(''))
        valid = [(100, 100, 100)] * 19 + [(0, 110, 100)]
        hit = dict(first_time='93000', amount='10', fd_amount='12', turnover_ratio='0',
                   open_times='0', industry='同行')
        industries = Counter({'同行': 2})
        a = features(valid, hit, industries)
        self.assertEqual((a['first'], a['breaks'], a['seal'], a['turnover'], a['peers']),
                         ('09:30:00', 0, 120, 0, 1))
        self.assertEqual(a['ret10'], 10)
        self.assertAlmostEqual(a['vol20'], 2.17945, places=5)
        self.assertIsNone(a['gap'])
        valid[1] = (None, None, None)
        b = features(valid, {}, industries)
        self.assertIsNone(b['vol20'])
        self.assertEqual(b['ret10'], 10)
        self.assertIsNone(b['breaks'])
        self.assertIsNone(b['seal'])
        valid[-3] = (None, None, None)
        self.assertIsNone(features(valid, {}, industries)['ret10'])

    def test_historical_seed(self):
        seed = json.loads(SEED.read_bytes())
        self.assertEqual(seed['schema'], 1)
        days = seed['days']
        self.assertEqual(days['20261211']['source'], ARCHIVE)
        ice = days['20261211']['rows']['000530.SZ']
        self.assertEqual((ice['first'], ice['last'], ice['breaks'], ice['turnover']),
                         ('09:37:57', '09:37:57', 0, 18.09))
        self.assertAlmostEqual(ice['seal'], 100 * 210553960 / 1381965792, places=5)
        dec = days['20261223']
        self.assertEqual(dec['t'], '20261224')
        self.assertEqual(len(dec['rows']), 4)
        self.assertEqual(dec['rows']['002101.SZ']['first'], '09:34:03')
        self.assertEqual(dec['rows']['002101.SZ']['tClose'], 9.69)
        self.assertIsNone(days['20261221']['rows']['603360.SH']['tOpen'])
        self.assertIsNone(days['20260921']['rows']['000002.SZ']['seal'])
        for d, item in days.items():
            self.assertLess(d, item['t'])
            if d > '20261216':
                self.assertRegex(item['receipt'], '^[0-9a-f]{64}$')
                self.assertRegex(item['pin'], '^[0-9a-f]{64}$')
            if item['t'] > seed['asof']:
                self.assertIsNone(item['tSource'])
                for r in item['rows'].values():
                    self.assertIsNone(r['tOpen'])
                    self.assertIsNone(r['tClose'])

    @unittest.skipUnless(ROOT, 'no runtime staged')
    def test_rebuild_and_bind(self):
        seed = json.loads(SEED.read_bytes())
        staged = build_market(ROOT, SEED)
        self.assertGreaterEqual(staged['asof'], seed['asof'])
        for d, old in seed['days'].items():
            new = staged['days'][d]
            if old['t'] <= seed['asof']:
                self.assertEqual(new, old)
            else:
                for c, r in old['rows'].items():
                    for k, val in r.items():
                        if k not in ('tOpen', 'tClose'):
                            self.assertEqual(new['rows'][c][k], val)
        # The next run must reconstruct forward observations independent of seed content.
        bad = deepcopy(seed)
        bad['days']['20261223']['rows']['002101.SZ']['tClose'] = -42
        self.assertEqual(build_market(ROOT, bad), staged)
        bad['days']['20261211']['rows'].pop('000530.SZ')
        with self.assertRaisesRegex(ValueError, 'historical seed'):
            build_market(ROOT, bad)

    @unittest.skipUnless(ROOT, 'no runtime staged')
    def test_previous_snapshot_rejects_future_T(self):
        # Rewind to the 23rd while still leaving later market files on disk.
        src = Path(ROOT).resolve()
        previous = json.loads((src / 'state/latest.json').read_bytes())
        previous['asof'] = '20261223'
        for name in ['days', 'rows']:
            previous[name] = [r for r in previous[name] if str(r['d']) <= previous['asof']]
        with TemporaryDirectory() as tmp:
            fixture = Path(tmp)
            (fixture / 'state').mkdir()
            for name in ['DC20', 'approved_sse.csv', 'state/market', 'state/signals']:
                if (src / name).exists():
                    (fixture / name).symlink_to(src / name)
            (fixture / 'state/latest.json').write_text(json.dumps(previous))
            market = build_market(fixture, SEED)['days']
            self.assertEqual(max(market), '20261223')
            self.assertIsNone(market['20261223']['tSource'])
            for row in market['20261223']['rows'].values():
                self.assertIsNone(row['tClose'])
                self.assertIsNone(row['tOpen'])
            self.assertEqual(market['20261223']['rows']['002101.SZ']['open'], 8.66)


if __name__ == '__main__':
    unittest.main()
