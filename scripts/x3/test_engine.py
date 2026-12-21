"""Offline CI for frozen X3, its price transport and the append-only factor state."""
import gzip
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
if __package__:
    from . import engine as E
else:
    import engine as E

D = 20261221
CAL = E.R.SEED / "calendar.csv"


class EngineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def test_real_20261221_replay_including_all_three_receipts(self):
        # Independent D-night run was sealed at 23:29:12 Beijing time.
        with patch.object(E.Upstream, "get", side_effect=AssertionError("network")):
            data, audit = E.calculate(D, CAL, self.base, now=E.R.day0(20261222))
        self.assertEqual(E.sha(data), "9566f790221548411a0c46344847fa4a07582294e0a8446d3da414a9084d7c8f")
        self.assertEqual(E.sha(E.canonical(audit["sessions"])),
                         "8bddd15051eb8b6672193e1f678b32bc0b7cfab5605d235242eaa96ab2cc3712")
        self.assertEqual([audit[k] for k in ("rows", "eligible", "flags")], [8, 8, 0])
        self.assertEqual(audit["scope"], "offline_replay_only")
        self.assertEqual(list(self.base.iterdir()), [])

    def test_exact_threshold_and_missing_component(self):
        p = 2 / 3
        data = pd.DataFrame(dict(d=[D]*4, code=["a", "b", "c", "d"], stage=[2]*4,
                                 verified=[True, True, True, False], stock=[p]*4,
                                 cycle=[p, np.nextafter(p, 0), p, p], night=[p]*4, link=[p, p, np.nan, p]))
        with patch.object(E.R, "pressure", return_value=data):
            out = E.score(None, None, None, D)
        self.assertEqual(out.flag.tolist(), [1, 0, 0, 0])
        self.assertEqual(out.eligible.tolist(), [1, 1, 0, 0])
        self.assertEqual(out.reason.tolist()[2:], ["unavailable_link", "minute_missing_or_unverified"])

    def test_calendar_year_boundary_requires_complete_chain(self):
        file = self.base / "sse.csv"
        s = ("exchange,cal_date,is_open,pretrade_date\nSSE,20261231,1,20261230\nSSE,20270101,0,20261231\n"
             "SSE,20270102,0,20261231\nSSE,20270103,0,20261231\nSSE,20270104,1,20261231\n")
        file.write_text(s)
        self.assertEqual(E.R.sessions(file, 20261231, 20270104), [20270104])
        self.assertEqual(E.path_for(20270104), "data/raw/2027/20270104")
        with self.assertRaises(ValueError):
            E.R.sessions(file, 20261231, 20270103)
        file.write_text(s.replace("20270104,1,20261231", "20270104,1,20261230"))
        with self.assertRaises(ValueError):
            E.R.sessions(file, 20261231, 20270104)
        file.write_text(s.replace("SSE,20270102,0,20261231\n", ""))
        with self.assertRaises(ValueError):
            E.R.sessions(file, 20261231, 20270104)

    def test_early_and_partial_data_cannot_lock_an_early_grey_record(self):
        with self.assertRaisesRegex(ValueError, "before close"):
            E.calculate(D, CAL, self.base, now=E.R.day0(D).replace(hour=14))
        info = dict(d=D, minute_errors={"000573.SZ": "missing"}, night_ready=False)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            E.ready(info, E.end_of_day(D))
        info["night_ready"] = True
        with self.assertRaisesRegex(ValueError, "retry"):
            E.ready(info, E.R.day0(D).replace(hour=20))
        E.ready(info, E.end_of_day(D))
        self.assertEqual(list(self.base.iterdir()), [])

    def test_factor_cache_chain_refuses_changed_day_and_corruption(self):
        d = 20261217
        body = (E.BOOT / f"{d}.json.gz").read_bytes()
        rec, digest = E.unpack(body, d, E.SEED_HASH, E.end_of_day(d))
        self.assertEqual(E.sha(E.canonical(rec)), digest)
        for key in ("trade_time", "MARKET_TOKEN", "Authorization", "raw.githubusercontent.com"):
            self.assertNotIn(key.encode(), gzip.decompress(body))
        with self.assertRaisesRegex(ValueError, "history"):
            E.unpack(body, d, "bad-parent", E.end_of_day(d))
        with self.assertRaisesRegex(ValueError, "source"):
            E.unpack(body, d, E.SEED_HASH, E.R.day0(d).replace(hour=17))
        with self.assertRaisesRegex(ValueError, "corrupt"):
            E.unpack(gzip.compress(gzip.decompress(body) + b" "), d, E.SEED_HASH, E.end_of_day(d))

    def test_transient_retry_and_api_only_auth(self):
        remote = E.Upstream()
        remote.client = Mock()
        remote.client.get.side_effect = [Mock(status_code=status) for status in [502, 200, 200, 302]]
        with patch.dict(os.environ, {"MARKET_TOKEN": "synthetic"}), patch.object(E.time, "sleep"):
            remote.get(E.API + "/commits")
            remote.get(E.RAW + "/file")
            with self.assertRaisesRegex(ValueError, "HTTP 302"):
                remote.get(E.API + "/contents")
        calls = [c.kwargs for c in remote.client.get.call_args_list]
        self.assertEqual(calls[1]["headers"]["Authorization"], "Bearer synthetic")
        self.assertNotIn("Authorization", calls[2]["headers"])
        self.assertTrue(all(not c["allow_redirects"] for c in calls))

    def test_commit_must_be_dated_same_night(self):
        source = E.Upstream()
        response = Mock()
        source.get = Mock(return_value=response)
        doc = dict(sha="a"*40, commit=dict(committer=dict(date="2026-12-21T11:00:00Z")))
        response.json.return_value = [doc]
        self.assertEqual(source.pin(D, E.end_of_day(D))[0], doc["sha"])
        self.assertEqual(source.get.call_args.args[1]["path"], "data/raw/2026/20261221")
        doc["commit"]["committer"]["date"] = "2026-12-21T16:00:00Z"
        with self.assertRaisesRegex(ValueError, "invalid market commit"):
            source.pin(D, E.end_of_day(D))

    def test_quote_cache_cannot_bypass_hash_verification(self):
        source = E.Upstream(self.base / "quotes", self.base / "mirror")
        entry = Path("2026/20261221/daily.csv")
        E.write_once(source.mirror / entry, b"stale")
        source.get = Mock(return_value=SimpleNamespace(content=b"wrong"))
        args = (D, "f"*40, "daily.csv", lambda b: b == b"new")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            source.read(*args)
        self.assertFalse((source.quotes / entry).exists())
        source.get.return_value.content = b"new"
        self.assertEqual(source.read(*args), b"new")
        source.get.side_effect = AssertionError("cache should be used")
        self.assertEqual(source.read(*args), b"new")
        with self.assertRaisesRegex(ValueError, "immutable"):
            E.write_once(source.quotes / entry, b"changed")


if __name__ == "__main__":
    unittest.main()
