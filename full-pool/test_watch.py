"""Fixed clock checks. No network, training, or publication."""
import unittest
from datetime import datetime
from io import BytesIO
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from watch import ZONE, RETRY_SECONDS, needed, target, due, wait_for_market
from entry_suspensions import with_entry_evidence
from channel import check_new_freeze

CAL = ["20260914", "20261216", "20261217", "20261218", "20261221", "20261222"]


class TimerTest(unittest.TestCase):
    def setUp(self):
        days = [dict(d=d, t=CAL[i+1], scheduled_exit=CAL[i+2]) for i, d in enumerate(CAL[:3])]
        self.row = dict(d="20261217", promotion_rank=1, rank=1, state="PENDING")
        self.book = dict(days=days, rows=[self.row], asof="20261217")
        self.state = {"latest.json": self.book}
        self.audit = dict(days=3, rows=1, d="20261217", asof="20261217", scored=1, gaps=0)

    def check_due(self, d="20261217"):
        return needed(self.state, self.audit, CAL, d)

    def test_timer(self):
        for hour, minute in [(19, 10), (21, 15), (21, 37), (22, 37)]:
            self.assertEqual(target(CAL, datetime(2026,12,17,hour,minute,tzinfo=ZONE)), "20261217")
        self.assertEqual(target(CAL, datetime(2026,12,18,7,37,tzinfo=ZONE)), "20261217")
        self.assertIsNone(target(CAL, datetime(2026,12,18,19,9,tzinfo=ZONE)))
        self.assertEqual(target(CAL, datetime(2026,12,19,21,15,tzinfo=ZONE)), "20261218")
        with self.assertRaises(ValueError):
            target(CAL, datetime(2026,12,23,7,37,tzinfo=ZONE))

    def test_idempotence_and_lag(self):
        self.assertFalse(self.check_due())
        self.assertTrue(self.check_due("20261218"))
        with self.assertRaises(ValueError):
            self.check_due("20261216")

    def test_aligned_start_boundary(self):
        before = datetime(2026,12,18,19,9,59,tzinfo=ZONE)
        start = datetime(2026,12,18,19,10,0,tzinfo=ZONE)
        self.assertIsNone(target(CAL, before))
        self.assertEqual(target(CAL, start), "20261218")
        for event in ("schedule", "workflow_dispatch", "workflow_run"):
            self.assertFalse(due(self.state, self.audit, CAL, before, event))
            # Every trigger skips a complete delivery.
            delivered = datetime(2026,12,17,19,10,0,tzinfo=ZONE)
            self.assertFalse(due(self.state, self.audit, CAL, delivered, event))
            self.assertFalse(due(self.state, self.audit, CAL,
                                 datetime(2026,12,17,21,15,0,tzinfo=ZONE), event))
            self.assertTrue(due(self.state, self.audit, CAL, start, event))
            self.assertTrue(due(self.state, self.audit, CAL,
                                datetime(2026,12,18,21,15,0,tzinfo=ZONE), event))
        for hour, minute in [(19,26), (19,31), (19,42), (19,46), (20,16), (20,46)]:
            for event in ("schedule", "workflow_run"):
                self.assertTrue(due(self.state, self.audit, CAL,
                                    datetime(2026,12,18,hour,minute,tzinfo=ZONE), event))

    def test_weekend_target_and_freeze_cutoff(self):
        for day, hour, minute in ((18,19,10), (19,0,37), (19,3,37), (21,8,10)):
            self.assertEqual(target(CAL, datetime(2026,12,day,hour,minute,tzinfo=ZONE)),
                             "20261218")
        for event in ("schedule", "workflow_dispatch", "workflow_run"):
            self.assertTrue(due(self.state, self.audit, CAL,
                                datetime(2026,12,21,9,14,59,tzinfo=ZONE), event))
            with self.assertRaisesRegex(ValueError, "09:15"):
                due(self.state, self.audit, CAL,
                    datetime(2026,12,21,9,15,0,tzinfo=ZONE), event)
        # The cutoff blocks a late new freeze, not repairs to an existing signal.
        self.book["days"].append(dict(d="20261218", t="20261221", scheduled_exit="20261222"))
        self.book["asof"] = "20261218"
        self.audit.update(days=4, d="20261218", asof="20261218", gaps=1)
        self.row["reason"] = "PENDING_EXIT_MISSING_MINUTES"
        self.assertTrue(due(self.state, self.audit, CAL,
                            datetime(2026,12,21,9,15,0,tzinfo=ZONE), "workflow_dispatch"))

    def test_evidence(self):
        self.row["reason"] = "PENDING_EXIT_MISSING_MINUTES"
        with self.assertRaises(ValueError):
            self.check_due()
        self.audit["gaps"] = 1
        self.assertTrue(self.check_due())
        del self.row["reason"]
        self.audit["gaps"] = 0
        self.row["state"] = "UNKNOWN"
        self.assertTrue(self.check_due())

    def test_real_freeze_clock_at_publication(self):
        day = dict(d="20261231", t="20270104", mode="前向冻结",
                   recorded="2026-12-31T19:10:00+08:00")
        data = dict(days=[day], asof=day["d"])
        check_new_freeze(data, self.book)
        day["recorded"] = "2027-01-04T01:14:59+00:00"
        check_new_freeze(data, self.book)
        for stamp in ("2026-12-31T19:09:59+08:00", "2027-01-04T09:15:00+08:00",
                      "2027-01-04T09:14:59"):
            day["recorded"] = stamp
            with self.assertRaises(ValueError):
                check_new_freeze(data, self.book)
        day.update(recorded="2026-12-31T19:15:00+08:00", mode="历史复算")
        with self.assertRaises(ValueError):
            check_new_freeze(data, self.book)
        check_new_freeze(data, data)  # Existing evidence remains repairable.

    def test_due_across_delivery_paths(self):
        def at(day, hour, minute, event="workflow_dispatch"):
            return due(self.state, self.audit, CAL, datetime(2026,12,day,hour,minute,tzinfo=ZONE), event)
        for event in ("schedule", "workflow_dispatch", "workflow_run"):
            self.assertFalse(at(17,22,37,event))  # already delivered
            self.assertFalse(at(18,18,0,event))   # before D evening
            self.assertTrue(at(18,21,20,event))
            self.assertTrue(at(19,0,37,event))
            self.assertTrue(at(19,3,37,event))
            self.assertTrue(at(21,9,14,event))    # Friday through Monday
            with self.assertRaisesRegex(ValueError, "09:15"):
                at(21,9,15,event)
        self.assertTrue(at(18,21,19,"workflow_run"))
        self.assertTrue(at(18,21,15,"schedule"))
        self.audit["gaps"] = 1
        self.row["reason"] = "PENDING_EXIT_MISSING_MINUTES"
        self.assertTrue(at(18,10,0))  # existing frozen signal, settlement only

    def test_history(self):
        self.book["days"].pop(1)
        self.audit["days"] = 2
        with self.assertRaises(ValueError):
            self.check_due()

    def test_rank(self):
        self.row["promotion_rank"] = 2
        with self.assertRaises(ValueError):
            self.check_due()

    def test_settlement_only(self):
        self.book["days"].append(dict(d="20261218",t="20261221",scheduled_exit="20261222"))
        self.audit.update(days=4, d="20261218", asof="20261218")
        self.book["asof"] = "20261218"
        self.assertTrue(self.check_due("20261221"))
        self.audit["asof"] = self.book["asof"] = "20261221"
        self.assertFalse(self.check_due("20261221"))


class MarketWaitTest(unittest.TestCase):
    @patch("watch.time.sleep")
    @patch("watch.channel.api")
    def test_delayed_commit_and_wrong_date(self, api, sleep):
        old, fresh, d = "a"*40, "b"*40, "20261231"
        api.return_value = {"sha": fresh}
        sync = Mock(side_effect=[HTTPError("", 404, "", {}, BytesIO()),
                                 dict(trade_date="20261230", source_commit=fresh),
                                 dict(trade_date=d, source_commit=fresh)])
        self.assertEqual(wait_for_market(d, old, sync), fresh)
        self.assertEqual([c.args[1:] for c in sync.call_args_list],
                         [(d, old), (d, fresh), (d, fresh)])
        self.assertEqual([c.args[0] for c in sleep.call_args_list], list(RETRY_SECONDS[1:3]))
        api.assert_called_with("commits/main", market=True)

    @patch("watch.time.sleep")
    @patch("watch.channel.api")
    def test_no_stale_fallback_or_unbounded_wait(self, api, sleep):
        pin = "a"*40
        api.return_value = {"sha": pin}
        sync = Mock(side_effect=ValueError("auction not ready"))
        with self.assertRaisesRegex(RuntimeError, "no publication"):
            wait_for_market("20261231", pin, sync)
        self.assertEqual(sync.call_count, len(RETRY_SECONDS))
        self.assertLessEqual(sum(RETRY_SECONDS), 13 * 60)

    @patch("watch.time.sleep")
    @patch("watch.channel.api")
    def test_ready_first_try_and_permission_error(self, api, sleep):
        pin, d = "a"*40, "20261231"
        sync = Mock(return_value=dict(trade_date=d, source_commit=pin))
        self.assertEqual(wait_for_market(d, pin, sync), pin)
        sync.side_effect = HTTPError("", 403, "", {}, BytesIO())
        with self.assertRaises(HTTPError):
            wait_for_market(d, pin, sync)
        sleep.assert_not_called()
        api.assert_not_called()


class EntryEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.t, self.code = "20261222", "603360.SH"
        self.sources = {}
        self.tables = {k: {"other": {}} for k in ("daily", "stk_auction", "daily_basic")}
        self.tables["stock_basic"] = {self.code: {"name": "百傲化学"}}
        self.tables["stk_limit"] = {self.code: {"trade_date": self.t}}
        self.original = dict(t=self.t, observed_through=self.t, code=self.code, state="UNKNOWN",
                             reason="MISSING_T_DAILY_OR_LIMIT", net_fen=None, net_return=None)
        self.solve = with_entry_evidence(lambda *args: self.original.copy())

    def table(self, date, key):
        self.assertEqual(date, self.t)
        return self.tables[key]

    def outcome(self):
        return self.solve("20261221", self.code, self.t, self)

    def test_proven_full_day(self):
        result = self.outcome()
        self.assertEqual((result["state"], result["reason"], result["known_date"]),
                         ("NO_FILL", "NO_FILL_SUSPENDED", self.t))
        self.assertIsNone(result["net_fen"])
        self.assertIsNone(result["net_return"])
        self.assertEqual(len(self.sources), 1)

    def test_no_inference_from_gaps_or_conflicts(self):
        for key in ("daily", "stk_auction", "daily_basic"):
            self.tables[key][self.code] = {}
            self.assertEqual(self.outcome(), self.original)
            del self.tables[key][self.code]
        self.tables["stk_limit"].clear()
        self.assertEqual(self.outcome(), self.original)
        self.assertFalse(self.sources)

    def test_unrelated_and_existing_outcomes_untouched(self):
        for change in (dict(t="20261223"), dict(state="SETTLED"), dict(reason="MISSING_T_AUCTION"),
                       dict(entry_price=13.13), dict(reason="VERIFIED_SUSPENSION_NO_LEDGER_BRIDGE")):
            old = self.original
            self.original = dict(old, **change)
            self.assertEqual(self.outcome(), self.original)
            self.original = old
        self.assertFalse(self.sources)


if __name__ == "__main__":
    unittest.main()
