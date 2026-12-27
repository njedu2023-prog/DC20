"""Post-freeze RC25 forward monitor, isolated from the immutable Ridge ledger.

Only consumes already verified days and summary. A promoted third has no
formal Ridge top-two settlement, so it requires its own native-policy research
label. No matching by slot alone and no price substitution or live P&L claim.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re

MODEL_ID = "hunter1_rc25_v1"
SETTLED = "SETTLED_1000_LIMIT_HOLD_MINUTE_PROXY"
NO_FILL = {"NO_FILL_CANONICAL_AUCTION_ZERO_VOLUME", "NO_FILL_SUSPENDED",
           "NO_FILL_OPENING_LIMIT_UP_UNCONFIRMED", "NO_FILL_CAPACITY"}
TERMINAL = NO_FILL | {SETTLED}
NOTIONAL = 100_000
COST = 0.0045


def _require(ok):
    if not ok:
        raise ValueError("RC25_MONITOR_BINDING_INVALID")


def _number(v):
    return type(v) in (float, int) and math.isfinite(v)


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _terminal(row, day, asof, value):
    status, fill = row["status"], row["proxy_fill"]
    actual, available = row["actual_exit_date"], row["label_available_date"]
    _require(type(fill) is int and _number(value) and available <= asof)
    if status == SETTLED:
        _require(fill == 1 and actual == available and actual >= day["exit_date"]
                 and value > -1 - COST)
        return value
    _require(status in NO_FILL and fill == 0 and value == 0 and actual is None
             and available == day["exec_date"])
    return None  # No transaction in the filled-trade denominator.


def _label(root, day, summary, code, dates):
    d, t, t1 = day["signal_date"], day["exec_date"], day["exit_date"]
    target = root / "outputs/decision/profit_research/labels" / d / (code + ".json")
    _require(not target.is_symlink() and target.resolve().is_relative_to(root))
    _require(target.is_file() and 0 < target.stat().st_size <= 131072)
    raw = target.read_bytes()
    lab = json.loads(raw, object_pairs_hook=_unique)
    _require(lab["schema_version"] == "dc20_research_counterfactual_label_v1"
             and lab["basis"] == "COUNTERFACTUAL_NATIVE_POLICY"
             and lab["collector_test_only"] is lab["actual_execution_claimed"] is False
             and lab["raw_provider_data_public"] is False
             and lab["signal_date"] == d and lab["ts_code"] == code
             and lab["snapshot_sha256"] == day["snapshot_file_sha256"]
             and lab["model_sha256"] == day["model_canonical_sha256"]
             and lab["entry_policy_id"] == day["entry_policy_id"]
             and lab["exit_policy_id"] == day["exit_policy_id"]
             and lab["round_trip_cost_rate"] == COST
             and re.fullmatch("[0-9a-f]{40}", lab["source_revision"])
             and lab["as_of_date"] in dates and lab["label_available_date"] in dates
             and lab["as_of_date"] <= summary["as_of_date"])
    value = _terminal(lab, day, lab["as_of_date"], lab["net_return"])
    # Receipt hashes and privacy-preserving source fingerprints come from
    # collect_profit_research. This cannot independently verify provider bytes.
    files = _unique([(b["path"], b["sha256"]) for b in lab["source_bindings"]])
    _require(all(re.fullmatch("[0-9a-f]{64}", sha) for sha in files.values())
             and files[f"research_inputs/candidate_natural_forward/day_{d}.json"]
             == day["snapshot_file_sha256"]
             and (files["data/market/trade_cal_sse.csv"] == summary["calendar_sha256"]
                  or (day["signal_date"] < "20261228"
                      and summary["calendar_sha256"] == "f9aea5ba9ef9d74d2d5a0f6b138e6ec1184eb4dfdf8904a05cceeb3db49ee031"
                      and files["data/market/trade_cal_sse.csv"] == "150a3e29ebd6e050d55caee1df218ef5dcfc3542053d8a7478d6be50d09fd748")))
    receipts = set()
    for r in lab["request_receipts"]:
        _require(r["ts_code"] == code and t <= r["date"] <= lab["as_of_date"]
                 and r["date"] in dates and re.fullmatch("[0-9a-f]{64}", r["response_sha256"]))
        receipts.add((r["date"], r["api"]))
    _require({(t, k) for k in ("daily", "stk_limit", "stk_auction")} <= receipts)
    entry = lab["entry_observation"]
    _require(entry["auction_request_receipt_observed"] is True)
    if value is not None:
        end = lab["actual_exit_date"]
        _require(_number(entry["entry_price"]) and entry["entry_price"] > 0
                 and entry["entry_qualification_status"] in
                 {"CANONICAL_PRICE_OBSERVED", "DAILY_OPEN_PRICE_PROXY_CAPACITY_UNKNOWN"}
                 and entry.get("t_opening_limit_up_observed") is not True
                 and {(end, k) for k in ("daily", "stk_limit", "stk_mins")} <= receipts)
        prefix = f"research_inputs/minute_truth_0931/{end[:4]}/{end}/{code.replace('.', '_')}"
        _require(all(prefix + ext in files for ext in (".data.json", ".meta.json")))
    elif lab["status"] == "NO_FILL_OPENING_LIMIT_UP_UNCONFIRMED":
        _require(entry["t_opening_limit_up_observed"] is True)
    elif lab["status"] == "NO_FILL_CAPACITY":
        _require(_number(entry["capacity_amount"]) and 0 < entry["capacity_amount"] * .01 < NOTIONAL)
    elif lab["status"] == "NO_FILL_CANONICAL_AUCTION_ZERO_VOLUME":
        _require(entry["auction_trade_observed"] is False)
    return {"status": lab["status"], "net_return": value, "actual_exit_date": lab["actual_exit_date"],
            "basis": "COUNTERFACTUAL_NATIVE_POLICY", "source_sha256": hashlib.sha256(raw).hexdigest()}


def _replacement(root, day, summary, code, dates):
    asof = summary["as_of_date"]
    status = ("PENDING_T_NOT_DUE" if day["exec_date"] > asof else
              "PENDING_T1" if day["exit_date"] > asof else "MISSING_RESEARCH_LABEL")
    if day["exec_date"] <= asof:
        try:
            path = root / "outputs/decision/profit_research/labels" / day["signal_date"] / (code + ".json")
            if path.exists() or path.is_symlink():
                return _label(root, day, summary, code, dates)
        except (KeyError, ValueError, TypeError, OSError, OverflowError, RecursionError, RuntimeError):
            status = "INVALID_RESEARCH_LABEL"
    return {"status": status, "net_return": None, "basis": "AWAITING_RESEARCH_LABEL",
            "actual_exit_date": None, "source_sha256": None}


def _ridge(row, day, idx, ridges, asof):
    code = ridges[idx] if idx < len(ridges) else None
    _require(row["slot"] == idx + 1 and row["ts_code"] == code
             and all(row[k] == day[k] for k in ("signal_date", "exec_date", "exit_date", "snapshot_file_sha256")))
    status = row["status"]
    value = None
    if status in TERMINAL:
        _require(code is not None)
        value = _terminal(row, day, asof, row["slot_net_return"])
    return {"rank": idx + 1, "ts_code": code, "name": day["rows"][idx]["name"] if code else None,
            "status": status, "basis": "RIDGE_SAME_STOCK_PROXY", "net_return": value,
            "actual_exit_date": row["actual_exit_date"], "source_sha256": row["terminal_economic_source_sha256"]}


def _metrics(slots):
    values = [s["net_return"] for s in slots if s["status"] == SETTLED]
    n = len(values)
    skipped = sum(s["status"] in NO_FILL for s in slots)
    missing = sum(s["ts_code"] is None for s in slots)
    return {"settled": n, "no_fill": skipped, "pending": len(slots) - n - skipped - missing,
            "missing": missing, "win_rate": sum(v > 0 for v in values) / n if n else None,
            "mean_net_return": math.fsum(values) / n if n else None,
            "net_pnl_cny": round(math.fsum(values) * NOTIONAL, 2) if n else None}


def build_ledger(root: Path, days: list[dict], summary: dict) -> dict:
    """Pairs are compared only when both strategies have two terminal slots."""
    root = Path(root).resolve()
    asof = summary["as_of_date"]
    dates = set(summary["signal_dates"])
    _require(summary["round_trip_cost_rate"] == COST and summary["shadow_notional_cny"] == NOTIONAL
             and summary["test_only"] is False and summary["actual_execution_claimed"] is False)
    groups = ("candidate_top1", "candidate_top2")
    baseline = [{r["signal_date"]: r for r in summary["groups"][g]["daily_sequence"]} for g in groups]
    rows, diffs = [], []
    for day in sorted(days, key=lambda x: x["signal_date"]):
        if "rc25" not in day:
            continue
        d, info = day["signal_date"], day["rc25"]
        choice = info["decision"]
        _require(info["model_id"] == MODEL_ID and d in dates and d <= asof
                 and (not rows or d > rows[-1]["signal_date"])
                 and choice in {"CONFIRMED_THIRD", "KEEP_SECOND", "FALLBACK_D", "INSUFFICIENT_POOL"}
                 and all(day[k] == summary[k] for k in ("model_canonical_sha256", "entry_policy_id",
                         "exit_policy_id", "round_trip_cost_rate", "shadow_notional_cny")))
        ridge = [r["ts_code"] for r in day["rows"]]
        swapped = choice == "CONFIRMED_THIRD"
        _require(not swapped or len(ridge) >= 3)
        _require(info["final_codes"] == (ridge[:1] + [ridge[2], ridge[1]] + ridge[3:] if swapped else ridge))
        refs = [_ridge(table[d], day, i, ridge, asof) for i, table in enumerate(baseline)]
        slots = refs.copy()
        if swapped:
            slots[1] = {"rank": 2, "ts_code": ridge[2], "name": day["rows"][2]["name"],
                        **_replacement(root, day, summary, ridge[2], dates)}
        complete = all(s["status"] in TERMINAL for s in slots)
        delta = None
        if complete and all(s["status"] in TERMINAL for s in refs):
            # No-fill contributes no cash flow in a complete paired comparison.
            delta = ((slots[1]["net_return"] or 0) - (refs[1]["net_return"] or 0)) * NOTIONAL
            diffs.append(delta)
        rows.append({"signal_date": d, "exec_date": day["exec_date"], "exit_date": day["exit_date"],
                     "decision": choice, "slots": slots, "complete": complete, "ridge_second": refs[1],
                     "paired_delta_cny": round(delta, 2) if delta is not None else None})
    return {"schema_version": "dc20_rc25_monitor_v1", "model_id": MODEL_ID, "as_of_date": asof,
            "start_date": rows[0]["signal_date"] if rows else None, "signal_days": len(rows),
            "complete_days": sum(r["complete"] for r in rows), "review_days": 60,
            "switch_days": sum(r["decision"] == "CONFIRMED_THIRD" for r in rows),
            "fallback_days": sum(r["decision"] == "FALLBACK_D" for r in rows),
            "invalid_labels": sum(r["slots"][1]["status"] == "INVALID_RESEARCH_LABEL" for r in rows),
            "round_trip_cost_rate": COST, "shadow_notional_cny": NOTIONAL,
            "actual_execution_claimed": False, "capital_nav_claimed": False,
            "fees_subtracted_again": False, "ridge_summary_sha256": summary["summary_sha256"],
            "groups": {g: _metrics([r["slots"][i] for r in rows]) for i, g in enumerate(groups)},
            "paired_days": len(diffs), "paired_delta_cny": round(math.fsum(diffs), 2) if diffs else None,
            "rows": rows}
