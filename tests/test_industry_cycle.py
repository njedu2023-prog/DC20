"""Regression checks for the optional full-pool cycle panel."""
import hashlib
import json
from pathlib import Path
import re

from scripts import industry_heat
from scripts.industry_cycle import industry_phases


def history():
    dates = [f"202612{i:02d}" for i in range(1, 23)]
    days = {d: [["乙", 1, 0, 0, "000001.SZ", 100]] for d in dates}
    names = " ".join(f"{i:06d}.SZ" for i in range(2, 8))
    days[dates[-2]].append(["甲", 6, 0, 0, names, 100])
    return dict(sessions=dates, days=days)


def test_phases_observe_cutoff_and_reset_after_gap():
    h = history()
    before, after = h["sessions"][-2:]
    result = industry_phases(h)
    assert result[before]["甲"] == "高潮"
    assert "甲" in result[after]  # allow zero on the decline board
    h["sessions"].pop()
    del h["days"][after]
    assert industry_phases(h)[before] == result[before]
    del h["days"][h["sessions"][3]]
    assert industry_phases(h)[before]["甲"] == "待确认"


def test_full_view_pins_one_packet_and_keeps_seed(tmp_path, monkeypatch):
    raw = (Path(__file__).resolve().parents[1] / "full-pool/index.html").read_bytes()
    monkeypatch.setattr(industry_heat, "market_history", lambda root: history())
    staged = {}
    page = industry_heat.add_industry_heat(tmp_path, raw, "full", stage_cycle=staged.__setitem__)
    digest = json.loads(re.search(rb'id="dc-heat-data">(.*?)</script>', page)[1])["cycles"]
    assert list(staged) == [f"cycles-{digest}.json"]
    packet = next(iter(staged.values()))
    assert hashlib.sha256(packet).hexdigest() == digest
    data = json.loads(packet)
    assert data["side"] == "full" and data["sectors"]["20261221"]["甲"] == "高潮"
    assert data["stocks"] == {}  # no verified per-stock bars
    assert b"function openCycle(" in page and b"function showBasic(" in page
    assert page.split(b'id="seed">')[1].split(b"</script>")[0] == raw.split(
        b'id="seed">')[1].split(b"</script>")[0]


def test_stock_chart_does_not_leak_future_or_other_days_members(tmp_path, monkeypatch):
    from scripts import industry_cycle
    h = history()
    d, later = h["sessions"][-2:]
    a, b = "000001.SZ", "000002.SZ"
    bar = [10.50, 5, 1.51, 0]
    quotes = {a: {d: bar, later: [11, 4.7619, 2, 0]}, b: {later: bar}}
    monkeypatch.setattr(industry_cycle, "build_trends", lambda *_: quotes)
    staged = {}
    hashes = industry_heat._stage_trends(tmp_path, h, {d: {a: {}}, later: {b: {}}},
                                         staged.__setitem__)
    assert len(staged) == 2
    for day, code in ((d, a), (later, b)):
        raw = staged[f"stock-trend-{hashes[day]}.json"]
        assert hashlib.sha256(raw).hexdigest() == hashes[day]
        trend = json.loads(raw)
        assert trend["dates"][-1] == day
        assert trend["bars"] == {code: [None] * (len(trend["dates"]) - 1) + [bar]}
