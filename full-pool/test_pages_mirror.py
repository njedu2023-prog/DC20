"""Offline checks for the optional full-pool Pages mirror."""
import base64
import gzip
import json
import os
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pages_mirror as mirror
from channel import digest, dump


def fixture():
    dates = [(date(2026, 9, 14) + timedelta(days=i)).strftime("%Y%m%d")
             for i in [*range(61), 93, 94, 95]]
    days = [dict(d=d, t=dates[i+1], scheduled_exit=dates[i+2]) for i, d in enumerate(dates[:-2])]
    rows = [dict(**day, code=str(i), rank=i+1, stage=2, risk_grade=1, state="PENDING",
                 net_return=None, net_fen=None) for day in days for i in range(13)]
    return dict(side="full", label="全池研究", asof=days[-1]["d"], days=days, rows=rows)


class TestMirror(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        self.root = mirror.TARGET
        self.root.mkdir(parents=True)
        self.data = fixture()
        self.manifest = self.root / "mirror.json"
        self.old = self.root / ("snapshot-" + digest(b"old") + ".json")
        self.old.write_bytes(b"old")
        self.meta = dict(asof=self.data["asof"], d=self.data["asof"], days=62, rows=806,
                         files={"latest.json": digest(b"old")})
        self.manifest.write_bytes(dump(self.meta))
        self.ref = dict(ref="refs/heads/full-pool-data", object=dict(type="commit", sha="a"*40))

    def run_mirror(self, audit_changes=None, **packet_changes):
        body = dump(self.data)
        packet = dict(version=1, asof=self.data["asof"], sha256=digest(body),
                      payload=base64.b64encode(gzip.compress(body)).decode())
        packet.update(packet_changes)
        raw = dump(packet)
        audit = dict(self.meta, files={"latest.json": digest(raw)}, gaps=0)
        audit.update(audit_changes or {})
        with patch.object(mirror, "read", side_effect=[dump(self.ref), dump(audit), raw]) as fetch:
            mirror.refresh()
        self.assertEqual([call.args[0].split("/")[-2:] for call in fetch.call_args_list],
                         [["heads", "full-pool-data"], ["a"*40, "audit.json"], ["a"*40, "latest.json"]])
        self.assertEqual(json.loads(self.manifest.read_bytes()), dict(self.meta, files=audit["files"]))
        self.assertEqual((self.root / ("snapshot-" + digest(raw) + ".json")).read_bytes(), raw)
        self.assertEqual(self.old.read_bytes(), b"old")

    def test_same_day_correction(self):
        self.run_mirror()

    def test_data_refresh_preserves_page_identity(self):
        self.meta.update(version="b"*64, build=123)
        self.manifest.write_bytes(dump(self.meta))
        self.run_mirror()

    def test_failures_keep_previous(self):
        before = self.manifest.read_bytes()
        for args in [dict(sha256="b"*64), dict(audit_changes={"files": {"latest.json": "b"*64}}),
                     dict(audit_changes={"rows": 807}), dict(audit_changes={"d": "20261215"}),
                     dict(audit_changes={"asof": "20261215"})]:
            with self.assertRaises(ValueError):
                self.run_mirror(**args)
        with patch.object(mirror, "BODY_LIMIT", 100), self.assertRaises(ValueError):
            self.run_mirror()
        self.data["side"] = "formal"
        with self.assertRaises(ValueError):
            self.run_mirror()
        self.data["side"] = "full"
        self.data["days"][0]["t"] = "20260914"
        with self.assertRaises(ValueError):
            self.run_mirror()
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual(set(self.root.iterdir()), {self.old, self.manifest})

    def test_forbid_symlink_mount(self):
        self.root.symlink_to(self.root.rename("other").resolve(), target_is_directory=True)
        with patch.object(mirror, "read") as fetch, self.assertRaises(ValueError):
            mirror.refresh()
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
