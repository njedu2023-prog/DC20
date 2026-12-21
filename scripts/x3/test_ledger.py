"""Synthetic edge cases and two original, sealed X3 observations. No network."""
import argparse
import base64
import csv
import gzip
import io
import shutil
import tempfile
import unittest
from pathlib import Path

if __package__:
    from . import ledger as l
else:
    import ledger as l

D, T, U = '20261221', '20261222', '20261223'
DAYS = ['20261216', '20261217', '20261218', D, T, U, '20261224']
NOW = l.instant('2026-12-21T23:50:00+08:00')
LATER = l.instant('2026-12-23T20:00:00+08:00')
A, B, C = '603360.SH', '002724.SZ', '000573.SZ'


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = payload if isinstance(payload, bytes) else l.encode(payload)
    path.write_bytes(raw)
    return l.sha(raw)


def seed(side):
    return l.checked(l.HERE / 'bootstrap/freeze' / side / (D + '.json'))


class TestLedger(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.args = argparse.Namespace(root=root, day=D, side='formal', store=root / 'store', pool=root / 'pool',
                                       market_root=None, calc=root / 'calc', calendar=root / 'cal.csv')
        self.base = root / l.BASE

    def calc(self):
        web = seed('formal')['evidence']
        raw = io.StringIO()
        fields = ['d', 'code', 'stage', 'verified', 'eligible', 'flag', 'reason', *l.FACTORS]
        writer = csv.DictWriter(raw, fieldnames=fields)
        writer.writeheader()
        for code in (A, B, C):
            writer.writerow(dict(d=D, code=code, stage=2 if code == A else 3, verified=1, eligible=1, flag=1,
                                 reason='evaluated', **{k: 2 / 3 for k in l.FACTORS}))
        h = write(self.args.calc / (D + '.csv'), raw.getvalue().encode())
        cal_hash = write(self.args.calendar, b'calendar-fixture')
        today = dict(web['session'], candidates=3)
        audit = dict(d=int(D), through=20261216, csv_sha256=h, calendar_sha256=cal_hash,
                     asof_bj=web['asof_bj'], calculator_sha256=web['calculator_sha256'],
                     seed_sha256=web['seed_sha256'], rows=3, eligible=3, flags=3,
                     sessions=[{'d': 20261217}, {'d': 20261218}, today])
        write(self.args.calc / (D + '.json'), audit)

    def formal(self, codes=(A, C, B), ranks=(A, B, C)):
        rc = dict(signal_date=D, model_id='hunter1_rc25_v1', final_codes=list(codes),
                  decision='CONFIRMED_THIRD' if ranks else 'INSUFFICIENT_POOL',
                  frozen_at_utc='2026-12-21T12:00:00Z')
        rows = [dict(ts_code=c, candidate_rank=i) for i, c in enumerate(ranks, 1)]
        original = [dict(ts_code=c, promotion_rank=i, board_stage=2 if c == A else 3, name=c)
                    for i, c in enumerate((A, B, C), 1)]
        binding = dict(signal_date=D, p0_file_sha256='f' * 64, snapshot_file_sha256='e' * 64)
        day = dict(**binding, rc25=rc, exec_date=T, exit_date=U, candidate_count=len(rows), rows=rows,
                   original_rows=original, status='FROZEN_FORMAL_PROFIT_FORWARD_VALIDATION',
                   model_canonical_sha256='a' * 64, shadow_notional_cny=100000, round_trip_cost_rate=.0045,
                   actual_execution_claimed=False, entry_policy_id='entry', exit_policy_id='exit')
        h = write(self.base / f'day_{D}.json', day)
        write(self.base / 'index.json', dict(days=[dict(**binding, sha256=h, path=str(l.BASE / f'day_{D}.json'))]))

    def pool(self, code=A, forward=True, settled=False, net=-126360):
        day = dict(d=D, t=T, scheduled_exit=U, forward=forward, recorded='2026-12-21T20:30:00+08:00', decision='')
        row = dict(**day, rank=1, base_rank=1, stage=2, code=code, name='stock', promotion_rank=7, state='PENDING')
        if settled:
            row.update(state='SETTLED', capacity='VERIFIED', entry_price=111.0, exit_price=109.92, exit_date=U,
                       known_date=U, shares=800, fee_fen=39960, notional_fen=8880000, net_fen=net)
        asof = U if settled else D
        body = l.encode(dict(side='full', asof=asof, model='full', days=[day], rows=[row]))
        h = write(self.args.pool / 'latest.json', dict(version=1, sha256=l.sha(body), asof=asof,
                    payload=base64.b64encode(gzip.compress(body)).decode()))
        write(self.args.pool / 'audit.json', dict(asof=asof, rows=1, days=1, files={'latest.json': h}))

    def test_preexisting_freezes_and_repeat(self):
        shutil.copytree(l.HERE / 'bootstrap/freeze', self.args.store / 'freeze')
        first = l.indexes(self.args, DAYS, NOW)
        self.assertEqual(first, l.indexes(self.args, DAYS, NOW))
        self.assertEqual((first['rows'], first['candidates'], first['unique_stock_days']), (2, 16, 1))
        self.assertFalse(first['gaps'])
        for side in l.SIDES:
            f = seed(side)
            origin = f['imported']['archive_data']
            self.assertEqual(l.digest(origin), f['imported']['archive_data_sha256'])
            self.assertEqual((f['code'], f['frozen_at'], f['eligible'], f['flag']), (A, origin['stamp'], True, False))
            self.assertEqual(first['sides'][side]['pending'], 1)
            self.assertIsNone(first['sides'][side]['marked']['precision'])

    def test_red_only_for_final_first_and_rank_binding(self):
        self.formal()
        self.calc()
        f = l.build(self.args, DAYS, NOW)
        self.assertEqual([r['code'] for r in f['candidates'] if r['flag']], [A])
        self.assertEqual(f['reason'], 'triggered')
        self.assertEqual(l.one(f['candidates'], rank=2)['base_rank'], 3)
        self.assertEqual(l.one(f['candidates'], rank=3)['base_rank'], 2)
        self.formal(codes=(B, C, A))
        with self.assertRaises(ValueError):
            l.build(self.args, DAYS, NOW)

    def test_no_rank_not_substituted(self):
        self.formal((), ())
        self.calc()
        f = l.build(self.args, DAYS, NOW)
        self.assertEqual(f['reason'], 'no_seat')
        self.assertFalse(any(r['flag'] for r in f['candidates']))
        l.write_once(self.args.store / 'no_seat/formal' / (D + '.json'), f)
        audit = l.indexes(self.args, DAYS, NOW)
        self.assertEqual(audit['rows'], 0)
        self.assertEqual(audit['sides']['formal']['no_seat'], [D])

    def test_no_backdating_or_unverified_claim(self):
        self.formal()
        self.calc()
        with self.assertRaises(ValueError):
            l.build(self.args, DAYS, l.instant('2026-12-22T00:00:00+08:00'))
        with self.assertRaises(ValueError):
            l.build(self.args, DAYS, l.instant('2026-12-21T14:59:00+08:00'))
        with self.assertRaises(ValueError):
            l.build(self.args, DAYS[:4] + [U], NOW)
        write(self.args.calc / (D + '.csv'), b'changed')
        with self.assertRaises(ValueError):
            l.build(self.args, DAYS, NOW)

    def test_bad_evidence_and_missing_factor(self):
        session = seed('formal')['evidence']['session']
        row = dict(seed('formal')['imported']['archive_data']['signal'])
        with self.assertRaises(ValueError):
            l.pressure(dict(row, flag='1'), session)
        with self.assertRaises(ValueError):
            l.pressure(row, dict(session, inputs={}))
        with self.assertRaises(ValueError):
            l.pressure(dict(row, night='NaN'), session)
        missing = l.pressure(dict(row, stock='', eligible='0', reason='unavailable_stock'), session)
        self.assertFalse(missing['eligible'] or missing['crossed'])

    def test_immutable_and_checksum(self):
        path = self.args.store / 'x.json'
        l.write_once(path, {'ok': 1})
        with self.assertRaises(FileExistsError):
            l.write_once(path, {'ok': 2})
        write(path, path.read_bytes().replace(b'"ok":1', b'"ok":2'))
        with self.assertRaises(ValueError):
            l.checked(path)

    def test_pool_replay_and_changed_seat_rejected(self):
        self.calc()
        self.args.side = 'full'
        self.pool(forward=False)
        with self.assertRaises(ValueError):
            l.build(self.args, DAYS, NOW)
        self.pool()
        f = l.build(self.args, DAYS, NOW)
        self.pool(B, settled=True)
        with self.assertRaises(ValueError):
            l.pool_result(self.args, f)
        self.pool(settled=True, net=-1)
        with self.assertRaises(ValueError):
            l.pool_result(self.args, f)
        self.pool(settled=True)
        row = l.settle(self.args, f, DAYS, LATER)
        self.assertTrue(row['strict'])
        self.pool(settled=True, net=-1)
        self.assertEqual(l.settle(self.args, f, DAYS, LATER), row)
        self.assertEqual(l.stats([row])['delta_fen'], 126360)

    def test_unknown_capacity_and_no_fill_are_not_hits(self):
        f = seed('formal')
        row = dict(state='SETTLED', asof=U, known_date=U, exit_date=U, capacity='UNKNOWN',
                   entry_price=111, exit_price=109.92)
        unverified = l.verify_result(f, row, DAYS, LATER)
        self.assertFalse(unverified['strict'])
        self.assertEqual(unverified['net_fen'], -126360)
        no_fill = l.verify_result(f, dict(row, state='NO_FILL', exit_date=None, exit_price=None), DAYS, LATER)
        self.assertIsNone(no_fill['net_fen'])
        self.assertIsNone(l.stats([unverified, no_fill])['delta_fen'])
        with self.assertRaises(ValueError):
            l.verify_result(f, dict(row, exit_date=T), DAYS, LATER)
        with self.assertRaises(ValueError):
            l.verify_result(f, row, DAYS, NOW)

    def test_budget_includes_fees(self):
        self.assertEqual(l.money(10, 10)['shares'], 9900)
        self.assertEqual(l.money(111, 109.92)['net_fen'], -126360)
        with self.assertRaises(ValueError):
            l.money(1.001, 2)

    def test_formal_same_stock_reconciliation(self):
        self.formal()
        self.calc()
        f = l.build(self.args, DAYS, NOW)
        row = dict(slot=1, candidate_rank=1, ts_code=A, signal_date=D, exec_date=T, exit_date=U,
                   status='SETTLED_1000_LIMIT_HOLD_MINUTE_PROXY', snapshot_file_sha256='e' * 64,
                   entry_price=111, exit_price=109.92, actual_exit_date=U, label_available_date=U, proxy_fill=1,
                   entry_price_source='TUSHARE_STK_AUCTION', terminal_economic_source_sha256='d' * 64)
        summary = dict(schema_version='dc20_candidate_formal_shadow_summary_v1', as_of_date=U,
                       actual_execution_claimed=False, test_only=False, model_canonical_sha256='a' * 64,
                       round_trip_cost_rate=.0045, shadow_notional_cny=100000, entry_policy_id='entry',
                       exit_policy_id='exit', groups={'candidate_top1': {'daily_sequence': [row]}})
        write(self.base / 'summary.json', summary)
        self.assertFalse(l.settle(self.args, f, DAYS, LATER)['strict'])
        market = self.args.root / 'data/market/raw' / T[:4] / T
        source = {'daily': f'trade_date,ts_code,open,pre_close\n{T},{A},111,110\n',
                  'stk_auction': f'trade_date,ts_code,price,vol,amount\n{T},{A},111,100000,11100000\n'}
        files = [dict(name=k, success=True, sha256=write(market / (k+'.csv'), v.encode()))
                 for k, v in source.items()]
        write(market / '_sync_meta.json', dict(trade_date=T, resolved_trade_date=T, files=files))
        self.assertTrue(l.settle(self.args, f, DAYS, LATER)['strict'])
        row['ts_code'] = B
        write(self.base / 'summary.json', summary)
        with self.assertRaises(ValueError):
            l.formal_result(self.args, f)


if __name__ == '__main__':
    unittest.main()
