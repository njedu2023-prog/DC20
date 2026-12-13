"""DC20 two-slot simulation. Dates are signal dates. Empty slots earn zero."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from predict import export_bundle
from train import KEY, engineer, load_predictions, rank, scores

OUT = Path("results")
PERIODS = {
    "五年": (20210101, 20251231),
    "年内": (20260101, 20261208),
    "近期": (20260914, 20261208),
    "年初至9月11日": (20260101, 20260911),
}
PERIODS.update({str(y): (y * 10000 + 101, y * 10000 + 1231) for y in range(2021, 2026)})


def apply_gate(a, baseline, oof_rank, estimate, level=0.20):
    # Only past D scores are used for percentile calibration. Initial year unchanged.
    yr = a.signal_date // 10000
    cuts = {}
    threshold = pd.Series(np.nan, index=a.index)
    for year in range(2022, 2027):
        past = a.signal_date.between(20210401, year * 10000 - 1)
        cuts[str(year)] = {}
        for slot in (1, 2):
            cut = estimate[past & (oof_rank == slot)].quantile(level)
            cuts[str(year)][str(slot)] = cut
            threshold.loc[(yr == year) & (baseline == slot)] = cut
    return baseline.mask(estimate < threshold, 0), cuts, threshold


def ci(arr, block=5):
    arr = np.array(arr)
    n = len(arr)
    rng = np.random.default_rng(20261213)
    part = np.array([np.roll(arr, -k) for k in range(block)]).cumsum(axis=0)
    batches = []
    for i in range(20):
        sample = part[block - 1, rng.integers(n, size=(1000, n // block))].sum(axis=1)
        if n % block:
            sample += part[n % block - 1, rng.integers(n, size=1000)]
        batches.append(sample)
    return np.quantile(np.concatenate(batches), [0.025, 0.975])


def summarize(t):
    closed = t[t.filled]
    z = closed.groupby("actual_exit_date").cash.sum().cumsum().to_numpy()
    z = np.r_[0, z]
    return dict(
        signals=len(t),
        skip=int(t.skip.sum()),
        unfilled=int((~t.filled & ~t.skip).sum()),
        fills=len(closed),
        win=(closed.cash > 0).mean(),
        avg=closed.slot_net_return.mean(),
        median=closed.slot_net_return.median(),
        pnl=t.cash.sum(),
        gain_loss=closed.cash.clip(lower=0).sum() / -closed.cash.clip(upper=0).sum(),
        drawdown=(z - np.maximum.accumulate(z)).min(),
        max_win=closed.cash.max(),
        max_loss=closed.cash.min(),
        trimmed=t.cash.sum() - t.cash.nlargest(3).sum(),
        loss8=int((closed.slot_net_return <= -0.08).sum()),
        per_signal=t.cash.mean(),
    )


def gates(p):
    q = p["fill"] * p["pay"]
    gross = 0.5 * p["edge"] + 0.25 * p["forest"] + 0.25 * q
    return {
        "gross": gross,
        "risk": gross - 0.05 * p["fill"] * (p.risk - 0.25),
        "linear": p.lin,
        "fill_weighted": q,
        "downside": p["tail"],
        "win": p.win - 0.5 * p.risk,
    }


def run(box=None):
    OUT.mkdir(exist_ok=True)
    Path("frozen").mkdir(exist_ok=True)
    a = pd.read_csv("panel.csv.gz")
    p = load_predictions(a)
    assert (
        len(a) == len(p)
        and not a.duplicated(KEY).any()
        and a.equals(a.sort_values(KEY))
    )
    assert a.loc[a.eligible_day, "pnl"].notna().all()
    assert (a.loc[a.proxy_fill.eq(0) & a.eligible_day, "pnl"] == 0).all()
    assert (
        a.loc[a.actual_exit_date.notna(), "actual_exit_date"]
        >= a.loc[a.actual_exit_date.notna(), "scheduled_exit_date"]
    ).all()
    assert (
        a.loc[a.label_available_date.notna(), "label_available_date"] <= 20261211
    ).all()
    r = rank(a, scores(a, p))
    b = a.old
    assert (b == r.old).all()
    reg = gates(p)
    thresholds = {}
    out = a[KEY + ["old"]].copy()
    picked = Path("frozen/choice.txt").read_text().strip()
    approaches = {
        "原版": (b, b),
        "按季重训Ridge": (r.walk, r.walk),
        "重排": (r[picked], r[picked]),
    }
    traces = []
    latest = {}
    for k, name in [("gross", "收益过滤"), ("downside", "亏损过滤")]:
        v, c, t = apply_gate(a, b, r.anchor, reg[k])
        thresholds[k] = c
        latest[k] = c["2026"]
        out[k] = reg[k]
        out[k + "_skip"] = v.eq(0)
        approaches[name] = (b, v)
        approaches["滚动基线+" + name] = (
            r.anchor,
            apply_gate(a, r.anchor, r.anchor, reg[k])[0],
        )
        out[k + "_cut"] = t
    if box is not None:
        export_bundle(box, latest)
    Path("frozen/cuts.json").write_text(json.dumps(thresholds, indent=2))
    out.loc[(b <= 2) & a.signal_date.ge(20260101)].to_csv(
        OUT / "scores_2026.csv", index=False
    )
    cap = pd.read_csv("archives/capacity.csv")
    capacity = a.merge(
        cap[KEY + ["capacity_price_match"]], on=KEY, how="left", validate="one_to_one"
    ).capacity_price_match
    z = engineer(a, pd.read_csv("archives/limits.csv"))
    all_present = z.notna().all(axis=1).groupby(a.signal_date).transform("all")
    book = a.join(out.drop(columns=KEY + ["old"]))
    book["capacity_stress_fail"] = (
        capacity.eq(0)
        & a.entry_price_source.eq("DAILY_OPEN_PROXY")
        & a.proxy_fill.eq(1)
    )
    book["complete_features"] = all_present
    inconsistent = pd.read_csv("archives/unverified_amounts.csv")
    book["amount_stress_fail"] = book.merge(
        inconsistent, on=KEY, how="left", validate="one_to_one"
    ).reported_auction_amount.lt(1e7)

    book["notional"] = (
        np.floor(1e5 / (100 * 1.0045 * a.entry_price)) * 100 * a.entry_price
    )
    rows = []
    paired = []
    for name, (base, action) in approaches.items():
        t = book.loc[base.le(2) & a.eligible_day].copy()
        t["skip"] = action.loc[t.index].eq(0)
        t["slot"] = base.loc[t.index]
        t["filled"] = ~t.skip & t.proxy_fill.eq(1)
        t["cash"] = t.pnl.mask(t.skip, 0)
        if name in ["原版", "收益过滤", "亏损过滤"]:
            traces.append(t.assign(method=name))
        for key, (lo, hi) in PERIODS.items():
            u = t.loc[t.signal_date.between(lo, hi)]
            for slot in (1, 2, 0):
                v = u[u.slot.eq(slot)] if slot else u
                metrics = summarize(v)
                rows.append(dict(window=key, method=name, slot=slot, **metrics))
                if name not in ["收益过滤", "亏损过滤"] or key not in list(PERIODS)[:4]:
                    continue
                delta = v.cash - v.pnl
                by_d = delta.groupby(v.signal_date).sum()
                changed = v.loc[v.skip & v.proxy_fill.eq(1)]
                avoid = changed.pnl.clip(upper=0).sum()
                sacrificed = changed.pnl.clip(lower=0).sum()
                stress = delta.where(~v.capacity_stress_fail, 0)
                fees = delta + v.notional.where(v.skip & v.proxy_fill.eq(1), 0) * 0.002
                lo5, hi5 = ci(by_d)
                lo10, hi10 = ci(by_d, 10)
                paired.append(
                    dict(
                        window=key,
                        method=name,
                        slot=slot,
                        delta=delta.sum(),
                        skip=v.skip.sum(),
                        changed=len(changed),
                        avoided=-avoid,
                        sacrificed=sacrificed,
                        ci_lower=lo5,
                        ci_upper=hi5,
                        lo10=lo10,
                        hi10=hi10,
                        extra_cost_20bp=fees.sum(),
                        capacity=stress.sum(),
                        low_unverified=delta[~v.amount_stress_fail].sum(),
                        complete_features=delta[v.complete_features].sum(),
                        remove_best=delta.sum() - max(0, delta.max()),
                        remove_best3=delta.sum()
                        - delta.clip(lower=0).nlargest(3).sum(),
                    )
                )
    pd.DataFrame(rows).round(7).to_csv(OUT / "metrics.csv", index=False)
    pd.DataFrame(paired).round(2).to_csv(OUT / "paired.csv", index=False)
    cols = [
        "signal_date",
        "slot",
        "ts_code",
        "name",
        "source",
        "exec_date",
        "scheduled_exit_date",
        "actual_exit_date",
        "entry_price",
        "label_status",
        "proxy_fill",
        "slot_net_return",
        "pnl",
        "gross",
        "gross_cut",
        "gross_skip",
        "downside",
        "downside_cut",
        "downside_skip",
        "capacity_stress_fail",
        "complete_features",
    ]
    t = traces[0][cols].sort_values(["signal_date", "slot"]).copy()
    for tag in ("gross", "downside"):
        t[tag + "_cash"] = t.pnl.mask(t[tag + "_skip"], 0)
    t.rename(
        columns=dict(
            zip(
                cols + ["gross_cash", "downside_cash"],
                "信号日 盈利名次 股票代码 名称 样本来源 买入观察日 计划退出日 实际模拟退出日 入场参考价 核验状态 模拟成交 扣费收益率 原版盈亏 收益分 收益阈值 收益过滤跳过 亏损分 亏损阈值 亏损过滤跳过 容量压力不通过 当日特征完整 收益过滤盈亏 亏损过滤盈亏".split(),
            )
        )
    ).to_csv(
        OUT / "逐笔对照.csv", index=False, encoding="utf-8-sig", float_format="%.9g"
    )
    grid = []
    for k, s in reg.items():
        for rate in (
            [0.10, 0.15, 0.175, 0.20, 0.225, 0.25, 0.30]
            if k in ["gross", "downside"]
            else [0.1, 0.2, 0.3]
        ):
            v = apply_gate(a, b, r.anchor, s, rate)[0]
            ww = apply_gate(a, r.anchor, r.anchor, s, rate)[0]
            dct = dict(method=k, level=rate)
            for period, (lo, hi) in list(PERIODS.items())[:3]:
                mask = a.eligible_day & a.signal_date.between(lo, hi)
                for i in (1, 2):
                    dct[period + str(i)] = -a.pnl[mask & b.eq(i) & v.eq(0)].sum()
                    if period == "五年":
                        dct["滚动" + str(i)] = -a.pnl[
                            mask & r.anchor.eq(i) & ww.eq(0)
                        ].sum()
            grid.append(dct)
    pd.DataFrame(grid).round(3).to_csv(OUT / "sensitivity.csv", index=False)


if __name__ == "__main__":
    run()
