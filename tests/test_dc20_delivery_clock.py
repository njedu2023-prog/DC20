import datetime as dt
import json
import unittest

from scripts.check_dc20_delivery_clock import BJ, BASE, PROFIT, session, due_gaps, digest, check_chain


def window(day=21, hour=21, minute=0, missing=None):
    rows = [dict(exchange='SSE', cal_date=f'202612{i:02d}', is_open=str(int(i not in (19,20))))
            for i in range(17,25) if i != missing]
    return session(rows, dt.datetime(2026,12,day,hour,minute,tzinfo=BJ))


def example(codes, decision=None, final=None):
    d,t,u = window()
    dates = dict(signal_date=d,exec_date=t,exit_date=u)
    p0 = BASE+'three_rank_top10_'+d+'.json'
    day = PROFIT+'day_'+d+'.json'
    data = {}
    def put(path, **doc):
        data[path] = json.dumps(doc).encode()
        return digest(data[path])
    rows = [dict(ts_code=code) for code in codes]
    p0_hash = put(p0, **dates, rows=rows)
    put(BASE+'primary_d_runtime_index.json',latest_signal_date=d,latest_exec_date=t,
        latest_exit_date=u,latest_three_rank_json_url=p0,latest_three_rank_json_sha256=p0_hash)
    link = dict(signal_date=d,snapshot_file_sha256='s',p0_file_sha256=p0_hash)
    day_hash = put(day, **link, exec_date=t, exit_date=u, rows=rows,candidate_count=len(rows),
                   rc25=dict(signal_date=d,ridge_snapshot_sha256='s',model_id='hunter1_rc25_v1',
                             decision=decision or ('INSUFFICIENT_POOL' if len(codes)<3 else 'KEEP_SECOND'),
                             final_codes=codes if final is None else final))
    put(PROFIT+'index.json', latest_signal_date=d,enabled=True,
        days=[dict(path=day,sha256=day_hash,**link)])
    put(PROFIT+'summary.json',as_of_date=d,published_signal_dates=[d],
        groups={key:dict(daily_sequence=[]) for key in ('candidate_top1','candidate_top2')})
    put('revision.json',signal_date=d,primary_d_status='READY')
    return data


class DeliveryClockTest(unittest.TestCase):
    def test_monday_and_friday(self):
        self.assertEqual(window(21,8), ('20261218','20261221','20261222'))
        self.assertEqual(window(18,23), window(21,8))
        self.assertIsNone(window(20))

    def test_no_early_check(self):
        self.assertIsNone(window(21,20,49))
        self.assertEqual(window(21,20,50), ('20261221','20261222','20261223'))

    def test_calendar_integrity(self):
        for day, missing in [(23,None),(21,22),(18,19),(25,None)]:
            with self.assertRaises(ValueError):
                window(day,missing=missing)

    def test_correct_empty_and_short_lists(self):
        for codes in ([], ['A'], ['A','B']):
            data = example(codes)
            self.assertEqual(check_chain(data.__getitem__,window(),data.__getitem__)['final_seats'],codes)

    def test_exact_seat_order(self):
        codes = ['A','B','C','D']
        switched = ['A','C','B','D']
        for decision, final in [('CONFIRMED_THIRD', switched), ('FALLBACK_D', codes), ('KEEP_SECOND', codes)]:
            data = example(codes,decision,final)
            self.assertEqual(check_chain(data.__getitem__,window(),data.__getitem__)['final_seats'],final[:2])
        for decision, final in [('CONFIRMED_THIRD',codes),('KEEP_SECOND',switched),('FALLBACK_D',switched)]:
            data = example(codes,decision,final)
            with self.assertRaisesRegex(ValueError,'RC25 seat mismatch'):
                check_chain(data.__getitem__,window(),data.__getitem__)

    def test_stale_page(self):
        data = example(['A'])
        page = dict(data)
        page[PROFIT+'summary.json'] = b'{}'
        with self.assertRaisesRegex(ValueError,'public bytes'):
            check_chain(data.__getitem__,window(),page.__getitem__)

    def test_mixed_daily_receipts(self):
        data = example(['A'])
        data[PROFIT+'day_20261221.json'] += b' '
        with self.assertRaisesRegex(ValueError,'day digest'):
            check_chain(data.__getitem__,window(),data.__getitem__)

    def test_late_settlement_and_hold(self):
        def row(day, status, asof):
            return dict(signal_date=day,exec_date='20261218',exit_date='20261221',
                        slot=1,ledger_as_of_date=asof,status=status)
        group = dict(daily_sequence=[row('20261217','PENDING_T1','20261218'),
                                     row('20261216','PENDING_T1','20261221')])
        summary = dict(groups=dict(candidate_top1=group,candidate_top2=dict(daily_sequence=[])))
        self.assertEqual(due_gaps(summary,'20261221'),[('20261217',1,'PENDING_T1')])
        self.assertEqual(due_gaps(summary,'20261218'),[])
