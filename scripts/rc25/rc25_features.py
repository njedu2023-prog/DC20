"""Reconstruct the original RC25 D cross section from a verified Ridge snapshot.

Only Git-bound dated market files at or before D are read. A missing row must
invalidate the whole overlay because percentile and median features use the full
eligible slate. The caller keeps the original Ridge order on FeatureError.
"""
import csv
from datetime import datetime
import hashlib
import io
import json
import math
import re


CALENDAR = "data/market/trade_cal_sse.csv"
BASE = (
    "promotion_rank d_pct_change volume_ratio ret_2d ret_5d ret_10d "
    "volatility_5d volatility_20d stage_pool_share five_year_board_stage_delta "
    "five_year_streak_runup five_year_pre_streak_1d_return five_year_recent_20d_rate "
    "five_year_recent_60d_rate five_year_stock_prior_rate focus_pool_size "
    "stage2_pool_size stage3_pool_size"
).split()


class FeatureError(ValueError):
    """A required D source, identity or price path was unavailable or inconsistent."""


def _check(ok, reason):
    if not ok:
        raise FeatureError(reason)


def _number(row, key):
    value = row[key]
    _check(type(value) in (float, int, str) and math.isfinite(float(value)), "INVALID_" + key.upper())
    return float(value)


def _csv(raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    _check(reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames), "CSV_HEADER")
    return reader


def _minute(value):
    h, mmss = divmod(int(value), 10000)
    minute, second = divmod(mmss, 100)
    _check(value == int(value) and minute < 60 and second < 60
           and 92500 <= value <= 150010 and not 113011 <= value <= 125949, "INVALID_SEAL_TIME")
    # Natural minutes from 09:30, including lunch. 09:25 is -5.
    return h * 60 + minute + second / 60 - 570


def _limit(row, stage):
    _check(row["limit_type"] == "U" and _number(row, "limit_times") == stage,
           "STREAK_STAGE_MISMATCH")
    values = {k: _number(row, k) for k in ("amount", "fd_amount", "open_times", "turnover_ratio")}
    _check(min(values.values()) >= 0 and values["amount"] > 0 and _number(row, "close") > 0
           and values["open_times"].is_integer(), "INVALID_LIMIT_FIELDS")
    first, last = _minute(_number(row, "first_time")), _minute(_number(row, "last_time"))
    _check(first <= last, "INVERTED_SEAL_TIME")
    return dict(values, first_min=first, last_min=last, seal_ratio=values["fd_amount"] / values["amount"])


def _path(events):
    # The middle board validates the path. Only the first and D enter the deltas.
    first, last = events[0], events[-1]
    out = {"seal_span_min": last["last_min"] - last["first_min"]}
    for field in ("first_min", "last_min", "open_times", "turnover_ratio", "seal_ratio"):
        out[field] = last[field]
        out["delta_" + field] = last[field] - first[field]
    for field in ("amount", "fd_amount"):
        out["log_change_" + field] = math.log1p(last[field]) - math.log1p(first[field])
    return out


def _build(snapshot, read):
    day = snapshot["signal_date"]
    _check(re.fullmatch(r"20[0-9]{6}", day), "SIGNAL_DATE")
    generated = datetime.fromisoformat(snapshot["prediction_generated_at_utc"].replace("Z", "+00:00"))
    source = snapshot["D_source_evidence"]
    bound = {b["receipt_path"]: b["sha256"] for b in source["source_file_bindings"]}
    bindings = {}

    def load(path, registered=False):
        raw = read(path)
        digest = hashlib.sha256(raw).hexdigest()
        if registered:
            _check(bound.get(path) == digest, "RIDGE_BINDING_MISMATCH")
        bindings[path] = digest
        return raw

    dates = [r["cal_date"] for r in _csv(load(CALENDAR, True))
             if r["exchange"] == "SSE" and r["is_open"] == "1" and r["cal_date"] <= day]
    _check(len(dates) >= 3 and dates[-1] == day and dates == sorted(set(dates)), "CALENDAR")
    rows = snapshot["prediction"]["rows"]
    codes = {r["ts_code"] for r in rows}
    _check(0 < len(rows) == len(codes) <= 10 and
           sorted(r["candidate_rank"] for r in rows) == list(range(1, len(rows) + 1)), "RIDGE_SLATE")
    _check(all(r["board_stage"] in (2, 3) and r["signal_date"] == r["feature_as_of_date"] == day
               for r in rows), "FEATURE_DATE_OR_STAGE")
    sessions = dates[-max(r["board_stage"] for r in rows):]
    limits = []
    for date in sessions:
        _check(re.fullmatch(r"20[0-9]{6}", date), "SESSION_DATE")
        prefix = f"data/market/raw/{date[:4]}/{date}/"
        meta = json.loads(load(prefix + "_sync_meta.json", date == day))
        synced = datetime.fromisoformat(meta["created_at_utc"].replace("Z", "+00:00"))
        _check(meta["strict_dated_source"] is True and meta["trade_date"] == meta["requested_trade_date"]
               == meta["resolved_trade_date"] == date and synced <= generated, "SOURCE_NOT_AS_OF_D")

        def market_table(name):
            path = prefix + name + ".csv"
            entries = [item for item in meta["files"] if item["name"] == name]
            _check(len(entries) == 1, "MISSING_OR_DUPLICATE_RECEIPT")
            entry = entries[0]
            raw = load(path, name == "daily")
            _check(entry["success"] is True and entry["date_scoped"] is True
                   and entry["source_trade_date"] == date and entry["dated_path"] == path
                   and entry["bytes"] == len(raw) and entry["sha256"] == bindings[path],
                   "MARKET_RECEIPT_MISMATCH")
            result = {}
            for r in _csv(raw):
                _check(r["trade_date"] == date, "MIXED_MARKET_DATE")
                code = r["ts_code"]
                if code in codes:
                    _check(code not in result, "DUPLICATE_MARKET_ROW")
                    result[code] = r
            return result

        limits.append(market_table("limit_list_d"))
        if date == day:
            quotes = market_table("daily")

    inputs = []
    for r in sorted(rows, key=lambda item: item["ts_code"]):
        code, stage = r["ts_code"], r["board_stage"]
        _check(code in quotes and all(code in t for t in limits[-stage:]), "INCOMPLETE_PATH")
        events = [_limit(t[code], i) for i, t in enumerate(limits[-stage:], 1)]
        q = quotes[code]
        op, close, high, low, vol, prev = (_number(q, k) for k in
                                           ("open", "close", "high", "low", "vol", "pre_close"))
        _check(0 < low <= min(op, close) <= max(op, close) <= high and vol > 0 and prev > 0
               and close == _number(limits[-1][code], "close")
               and math.isclose(100 * (close / prev - 1), _number(r, "d_pct_change"), abs_tol=1e-7),
               "INCONSISTENT_D_QUOTE")
        values = {k: _number(r, k) for k in BASE}
        values.update(_path(events))
        _check(all(math.isfinite(v) for v in values.values()), "NONFINITE_INPUT")
        inputs.append(dict(values, signal_date=day, ts_code=code, old=r["candidate_rank"],
                           fixed=_number(r, "candidate_score"), stage_2=int(stage == 2),
                           stage_3=int(stage == 3), d_open=op, d_close=close, d_high=high,
                           d_low=low, d_volume=vol))
    return inputs, bindings


def build_inputs(snapshot, read):
    """Return (ordered eligible model rows, path -> SHA256) or fail the entire day."""
    try:
        return _build(snapshot, read)
    except FeatureError:
        raise
    except (ValueError, TypeError, LookupError, ArithmeticError, AttributeError, OSError, csv.Error) as exc:
        raise FeatureError("INVALID_D_SOURCE") from exc
