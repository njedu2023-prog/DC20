"""Offline regression checks for the two independent X3 handoffs."""
import subprocess
import unittest
from datetime import timedelta
from unittest.mock import patch

if __package__:
    from . import daily as D
else:
    import daily as D

DAY = '20261223'
DATES = ['20261224', '20261225']
CLOCK = D.L.close(DAY) + timedelta(hours=6)


class Handoff(unittest.TestCase):
    def collect(self, states, upcoming=DATES, bad_writer=None):
        operations = []

        def ready(side, d, dates, clock):
            self.assertEqual((d, dates), (DAY, DATES))
            if states[side] == 'waiting':
                raise FileNotFoundError
            if states[side] == 'bad':
                raise ValueError
            self.assertEqual(states[side], 'ready')
            return {'code': side}

        def execute(script, *args):
            key = 'engine' if script == 'engine.py' else args[args.index('--side')+1]
            operations.append(key)
            if key == bad_writer:
                raise subprocess.CalledProcessError(1, script)

        with patch.object(D, 'signed', lambda s, d: states[s] == 'signed'), \
                patch.object(D, 'verified_seat', ready), patch.object(D, 'report'), \
                patch.object(D, 'run', execute):
            D.observe(DAY, upcoming, [])
        return operations

    def test_either_version_can_arrive_first(self):
        for side, other in (('formal', 'full'), ('full', 'formal')):
            for state in ('waiting', 'bad', 'signed'):
                self.assertEqual(self.collect({side: 'ready', other: state}), ['engine', side])

    def test_shared_calculation_independent_ledgers(self):
        states = dict(formal='ready', full='ready')
        self.assertEqual(self.collect(states), ['engine', 'formal', 'full'])
        self.assertEqual(self.collect(states, bad_writer='formal'), ['engine', 'formal', 'full'])
        self.assertEqual(self.collect(states, bad_writer='engine'), ['engine'])

    def test_early_repeat_and_calendar_gap_do_not_compute(self):
        for state in ('waiting', 'bad', 'signed'):
            self.assertEqual(self.collect(dict(formal=state, full=state)), [])
        self.assertEqual(self.collect(dict(formal='ready', full='ready'), DATES[:1]), [])

    def setUp(self):
        self.seat = dict(t=DATES[0], u=DATES[1], recorded='2026-12-23T19:30:00+08:00')
        self.rows = [dict(code=str(n), promotion_rank=n, base_rank=n, rank=n) for n in (1, 2, 3)]
        self.source = dict(model='Ridge RC25', snapshot_sha256='snapshot')
        self.files = {
            'audit.json': dict(d=DAY),
            'primary_d_runtime_index.json': dict(latest_signal_date=DAY, latest_three_rank_json_sha256='p0'),
            'index.json': dict(enabled=True, latest_signal_date=DAY,
                               days=[dict(signal_date=DAY, p0_file_sha256='p0')]),
            'three_rank_top10_' + DAY + '.json': dict(signal_date=DAY, exec_date=DATES[0], exit_date=DATES[1],
                models=dict(promotion=dict(status='READY')),
                rows=[dict(ts_code=str(n), promotion_rank=n) for n in (1, 2, 3)]),
            'day_' + DAY + '.json': dict(rc25=dict(ridge_snapshot_sha256='snapshot'))}

    def verify(self, side, clock=CLOCK):
        with patch.object(D.L, 'select_source', return_value=(self.seat, self.rows, self.source)), \
                patch.object(D.L, 'read', lambda p: (self.files[p.name], 'p0')):
            return D.verified_seat(side, DAY, DATES, clock)

    def test_formal_requires_matching_promotion_and_snapshot(self):
        self.assertEqual(self.verify('formal'), self.seat)
        self.files['index.json']['days'][0]['p0_file_sha256'] = 'old'
        with self.assertRaises(ValueError):
            self.verify('formal')
        self.files['index.json']['days'][0]['p0_file_sha256'] = 'p0'
        self.source['snapshot_sha256'] = 'old'
        with self.assertRaises(ValueError):
            self.verify('formal')

    def test_full_has_own_ridge_and_final_seats(self):
        self.assertEqual(self.verify('full'), self.seat)
        self.rows[1]['rank'], self.rows[2]['rank'] = 3, 2
        self.assertEqual(self.verify('full'), self.seat)
        self.rows[0]['rank'], self.rows[2]['rank'] = 2, 1
        with self.assertRaises(ValueError):
            self.verify('full')
        self.files['audit.json']['d'] = '20261222'
        with self.assertRaises(FileNotFoundError):
            self.verify('full')

    def test_no_future_freeze_wrong_calendar_or_backdating(self):
        for side in D.L.SIDES:
            for clock in (D.L.close(DAY), CLOCK + timedelta(days=1)):
                with self.assertRaises(ValueError):
                    self.verify(side, clock)
            self.seat['t'] = '20261225'
            with self.assertRaises(ValueError):
                self.verify(side)
            self.seat['t'] = DATES[0]
            self.rows[0]['promotion_rank'] = 2
            with self.assertRaises(ValueError):
                self.verify(side)
            self.rows[0]['promotion_rank'] = 1


if __name__ == '__main__':
    unittest.main()
