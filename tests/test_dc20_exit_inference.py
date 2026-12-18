"""Offline regression checks using artificial inputs, with no price provider calls."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dc20_exit import inference as model


def snapshot(rank=1, close=984):
    identity = dict(d=20261217, t=20261218, code="000001.SZ")
    entry = dict(**identity, rank=rank, stage=2, prev=1000, limit=1100, entry=1020,
                 high=max(1030, close), low=min(930, close), close=close,
                 d_amount=1200000, t_amount=900000, d_vol=1200000, t_vol=900000,
                 d_turn=12, t_turn=10, d_fd=5000000, d_opens=5, d_first=103000,
                 d_last=112000, t_auction=12000000, t_auction_vol=1200000,
                 d_net_mf_amount=-500, t_net_mf_amount=-9000, d_large_net=-200, t_large_net=-6000)
    daily = {**identity, **dict.fromkeys(model.MARKET_FIELDS, 0.),
             "breadth": .47, "max_run": 6, "failed": .5}
    tape = {**identity, **dict.fromkeys(model.MINUTE_FIELDS, 0.), "t_tail30_clv": .4}
    return entry, daily, tape


class ExitModelTest(unittest.TestCase):
    def test_frozen_prices_and_strong_protection(self):
        examples = [snapshot(), snapshot(2, 925), snapshot(1, 1100), snapshot(3)]
        batch = model.predict(*zip(*examples))
        self.assertEqual([(p["category"], p["active"], p["prices_fen"]) for p in batch], [
            ("普通", True, [1077, 1063, 1058]),
            ("偏弱", True, [1013, 1011, 1008]),
            ("偏强", False, [1205, 1202, 1199]),
            ("普通", False, [1077, 1075, 1073])
        ])
        self.assertGreater(batch[2]["score_bp"], 0)
        for r, (stock, state, tape) in zip(batch, examples):
            amended = dict(stock, t1_high=2000, sell=500, u=19990101, actual_profit=1e6)
            single = model.predict([amended], [state], [tape])[0]
            self.assertEqual(single["prices_fen"], r["prices_fen"])
            self.assertEqual(single["active"], r["active"])
            self.assertAlmostEqual(single["fill_probability"], r["fill_probability"], places=10)
            self.assertAlmostEqual(single["score_bp"], r["score_bp"], places=10)

    def test_input_boundaries(self):
        stock, state, tape = snapshot()
        self.assertEqual([], model.predict([], [], []))
        with self.assertRaises(ValueError):
            model.predict([stock], [state], [])
        with self.assertRaises(ValueError):
            model.predict([stock], [dict(state, code="000002.SZ")], [tape])
        with self.assertRaises(ValueError):
            model.predict([stock], [state], [dict(tape, available=False)])
        with self.assertRaises(ValueError):
            model.predict([stock], [dict(state, breadth=float("nan"))], [tape])
        with self.assertRaises(ValueError):
            model.predict(*[[dict(v, d=model.TRAINING_END)] for v in snapshot()])

    def test_checksum(self):
        model._load.cache_clear()
        with patch.object(model, "MODEL_SHA256", "0" * 64):
            with self.assertRaisesRegex(ValueError, "checksum"):
                model.predict(*[[v] for v in snapshot()])


if __name__ == "__main__":
    unittest.main()
