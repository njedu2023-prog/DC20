"""No network. Validate minute identity, units, market coverage and per-stock isolation."""
import copy
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dc20_exit import features
from dc20_exit.core import freeze, check_day
from dc20_exit.inference import predict


D, T, U = "20261217", "20261218", "20261221"
CODE, SECOND = "600000.SH", "600001.SH"


def make_bars(code):
    return [dict(ts_code=code, trade_time="2026-12-18 " + f"{i//60:02d}:{i%60:02d}:00",
                 open=11., high=11.2, low=10.85, close=11., vol=10000, amount=110000)
            for i in (*range(570,691),*range(781,901))]


class TestFeatures(unittest.TestCase):
    def setUp(self):
        self.bars = {c: make_bars(c) for c in (CODE, SECOND)}
        self.called = []

        def stub(api, p, fields):
            self.called.append((api, p))
            if api == "trade_cal":
                first = features.date_value(p["start_date"])
                last = features.date_value(p["end_date"])
                labels = [first + timedelta(days=i) for i in range((last-first).days+1)]
                return [dict(cal_date=x.strftime("%Y%m%d"), exchange="SSE", is_open=int(x.weekday()<5))
                        for x in labels]
            if api == "stk_mins":
                self.assertEqual(p["start_date"], "2026-12-18 09:30:00")
                return list(reversed(self.bars[p["ts_code"]]))
            self.fail(api)

        self.client = features.Market(query=stub)
        self.codes = ["%s%03d.SH" % (p,i) for p in ("600","601","603") for i in range(901)]
        self.sources = [dict(code=c,stage=2,rank=i) for i,c in enumerate((CODE,SECOND))]
        self.dates = self.client.calendar("20261014", U)
        stock = dict(open=10.4,close=11.,pre_close=10.,high=11.,low=10.,vol=24000,amount=26000)
        traded = dict(open=11.,close=11.,pre_close=11.,high=11.2,low=10.85,vol=24100,amount=26600)
        limits = dict(up_limit=11., down_limit=9.)
        limits2 = dict(up_limit=12.1,down_limit=9.9)
        tb = self.client._tables
        for day in self.dates[-25:-1]:
            tb[day,"daily"] = dict.fromkeys(self.codes, traded if day==T else stock)
            tb[day,"stk_limit"] = dict.fromkeys(self.codes, limits2 if day==T else limits)
            tb[day,"daily_basic"] = dict.fromkeys(self.codes,dict(turnover_rate=15.7))
            tb[day,"limit_list_d"] = {} if day==T else dict.fromkeys(self.codes,dict(
                fd_amount=110000,open_times=0,first_time=92500,last_time=92500))
            tb[day,"moneyflow"] = dict.fromkeys(self.codes,dict(
                net_mf_amount=200,buy_lg_amount=65,buy_elg_amount=35,sell_lg_amount=55,sell_elg_amount=55))
        tb[T, "stk_auction"] = {k: dict(price=11., vol=1000000, amount=11000000) for k in (CODE,SECOND)}

    def test_valid(self):
        result = self.client.prepare(D,T,U,self.sources)
        rows, states, minute, errors = result
        self.assertEqual(errors,{})
        self.assertEqual([r["rank"] for r in rows],[0,1])
        self.assertEqual(len(predict(rows,states,minute)),2)
        self.assertEqual(rows[0]["shares"],9000)
        self.assertEqual(rows[0]["capacity"],"VERIFIED")
        self.assertEqual(states[0]["history_n"],24)
        self.assertEqual(minute[0]["t_tail30_ret"],0.)
        plan = freeze("full",dict(d=D,t=T,u=U,stocks=self.sources), result,
                      datetime(2026,12,18,22,0,tzinfo=features.CN))
        check_day(plan)
        session = self.client.session(T,CODE)
        self.assertEqual(session["date"],T)
        self.assertEqual(session["bars"][0],[1100,1120,1085,1100,10000])
        self.assertEqual(len(session["bars"]),240)
        self.assertEqual(len(self.called),3)

    def test_dates(self):
        with self.assertRaisesRegex(ValueError,"DATE_NOT_ADJACENT"):
            self.client.prepare("20261216",T,U,self.sources)

    def test_bad_clock(self):
        self.bars[CODE][2]["trade_time"]="2026-12-18 09:30:00"
        with self.assertRaisesRegex(ValueError,"MINUTE_IDENTITY"):
            self.client.session(T,CODE)
        del self.bars[CODE][2]
        with self.assertRaisesRegex(ValueError,"MINUTE_CLOCK"):
            self.client.session(T,CODE)

    def test_foreign_security(self):
        self.bars[CODE][20]["ts_code"]=SECOND
        r,m,i,e = self.client.prepare(D,T,U,self.sources)
        self.assertEqual([x["code"] for x in r],[SECOND])
        self.assertEqual(e,{CODE:"MINUTE_IDENTITY_CONFLICT"})

    def test_volume_and_close(self):
        self.bars[CODE][-1]["close"]=10.97
        with self.assertRaisesRegex(ValueError,"DAILY_MINUTE"):
            self.client.session(T,CODE)
        self.bars[CODE][-1]["close"]=11.
        for r in self.bars[CODE]:r["vol"]//=100
        with self.assertRaisesRegex(ValueError,"MINUTE_VOLUME_UNIT"):
            self.client.session(T,CODE)
        self.bars[CODE]=make_bars(CODE)[1:]
        with self.assertRaisesRegex(ValueError,"MINUTE_VOLUME_UNIT"):
            self.client.session(T,CODE)
        self.client._tables[T,"stk_auction"][CODE]["vol"]=10000
        self.assertEqual(len(self.client.session(T,CODE)["bars"]),240)

    def test_unknown_capacity(self):
        self.client._tables[T,"stk_auction"][SECOND]["amount"]+=1
        self.client._tables[T,"stk_auction"][CODE].update(vol=500000,amount=5500000)
        r,m,i,e = self.client.prepare(D,T,U,self.sources)
        self.assertEqual(e,{})
        self.assertEqual(r[0]["state"],"NO_FILL")
        self.assertEqual(r[1]["capacity"],"UNKNOWN")

    def test_missing_flow(self):
        del self.client._tables[T,"moneyflow"][CODE]
        r,m,i,e=self.client.prepare(D,T,U,self.sources)
        self.assertEqual(len(r),1)
        self.assertIn(CODE,e)

    def test_corporate_action(self):
        self.client._tables[T,"daily"][CODE]=dict(self.client._tables[T,"daily"][CODE],pre_close=10.9)
        r,m,i,e=self.client.prepare(D,T,U,self.sources)
        self.assertEqual(e[CODE],"REFERENCE_CLOSE_CHANGED")

if __name__=="__main__":
    unittest.main()
