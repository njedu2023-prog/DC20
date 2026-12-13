"""Production overlay on an already admitted, proof-bound, same-D Ridge projection."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re
from statistics import mean, stdev

MODEL = "hunter1_rc25_v1"
START = "20261214"
RIDGE = "999666791b147e4d120ba9b7e10d9d1fc846ba171efbba73b2488ca56ce6f589"
WEIGHTS = "a9f92584c0954d183c928deaa50011b01ca163ee88d77c25bd0e801fc33f5bec"
CONFIG = "scripts/rc25/decision_rc25_activation_v1.json"
LOCK = "scripts/rc25/decision_rc25_v1.lock.json"
SCORER_FILES = tuple("scripts/rc25/" + name for name in
                     ("__init__.py", "policy.py", "rc25_features.py", "rc25_model.py", "rc25.npz.xz"))
ACTIVE = {"model_id": MODEL, "effective_from_signal_date": START, "enabled": True,
          "scope": "DAILY_SIGNALS_MANUAL_REVIEW", "real_order_execution_allowed": False,
          "baseline": "Ridge", "base_model_sha256": RIDGE, "training_label_cutoff": "20251231",
          "ranking_weights": [0.75, 0.25], "require_strict_payoff_confirmation": True,
          "allow_retrain": False, "allow_backfill": False, "review_after_signal_days": 60,
          "shadow_notional_per_slot_cny": 100000, "round_trip_cost_rate": 0.0045,
          "observation_only": ["hunter2_T"]}
T_CUT = -0.045161015800336934
FIELDS = ("edge", "forest", "fill", "win", "risk", "pay", "tail")


def require(test, message):
    if not test:
        raise ValueError("RC25_" + message)


def digest(raw):
    return sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":")).encode()


def release(read):
    config = json.loads(read(CONFIG))
    require(type(config.get("enabled")) is bool
            and canonical({**config, "enabled": True}) == canonical(ACTIVE), "POLICY_DRIFT")
    raw = read(LOCK)
    lock = json.loads(raw)
    require(lock["model_id"] == MODEL and set(lock["files"]) == set(SCORER_FILES)
            and lock["files"]["scripts/rc25/rc25.npz.xz"] == WEIGHTS, "LOCK_DRIFT")
    for path, expected in lock["files"].items():
        require(digest(read(path)) == expected, "LOCK_FAILED_" + path)
    return config["enabled"], digest(raw)


def zscore(values):
    center = mean(values)
    scale = max(1e-8, stdev(values))
    return [(value - center) / scale for value in values]


def select(rows, predictions):
    """Recompute the two tests from frozen D outputs. Preserve every other rank."""
    codes = [r["ts_code"] for r in rows]
    require(len(codes) >= 3 and len(set(codes)) == len(codes)
            and set(predictions) == set(codes), "ROSTER")
    odds, gross = [], {}
    for code in codes:
        p = predictions[code]
        require(set(p) == set(FIELDS) and all(type(x) in (float, int)
                and math.isfinite(x) for x in p.values()), "PREDICTION")
        require(all(0 <= p[key] <= 1 for key in ("fill", "win", "risk")), "PROBABILITY")
        odds.append(p["fill"] * (p["win"] - .46 - .6 * (p["risk"] - .25)))
        gross[code] = .5 * p["edge"] + .25 * p["forest"] + .25 * p["fill"] * p["pay"]
    anchor = zscore([r["candidate_score"] for r in rows])
    scores = dict(zip(codes, [.75*a + .25*b for a, b in zip(anchor, zscore(odds))]))
    lead = min(codes[1:], key=lambda c: (-scores[c], c))
    passed = lead == codes[2] and gross[lead] > gross[codes[1]]
    final = codes.copy()
    if passed:
        final[1], final[2] = final[2], final[1]
    observe = [final[2] if predictions[final[0]]["tail"] < T_CUT else final[0], final[1]]
    return {"decision": "CONFIRMED_THIRD" if passed else "KEEP_SECOND",
            "final_codes": final, "observation_T": observe, "leader": lead,
            "confirmation": gross[lead] > gross[codes[1]]}


def unchanged(rows, decision):
    codes = [r["ts_code"] for r in rows]
    return {"decision": decision, "final_codes": codes, "observation_T": codes[:2],
            "leader": None, "confirmation": False}


def attach(day, snapshot_raw, read, lock_sha):
    """Only called for the new projection in the publisher's pre-CAS window."""
    from .rc25_features import build_inputs, FeatureError
    from .rc25_model import score_day, CohortError
    require("rc25" not in day and day["signal_date"] >= START and day["model_canonical_sha256"] == RIDGE
            and digest(snapshot_raw) == day["snapshot_file_sha256"], "INVALID_BASE")
    snapshot = json.loads(snapshot_raw)
    require(all(snapshot[k] == day[k] for k in ("signal_date","exec_date","exit_date")), "SAME_D")
    rows = day["rows"]
    require([(r["ts_code"], r["candidate_rank"], r["candidate_score"]) for r in rows] ==
            [(r["ts_code"], r["candidate_rank"], r["candidate_score"]) for r in snapshot["prediction"]["rows"]],
            "RIDGE_MISMATCH")
    bindings, preds, reason = {}, {}, None
    if len(rows) < 3:
        result = unchanged(rows, "INSUFFICIENT_POOL")
    else:
        try:
            inputs, bindings = build_inputs(snapshot, read)
            values = score_day(inputs)
        except (FeatureError, CohortError) as error:
            result = unchanged(rows, "FALLBACK_D")
            bindings = {}
            reason = str(error) if isinstance(error, FeatureError) else "INVALID_COHORT"
            if not re.fullmatch("[A-Z0-9_]{1,80}", reason):
                reason = "D_INPUT_INCOMPLETE"
            print("::warning::RC25 D input unavailable, retained Ridge " + day["signal_date"]
                  + " (" + reason + ")")
        else:
            preds = {c: {k: float(p[k]) for k in FIELDS} for c, p in values.items()}
            result = select(rows, preds)
    stamp = datetime.now(timezone.utc).isoformat()
    record = {"model_id": MODEL, "lock_sha256": lock_sha, "weights_sha256": WEIGHTS,
              "signal_date": day["signal_date"], "ridge_snapshot_sha256": day["snapshot_file_sha256"],
              "frozen_at_utc": stamp, "inputs": bindings, "predictions": preds, "reason": reason,
              **result}
    candidate = {**day, "rc25": record}
    validate(candidate, lock_sha)
    return candidate


def validate(day, lock_sha):
    """Existing receipts are checked, never scored anew, including after rollback."""
    if "rc25" not in day:
        return
    r, rows = day["rc25"], day["rows"]
    require(day["signal_date"] >= START and r["signal_date"] == day["signal_date"]
            and day["model_canonical_sha256"] == RIDGE and r["model_id"] == MODEL
            and r["lock_sha256"] == lock_sha and r["weights_sha256"] == WEIGHTS
            and r["ridge_snapshot_sha256"] == day["snapshot_file_sha256"], "VERSION")
    require(datetime.fromisoformat(day["projection_generated_at_utc"])
            <= datetime.fromisoformat(r["frozen_at_utc"])
            < datetime.fromisoformat(day["formal_publication_deadline_utc"]), "WINDOW")
    if len(rows) < 3 or r["decision"] == "FALLBACK_D":
        require(r["inputs"] == {} and r["predictions"] == {} and (
            r["reason"] is None if len(rows) < 3 else re.fullmatch("[A-Z0-9_]{1,80}", r["reason"])), "FALLBACK")
        expected = unchanged(rows, "INSUFFICIENT_POOL" if len(rows) < 3 else "FALLBACK_D")
    else:
        require(r["reason"] is None and r["inputs"] and all(re.fullmatch("[a-f0-9]{64}", sha)
                for sha in r["inputs"].values()), "SOURCES")
        expected = select(rows, r["predictions"])
    require(canonical({k:r[k] for k in expected}) == canonical(expected), "FINAL_RANK")
