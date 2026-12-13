"""Frozen 猎锋一号 RC25 auxiliary scores for a single complete D cohort.

The packaged 2026 weights are data-only NumPy arrays. No fitting, model
downloads or unpickling. Independent ranking and publication remain the
caller's responsibility. A rejected cohort must keep the full Ridge list.
"""

import hashlib
import io
import lzma
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

MODEL_SHA256 = "a9f92584c0954d183c928deaa50011b01ca163ee88d77c25bd0e801fc33f5bec"
TRAINING_LABEL_CUTOFF = 20251231
QUOTES = ["d_open", "d_close", "d_high", "d_low", "d_volume"]
# 'tail' is observation-only. It is never used in the production rank.
_HEADS = ["edge", "pay", "fill", "win", "risk", "tail"]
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


def _engineer(p):
    # all features must be observable on D. Encode only within a single slate.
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


@lru_cache(maxsize=1)
def _weights():
    packed = Path(__file__).with_name("rc25.npz.xz").read_bytes()
    if hashlib.sha256(packed).hexdigest() != MODEL_SHA256:
        raise ValueError("RC25 artifact hash mismatch")
    with np.load(io.BytesIO(lzma.decompress(packed)), allow_pickle=False) as src:
        w = dict(src)
    if w["models"].tolist() != _HEADS or w["cutoff"].item() != TRAINING_LABEL_CUTOFF:
        raise ValueError("RC25 artifact vintage mismatch")

    # Preorder forest. Left branch is the following node; the offset
    # to its sibling is stored for each internal node. Only leaf values
    # are needed. Missing inputs are rejected before any tree is evaluated.
    split = w["feature"] >= 0
    w["jump"] = np.ones(len(split), dtype=np.int32)
    w["jump"][split] += w["right"]
    w["bound"] = np.zeros(len(split), dtype=np.float32)
    w["bound"][split] = w["threshold"]
    w["leaf"] = np.zeros(len(split))
    w["leaf"][~split] = w["leaves"]
    return w


def _predict(z):
    w = _weights()
    if list(z) != w["features"].tolist():
        raise ValueError("RC25 feature order mismatch")
    x = z.to_numpy(dtype=np.float32)
    if not np.isfinite(x).all():
        raise CohortError("RC25 missing/nonfinite feature")
    # Six symmetric-tree CatBoost heads. Bit 0 is the first depth split.
    bits = x[:, w["split"]] > w["border"]
    idx = np.sum(bits * np.array([1, 2, 4, 8]), axis=-1)
    values = np.take_along_axis(w["value"][None, :, :, :], idx[..., None], axis=3)
    raw = np.cumsum(values[..., 0], axis=2)[:, :, -1] + w["bias"]
    raw[:, 2:5] = 1.0 / (1.0 + np.exp(-raw[:, 2:5]))
    out = pd.DataFrame(raw, columns=_HEADS)

    # ExtraTrees compares float32 inputs to float64 thresholds. For any
    # float32 x, x <= t iff x <= floor_float32(t). The exporter checked
    # floor_float32(t) <= t < next_float32(floor_float32(t)) at every split.
    pos = np.tile(w["roots"], (len(x), 1))
    while True:
        row, tree = np.nonzero(w["feature"][pos] >= 0)
        if len(row) == 0:
            break
        node = pos[row, tree]
        left = x[row, w["feature"][node]] <= w["bound"][node]
        pos[row, tree] += np.where(left, 1, w["jump"][node])
    out["forest"] = np.cumsum(w["leaf"][pos], axis=1)[:, -1] / len(w["roots"])
    return out


class CohortError(ValueError):
    """Reject the whole D input without masking model integrity failures."""


def _validate(x):
    if not 1 <= len(x) <= 10 or x.ts_code.duplicated().any():
        raise CohortError("RC25 invalid candidate count or duplicate code")
    if not x.ts_code.map(
        lambda t: isinstance(t, str) and bool(re.fullmatch(r"[0-9]{6}\.(SH|SZ)", t))
    ).all():
        raise CohortError("RC25 invalid stock code")
    day = x.signal_date.astype(str)
    if day.nunique() != 1 or not re.fullmatch("[0-9]{8}", day.iat[0]):
        raise CohortError("RC25 requires one YYYYMMDD date")
    if (
        int(day.iat[0]) <= TRAINING_LABEL_CUTOFF
        or datetime.strptime(day.iat[0], "%Y%m%d").weekday() >= 5
    ):
        raise CohortError("RC25 invalid signal date")
    a = x.drop(columns=["ts_code", "signal_date"])
    if (
        a.isna().any().any()
        or not all(t.kind in "iuf" for t in a.dtypes)
        or not np.isfinite(a).all().all()
    ):
        raise CohortError("RC25 incomplete numeric inputs")
    if not x.fixed.rank(method="first", ascending=False).eq(x.old).all():
        raise CohortError("RC25 original rank and score disagree")
    if (
        (x[QUOTES] <= 0).any().any()
        or not x.d_open.between(x.d_low, x.d_high).all()
        or not x.d_close.between(x.d_low, x.d_high).all()
    ):
        raise CohortError("RC25 invalid D prices or volume")
    rates = [
        "five_year_recent_20d_rate",
        "five_year_recent_60d_rate",
        "five_year_stock_prior_rate",
    ]
    if ((x[rates] < 0) | (x[rates] > 1)).any().any():
        raise CohortError("RC25 invalid historical rates")
    sizes = ["focus_pool_size", "stage2_pool_size", "stage3_pool_size"]
    integers = sizes + ["promotion_rank", "open_times", "delta_open_times"]
    if (x[integers] != x[integers].round()).any().any() or (x[sizes] < 0).any().any():
        raise CohortError("RC25 invalid ranks or counts")
    if (
        x.promotion_rank.duplicated().any()
        or not x.promotion_rank.between(1, 10).all()
        or (x.promotion_rank > x.focus_pool_size).any()
        or (x[sizes].nunique() != 1).any()
        or (x.focus_pool_size != x.stage2_pool_size + x.stage3_pool_size).any()
        or not x.stage_2.isin([0, 1]).all()
        or (x.stage_2 + x.stage_3 != 1).any()
    ):
        raise CohortError("RC25 inconsistent promotion data")
    share = (
        x.stage2_pool_size * x.stage_2 + x.stage3_pool_size * x.stage_3
    ) / x.focus_pool_size
    if (share - x.stage_pool_share).abs().gt(1e-8).any():
        raise CohortError("RC25 inconsistent stage pool share")
    for col in ("turnover_ratio", "open_times", "seal_ratio"):
        if ((x[col] < 0) | (x[col] - x["delta_" + col] < -1e-8)).any():
            raise CohortError("RC25 negative path value")
    if (x.turnover_ratio - x.turnover_ratio.round(2)).abs().gt(1e-8).any():
        raise CohortError("RC25 expects turnover in percentage points")
    if (x.last_min - x.first_min - x.seal_span_min).abs().gt(1e-6).any():
        raise CohortError("RC25 invalid seal span")
    for start, end in (
        (x.first_min, x.last_min),
        (x.first_min - x.delta_first_min, x.last_min - x.delta_last_min),
    ):
        if (start > end + 1e-6).any():
            raise CohortError("RC25 seal times reversed")
        for time in (start, end):
            if (
                (time < -5.000001)
                | (time > 330.000001)
                | time.between(120.000001, 209.999999)
            ).any():
                raise CohortError("RC25 invalid seal time from 09:30")


def score_day(rows):
    """Return scores keyed by code. Caller verifies the independent D roster."""
    fields = ["ts_code", "signal_date", "fixed", "old"] + FEATS + QUOTES + PATHS
    try:
        x = pd.DataFrame.from_records(rows, columns=fields)
        x = x.sort_values("ts_code").reset_index(drop=True)
        _validate(x)
        x["signal_date"] = x.signal_date.astype(int)
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise CohortError("RC25 invalid input records") from exc
    out = _predict(_engineer(x))

    def norm(series):
        g = series.groupby(x.signal_date)
        return (
            (series - g.transform("mean")) / g.transform("std").clip(lower=1e-8)
        ).fillna(0)

    out["anchor_z"] = norm(x.fixed)
    out["odds_z"] = norm(out["fill"] * (out.win - 0.46 - 0.6 * (out.risk - 0.25)))
    out["score"] = 0.75 * out.anchor_z + 0.25 * out.odds_z
    out["gross"] = 0.5 * out.edge + 0.25 * out.forest + 0.25 * out["fill"] * out.pay
    if not np.isfinite(out).all().all():
        raise ValueError("RC25 nonfinite forecast")
    return out.set_index(x.ts_code).to_dict(orient="index")
