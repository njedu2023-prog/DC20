"""Offline checks of the edition-specific forward simulation ledger."""
from copy import deepcopy
from unittest import TestCase

from scripts.dc20_exit import core, ledger

D, T, U, NEXT, LAST = '20261217', '20261218', '20261221', '20261222', '20261223'
CODE = '600000.SH'


def plan(hold=False, side='formal'):
    kind = 'HOLD' if hold else 'ACTIVE'
    r = dict(code=CODE, rank=1, shares=9900, close_fen=1000, entry_fen=1000,
             prices_fen=[1050, 1040, 1030], active=not hold, state=kind,
             check='BASE' if hold else 'PENDING', capacity='VERIFIED', result=None,
             category='偏强' if hold else '普通')
    day = dict(d=D, t=T, u=U, side=side, frozen_at='2026-12-18T22:00:00+08:00',
               model_sha256='1'*64, rows={CODE: r})
    day['plan_sha256'] = core.lock_hash(day)
    return day


def session(date=U, prev=1000, px=1000):
    return dict(date=date, code=CODE, pre_close=prev, close=px, up=(110*prev+50)//100,
                down=(90*prev+50)//100, bars=[[px, px, px, px, 2_000_000] for _ in range(240)])


class Market:
    def __init__(self, *sessions):
        self.data = {(s['date'], s['code']): s for s in sessions}
        self.calls = []

    def calendar(self, start, end):
        return [x for x in [D, T, U, NEXT, LAST] if start <= x <= end]

    def session(self, date, code):
        self.calls.append((date, code))
        return self.data[date, code]


class ExitLedger(TestCase):
    def test_stress_labels_only_affect_the_first_session_receipt(self):
        d, s = plan(), session()
        for j in (0, 8, 20):
            s['bars'][j] = [1000, 1080, 1000, 1000, 1_980_000]
            s['bars'][j + 1] = [1000, 1070, 1000, 1000, 1_979_999]
            s['bars'][j + 2] = [1000, 1060, 1000, 1000, 1_980_000]
        s['bars'][8][-1] -= 1
        s['bars'][20][1] = 1050
        hit = core.fill(d['rows'][CODE], s)
        entries = ledger.update(d, None, Market(s), core.at(U, 20))
        v = entries[CODE]
        self.assertEqual(hit, d['rows'][CODE]['result'])
        self.assertEqual(v['combo']['net_fen'], hit['net_fen'])
        self.assertEqual(v['thresholds'], [1079, 1079, 1069])
        self.assertNotIn('stress', v)
        self.assertEqual(v['sessions'][U]['stress'], {
            'volume_0_5pct': [1079, 1059, 1059],
            'delay_1m': [1069, 1069, 1069],
            'both': [1059, 1059, 1059]})
        for invalid in ([1060, 1060, 1059], [1079, 1080, 1059], [1, 1, 1], [], [True]*3):
            bad = deepcopy(entries)
            bad[CODE]['sessions'][U]['stress']['both'] = invalid
            with self.assertRaisesRegex(ValueError, 'STRESS'):
                ledger.validate(d, bad)

    def test_delayed_break_bar_cuts_off_later_limits(self):
        d, s = plan(hold=True), session()
        s['bars'][7] = [1100]*4 + [10]
        s['bars'][8] = [1080, 1100, 1060, 1080, 2_000_000]
        s['bars'][9] = [1090]*4 + [2_000_000]
        v = ledger.update(d, None, Market(s), core.at(U, 18))[CODE]
        self.assertEqual(v['sessions'][U]['stress'], {
            'volume_0_5pct': [999, 1099, 0],
            'delay_1m': [999, 0, 0],
            'both': [999, 0, 0]})
        self.assertEqual(v['base']['minute'], '09:39')
        self.assertEqual(v['combo'], v['base'])
        # The historical bootstrap does not carry a sessions dictionary.
        scratch = {}
        ledger._limits(d['rows'][CODE], scratch, s, None, None)
        self.assertEqual(scratch, {'thresholds': [999, 1099, 0]})

    def test_clock_and_finality(self):
        d, s = plan(), session()
        s['bars'][7] = [1000, 1050, 1000, 1000, 990000]
        s['bars'][8] = [1000, 1041, 1000, 1000, 989999]
        s['bars'][9] = [1000, 1041, 1000, 1000, 990000]
        s['bars'][20] = [1000, 1070, 1000, 1000, 2000000]
        m = Market(s)
        old = ledger.update(d, None, m, core.at(U, 14))
        self.assertFalse(m.calls)
        self.assertIsNone(old[CODE]['thresholds'])
        self.assertIsNone(old[CODE]['known_date'])
        closed = ledger.update(d, old, m, core.at(U, 15))
        v = closed[CODE]
        self.assertEqual(v['state'], 'SETTLED')
        self.assertEqual(v['known_date'], U)
        self.assertEqual(v['thresholds'], [1049, 1040, 1069])
        self.assertEqual(v['combo']['minute'], '09:39')
        self.assertEqual(v['combo']['fee_fen'], 44550)
        self.assertEqual(v['combo']['net_fen'], 40*9900-44550)
        self.assertEqual(v['combo']['net_return'], .0355)
        self.assertEqual(v['base']['net_fen'], -44550)
        self.assertEqual(v['fixed']['minute'], '10:00')
        self.assertEqual(v['base'], v['fixed'])
        self.assertEqual(old[CODE]['sessions'], {})
        self.assertEqual(closed, ledger.update(d, closed, None, core.at(NEXT, 18)))
        tampered = deepcopy(closed)
        tampered[CODE]['base']['net_fen'] += 1
        with self.assertRaises(ValueError):
            ledger.validate(d, tampered)
        with self.assertRaises(ValueError):
            ledger.transition(closed, tampered)
        with self.assertRaises(ValueError):
            ledger.validate(plan(side='full'), closed)

    def test_late_hold_and_chain(self):
        d = plan()
        m = Market(session(U, px=1100), session(NEXT, prev=1100, px=1080))
        a = ledger.update(d, None, m, core.at(U, 20))
        v = a[CODE]
        self.assertEqual(v['state'], 'PENDING')
        self.assertEqual(v['combo']['sell_fen'], 1050)
        self.assertEqual(v['fixed']['sell_fen'], 1100)
        self.assertIsNone(v['base'])
        self.assertIsNone(v['known_date'])
        del m.data[U, CODE]
        b = ledger.update(d, a, m, core.at(NEXT, 18))
        self.assertEqual(b[CODE]['known_date'], NEXT)
        self.assertEqual(b[CODE]['base']['minute'], '10:00')
        self.assertEqual(b[CODE]['base']['sell_fen'], 1080)
        self.assertEqual(b[CODE]['combo'], v['combo'])
        self.assertNotIn('stress', b[CODE]['sessions'][NEXT])
        self.assertEqual(m.calls, [(U, CODE), (NEXT, CODE)])
        self.assertEqual(d['rows'][CODE]['check'], 'HIT')

    def test_break_terminates_orders_if_volume_too_small(self):
        d, s = plan(), session()
        s['bars'][1] = [1100, 1100, 1100, 1100, 100]
        s['bars'][2] = [1050, 1100, 1040, 1050, 100]
        s['bars'][3] = [1020, 1100, 1020, 1020, 4_000_000]
        v = ledger.update(d, None, Market(s), core.at(U, 21))[CODE]
        self.assertEqual(v['thresholds'], [999, 0, 0])
        self.assertEqual(d['rows'][CODE]['check'], 'MISS')
        self.assertEqual(v['combo'], v['base'])
        self.assertEqual(v['base']['sell_fen'], 1020)
        self.assertEqual(v['base']['minute'], '09:33')
        self.assertEqual(v['fixed']['sell_fen'], 1000)

    def test_hold_protection_and_pending_sell_cross_day(self):
        d, s = plan(hold=True), session(U, px=1100)
        s['bars'][-1] = [1100, 1100, 1070, 1100, 100]
        m = Market(s, session(NEXT, prev=1100, px=990), session(LAST, prev=990, px=1000))
        v = ledger.update(d, None, m, core.at(LAST, 18))[CODE]
        self.assertEqual(v['fixed']['date'], U)
        self.assertEqual(v['base']['date'], LAST)
        self.assertEqual(v['base']['minute'], '09:30')
        self.assertEqual(v['base']['reason'], 'LIMIT_UP_BREAK')
        self.assertEqual(v['base'], v['combo'])
        self.assertEqual(v['thresholds'], [1099]*3)
        self.assertEqual(len(v['sessions']), 3)

    def test_calendar_and_data_gaps(self):
        d = plan()
        altered = session(prev=1001)
        m = Market(altered, session(NEXT))
        review = ledger.update(d, None, m, core.at(NEXT, 20))
        self.assertEqual(m.calls, [(U, CODE)])
        self.assertEqual(review[CODE]['review'], 'PRICE_BASIS_CHANGED')
        self.assertEqual(d['rows'][CODE]['check'], 'REVIEW')
        self.assertIsNone(review[CODE]['combo'])
        b = ledger.update(d, review, Market(session()), core.at(NEXT, 22))
        self.assertEqual(b[CODE]['known_date'], NEXT)
        self.assertEqual(b[CODE]['combo']['date'], U)
        self.assertEqual(d['rows'][CODE]['check'], 'MISS')
        c = ledger.update(d, None, Market(session(px=1020)), core.at(NEXT, 22))
        self.assertEqual(c[CODE]['state'], 'REVIEW')
        self.assertEqual(c[CODE]['review'], 'PREVIOUS_CHECK_CHANGED')
        m.calendar = lambda *_: [D, U, NEXT]
        self.assertEqual(ledger.update(plan(), None, m, core.at(NEXT, 20))[CODE]['review'],
                         'CALENDAR_GAP')

    def test_suspension_only_with_proof(self):
        class Suspended(Market):
            def session(self, date, code):
                if date == U:
                    raise ValueError('NO_DAILY_VOLUME')
                return super().session(date, code)

            def _table(self, date, api):
                if api == 'daily':
                    return {CODE: dict(open=10, high=10, low=10, close=10, pre_close=10, vol=0)}
                return {CODE: dict(up_limit=11, down_limit=9)}
        d = plan()
        v = ledger.update(d, None, Suspended(session(NEXT)), core.at(NEXT, 18))[CODE]
        self.assertEqual(v['thresholds'], [0]*3)
        self.assertTrue(v['sessions'][U]['suspended'])
        self.assertTrue(all(arr == [0, 0, 0] for arr in v['sessions'][U]['stress'].values()))
        self.assertEqual(v['base']['date'], NEXT)
        self.assertEqual(v['fixed']['minute'], '10:00')
        self.assertEqual(v['combo'], v['base'])
        self.assertEqual(d['rows'][CODE]['check'], 'MISS')
        missing = ledger.update(plan(), None, Market(session(NEXT)), core.at(NEXT, 18))
        self.assertEqual(missing[CODE]['state'], 'REVIEW')

    def test_unverified_capacity_and_missing(self):
        for state in ('UNKNOWN', 'NO_FILL', 'MISSING'):
            d = plan()
            d['rows'][CODE].update(state=state, active=False, check='BASE', shares=0)
            d['plan_sha256'] = core.lock_hash(d)
            v = ledger.update(d, None, None, core.at(U, 23))[CODE]
            self.assertEqual(v['state'], 'NO_FILL' if state == 'NO_FILL' else 'UNKNOWN')
            self.assertIsNone(v['combo'])
            self.assertIsNone(v['thresholds'])
