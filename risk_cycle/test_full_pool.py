"""Point-in-time adapter checks, using only synthetic full-pool evidence."""
from pathlib import Path
import tempfile
import unittest

import full_pool as fp


D, T, U = '20261221', '20261222', '20261223'
STAMP = '2026-12-21T21:00:00+08:00'


class TestFullPool(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.day = dict(d=D, t=T, scheduled_exit=U, recorded=STAMP, forward=True, mode='前向冻结')
        self.info = dict(cutoff=U, sources={D: dict(recorded=STAMP, signal='b'*64)})
        self.seat = dict(side='full', d=D, seat=1, code='000001.SZ', stage=2,
                         eligible=True, flag=True, frozen_at=STAMP, recorded=STAMP, reason='triggered')
        self.candidates = []
        self.rows = []
        for n in (1, 2, 13):
            stock = dict(code=f'{n:06}.SZ', stage=2, rank=n, base_rank=n, promotion_rank=n)
            self.candidates.append(dict(**stock, verified=True, eligible=True, flag=n == 1, crossed=True,
                                        **{k: 2/3 for k in fp.PRESSURE}))
            self.rows.append(dict(**stock, **self.day, state='SETTLED', capacity='VERIFIED',
                net_fen=-34650, notional_fen=9900000, fee_fen=44550, shares=9900,
                known_date=U, exit_date=U, entry_price=10., exit_price=10.01))
        self.ui = dict(days=[self.day], rows=self.rows, model='full')
        self.state = {f'evidence/{U}.json': dict(asof=U, evidence=self.rows)}

    def write(self, path, value):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(fp.R.dump(value))
        return fp._hash(value)

    def seal(self, path, value):
        h = fp._hash(value)
        self.write(path, dict(data=value, sha256=h))
        return h

    def prepare(self, trials=True):
        if trials:
            for q in self.candidates[1:]:
                q['trial_id'] = fp.TRIALS[q['rank']]
        frozen = dict(**self.seat, model='X3', version=1, t=T, u=U, origin='online', candidates=self.candidates,
                      source=dict(day_sha256=fp._hash(self.day), model='full'))
        h = self.seal(f'freeze/full/{D}.json', frozen)
        self.training = []
        for q, row in zip(self.candidates, self.rows):
            result = dict(**row, strict=True, asof=U, evidence=dict(record_sha256=fp._hash(row)))
            v = dict(**q, d=D, t=T, u=U, side='full', frozen_sha256=h, origin='online', frozen_at=STAMP,
                     result=result if q['rank'] == 1 else None)
            if 'trial_id' in q:
                v['trial_result'] = result
                self.seal(f"trial{v['rank']}/full/{D}.json",
                          dict(d=D, side='full', model='X3', version=1, code=v['code'], rank=v['rank'],
                               trial_id=q['trial_id'], frozen_sha256=h, result=result))
            self.training.append(v)

    def load(self, cutoff=U):
        meta = dict(model='X3', version=1, actual_execution_claimed=False)
        hashes = {'latest.json': self.write('latest.json', dict(**meta, rows=[self.seat])),
                  'training.json': self.write('training.json', dict(**meta, rows=self.training))}
        self.write('audit.json', dict(**meta, files=hashes, rows=1, candidates=len(self.training)))
        out = {k: [] for k in fp.FEATURES}
        fp._x3_rows(self.root, self.ui, dict(self.info, cutoff=cutoff), self.state, out)
        return out

    def test_freeze_then_strict_outcome_per_seat(self):
        self.prepare()
        prior = self.load(T)
        now = self.load()
        for n in (1, 2, 13):
            first, final = prior[f'X3-{n}'][0], now[f'X3-{n}'][0]
            self.assertEqual(first['x'], [2/3]*4)
            self.assertTrue(first['base'])
            self.assertIsNone(first['known'])
            self.assertIsNone(first['net_fen'])
            self.assertIsNone(first['y'])
            self.assertEqual(final, dict(first, known=U, net_fen=-34650, y=1))
        self.training[0]['result']['capacity'] = 'UNKNOWN'
        with self.assertRaises(ValueError):
            self.load()

    def test_no_relabeling_old_controls_or_moving_original_stock(self):
        self.prepare(trials=False)
        out = self.load()
        self.assertEqual(out['X3-2'] + out['X3-13'], [])
        self.training[1]['trial_id'] = 'X3-F2-v1'
        with self.assertRaises(ValueError):
            self.load()
        self.training[1].pop('trial_id')
        self.rows[0]['rank'] = 3
        with self.assertRaises(ValueError):
            self.load()

    def test_rehashed_training_cannot_replace_trial_or_datestamp(self):
        self.prepare()
        self.training[2]['trial_result']['net_fen'] = 1
        with self.assertRaises(ValueError):
            self.load()
        self.training[2]['trial_result']['net_fen'] = -34650
        self.training[0]['frozen_at'] = '2026-12-22T09:30:00+08:00'
        with self.assertRaises(ValueError):
            self.load()

    def test_risk_uses_d_fields_only_and_correct_target_dates(self):
        q = dict(d=D, code=self.seat['code'], stage=2, first='09:25:00', last='09:35:00',
                 breaks=1, seal=5., turnover=10., gap=5., ret10=12., vol20=3., peers=4,
                 open=10., close=11., risk_grade=4, rank=1, score=-.01)
        x = fp._vector(q)
        self.assertEqual(len(x), len(fp.FEATURES['R5']))
        self.assertEqual(x, fp._vector(dict(q, tOpen=100., tClose=3., rank=13, score=10., risk_grade=1)))
        self.assertIsNone(fp._vector(dict(q, turnover=None)))
        y = dict(d=D, code=q['code'], t=T, known_date=U, R1=False, R2=True, R4=None, R5=False)
        out = {k: [] for k in fp.FEATURES}
        fp._risk_rows(dict(self.info, features=[q], labels=[y]), {'latest.json': self.ui}, out)
        for k, value, base, known in [('R1', 0, None, T), ('R2', 1, None, T),
                                      ('R4', None, None, None), ('R5', 0, True, U)]:
            r = out[k][0]
            self.assertEqual((r['y'], r['base'], r['known']), (value, base, known))
            self.assertEqual(r['net_fen'], -34650 if k == 'R5' else None)
