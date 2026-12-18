"""DC20 after-close data contract. No raw provider data is published.

prepare() takes a frozen D list and never reads a quotation beyond T.
session() separately verifies one completed day for the historical simulator.
All dates are YYYYMMDD. Prices use integer fen and volumes use shares in bars.
"""
from __future__ import annotations

import csv
import json
import math
import os
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import numpy as np

MAIN = ("000", "001", "002", "003", "600", "601", "603", "605")
CN = timezone(timedelta(hours=8))
FIELDS = {
    "daily": "open,high,low,close,pre_close,vol,amount",
    "daily_basic": "turnover_rate",
    "stk_limit": "up_limit,down_limit",
    "stk_auction": "price,vol,amount",
    "limit_list_d": "limit,open_times,fd_amount,first_time,last_time",
    "moneyflow": "net_mf_amount,buy_lg_amount,buy_elg_amount,sell_lg_amount,sell_elg_amount",
}


class DataError(ValueError):
    """Safe to display. Never include provider response bodies or credentials."""


def require(test, reason):
    if not test:
        raise DataError(reason)


def date_value(day):
    require(bool(re.fullmatch(r"[0-9]{8}", str(day))), "INVALID_SESSION")
    try:
        return datetime.strptime(str(day), "%Y%m%d").date()
    except ValueError:
        raise DataError("INVALID_SESSION") from None


def completed(day):
    now = datetime.now(CN)
    val = date_value(day)
    require(val < now.date() or (val == now.date() and now.hour >= 15), "SESSION_NOT_CLOSED")


def code_ok(code):
    return isinstance(code, str) and code.startswith(MAIN) and bool(
        re.fullmatch(r"(?:0[0-9]{5}\.SZ|6[0-9]{5}\.SH)", code)
    )


def number(x):
    try:
        f = float(x)
    except (TypeError, ValueError, OverflowError):
        raise DataError("NUMERIC_FIELD_MISSING") from None
    require(math.isfinite(f) and not isinstance(x, bool), "NUMERIC_FIELD_INVALID")
    return f


def integer(x, multiplier=1):
    try:
        v = Decimal(str(x)) * multiplier
        require(v.is_finite() and v == v.to_integral_value(), "UNIT_MISMATCH")
        return int(v)
    except (InvalidOperation, TypeError, OverflowError):
        raise DataError("UNIT_MISMATCH") from None


def fen(x):
    return integer(x, 100)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise DataError("EXTERNAL_REDIRECT_BLOCKED")


def _provider(api, params, fields):
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    require(bool(token), "TUSHARE_TOKEN_REQUIRED")
    req = urllib.request.Request(
        "https://api.tushare.pro",
        data=json.dumps(dict(api_name=api, params=params, fields=fields, token=token)).encode(),
        headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=25) as response:
            data = response.read(12_000_001)
        require(len(data) <= 12_000_000 and token.encode() not in data, "PROVIDER_BODY_REJECTED")
        payload = json.loads(data)
        require(payload.get("code") == 0, "PROVIDER_REJECTED")
        block = payload["data"]
        cols = block["fields"]
        require(sorted(cols) == sorted(fields.split(",")), "PROVIDER_SCHEMA_CHANGED")
        return [dict(zip(cols, item, strict=True)) for item in block["items"]]
    except Exception:
        raise DataError("UNAVAILABLE_" + api.upper()) from None


class Market:
    """One instance per job, shared between the two lists. Cache is memory-only."""

    def __init__(self, raw_root=None, *, query=None):
        self.root = Path(raw_root) if raw_root else None
        self._query = query or _provider
        self._tables = {}
        self._sessions = {}
        self._calendar = {}
        self._wait = 0.0
        self._delay = 0 if query else .35

    def _fetch(self, api, params, fields):
        for attempt in range(3):
            time.sleep(max(0., self._wait - time.monotonic()))
            self._wait = time.monotonic() + self._delay
            try:
                return self._query(api, params, fields)
            except DataError as exc:
                if attempt == 2 or str(exc) == "TUSHARE_TOKEN_REQUIRED":
                    raise
                time.sleep(1 + attempt)

    def calendar(self, start, end):
        start, end = str(start), str(end)
        days = (date_value(end) - date_value(start)).days
        require(0 <= days <= 1800, "INVALID_CALENDAR_SPAN")
        if (start, end) not in self._calendar:
            rows = self._fetch("trade_cal", dict(exchange="SSE", start_date=start, end_date=end),
                               "exchange,cal_date,is_open")
            seen, opened = set(), []
            for row in rows:
                day = str(row["cal_date"])
                date_value(day)
                require(start <= day <= end and day not in seen and row.get("exchange") == "SSE"
                        and str(row.get("is_open")) in {"0", "1"}, "CALENDAR_CONFLICT")
                seen.add(day)
                if int(row["is_open"]):
                    opened.append(day)
            require(len(seen) == days + 1, "INCOMPLETE_CALENDAR")
            self._calendar[start, end] = sorted(opened)
        return list(self._calendar[start, end])

    def _table(self, day, api):
        completed(day)
        if (day, api) in self._tables:
            return self._tables[day, api]
        path = self.root / day[:4] / day / (api + ".csv") if self.root else None
        if path and api in ("daily", "stk_limit") and path.is_file():
            with path.open(encoding="utf-8-sig") as fp:
                records = list(csv.DictReader(fp))
        else:
            params = dict(trade_date=day)
            if api == "limit_list_d":
                params["limit_type"] = "U"
            records = self._fetch(api, params, "ts_code,trade_date," + FIELDS[api])
        result = {}
        for row in records:
            key = row.get("ts_code")
            require(key and key not in result and str(row.get("trade_date")) == day,
                    "DAILY_IDENTITY_CONFLICT")
            if api == "limit_list_d":
                require(row["limit"] == "U", "BOARD_DIRECTION_CONFLICT")
            result[key] = row
        require(api == "limit_list_d" or len(result) >= 2500, "INCOMPLETE_" + api.upper())
        self._tables[day, api] = result
        return result

    def session(self, day, code):
        """OHLC and reference close are unadjusted fen. Check pre_close against
        the prior actual close before settling across a corporate action."""
        day = str(day)
        completed(day)
        require(code_ok(code), "INVALID_SECURITY")
        if (day, code) in self._sessions:
            return self._sessions[day, code]
        daily = self._table(day, "daily").get(code)
        bounds = self._table(day, "stk_limit").get(code)
        require(daily and bounds, "MISSING_DAILY_QUOTE")
        try:
            price = {k: fen(daily[k]) for k in ("pre_close", "open", "high", "low", "close")}
            price.update(up=fen(bounds["up_limit"]), down=fen(bounds["down_limit"]))
            require(0 < price["down"] <= price["low"] <= min(price["open"], price["close"])
                    <= max(price["open"], price["close"]) <= price["high"] <= price["up"]
                    and price["pre_close"] > 0, "DAILY_BOUNDS_CONFLICT")
            vol = integer(daily["vol"], 100)
            require(vol > 0, "NO_DAILY_VOLUME")
            iso = date_value(day).isoformat()
            raw = self._fetch("stk_mins", dict(ts_code=code, freq="1min",
                              start_date=iso + " 09:30:00", end_date=iso + " 15:00:00"),
                              "ts_code,trade_time,open,high,low,close,vol,amount")
            bars = _bars(iso, code, raw, price, vol)
            if len(raw) == 240:
                # A feed without a standalone opening bar may omit the auction.
                # Never infer a volume multiplier from unexplained discrepancies.
                gap = vol - sum(bar[4] for bar in bars)
                if gap:
                    auction = self._table(day, "stk_auction")[code]
                    require(fen(auction["price"]) == price["open"] and
                            integer(auction["vol"]) == gap, "MINUTE_VOLUME_UNIT_CONFLICT")
        except (KeyError, TypeError, IndexError):
            raise DataError("SESSION_FIELD_MISSING") from None
        self._sessions[day, code] = dict(price, date=day, code=code, bars=bars)
        return self._sessions[day, code]

    def prepare(self, d, t, u, rows):
        d, t, u = str(d), str(t), str(u)
        completed(t)
        start = (date_value(t) - timedelta(days=65)).strftime("%Y%m%d")
        require(date_value(d) < date_value(t) < date_value(u), "DATE_ORDER")
        dates = self.calendar(start, u)
        require(len(dates) >= 25 and dates[-3:] == [d, t, u], "DATE_NOT_ADJACENT")
        codes = [r["code"] for r in rows]
        require(len(codes) == len(set(codes)) and all(code_ok(c) for c in codes),
                "INVALID_FROZEN_LIST")
        # Only calendar labels can extend past T. No T+1 prices enter this path.
        days = dates[-25:-1]
        hist = {code: [] for code in codes}
        states, last = {}, {}
        for day in days:
            day_data = self._table(day, "daily")
            limits = self._table(day, "stk_limit")
            states[day], last = _breadth(day, day_data, limits, last, hist)
        tables = {day: {k: self._table(day, k) for k in FIELDS if k != "stk_auction" or day == t}
                  for day in (d, t)}
        records, market, intraday, errors = [], [], [], {}
        for source in rows:
            code = source["code"]
            try:
                row = _record(d, t, u, source, tables)
                state = _stock_state(row, hist[code], states[d], states[t])
                intra = _minute_features(row, self.session(t, code)["bars"])
            except DataError as exc:
                errors[code] = str(exc)
                continue
            except (KeyError, TypeError, ValueError, ArithmeticError, IndexError):
                errors[code] = "FEATURE_INPUT_INVALID"
                continue
            records.append(row)
            market.append(state)
            intraday.append(intra)
        return records, market, intraday, errors


def _bars(iso, code, raw, day, daily_shares):
    """The standalone 09:30 record is not a continuous-trading minute."""
    times = [iso + f" {m//60:02d}:{m%60:02d}:00"
             for m in (*range(571, 691), *range(781, 901))]
    opening = iso + " 09:30:00"
    by_time = {}
    for r in raw:
        key = r["trade_time"]
        require(r["ts_code"] == code and key not in by_time, "MINUTE_IDENTITY_CONFLICT")
        by_time[key] = r
    first = by_time.pop(opening, None)
    require(sorted(by_time) == times, "MINUTE_CLOCK_CONFLICT")
    bars = []
    previous = day["open"]
    for key in times:
        r = by_time[key]
        a, h, l, c = (fen(r[k]) for k in ("open", "high", "low", "close"))
        v = integer(r["vol"])
        require(day["low"] <= l <= min(a, c) <= max(a, c) <= h <= day["high"] and v >= 0,
                "MINUTE_BOUNDS_CONFLICT")
        require(v > 0 or a == h == l == c == previous, "ZERO_VOLUME_PRICE_CHANGE")
        previous = c
        bars.append([a, h, l, c, v])
    quantity = sum(b[4] for b in bars)
    require(previous == day["close"] and 0 < quantity <= daily_shares, "DAILY_MINUTE_CONFLICT")
    if first is not None:
        require(fen(first["open"]) == day["open"] and
                quantity + integer(first["vol"]) == daily_shares, "MINUTE_VOLUME_UNIT_CONFLICT")
    return bars


def _record(d, t, u, source, tables):
    code = source["code"]
    stage, rank = integer(source["stage"]), integer(source["rank"])
    require(stage in (2, 3) and rank >= 0, "FROZEN_RANK_CONFLICT")
    a, b = tables[d], tables[t]
    previous, daily = a["daily"][code], b["daily"][code]
    prev = fen(previous["close"])
    entry, high, low, close = [fen(daily[k]) for k in ("open", "high", "low", "close")]
    limit = fen(b["stk_limit"][code]["up_limit"])
    require(prev == fen(daily["pre_close"]), "REFERENCE_CLOSE_CHANGED")
    require(prev == fen(a["stk_limit"][code]["up_limit"]) and
            limit == (prev * 110 + 50) // 100, "LIMIT_REGIME_CHANGED")
    record = dict(d=d, t=t, code=code, stage=stage, rank=rank, prev=prev, entry=entry,
                  high=high, low=low, close=close, limit=limit, u=u, name=source.get("name", code))
    for key, tab in (("d", a), ("t", b)):
        price = tab["daily"][code]
        board = tab["limit_list_d"].get(code)
        require(bool(board) == (key == "d" or close == limit), "BOARD_EVENT_MISSING")
        flow = tab["moneyflow"][code]
        large = [number(flow[x + "_amount"]) for x in ("buy_lg", "buy_elg", "sell_lg", "sell_elg")]
        record.update({key + "_vol": number(price["vol"]),
                       key + "_amount": number(price["amount"]),
                       key + "_turn": number(tab["daily_basic"][code]["turnover_rate"]),
                       key + "_fd": number(board["fd_amount"]) if board else None,
                       key + "_opens": integer(board["open_times"]) if board else None,
                       key + "_net_mf_amount": number(flow["net_mf_amount"]),
                       key + "_large_net": round(large[0] + large[1] - large[2] - large[3], 2)})
        require(min(record[key + x] for x in ("_amount", "_vol", "_turn")) > 0,
                "DAILY_AMOUNT_INVALID")
        if board:
            require(record[key + "_fd"] >= 0 and record[key + "_opens"] >= 0, "BOARD_EVENT_INVALID")
        if key == "d":
            record["d_first"], record["d_last"] = integer(board["first_time"]), integer(board["last_time"])
            require(92500 <= record["d_first"] <= record["d_last"] <= 150000, "INVALID_SEAL_TIMES")
    auction = b["stk_auction"][code]
    amount, volume = fen(auction["amount"]), integer(auction["vol"])
    require(fen(auction["price"]) == entry and amount > 0 and volume > 0, "AUCTION_CONFLICT")
    # Match the production capacity arithmetic (2 fen tolerance, CNY 10m floor).
    capacity = ("UNKNOWN" if abs(entry * volume - amount) > 2 else
                "VERIFIED" if amount >= 1_000_000_000 else "INSUFFICIENT")
    shares = 10_000_000 * 10_000 // (entry * 100 * 10_045) * 100
    missing = entry == limit or capacity == "INSUFFICIENT" or not shares
    record.update(t_auction=amount / 100, t_auction_vol=volume, capacity=capacity,
                  shares=0 if missing else shares, state="NO_FILL" if missing else "PENDING")
    return record


def _mean(x):
    return float(np.mean(x)) if len(x) else 0.


def _med(x):
    return float(np.median(x)) if len(x) else 0.


def _breadth(day, daily, limits, last, history):
    """Only standard +/-10% main-board rows enter daily market ratios."""
    cross, streak = [], {}
    for code, r in daily.items():
        if not code.startswith(MAIN) or code not in limits:
            continue
        o, h, l, c, p, v = (number(r.get(k) or 0) for k in
                             ("open", "high", "low", "close", "pre_close", "vol"))
        if min(o, h, l, c, p, v) <= 0:
            continue
        up = number(limits[code].get("up_limit") or 0)
        down = number(limits[code].get("down_limit") or 0)
        normal = abs(up - p * 1.1) <= .00501 and abs(down - p * .9) <= .00501
        count = last.get(code, 0)
        run = count + 1 if normal and c == up else 0
        if run:
            streak[code] = run
        if normal:
            cross.append((c / p - 1, o / p - 1, c / o - 1, c == up, h == up,
                          c == down, run, count, v * c))
        if code in history:
            history[code].append((int(day), o, h, l, c, p, v, run))
    require(len(cross) >= 2400, "MARKET_COVERAGE_TOO_LOW")
    ret, gap, body, cap, hit, floor, run, prior, cash = np.asarray(cross).T
    leaders, chain = prior >= 1, prior >= 2
    state = dict(
        breadth=_mean(ret > 0), m_return=_med(ret), m_body=_med(body),
        up_n=int(cap.sum()), down_n=int(floor.sum()), failed=1 - cap.sum() / max(hit.sum(), 1),
        multi=int((run >= 2).sum()), max_run=int(run.max()),
        y_up=int(leaders.sum()), y_multi=int(chain.sum()), carry_ret=_med(ret[leaders]),
        carry_body=_med(body[leaders]), carry_open=_med(gap[leaders]),
        carry_rate=_mean(cap[leaders]), carry_bad=_mean(ret[leaders] <= -.05),
        leaders_ret=_med(ret[chain]), leaders_rate=_mean(cap[chain]),
        leaders_body=_med(body[chain]), leaders_bad=_mean(ret[chain] <= -.05),
        large_up=_mean(ret > .05), large_dn=_mean(ret < -.05),
        cap_share=cash[cap > 0].sum() / cash.sum()
    )
    return state, streak


def _stock_state(r, history, d, t):
    require(len(history) >= 20 and [z[0] for z in history[-2:]] == [int(r["d"]), int(r["t"])],
            "INSUFFICIENT_HISTORY")
    hist = np.asarray(history, dtype=float)
    ret, turn = hist[:, 4] / hist[:, 5] - 1, hist[:, 6]
    base = hist[:-1-r["stage"]][-15:]
    pre = base[:, 4] / base[:, 5] - 1
    vol = np.median(base[:, 6])
    prev = history[-2]
    return dict(d=int(r["d"]), t=int(r["t"]), code=r["code"], **t,
                d_breadth=d["breadth"], d_carry=d["carry_body"], d_up=d["up_n"],
                d_failed=d["failed"], breadth_shift=t["breadth"] - d["breadth"],
                heat_shift=math.log((t["up_n"] + 1) / (d["up_n"] + 1)),
                ladder_shift=t["carry_rate"] - d["carry_rate"],
                cash_shift=t["cap_share"] - d["cap_share"],
                relative=r["close"] / r["prev"] - 1 - t["leaders_ret"],
                day_gap=prev[1] / prev[5] - 1, d_range=(prev[2] - prev[3]) / prev[5],
                ret5=np.prod(1 + ret[-5:]) - 1, ret20=np.prod(1 + ret[-20:]) - 1,
                prev_strength=np.prod(1 + pre) - 1, prior_spread=_med((base[:, 2] - base[:, 3]) / base[:, 5]),
                prior_sigma=np.std(pre), prior_caps=int((base[:, 7] > 0).sum()),
                v_base=np.log(turn[-1] / vol), d_v_base=np.log(turn[-2] / vol), history_n=len(hist))


def _minute_features(r, bars):
    _, hi, lo, cl, v = np.array(bars, dtype=np.int64).T
    total, close = r["t_vol"] * 100, r["close"]
    out = dict(t_open30_ret=cl[29] / r["entry"] - 1,
               t_early_retrace=cl[29] / hi[:30].max() - 1,
               t_midday_ret=cl[119] / cl[29] - 1,
               t_pm_to_1430=cl[209] / cl[119] - 1)
    for n in (30, 10, 5):
        out[f"t_tail{n}_ret"] = close / cl[-n-1] - 1
        out[f"t_tail{n}_volshare"] = v[-n:].sum() / total
    weights = v[-30:]
    proxy = (hi[-30:] + lo[-30:] + cl[-30:]) / 3
    vwap = (weights * proxy).sum() / max(weights.sum(), 1)
    top, bottom = hi[-30:].max(), lo[-30:].min()
    sealed = cl == r["limit"]
    out.update(
        t_tail30_vwap_gap=close / max(1, vwap) - 1 if weights.sum() else 0.,
        t_pm_drawdown=(cl[119:] / np.maximum.accumulate(cl[119:]) - 1).min(),
        t_tail30_clv=.5 if top == bottom else (close - bottom) / max(1, top - bottom),
        t_tail30_signed=(np.sign(np.diff(cl[-31:])) * weights).sum() / max(weights.sum(), 1),
        t_tail10_signed=(np.sign(np.diff(cl[-11:])) * weights[-10:]).sum() / max(weights[-10:].sum(), 1),
        t_pm_up_time=sealed[120:].mean(),
        t_limit_breaks=np.log1p((sealed[:-1] & (lo[1:] < r["limit"]) & (v[1:] > 0)).sum()),
        t_tail30_rvol=np.sqrt((np.diff(np.log(cl[-31:])) ** 2).sum()),
    )
    # Same serialized precision used for forest training and the 20261218 freeze.
    return dict(d=int(r["d"]), t=int(r["t"]), code=r["code"], available=True,
                **{k: float(format(value, ".12g")) for k, value in out.items()})
