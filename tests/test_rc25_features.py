"""Causality and whole-slate tests for frozen RC25 inputs."""
import hashlib
import json
import math
import re

import pytest

from scripts.rc25 import rc25_features as feature


D = "20261214"
DAYS = ("20261210", "20261211", D)
CODE = "600000.SH"


def _root(day):
    return f"data/market/raw/2026/{day}/"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _example():
    files = {feature.CALENDAR: (
        "exchange,cal_date,is_open\nSSE,20261210,1\nSSE,20261211,1\nSSE,20261212,0\n"
        "SSE,20261213,0\nSSE,20261214,1\nSSE,20261215,1\n"
    ).encode()}
    for stage, day in enumerate(DAYS, 1):
        root = _root(day)
        files[root + "limit_list_d.csv"] = (
            "trade_date,ts_code,limit_type,close,limit_times,amount,fd_amount,open_times,"
            "turnover_ratio,first_time,last_time\n"
            f"{day},{CODE},U,11,{stage},100,{stage * 50},{3-stage},{stage * 2},"
            + ("92500,130030\n" if day == D else "100000,140000\n")
        ).encode()
        if day == D:
            files[root + "daily.csv"] = (
                "trade_date,ts_code,open,high,low,close,pre_close,vol\n"
                f"{D},{CODE},10,11,9,11,10,321\n"
            ).encode()
        records = [dict(name=path.split("/")[-1][:-4], success=True, date_scoped=True,
                        source_trade_date=day, dated_path=path, bytes=len(body), sha256=_sha(body))
                   for path, body in files.items() if path.startswith(root)]
        files[root + "_sync_meta.json"] = json.dumps(dict(
            trade_date=day, requested_trade_date=day, resolved_trade_date=day, strict_dated_source=True,
            created_at_utc=f"2026-12-{day[-2:]}T10:01:00Z", files=records)).encode()
    bindings = [dict(receipt_path=p, sha256=_sha(files[p])) for p in
                (feature.CALENDAR, _root(D) + "_sync_meta.json", _root(D) + "daily.csv")]
    r = dict.fromkeys(feature.BASE, 1.0)
    r.update(signal_date=D, feature_as_of_date=D, board_stage=3, d_pct_change=10.0,
             candidate_rank=1, candidate_score=0.0123, ts_code=CODE)
    return dict(signal_date=D, prediction_generated_at_utc="2026-12-14T11:30:00Z",
                D_source_evidence=dict(source_file_bindings=bindings), prediction=dict(rows=[r])), files


def test_rc25_d_path_uses_first_board_natural_minutes_and_only_d_or_prior_dates():
    snapshot, files = _example()
    rows, hashes = feature.build_inputs(snapshot, files.__getitem__)
    assert hashes == {key: _sha(raw) for key, raw in files.items()}
    row, = rows
    assert row["signal_date"] == D and row["ts_code"] == CODE
    assert row["old"] == 1 and row["fixed"] == 0.0123 and row["d_volume"] == 321
    assert (row["first_min"], row["last_min"], row["seal_span_min"]) == (-5, 210.5, 215.5)
    assert (row["delta_first_min"], row["delta_last_min"], row["delta_open_times"]) == (-35, -59.5, -2)
    assert (row["seal_ratio"], row["delta_seal_ratio"], row["delta_turnover_ratio"]) == (1.5, 1, 4)
    assert row["log_change_fd_amount"] == pytest.approx(math.log1p(150) - math.log1p(50))


@pytest.mark.parametrize("case", ["date", "nan", "clock", "duplicate", "revision", "receipt", "missing", "partial"])
def test_rc25_rejects_bad_day_without_scoring_a_subset(case):
    snapshot, files = _example()
    rows = snapshot["prediction"]["rows"]
    if case == "date":
        rows[0]["feature_as_of_date"] = "20261215"
    elif case == "nan":
        rows[0]["volume_ratio"] = math.nan
    elif case == "clock":
        snapshot["prediction_generated_at_utc"] = "2026-12-14T10:00:59Z"
    elif case == "duplicate":
        rows.append(dict(rows[0], candidate_rank=2))
    elif case == "revision":
        files[_root(D) + "_sync_meta.json"] += b" "
    elif case == "receipt":
        files[_root(DAYS[0]) + "limit_list_d.csv"] += b" "
    elif case == "missing":
        del files[_root(DAYS[1]) + "limit_list_d.csv"]
    elif case == "partial":
        rows.append(dict(rows[0], candidate_rank=2, ts_code="600001.SH"))
    with pytest.raises(feature.FeatureError) as error:
        feature.build_inputs(snapshot, files.__getitem__)
    assert re.fullmatch("[A-Z_0-9]+", str(error.value))
