"""Research only. Pooled cross-sectional ranking. No inference from T data."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier, CatBoostRanker, CatBoostRegressor
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

KEY = ["signal_date", "ts_code"]
FEATS = [
    "promotion_rank",
    "d_pct_change",
    "volume_ratio",
    "ret_2d",
    "ret_5d",
    "ret_10d",
    "volatility_5d",
    "volatility_20d",
    "stage_pool_share",
    "five_year_board_stage_delta",
    "five_year_streak_runup",
    "five_year_pre_streak_1d_return",
    "five_year_recent_20d_rate",
    "five_year_recent_60d_rate",
    "five_year_stock_prior_rate",
    "focus_pool_size",
    "stage2_pool_size",
    "stage3_pool_size",
    "stage_2",
    "stage_3",
]
PATHS = [
    "turnover_ratio",
    "first_min",
    "last_min",
    "open_times",
    "seal_ratio",
    "seal_span_min",
    "delta_first_min",
    "delta_last_min",
    "delta_open_times",
    "delta_turnover_ratio",
    "delta_seal_ratio",
    "log_change_amount",
    "log_change_fd_amount",
]


def engineer(x, paths):
    # all features must be observable on D. Encode only within a single slate.
    p = x.merge(paths[KEY + PATHS], on=KEY, how="left", validate="one_to_one")
    z = p[FEATS].copy()
    z["price"] = np.log(p.d_close)
    z["traded"] = np.log1p(p.d_close * p.d_volume)
    z["body"] = p.d_close / p.d_open - 1
    z["range"] = (p.d_high - p.d_low) / p.d_close
    z["oneprice"] = (p.d_high == p.d_low).astype(float)
    z["gap"] = p.d_open / p.d_close * (1 + p.d_pct_change / 100) - 1
    z["vrlog"] = np.log(p.volume_ratio.clip(0.01, 100))
    z["runpre"] = (1 + p.ret_10d) / (1 + p.five_year_streak_runup) - 1
    z["vol_resid"] = p.volatility_5d - p.volatility_20d
    z["prev5"] = (1 + p.ret_10d) / (1 + p.ret_5d) - 1
    z["market_delta"] = p.five_year_recent_20d_rate - p.five_year_recent_60d_rate
    z["auction_strength"] = z.gap - z["range"]
    z["sh"] = p.ts_code.str.endswith("SH").astype(int)
    z[PATHS] = p[PATHS]
    z["seal_strength"] = np.log1p(z.seal_ratio) * np.exp(-z.last_min.clip(0, 330) / 180)
    z["supply"] = z.turnover_ratio / (1 + z.seal_ratio)
    z["locked_cash"] = np.log1p(z.seal_ratio * p.d_volume * p.d_close)
    for c in [
        "price",
        "traded",
        "gap",
        "range",
        "volume_ratio",
        "ret_5d",
        "ret_10d",
        "volatility_20d",
        "five_year_stock_prior_rate",
        "turnover_ratio",
        "first_min",
        "last_min",
        "open_times",
        "seal_ratio",
        "log_change_amount",
        "locked_cash",
        "delta_turnover_ratio",
    ]:
        g = z[c].groupby(p.signal_date)
        z["rel_" + c] = g.rank(pct=True)
        if c in (
            "gap",
            "volume_ratio",
            "volatility_20d",
            "turnover_ratio",
            "first_min",
            "seal_ratio",
        ):
            z["med_" + c] = g.transform("median")
    for c in [
        "gap",
        "oneprice",
        "runpre",
        "volatility_20d",
        "traded",
        "rel_seal_ratio",
        "rel_turnover_ratio",
    ]:
        z["heat_" + c] = z[c] * (z.five_year_recent_20d_rate - 0.38)
        z["stage3_" + c] = z[c] * z.stage_3
    return z.replace([np.inf, -np.inf], np.nan)


def ridge(alpha):
    return make_pipeline(
        SimpleImputer(strategy="median", keep_empty_features=True),
        StandardScaler(),
        Ridge(alpha=alpha, solver="svd"),
    )


def fit(a, z, tr, te):
    t = a.loc[tr]
    X = z.loc[tr].copy()
    V = z.loc[te].copy()
    y = t.slot_net_return
    fill = t.proxy_fill.eq(1)
    sid = t.signal_date
    # tree models may handle fat tails through shrinkage, clipped fit targets and ordinal objectives
    w = np.power(0.5, (t.idx.max() - t.idx) / 520)
    pars = dict(
        iterations=155,
        learning_rate=0.046,
        depth=4,
        l2_leaf_reg=14,
        random_seed=125,
        verbose=False,
        thread_count=3,
        allow_writing_files=False,
    )
    box = {}
    estimates = {}

    def add(name, model, target, cols=None, sub=None, **kw):
        col = list(X) if cols is None else cols
        rows = X.index if sub is None else X.index[sub]
        model.fit(X.loc[rows, col], target.loc[rows], **kw)
        box[name] = {"model": model, "cols": col}
        estimates[name] = (
            model.predict_proba(V[col])[:, 1]
            if isinstance(model, CatBoostClassifier)
            else model.predict(V[col]).ravel()
        )

    add("walk", ridge(10), y, FEATS)
    add("lin", ridge(800), y.clip(-0.22, 0.28))
    add("edge", CatBoostRegressor(**pars), y.clip(-0.22, 0.32), sample_weight=w)
    add(
        "excess",
        CatBoostRegressor(**pars),
        y.clip(-0.26, 0.32) - y.clip(-0.26, 0.32).groupby(sid).transform("mean"),
    )
    add("fill", CatBoostClassifier(**pars), fill.astype(int))
    add(
        "pay",
        CatBoostRegressor(**pars),
        y.clip(-0.30, 0.36),
        sub=fill,
        sample_weight=w[fill],
    )
    add("risk", CatBoostClassifier(**pars), (y <= -0.08).astype(int), sub=fill)
    add("win", CatBoostClassifier(**pars), y.gt(0).astype(int), sub=fill)
    add("tail", CatBoostRegressor(**pars), y.clip(upper=0))
    add(
        "forest",
        ExtraTreesRegressor(
            n_estimators=225,
            min_samples_leaf=28,
            max_features=0.44,
            random_state=91,
            n_jobs=3,
        ),
        y.clip(-0.26, 0.35),
    )
    add(
        "pair",
        CatBoostRanker(**dict(pars, iterations=110, loss_function="PairLogit")),
        y.clip(-0.25, 0.35),
        group_id=sid.to_numpy(),
    )
    return pd.DataFrame(estimates, index=V.index), box


def estimate(a):
    paths = pd.read_csv("archives/limits.csv")
    z = engineer(a, paths)
    chunks = []
    audit = []
    for lo, hi in [
        (
            y * 10000 + m * 100 + 1,
            y * 10000 + (m + 3) * 100 + 1 if m != 10 else (y + 1) * 10000 + 101,
        )
        for y in range(2021, 2026)
        for m in [1, 4, 7, 10]
        if (y, m) > (2021, 1)
    ] + [(20260101, 20270101)]:
        tr = (a.signal_date < lo) & (
            a.eligible_day & (a.label_available_date < lo)
        ).groupby(a.signal_date).transform("all")
        te = (a.signal_date >= lo) & (a.signal_date < hi)
        assert (
            not (te & tr).any()
            and a.loc[tr, "label_available_date"].max() < a.loc[te, "signal_date"].min()
        )
        rec = {
            "start": lo,
            "end_exclusive": hi,
            "n": int(tr.sum()),
            "n_day": a[tr].signal_date.nunique(),
            "max_label": int(a[tr].label_available_date.max()),
            "test": int(te.sum()),
        }
        print(rec, flush=True)
        audit.append(rec)
        pred, box = fit(a, z, tr, te)
        chunks.append(pred)
    pd.DataFrame(audit).to_csv("folds.csv", index=False)
    pred = pd.concat(chunks).reindex(a.index)
    a[KEY].join(pred).to_csv("pred.csv.gz", index=False)
    return pred, box


def load_predictions(a):
    tab = pd.read_csv("pred.csv.gz")
    if not tab[KEY].equals(a[KEY]):
        raise ValueError("Predictions do not match the panel dates and stocks")
    return tab.drop(columns=KEY)


def scores(a, p):
    # Standardise the signal cross section, never use a future distribution.
    d = a.signal_date

    def norm(s):
        g = s.groupby(d)
        return ((s - g.transform("mean")) / g.transform("std").clip(lower=1e-8)).fillna(
            0
        )

    h = p.fillna(0)
    anchor = norm(p.walk.where(d < 20260101, a.fixed))
    b = {k: norm(h[k]) for k in ["lin", "edge", "excess", "forest", "pair"]}
    b["expect"] = norm(h["fill"] * h.pay)
    b["safety"] = norm(h["fill"] * (h.pay - 0.055 * (h.risk - 0.25)))
    b["odds"] = norm(h["fill"] * (h.win - 0.46 - 0.6 * (h.risk - 0.25)))
    b["blend"] = (b["edge"] + b["expect"] + b["excess"] + b["forest"] + b["pair"]) / 5
    b["balance"] = (b["blend"] + b["safety"] + b["odds"]) / 3
    b["bag"] = (b["lin"] + b["blend"] + b["balance"]) / 3
    b["cautious"] = b["blend"] * 0.7 + norm(h["tail"]) * 0.3
    # risk adjusted two-slot objective. Same score, no duplicates, no new trade on no-fill.
    out = {"old": a.fixed, "walk": norm(p.walk), "anchor": anchor}
    for name, v in b.items():
        for pct in [25, 50, 100]:
            out[name + str(pct)] = anchor * (1 - pct / 100) + v * pct / 100
    return (
        pd.DataFrame(out)
        .where(d.ge(20210401), -a.promotion_rank, axis=0)
        .assign(old=a.fixed)
    )


def rank(a, s):
    return s.groupby(a.signal_date).rank(ascending=False, method="first")


def evaluate(a, r, mask):
    ar = a.loc[mask]
    R = r.loc[mask]
    ret = ar.pnl.values[:, None]

    def pts(q):
        v = (R == q).values * ret
        return (
            pd.DataFrame(v, columns=R.columns, index=ar.signal_date.to_numpy())
            .groupby(level=0)
            .sum()
        )

    x = pts(1)
    y = pts(2)

    def metric(x):
        diff = x.sub(x.anchor, axis=0)
        years = diff.groupby(diff.index // 10000).sum()
        return pd.DataFrame(
            {
                "profit": x.sum(),
                "adv": diff.sum(),
                "upyears": (years > 0).sum(),
                "worst": years.min(),
                "risk": x.std() * np.sqrt(len(x)),
            }
        )

    m = metric(x).add_suffix("1").join(metric(y).add_suffix("2"))
    m["J"] = (
        m[["adv1", "adv2"]].min(axis=1)
        + 0.25 * (m.adv1 + m.adv2)
        + 0.25 * m[["worst1", "worst2"]].min(axis=1)
        - 0.2 * (m.risk1 + m.risk2)
    )
    return m.sort_values("J", ascending=False)


if __name__ == "__main__":
    a = pd.read_csv("panel.csv.gz")
    if "fit" in sys.argv:
        p, final_box = estimate(a)
    else:
        p, final_box = load_predictions(a), None
    r = rank(a, scores(a, p))
    r.to_csv("ranks.csv.gz", index=False)
    hist = evaluate(
        a,
        r,
        a.signal_date.between(20220101, 20251231)
        & a.eligible_day
        & a.label_available_date.lt(20260101).groupby(a.signal_date).transform("all"),
    )
    choice = hist.drop(["old", "walk", "anchor"]).index[0]
    hist.to_csv("dev.csv")
    Path("frozen").mkdir(exist_ok=True)
    Path("frozen/choice.txt").write_text(choice)
    print(choice, hist.head().round(1).to_string())
    from evaluate import run

    run(final_box)
