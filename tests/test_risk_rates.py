"""R5 dashboard regression. Runs offline against fixed results through 2026-12-16.

To also verify the original risk-site build, set DC20_R5_OBSERVATIONS_20261216
to the path of that snapshot of risk/observations.json. Do not use a moving latest.
"""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from risk.build import HERE, RATE_BASE_SHA, checked
from risk.levels import FIRST, MODEL, START, daily_levels
from risk.rates import add, empty, performance

BASE = checked(HERE / "rate_base.json", RATE_BASE_SHA)
ASOF = "20261216"

# Frozen outcomes from the 2026-12-16 observation snapshot. Each line has D, T+1,
# then the closed net returns in promotion order (units of 1e-8). A dot means
# excluded at that cutoff. No grade, Ridge rank or RC25 result is encoded here.
RETURNS = """
20260914 20260916 . -4882432 -4819332 2293484 -15387759 1636957 8030565 21671212 -8598148 .
20260915 20260917 -6035586 15747531 -2854643 -7878571
20260916 20260918 -5523171 9195972 . -3920541 18977403 13706898 18379337 -8868182 -3432026
20260917 20260921 . 8463525 9934615 . 38348856 11228322 -2189971 -4659033
20260918 20260922 -4923684 . 8609233 -2159402 . . -13984416 1068438 9894828
20260921 20260923 . . . . . . . . . .
20260922 20260924 8488245 . -18522289 -7235714 . 9139041 -145122 . . .
20260923 20260928 . . -17558434 -20241667 -7857407 -5617959 -13239281 5683333 3524082 -12139655
20260924 20260929 -21980249 -14753797 -9998387 -6924820 1952402 . 6747662 . -11722727
20260928 20260930 . -4877481 -2994794 . -3155224 -6323016
20260929 20261008 26116885 . 32817327 -5394376 . -3515693 -6715313
20260930 20261009 . 32677572 . -3731378 -10044595 . -8722059 20313723 13957732
20261008 20261012 . . -15258207 2374552 -13049469 9039941 -2950000
20261009 20261013 -22554818 . -11731337 . -715252 -8917532 -1219231
20261012 20261014 2880412 . . 20275995 . . -8003957 -15693902 -6901613 .
20261013 20261015 2277273 17393866 . . -6420149 -16378189 -4099635 . -1450000 -18917742
20261014 20261016 . . 1428613 -3456993 . 1101930 -5706870 -7001476 9559183 -15228325
20261015 20261019 -9053418 22290964 -258429 -6738258
20261016 20261020 7602805 -11973688 -5638679 -8233019 .
20261019 20261021 24948633 -2923684 . -3558253 -6769218 -16030332 4703509 . . -450000
20261020 20261022 . . . -8227778 -8061549 2520885 476498 . 500292 .
20261021 20261023 . -6663018 . -13514833 -10733688 -19074891 -15112162 -8708929 -3538102 -10154641
20261022 20261026 . . . . . . .
20261023 20261027 . . 2755128 . -19233542 . . 36054581 3636022
20261026 20261028 . . -19861765 -17621717 26649738 4616667 11169635 2462621 1772222 885276
20261027 20261029 -13865711 . -6483376 2036486 . -2591802 7234426
20261028 20261030 . . -9127686 -7268182 . -14820370 4515012
20261029 20261102 -21189457 -9718293 -8558108 -9073549 . 13810250 . -7716566
20261030 20261103 -11765789 -7243049 . -12692991 14525845 . . 459962
20261102 20261104 . . . . . . . . .
20261103 20261105 . . 7748925 -5924255 26868296 -10005556 1897919 . . 13229245
20261104 20261106 . -10487879 -17650000 -17345604 . . 570408 -684302 -262734 -6860644
20261105 20261109 . -2846514 -3391176 8883333 -4616667 . . 936667 . 1554454
20261106 20261110 -8035335 . . 7943285 14775564 -15072990
20261109 20261111 . . . . -4683333 -1223196 10227966 -2329699
20261110 20261112 . . . -10037379 -450000 3030278 . . 86193 -5487783
20261111 20261113 . -4407382 . 5520149 -6129012 -9613636 21341667 . -14065870 -8550930
20261112 20261116 -24413397 -12040727 . -10329032 3038372 -11717606 .
20261113 20261117 -4619826 . -2589037 8102632 -19110141 3323585
20261116 20261118 -33812832 7092579 -29987367 -25742740 . -4000296 -10901306 -5211905 -23892136 -9197045
20261117 20261119 . . -1142384 -6247101 -9434105 -6650000
20261118 20261120 12402113 . -10471786 . -13735024 -279352
20261119 20261123 -3293602 19302237 1377676 651591 .
20261120 20261124 .
20261123 20261125 . . -5717857 1817574 . . 18947993 . 14113107 -4683871
20261124 20261126 . -5223869 -4409627 -2554829 . -3413311 -11851869 . . .
20261125 20261127 . . . . 1941697 9093568 9607143 . 12242308 .
20261126 20261130 . 4762766 -4894444 . 13099039 . -748507 . 4279730 6071739
20261127 20261201 . . . . -4078319 1547650 -3056061 14673457 -236780 215557
20261130 20261202 . . 27934687 1262465 4960822 -6100460 . . . 133333
20261201 20261203 . -9605937 -2709036 6564747 -10229180 157815 . 1825099 . .
20261202 20261204 -6943506 -7257512 -9400000 -10816625 -10343704 1398429 934768
20261203 20261207 -17737952 18623569 -16656897 2114103 -12408406 -15066322 800000 . . -5742553
20261204 20261208 . -681303 5487847 -10665827 . -6496512 -8646721 1115412 15292397
20261207 20261209 . -2206669 3916197 9617114 -4037444 11426076 20247051 -9945839
20261208 20261210 . -8017568 -7983760 . . -11475641 . -7058969 5595455 -2350000
20261209 20261211 20634337 . 2582787 13960828 9874484 2819231 -9551124 -2078866 -953356 -9507301
20261210 20261214 -16802941 -2141843 -7500093 -3340173 . -1551695 -74060 . . -4855177
20261211 20261215 11457984 -2859639 -2169902 -14628168 -9876230 2984817 1565113 7341808 13999918 .
20261214 20261216 . . . -5503599 . -6498587 -11718473 -8732334 . -17790521
20261215 20261217 . . . . . .
20261216 20261218 . . . . .
"""

# rows, closed, profitable, severe, profit %, severe %, mean net %
EXPECTED = {
    "year": [
        (615, 540, 250, 90, "46.30", "16.67", "-0.17"),
        (409, 332, 145, 72, "43.67", "21.69", "-0.30"),
        (357, 246, 96, 60, "39.02", "24.39", "-0.94"),
        (236, 137, 53, 44, "38.69", "32.12", "-2.10"),
        (245, 108, 30, 48, "27.78", "44.44", "-5.67"),
    ],
    "official": [
        (116, 92, 38, 21, "41.30", "22.83", "-0.88"),
        (113, 80, 29, 21, "36.25", "26.25", "-1.79"),
        (107, 67, 30, 17, "44.78", "25.37", "-0.40"),
        (80, 48, 19, 17, "39.58", "35.42", "-1.59"),
        (103, 41, 9, 20, "21.95", "48.78", "-6.71"),
    ],
}


def test_early_coverage_and_core_identity():
    assert BASE["first_d"] == "20260105" and BASE["last_d"] == "20260911"
    assert BASE["through"] == ASOF
    assert BASE["model"] == MODEL == BASE["inputs"]["stability/roll_core2026.json"]
    assert BASE["variant"] == "roll_core"
    groups = BASE["year"]["groups"]
    assert BASE["year"]["days"] == 169 and sum(g["rows"] for g in groups) == 1379
    assert sum(g["closed"] for g in groups[1:]) == 1035
    assert (groups[0]["rows"], groups[0]["closed"]) == (36, 31)


def replay():
    for line in RETURNS.strip().splitlines():
        d, u, *values = line.split()
        snap = BASE["days"][d]
        scores = snap["scores"]
        assert sorted(v[0] for v in scores.values()) == list(range(1, len(values) + 1))
        day = dict(d=d, u=u, kind="replay", rows=[])
        doc = dict(signal_date=d, bundle_sha256=snap["bundle"], rows=[])
        for code, (prom, _, _) in scores.items():
            doc["rows"].append(dict(ts_code=code, promotion_rank=prom))
            value = values[prom - 1]
            net = None if value == "." else int(value) / 1e8
            # Use T+1 as a synthetic exit for already-closed records only.
            day["rows"].append(dict(code=code, prom=prom, ridge=None, r1=None, r2=None,
                                    status="已模拟退出" if net is not None else "待核验",
                                    fill=net is not None, exit=u if net is not None else None,
                                    net=net, pnl=net))
        daily_levels(day, doc, snap["board_sha"], BASE, {}, None)
        yield day


def summarize(group):
    n = group["closed"]
    return (group["rows"], n, group["wins"], group["severe"],
            f"{100 * group['wins'] / n:.2f}", f"{100 * group['severe'] / n:.2f}",
            f"{100 * group['net_sum'] / n:.2f}")


def test_dashboard_ten_bands_as_of_20261216():
    days = list(replay())
    assert len(days) == 62 and [d["d"] for d in days] == sorted(BASE["days"])
    assert sum(len(d["rows"]) for d in days) == 519
    rates = performance(BASE, days, ASOF)
    assert rates["forward"] == empty()
    assert "prior" not in rates
    for name, values in EXPECTED.items():
        period = rates["current"][name]
        assert period["days"] == {"year": 231, "official": 62}[name]
        assert [summarize(g) for g in period["groups"][1:]] == values
    # Optional direct check against every original result, never a moving feed.
    snapshot = os.environ.get("DC20_R5_OBSERVATIONS_20261216")
    if snapshot:
        data = json.loads(Path(snapshot).read_bytes())
        assert data["asof"] == ASOF and data["r5Model"] == MODEL
        assert data["rates"] == performance(BASE, data["days"], ASOF)
        assert [d["d"] for d in data["days"]] == [d["d"] for d in days]
        for frozen, actual in zip(days, data["days"]):
            assert frozen["u"] == actual["u"] and actual["r5_kind"] == "replay"
            by_code = {r["code"]: r for r in actual["rows"]}
            assert len(by_code) == len(frozen["rows"])
            for row in frozen["rows"]:
                r = by_code[row["code"]]
                for k in ("prom", "r5_level", "r5_score"):
                    assert r[k] == row[k]
                if row["net"] is None:
                    assert r["pnl"] is None
                else:
                    assert r["net"] == pytest.approx(row["net"], abs=5.01e-9)
        for name, values in EXPECTED.items():
            assert [summarize(g) for g in data["rates"]["current"][name]["groups"][1:]] == values


def test_zero_is_not_win_and_severe_boundary():
    window = empty()
    for n in (None, 0., -.08, .05):
        add(window, 1, n)
    g = window["groups"][1]
    assert (g["rows"], g["closed"], g["wins"], g["severe"]) == (4, 3, 1, 1)
    add(window, None, .2)
    assert window["groups"][0]["wins"] == 1


def sample():
    row = dict(code="003021.SZ", prom=5, ridge=None, profit=None, r5_level=1, r5_score=.30,
               fill=True, status="已模拟退出", exit="20261221", net=.01, pnl=990.0)
    return [dict(d=FIRST, u="20260916", kind="replay", rows=[]),
            dict(d=START, u="20261221", kind="forward", r5_kind="forward", rows=[row]),
            dict(d="20261221", u="20261223", kind="late", rows=[])]


def run(days):
    return performance(BASE, days, days[-1]["d"])


def test_no_rank_needed_no_double_count_no_mutation():
    days = sample()
    old = deepcopy((days, BASE))
    a = run(days)
    assert run(days) == a and old == (days, BASE)
    assert a["forward"]["groups"][1]["wins"] == a["current"]["official"]["groups"][1]["wins"] == 1
    assert a["current"]["year"]["groups"][1]["wins"] == 213
    days[1]["rows"] *= 2
    with pytest.raises(ValueError, match="duplicate"):
        run(days)


@pytest.mark.parametrize("change", [dict(fill=False), dict(pnl=None), dict(exit="20261218"),
                                    dict(exit="20261222"), dict(status="已成交 · 价格衔接待核"),
                                    dict(status="等待成交核验")])
def test_unsettled_missing_and_future_results_not_zeros(change):
    days = sample()
    days[1]["rows"][0].update(change)
    stats = run(days)
    for w in [stats["forward"], stats["current"]["official"]]:
        assert w["groups"][1]["rows"] == 1 and w["groups"][1]["closed"] == 0


@pytest.mark.parametrize("change", [dict(r5_level=2), dict(r5_score=.81), dict(pnl=-10)])
def test_inconsistent_band_or_pnl_rejected(change):
    days = sample()
    days[1]["rows"][0].update(change)
    with pytest.raises(ValueError):
        run(days)


def test_ungraded_and_year_boundary():
    days = sample()
    row = dict(days[1]["rows"][0], code="000001.SZ", r5_level=None, r5_score=None, exit="20270106")
    days.append(dict(d="20270104", u="20270106", kind="partial", rows=[row]))
    days.append(dict(d="20270106", u="20270108", kind="late", rows=[]))
    a = run(days)
    assert a["current"]["official"]["groups"][0]["closed"] == 1
    assert a["current"]["year"]["groups"][0] == BASE["year"]["groups"][0]
    assert a["forward"]["days"] == 1


def test_forward_must_be_a_new_on_time_observation():
    for change in [dict(d=ASOF), dict(kind="late"), dict(r5_kind="replay")]:
        days = sample()
        days[1].update(change)
        with pytest.raises(ValueError):
            run(days)
