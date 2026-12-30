"""Day isolation, breadth and both checked daily renderers."""
import hashlib
import json
from pathlib import Path
import re

import pytest

from scripts.industry_heat import add_industry_heat, market_history
from scripts.rc25.pages import render
from scripts.rc25.risk_column import add_risk_column
from scripts.x3_column import add_x3_column

ROOT = Path(__file__).resolve().parents[1]
D = "20261229"
ROWS = [
    "20261229,000001.SZ,甲行业,U,11,11,2.0",
    "20261229,000002.SZ,甲行业,U,11,11,1",
    "20261229,000003.SZ,乙行业,U,11,11,3",
    "20261229,000004.SZ,丙行业,U,11,11,",
    "20261229,000005.SZ,乙行业,Z,10,11,",
]


def pool(root, rows=ROWS, d=D):
    base = root / "data/market"
    directory = base / "raw" / d[:4] / d
    directory.mkdir(parents=True, exist_ok=True)
    (base / "trade_cal_sse.csv").write_text(
        "exchange,cal_date,is_open\nSSE,20261225,1\nSSE,20261226,0\nSSE,20261228,1\nSSE,20261229,1\n")
    body = ("trade_date,ts_code,industry,limit_type,close,up_limit,limit_times\n"
            + "\n".join(rows)).encode("utf-8-sig")
    (directory / "limit_list_d.csv").write_bytes(body)
    meta = dict(trade_date=d, resolved_trade_date=d, files=[dict(
        name="limit_list_d", success=True, source_trade_date=d, bytes=len(body),
        sha256=hashlib.sha256(body).hexdigest())])
    (directory / "_sync_meta.json").write_text(json.dumps(meta))
    return directory


def test_complete_market_not_just_list_and_no_forward_fill(tmp_path):
    pool(tmp_path)
    pool(tmp_path, ["20261225,000001.SZ,乙行业,U,11,11,1"], "20261225")
    data = market_history(tmp_path)
    assert data["sessions"] == ["20261225", "20261228", D]
    assert "20261228" not in data["days"]
    assert data["days"]["20261225"] == [["乙行业", 1, 0, 0, "000001.SZ", 100]]
    assert data["days"][D] == [
        ["甲行业", 2, 1, 0, "000001.SZ 000002.SZ", 100],
        ["丙行业", 1, 0, 1, "000004.SZ", 50],
        ["乙行业", 1, 1, 0, "000003.SZ", 50],
    ]


def test_equal_breadth_equal_heat_regardless_of_streaks(tmp_path):
    # Same shape as D 2026-12-16, including three sectors with two U stocks
    # and respectively zero, one or two multi-board names.
    groups = {"汽车零部件": [1, 1, 2], "房地产开发": [2, 3], "电机Ⅱ": [2, 1],
              "软件开发": [1, 1], "半导体": [2]}
    rows = []
    for name, levels in groups.items():
        for level in levels:
            rows.append(f"{D},{len(rows)+1:06d}.SZ,{name},U,11,11,{level}")
    pool(tmp_path, rows[::-1])
    result = market_history(tmp_path)["days"][D]
    assert [row[1] for row in result] == [3, 2, 2, 2, 1]
    assert [row[-1] for row in result] == [100, 67, 67, 67, 33]
    assert sum(row[1] for row in result) == 10
    assert sum(row[2] for row in result) == 5


@pytest.mark.parametrize("fault", ["mixed", "wrong_receipt", "missing", "tamper", "duplicate", "bad_close"])
def test_bad_day_omitted_without_blocking_other_sessions(tmp_path, fault):
    pool(tmp_path, ["20261225,000001.SZ,乙行业,U,11,11,1"], "20261225")
    rows = list(ROWS)
    if fault == "mixed":
        rows[0] = rows[0].replace(D, "20261228")
    if fault == "duplicate":
        rows.append(rows[0])
    if fault == "bad_close":
        rows[0] = rows[0].replace("11,11", "10,11")
    folder = pool(tmp_path, rows)
    meta = folder / "_sync_meta.json"
    if fault == "wrong_receipt":
        meta.write_text(meta.read_text().replace(D, "20261228"))
    if fault == "tamper":
        f = folder / "limit_list_d.csv"
        f.write_bytes(f.read_bytes().replace(b"000001", b"000008"))
    if fault == "missing":
        meta.unlink()
    assert list(market_history(tmp_path)["days"]) == ["20261225"]


@pytest.mark.parametrize("entry", ["formal", "index", "rescue"])
def test_real_templates_preserve_x3_and_repaint_on_sort(tmp_path, entry):
    pool(tmp_path)
    side = "formal" if entry == "formal" else "full"
    if side == "formal":
        raw = render((ROOT / "decision.html").read_text(),
                     dict(enabled=True, monitor=None, lock_sha256="c"*64))
        raw = add_risk_column(raw).encode()
    else:
        raw = (ROOT / "full-pool" / (entry + ".html")).read_bytes()
    before = add_x3_column(raw, side)
    after = add_industry_heat(tmp_path, before, side)
    assert after != before
    assert after.count(b"window.dc20IndustryHeat?.(") == (3 if side == "formal" else 1)
    assert after.count(b"window.dc20X3?.(") == before.count(b"window.dc20X3?.(") == 1
    assert add_industry_heat(tmp_path, after, side) == after
    packet = json.loads(re.search(rb'id="dc-heat-data">(.*?)</script>', after)[1])
    assert packet["edition"] == ("正式版" if side == "formal" else "全池版")
    assert packet["names"][packet["days"][D][0][0]] == "甲行业"
    if side == "full":
        assert before.split(b'id="seed">')[1].split(b"</script>")[0] == after.split(
            b'id="seed">')[1].split(b"</script>")[0]
    assert add_industry_heat(tmp_path, b"<html>unrelated view</html>", side) == b"<html>unrelated view</html>"
