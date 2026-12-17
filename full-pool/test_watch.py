"""Fixed clock checks. No network, training, or publication."""
import unittest
from datetime import datetime
from watch import ZONE, needed, target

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
        for hour, minute in [(21, 10), (21, 37), (22, 37)]:
            self.assertEqual(target(CAL, datetime(2026,12,17,hour,minute,tzinfo=ZONE)), "20261217")
        self.assertEqual(target(CAL, datetime(2026,12,18,7,37,tzinfo=ZONE)), "20261217")
        self.assertIsNone(target(CAL, datetime(2026,12,18,21,9,tzinfo=ZONE)))
        self.assertEqual(target(CAL, datetime(2026,12,19,21,10,tzinfo=ZONE)), "20261218")
        with self.assertRaises(ValueError):
            target(CAL, datetime(2026,12,23,7,37,tzinfo=ZONE))

    def test_idempotence_and_lag(self):
        self.assertFalse(self.check_due())
        self.assertTrue(self.check_due("20261218"))
        with self.assertRaises(ValueError):
            self.check_due("20261216")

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


if __name__ == "__main__":
    unittest.main()
