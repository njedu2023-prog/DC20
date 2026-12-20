"""Frozen DC20 T-close classifier and three-window exit policy.

Input prices use integer fen. View/settlement code must separately verify buy
eligibility, capacity and next-session price limits before using a plan.
No network, date inference, parameter fitting or trading interface.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import io
import math
from pathlib import Path

import numpy as np


MODEL_VERSION = "DC20-3X-20261218-v1"
TRAINING_END = 20260911
MODEL_SHA256 = "ba12097a09e09bc12089f7ed664bba63130e76e6247b5c4d9a5a33ed19ca0a1a"
MODEL_PATH = Path(__file__).with_name("exit_20260911.npz")

MARKET_FIELDS = (
    "breadth m_return m_body failed max_run carry_ret carry_body carry_open "
    "carry_rate carry_bad leaders_ret leaders_rate leaders_body leaders_bad "
    "large_up large_dn cap_share d_breadth d_carry d_failed breadth_shift "
    "heat_shift ladder_shift cash_shift relative day_gap d_range ret5 ret20 "
    "prev_strength prior_spread prior_sigma prior_caps v_base d_v_base"
).split()
MINUTE_FIELDS = (
    "t_open30_ret t_early_retrace t_midday_ret t_pm_to_1430 t_tail30_ret "
    "t_tail30_volshare t_tail10_ret t_tail10_volshare t_tail5_ret "
    "t_tail5_volshare t_tail30_vwap_gap t_pm_drawdown t_tail30_clv "
    "t_tail30_signed t_tail10_signed t_pm_up_time t_limit_breaks t_tail30_rvol"
).split()
# Persistent column order for dc20-t-close-100-v1. No outcome belongs here.
BASE_FIELDS = (
    "open_gap body close_ret high_vs_open low_vs_open close_location high_vs_close "
    "range_over_prev close_limit touched_limit stage3 log_close_fen "
    "log_amount log_amount_ratio log_volume_ratio log1p_turn log_turn_ratio log_auction "
    "log_auction_cash_share log_auction_volume_share log_close_vwap log1p_d_seal_ratio "
    "first_seal_fraction last_seal_fraction log1p_d_opens log1p_t_seal_ratio log1p_t_opens "
    "above_x_volume cash_x_body auction_x_gap strength_x_body above_x_location turn_x_body "
    "d_net_share t_net_share d_large_share t_large_share net_change large_change large_minus_net "
    "net_x_volume large_x_above large_x_body net_x_auction net_x_large large_x_turn net_x_location"
).split()
FEATURE_NAMES = tuple(BASE_FIELDS + MARKET_FIELDS + MINUTE_FIELDS)
CATEGORY = ("偏弱", "普通", "偏强")


@lru_cache(maxsize=1)
def _load(path=None, sha=None):
    raw = (path or MODEL_PATH).read_bytes()
    if hashlib.sha256(raw).hexdigest() != (sha or MODEL_SHA256):
        raise ValueError("DC20 exit model checksum mismatch")
    with np.load(io.BytesIO(raw), allow_pickle=False) as model:
        if model["schema"].tolist() != [1, TRAINING_END, 96, 100, 153]:
            raise ValueError("DC20 exit model version mismatch")
        arrays = dict(model)
    arrays["hits"] = np.unpackbits(arrays["hits"], axis=1, count=153).astype(float)
    for x in arrays.values():
        x.setflags(write=False)
    return arrays


def _ratio(a, b):
    if a is None or b is None or b <= 0 or not math.isfinite(a + b):
        return None
    return a / b


def _log(x):
    return math.log(x) if x is not None and x > 0 else None


def _log1(x):
    return math.log1p(x) if x is not None and x >= 0 else None


def _mul(a, b):
    return a * b if a is not None and b is not None else None


def _minute(n):
    if not n or not math.isfinite(n):
        return None
    h, m = int(n) // 10000, int(n) // 100 % 100
    if not (9 <= h <= 15 and m < 60):
        return None
    return (h * 60 + m - 570 - (90 if h >= 13 else 0)) / 240


def _base(row):
    """Original 12 price/structure, 21 activity and 14 money flow terms."""
    p, o, h, l, c, up = [int(row[k]) for k in ("prev", "entry", "high", "low", "close", "limit")]
    if not (p > 0 and 0 < l <= min(c, o) <= max(c, o) <= h <= up and int(row["stage"]) in (2, 3)):
        raise ValueError("Invalid OHLC or stage")
    position = (c - l) / max(h - l, 1)
    x = [
        o / p - 1, c / o - 1, c / p - 1, h / o - 1, l / o - 1, position,
        h / c - 1, (h - l) / p, float(c == up), float(h == up),
        float(int(row["stage"]) == 3), math.log(c),
    ]

    def read(key):
        a = row.get(key)
        return float(a) if a is not None and a != "" and math.isfinite(float(a)) else None

    d, t, vd, vt, td, tt, auc, aq, fd, tf, do, to, first, last = map(
        read, ("d_amount t_amount d_vol t_vol d_turn t_turn t_auction t_auction_vol "
               "d_fd t_fd d_opens t_opens d_first d_last").split()
    )
    # Amount in thousands of yuan, turnover volume in lots, auction volume in shares.
    vwap = _ratio(_mul(t, 1000), vt)
    above = _log(_ratio(c, vwap))
    volume = _log(_ratio(vt, vd))
    cash = _log(_ratio(t, d))
    auction = _log(_ratio(auc, _mul(t, 1000)))
    strength = _log1(_ratio(fd, _mul(d, 1000)))
    flows = [
        _log(t), cash, volume, _log1(tt), _log(_ratio(tt, td)), _log(auc),
        auction, _log(_ratio(aq, _mul(vt, 100))), above, strength,
        _minute(first), _minute(last), _log1(do),
        _log1(_ratio(tf, _mul(t, 1000))) if c == up else 0.,
        _log1(to) if c == up else 0., _mul(above, volume), _mul(cash, c / o - 1),
        _mul(auction, o / p - 1), _mul(strength, c / o - 1),
        _mul(above, position), _mul(_log1(tt), c / o - 1),
    ]

    def money(day, kind, amount):
        return _ratio(_mul(read(day + "_" + kind), 10.), amount)

    def sub(a, b):
        return a - b if a is not None and b is not None else None

    dn, tn = money("d", "net_mf_amount", d), money("t", "net_mf_amount", t)
    dl, tl = money("d", "large_net", d), money("t", "large_net", t)
    return x + flows + [
        dn, tn, dl, tl, sub(tn, dn), sub(tl, dl), sub(tl, tn),
        _mul(tn, volume), _mul(tl, above), _mul(tl, c / o - 1), _mul(tn, auction),
        _mul(tn, tl), _mul(tl, _log1(tt)), _mul(tn, position),
    ]


def _identity(row):
    return int(row["d"]), int(row["t"]), row["code"]


def _inputs(records, market, intraday):
    features = []
    for row, state, tape in zip(records, market, intraday, strict=True):
        key = _identity(row)
        if key != _identity(state) or key != _identity(tape):
            raise ValueError("DC20 D/T/code alignment failure")
        if not TRAINING_END < key[0] < key[1]:
            raise ValueError("DC20 exit plan requires training end < D < T")
        if str(tape.get("available", True)).lower() not in ("true", "1"):
            raise ValueError("T minute observations absent")
        features.append(
            _base(row) + [state[k] for k in MARKET_FIELDS] + [tape[k] for k in MINUTE_FIELDS]
        )
    values = np.array(features, dtype=float)
    if values.shape[1] != len(FEATURE_NAMES) or len(FEATURE_NAMES) != 100 or not np.isfinite(values[:, 47:]).all():
        raise ValueError("DC20 market/minute features incomplete")
    return values


def _normalize(w):
    return w / np.maximum(w.sum(1, keepdims=True), 1.e-60)


def _classify(m, x, ranks):
    """Apply the previous T-only classifier unchanged, including seat correction."""
    a = m["kernel_centers"]
    raw = np.where(np.isfinite(x), x, m["kernel_md"])
    b = np.clip((raw - m["kernel_mu"]) / m["kernel_sd"], -3, 3) * m["kernel_scale"]
    d = np.maximum(0., (b * b).sum(1)[:, None] + (a * a).sum(1)[None, :] - 2 * b @ a.T)
    w = _normalize(np.exp(-1.75 * d))
    for seat in (1, 2):
        mask = ranks == seat
        if mask.any():
            local = _normalize(w[mask] * (m["kernel_seats"] == seat)[None, :])
            effective = 1. / np.maximum((local * local).sum(1, keepdims=True), 1.e-20)
            alpha = effective / (effective + 175.)
            w[mask] = (1 - alpha) * w[mask] + alpha * local
    weak, strong = (_normalize(w) @ m["kernel_class"]).T
    weak_cut, strong_cut = m["kernel_cut"]
    return np.where(strong >= strong_cut, 2, np.where(weak >= weak_cut, 0, 1))


def _weights(m, prefix, x, ranks):
    """Traverse frozen trees and accumulate leaf mass over their valuation bases."""
    index = m[prefix + "index"]
    ids = m[prefix + "ids"]
    bounds = m[prefix + "slices"]
    splits = m[prefix + "feature"]
    cuts = m[prefix + "threshold"]
    z = np.where(np.isfinite(x), x, m[prefix + "md"])
    w = np.zeros((len(z), len(index)))
    for i in range(len(splits)):
        node = np.zeros(len(z), dtype=int)
        for _ in range(5):
            column = splits[i, node]
            moving = np.flatnonzero(column >= 0)
            if not len(moving):
                break
            right = z[moving, column[moving]] > cuts[i, node[moving]]
            node[moving] = 2 * node[moving] + 1 + right
        for leaf in np.unique(node):
            start, end = bounds[i, leaf]
            w[np.ix_(node == leaf, ids[start:end])] += 1. / (end - start)
    w /= len(splits)
    for k in (1, 2):
        mask = ranks == k
        if mask.any():
            h = w[mask] * (m["seat"][index] == k)[None, :]
            h /= np.maximum(h.sum(1, keepdims=True), 1.e-14)
            eff = 1. / np.maximum((h * h).sum(1, keepdims=True), 1.e-14)
            adj = np.where(h.sum(1, keepdims=True) > 0, np.minimum(.3, eff / (eff + 180)), 0)
            w[mask] = h * adj + w[mask] * (1 - adj)
    if not np.allclose(w.sum(1), 1.):
        raise ValueError("Invalid DC20 leaf mass")
    return w


def _scores(m, prefix, w):
    # Stress-weighted valuation less half a standard error, clustered by five signal days.
    g = m["gain"][m[prefix + "index"]]
    boundaries = m[prefix + "blocks"]
    mean = w @ g
    ss = np.zeros_like(mean)
    for start, end in zip(boundaries, boundaries[1:]):
        h = w[:, start:end]
        residual = h @ g[start:end] - h.sum(1, keepdims=True) * mean
        ss += residual * residual
    n = len(boundaries) - 1
    return mean - .5 * np.sqrt(ss * n / (n - 1))


def _prices(close, action):
    """The 153 paths in their original order. Always round in integer fen."""
    up, down = (110 * close + 50) // 100, (90 * close + 50) // 100
    if action < 150:
        i, j = divmod(action, 5)
        a = -500 + 50 * i
        b, c = [(25, 25), (75, 75), (150, 150), (50, 150), (150, 50)][j]
        px = []
        for bp in (a, a - b, a - b - c):
            rounded = (close * (10000 + bp) + 5000) // 10000
            px.append(min(rounded, (px[-1] if px else up) - 1))
    else:
        steps = [(1, 2, 3), (1, 3, 5), (2, 4, 6)][action - 150]
        px = [up - v for v in steps]
    if not 0 < down <= px[2] < px[1] < px[0] < up:
        raise ValueError("Invalid T-close inferred price band")
    return px


def predict(records, market, intraday, *, weights=None):
    """Return per-stock three-price candidates in input order before capacity checks."""
    if len(records) != len(market) or len(records) != len(intraday):
        raise ValueError("DC20 exit feature count mismatch")
    if not records:
        return []
    x = _inputs(records, market, intraday)
    rank = np.array([int(row["rank"]) for row in records])
    m = _load() if weights is None else weights
    category = _classify(m, x[:, :47], rank)
    a, b = _weights(m, "a_", x, rank), _weights(m, "b_", x, rank)
    scores = np.minimum(_scores(m, "a_", a), _scores(m, "b_", b))
    if not np.isfinite(scores).all():
        raise ValueError("Invalid DC20 candidate scores")
    actions = scores.argmax(1)
    hits = a @ m["hits"]
    outputs = []
    for i, row in enumerate(records):
        j = int(actions[i])
        outputs.append({
            "code": row["code"],
            "prices_fen": _prices(int(row["close"]), j),
            "category": CATEGORY[category[i]],
            "active": bool(category[i] != 2 and scores[i, j] > 0),
            "score_bp": float(scores[i, j] * 10000),
            "fill_probability": float(np.clip(hits[i, j], 0, 1)),
        })
    return outputs
