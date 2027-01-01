"""Synthetic regression tests. Run python -B full-pool/test_risk_dataset.py."""
import unittest

from risk_dataset import PIN, dataset, progress


class PointInTimeTest(unittest.TestCase):
    def setUp(self):
        d, t, u, self.exit = '20261223', '20261224', '20261225', '20261228'
        self.day = dict(d=d, t=t, scheduled_exit=u, mode='前向冻结', recorded='2026-12-23T19:10:00+08:00')
        self.key = '000001.SZ'
        frozen = dict(d=d, t=t, scheduled_exit=u, code=self.key, rank=None, risk_grade=2, risk_score=.27)
        self.entry = dict(frozen, state='PENDING', entry_price=10, reason='PENDING_T1', capacity='VERIFIED')
        self.row = dict(self.entry, state='SETTLED', exit_date=self.exit, known_date=self.exit, exit_price=9.025,
                        net_return=-.08, net_fen=-8000, notional_fen=100000)
        snap = dict(pin=PIN, rows=[frozen])
        self.state = {
            'latest.json': dict(asof='20261231', rows=[self.row], days=[dict(self.day, d='20261216'), self.day]),
            f'signals/{d}.json': dict(snapshot=snap, digest='sealed'),
            f'market/{d}.json': dict(source_commit='D', receipt_sha256='d0'),
            f'market/{t}.json': dict(source_commit='T', receipt_sha256='t0'),
            f'evidence/{t}.json': dict(asof=t, evidence=[self.entry]),
            f'evidence/{self.exit}.json': dict(asof=self.exit, evidence=[self.row]),
        }
        self.quotes = dict(tOpen=10., tClose=9.5, breaks=0, seal=2., net_return=-.08)
        self.batch = dict(pin=PIN, source='D', receipt='d0', t=t, tSource='T', tReceipt='t0',
                          rows={self.key: self.quotes})
        self.market = {d: self.batch}

    def export(self, day='20270104'):
        return dataset(self.state, self.market, day)

    def test_delayed_exit_and_exact_thresholds(self):
        before_t = self.export('20261224')
        self.assertEqual(before_t['progress']['label_counts'], dict(R1=0, R2=0, R4=0, R5=0))
        at_exit = self.export(self.exit)
        self.assertEqual(at_exit['progress']['label_counts'], dict(R1=1, R2=1, R4=0, R5=0))
        self.assertIsNone(at_exit['labels'][0]['exit_date'])
        after = self.export()
        self.assertEqual(after['progress']['events'], dict(R1=0, R2=1, R4=1, R5=1))
        self.assertEqual(before_t['features'], after['features'])
        self.assertEqual(after['features'][0]['breaks'], 0)
        self.assertFalse({'net_return', 'tOpen', 'tClose'} & set(after['features'][0]))

    def test_no_fill_quotes_and_no_zero_returns(self):
        self.entry.update(state='NO_FILL', reason='NO_FILL_CAPACITY', known_date=self.day['t'])
        self.row.update(self.entry)
        y = self.export()['labels'][0]
        self.assertTrue(y['R1'] and y['R2'])
        self.assertIsNone(y['R4'])
        self.assertIsNone(y['R5'])
        self.assertIsNone(y['net_return'])

    def test_unknown_capacity_and_missing_quotes(self):
        self.row['capacity'] = self.entry['capacity'] = 'UNKNOWN'
        self.assertEqual(self.export()['progress']['label_counts'], dict(R1=0, R2=1, R4=0, R5=0))
        self.row['capacity'] = self.entry['capacity'] = 'VERIFIED'
        self.market.clear()
        self.assertEqual(self.export()['progress']['label_counts'], dict(R1=1, R2=0, R4=0, R5=1))

    def test_foreign_version_late_freeze_and_wrong_market(self):
        self.assertEqual(dataset(self.state, self.market, '20270104', '1' * 64)['features'], [])
        for key in ('t', 'source', 'receipt', 'tReceipt', 'pin'):
            original = self.batch[key]
            self.batch[key] = 'bad'
            with self.assertRaises(ValueError):
                self.export()
            self.batch[key] = original
        self.day['recorded'] = '2026-12-24T09:15:00+08:00'
        with self.assertRaises(ValueError):
            self.export()

    def test_r5_floor_needs_both_classes_for_each_target(self):
        def gate(returns):
            rows = [dict(d='20261223', R1=None, R2=None, R4=None, R5=r <= -.08, net_return=r, reason='READY') for r in returns]
            return progress([], rows)['r5_count_floor_met']
        self.assertFalse(gate([-.08] * 5 + [.01] * 94))
        self.assertFalse(gate([-.08] * 4 + [.01] * 96))
        self.assertFalse(gate([-.08] * 5 + [0.] * 91 + [.01] * 4))
        self.assertTrue(gate([-.08] * 5 + [0.] * 90 + [.01] * 5))


if __name__ == '__main__':
    unittest.main()
