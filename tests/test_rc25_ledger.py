"""Contract tests for the aggregate-only RC25 forward comparison."""
from copy import deepcopy
import json

import pytest

from scripts.rc25.rc25_ledger import build_ledger, SETTLED


D, T, T1 = "20261214", "20261215", "20261216"
CODES = ["000001.SZ", "000002.SZ", "000003.SZ"]
SHA = "a" * 64


def sample(swapped=True):
    policy = dict(entry_policy_id="entry", exit_policy_id="exit", round_trip_cost_rate=.0045,
                  shadow_notional_cny=100000, model_canonical_sha256=SHA)
    dates = dict(signal_date=D, exec_date=T, exit_date=T1, snapshot_file_sha256=SHA)
    rows = [dict(ts_code=c, name=c) for c in CODES]
    info = dict(model_id="hunter1_rc25_v1", decision="CONFIRMED_THIRD" if swapped else "KEEP_SECOND",
                final_codes=[CODES[0], CODES[2], CODES[1]] if swapped else list(CODES))
    day = dict(**dates, **policy, rows=rows, rc25=info)
    groups = {}
    for rank, ret in enumerate((.01, -.02), 1):
        row = dict(**dates, slot=rank, ts_code=CODES[rank-1], status=SETTLED, proxy_fill=1,
                   actual_exit_date=T1, slot_net_return=ret, label_available_date=T1,
                   terminal_economic_source_sha256=SHA)
        groups[f"candidate_top{rank}"] = {"daily_sequence": [row]}
    summary = dict(**policy, as_of_date=T1, signal_dates=[D, T, T1], groups=groups, calendar_sha256=SHA,
                   test_only=False, actual_execution_claimed=False, summary_sha256=SHA)
    return day, summary


def label(root):
    base = root / "outputs/decision/profit_research/labels" / D
    base.mkdir(parents=True)
    paths = [f"research_inputs/candidate_natural_forward/day_{D}.json", "data/market/trade_cal_sse.csv"]
    paths += [f"research_inputs/minute_truth_0931/2026/{T1}/000003_SZ.{ext}.json" for ext in ("data","meta")]
    receipts = [dict(api=k, date=d, ts_code=CODES[2], response_sha256=SHA)
                for d in (T,T1) for k in ("daily", "stk_limit", "stk_auction" if d == T else "stk_mins")]
    return base / (CODES[2] + ".json"), dict(
        schema_version="dc20_research_counterfactual_label_v1", basis="COUNTERFACTUAL_NATIVE_POLICY",
        collector_test_only=False, actual_execution_claimed=False, raw_provider_data_public=False,
        signal_date=D, ts_code=CODES[2], snapshot_sha256=SHA, model_sha256=SHA,
        entry_policy_id="entry", exit_policy_id="exit", round_trip_cost_rate=.0045,
        source_revision="f"*40, as_of_date=T1, label_available_date=T1, actual_exit_date=T1,
        status=SETTLED, net_return=.05, proxy_fill=1, request_receipts=receipts,
        source_bindings=[dict(path=p, sha256=SHA) for p in paths],
        entry_observation=dict(auction_request_receipt_observed=True, entry_price=5.0,
                               entry_qualification_status="CANONICAL_PRICE_OBSERVED"))


def test_ledger_has_no_pre_activation_history_or_synthetic_profit(tmp_path):
    day, summary = sample()
    day.pop("rc25")
    result = build_ledger(tmp_path, [day], summary)
    assert result["signal_days"] == 0 and result["start_date"] is None
    assert result["groups"]["candidate_top2"]["net_pnl_cny"] is None


def test_no_substitution_without_label_and_no_mutation(tmp_path):
    day, summary = sample()
    before = deepcopy((day, summary))
    result = build_ledger(tmp_path, [day], summary)
    assert result["switch_days"] == 1 and result["complete_days"] == 0
    assert result["rows"][0]["slots"][1]["ts_code"] == CODES[2]
    assert result["rows"][0]["slots"][1]["net_return"] is None
    assert result["paired_delta_cny"] is None
    assert (day, summary) == before


def test_confirmed_substitution_uses_own_label_and_paired_day(tmp_path):
    day, summary = sample()
    p, doc = label(tmp_path)
    p.write_text(json.dumps(doc))
    result = build_ledger(tmp_path, [day], summary)
    assert result["groups"]["candidate_top2"]["net_pnl_cny"] == 5000
    assert result["paired_days"] == result["complete_days"] == 1
    assert result["paired_delta_cny"] == 7000 and result["review_days"] == 60
    assert result["rows"][0]["slots"][1]["basis"] == "COUNTERFACTUAL_NATIVE_POLICY"
    summary["groups"]["candidate_top2"]["daily_sequence"][0].update(status="PENDING_T1", slot_net_return=None)
    assert build_ledger(tmp_path, [day], summary)["paired_delta_cny"] is None


def test_no_fill_not_a_zero_return_trade(tmp_path):
    day, summary = sample()
    p, doc = label(tmp_path)
    doc.update(status="NO_FILL_OPENING_LIMIT_UP_UNCONFIRMED", net_return=0, proxy_fill=0,
               actual_exit_date=None, label_available_date=T)
    doc["entry_observation"]["t_opening_limit_up_observed"] = True
    p.write_text(json.dumps(doc))
    result = build_ledger(tmp_path, [day], summary)
    g = result["groups"]["candidate_top2"]
    assert g["no_fill"] == 1 and g["win_rate"] is g["mean_net_return"] is None
    assert result["complete_days"] == 1 and result["paired_delta_cny"] == 2000


@pytest.mark.parametrize("key,bad", [
    ("snapshot_sha256", "b"*64), ("ts_code", CODES[1]), ("model_sha256", "x"),
    ("as_of_date","20261217"), ("actual_exit_date", T), ("round_trip_cost_rate", .001),
    ("entry_policy_id", "changed"), ("proxy_fill", True), ("collector_test_only", True),
    ("request_receipts", []), ("source_bindings", []), ("net_return", float("nan"))])
def test_unverified_replacement_does_not_pollute_ledger(tmp_path, key, bad):
    day, summary = sample()
    p, doc = label(tmp_path)
    doc[key] = bad
    p.write_text(json.dumps(doc))
    result = build_ledger(tmp_path, [day], summary)
    assert result["invalid_labels"] == 1 and result["groups"]["candidate_top2"]["settled"] == 0
    assert result["groups"]["candidate_top1"]["net_pnl_cny"] == 1000


def test_keep_and_fallback_use_same_code_frozen_slots(tmp_path):
    day, summary = sample(False)
    for decision in ("KEEP_SECOND", "FALLBACK_D"):
        day["rc25"]["decision"] = decision
        result = build_ledger(tmp_path, [day], summary)
        assert result["paired_delta_cny"] == 0
        assert result["fallback_days"] == (decision == "FALLBACK_D")
        assert result["groups"]["candidate_top2"]["net_pnl_cny"] == -2000
    day["rc25"]["final_codes"].reverse()
    with pytest.raises(ValueError):
        build_ledger(tmp_path, [day], summary)
