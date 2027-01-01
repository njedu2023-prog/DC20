"""Offline checks for full-pool shadow seats, independent of both public warnings."""
import base64
import gzip
import unittest

if __package__:
    from . import channel as channel, ledger as ledger, test_ledger as fixture
else:
    import channel
    import ledger
    import test_ledger as fixture


class TestFullTrials(unittest.TestCase):
    def setUp(self):
        self.case = fixture.TestLedger()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.calc()  # A, B, C all have four verified factors exactly at 2/3.
        self.args = self.case.args
        self.args.side = 'full'
        self.store = self.args.store
        self.day = dict(d=fixture.D, t=fixture.T, scheduled_exit=fixture.U, forward=True,
                        recorded='2026-12-21T20:30:00+08:00', decision='')
        codes = [fixture.A, fixture.C, *[f'{n:06}.SZ' for n in range(3, 13)], fixture.B]
        self.rows = [dict(**self.day, code=c, name=c, stage=2 if n == 1 else 3, promotion_rank=n,
                          rank=n, base_rank={2: 3, 3: 2}.get(n, n), state='PENDING')
                     for n, c in enumerate(codes, 1)]
        ledger.write_once(self.store / 'freeze/formal' / (fixture.D + '.json'), fixture.seed('formal'))

    def publish_pool(self, asof):
        body = ledger.encode(dict(side='full', asof=asof, model='full', days=[self.day], rows=self.rows))
        h = fixture.write(self.args.pool / 'latest.json', dict(version=1, asof=asof, sha256=ledger.sha(body),
                          payload=base64.b64encode(gzip.compress(body)).decode()))
        fixture.write(self.args.pool / 'audit.json',
                      dict(asof=asof, rows=len(self.rows), days=1, files={'latest.json': h}))

    def freeze(self):
        self.publish_pool(fixture.D)
        f = ledger.build(self.args, fixture.DAYS, fixture.NOW)
        ledger.write_once(self.store / 'freeze/full' / (fixture.D + '.json'), f)
        return f

    def fill(self, rank, sell, capacity='VERIFIED'):
        self.rows[rank - 1].update(state='SETTLED', capacity=capacity, entry_price=10, exit_price=sell,
                                   exit_date=fixture.U, known_date=fixture.U, **ledger.money(10, sell))

    def refresh(self):
        self.publish_pool(fixture.U)
        audit = ledger.indexes(self.args, fixture.DAYS, fixture.LATER)
        channel.validate(self.store)
        return audit

    def trial_path(self, rank):
        return self.store / f'trial{rank}/full' / (fixture.D + '.json')

    def test_final_ranks_cross_separately_and_never_turn_red(self):
        f = self.freeze()
        self.assertEqual([q['rank'] for q in f['candidates'] if q['flag']], [1])
        self.assertEqual({r['rank']: r['trial_id'] for r in f['candidates'] if 'trial_id' in r},
                         {2: 'X3-F2-v1', 13: 'X3-F13-v1'})
        self.assertEqual(ledger.one(f['candidates'], rank=2)['base_rank'], 3)
        audit = ledger.indexes(self.args, fixture.DAYS, fixture.NOW)
        for rank in (2, 13):
            a = audit['full_trials'][str(rank)]
            self.assertEqual((a['frozen'], a['eligible'], a['crossed']), (1, 1, 1))
            self.assertIsNone(a['marked']['precision'])
            self.assertFalse(self.trial_path(rank).exists())
        public = ledger.read(self.store / 'latest.json')[0]['rows']
        self.assertEqual([(r['side'], r['seat'], r['flag']) for r in public],
                         [('formal', 1, False), ('full', 1, True)])
        channel.validate(self.store)
        self.case.formal()
        self.args.side = 'formal'
        formal = ledger.build(self.args, fixture.DAYS, fixture.NOW)
        self.assertFalse(any('trial_id' in q for q in formal['candidates']))
        with self.assertRaises(ValueError):
            ledger.settle(self.args, formal, fixture.DAYS, fixture.LATER, trial=2)

    def test_original_controls_never_backdated_even_if_index_rehashed(self):
        old = fixture.seed('full')
        ledger.write_once(self.store / 'freeze/full' / (fixture.D + '.json'), old)
        audit = ledger.indexes(self.args, fixture.DAYS, fixture.NOW)
        a = audit['full_trials']['2']
        self.assertEqual((a['prior_controls'], a['frozen'], a['crossed']), (1, 0, 0))
        channel.validate(self.store)
        with self.assertRaises(ValueError):
            ledger.settle(self.args, old, fixture.DAYS, fixture.LATER, trial=2)
        data = ledger.read(self.store / 'training.json')[0]
        q = ledger.one(data['rows'], side='full', rank=2)
        self.assertNotIn('trial_result', q)
        q['trial_id'] = 'X3-F2-v1'
        audit['files']['training.json'] = fixture.write(self.store / 'training.json', data)
        fixture.write(self.store / 'audit.json', audit)
        with self.assertRaises(ValueError):
            channel.validate(self.store)

    def test_short_board_and_missing_pressure_do_not_promote_a_substitute(self):
        self.rows.pop()  # B still appears in the calculator, but has no final rank.
        self.rows[1]['code'], self.rows[2]['code'] = self.rows[2]['code'], self.rows[1]['code']
        self.freeze()
        self.fill(2, 9)
        trials = self.refresh()['full_trials']
        self.assertEqual(trials['13']['frozen'], 0)
        self.assertFalse(self.trial_path(13).exists())
        self.assertEqual(trials['2']['frozen'], 1)
        self.assertEqual(trials['2']['eligible'], 0)
        self.assertEqual(trials['2']['baseline']['n'], 0)
        self.assertEqual(trials['2']['unresolved'], [fixture.D])

    def test_separate_settlements_are_immutable_and_bound_to_their_seats(self):
        f = self.freeze()
        self.fill(1, 11)
        self.fill(2, 9)
        self.fill(13, 12)
        audit = self.refresh()
        self.assertEqual(audit['sides']['full']['marked']['precision'], 0)
        for rank, sell in ((2, 9), (13, 12)):
            s = audit['full_trials'][str(rank)]['marked']
            self.assertEqual((s['n'], s['hits'], s['delta_fen']), (1, int(sell < 10), -ledger.money(10, sell)['net_fen']))
            item = ledger.checked(self.trial_path(rank))
            self.assertEqual(item['frozen_sha256'], ledger.digest(f))
            self.assertEqual(item['code'], self.rows[rank-1]['code'])
        old = channel.validate(self.store)
        self.fill(2, 13)
        self.assertEqual(self.refresh()['full_trials'], audit['full_trials'])
        key = self.trial_path(2).relative_to(self.store).as_posix()
        with self.assertRaises(ValueError):
            channel.delta(old, {**old, key: 'changed'})
        item = dict(ledger.checked(self.trial_path(13)), rank=2)
        fixture.write(self.trial_path(13), dict(data=item, sha256=ledger.digest(item)))
        with self.assertRaises(ValueError):
            channel.validate(self.store)

    def test_mismatch_and_no_fill_keep_production_and_denominators_intact(self):
        self.freeze()
        self.fill(1, 9)
        self.rows[1].update(state='NO_FILL', capacity='INSUFFICIENT')
        self.rows[12]['code'] = '600003.SH'
        audit = self.refresh()
        self.assertEqual(audit['sides']['full']['marked']['hits'], 1)
        self.assertEqual(ledger.checked(self.trial_path(2))['result']['state'], 'NO_FILL')
        self.assertEqual(audit['full_trials']['13']['unresolved'], [fixture.D])
        self.assertFalse(self.trial_path(13).exists())
        for a in audit['full_trials'].values():
            self.assertEqual(a['marked']['n'], 0)
            self.assertIsNone(a['marked']['precision'])

    def test_only_verified_and_recomputed_exits_are_final(self):
        self.freeze()
        self.fill(2, 9, capacity='INSUFFICIENT')
        self.fill(13, 11)
        self.rows[12]['net_fen'] += 1
        trials = self.refresh()['full_trials']
        for rank in (2, 13):
            self.assertFalse(self.trial_path(rank).exists())
            self.assertEqual(trials[str(rank)]['unresolved'], [fixture.D])
            self.assertIsNone(trials[str(rank)]['marked']['precision'])
        self.fill(2, 9)
        self.fill(13, 11)
        self.rows[12]['exit_date'] = fixture.T
        trials = self.refresh()['full_trials']
        self.assertEqual(trials['2']['marked']['hits'], 1)
        self.assertEqual(trials['13']['marked']['n'], 0)
        self.assertFalse(self.trial_path(13).exists())
