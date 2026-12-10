import json
import sys
from pathlib import Path

import pandas as pd

from work.primary_exit_evidence import refresh
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from test_primary_observation_summary import _write_projection_fixture, minute_fixture


def test_exact_session_and_idempotent_retry(tmp_path, monkeypatch):
    _write_projection_fixture(tmp_path, monkeypatch, minute_mode="missing")
    (tmp_path/"outputs/decision/primary_d_runtime_index.json").write_text(json.dumps({"latest_signal_date": "20260914"}))
    monkeypatch.setattr(refresh, "ROOT", tmp_path)
    monkeypatch.setattr(refresh, "_strict_open_dates", lambda root: ["20260910","20260911","20260914","20260915"])
    seen = []
    class Client:
        def call(self, endpoint, params, fields):
            seen.append((endpoint, params))
            return pd.DataFrame(minute_fixture()[0], columns=fields)
    monkeypatch.setattr(refresh.TushareClient, "from_env", lambda **kw: Client())
    report = tmp_path/"manifest.json"
    refresh.collect(report)
    assert len(json.loads(report.read_bytes())) == 2
    assert len(seen) == 1 and seen[0][1]["ts_code"] == "600001.SH"
    assert refresh.build(tmp_path, "20260914")[1][0]["actual_exit_price"] == 10.4
    refresh.collect(report)
    assert json.loads(report.read_bytes()) == {} and len(seen) == 1
