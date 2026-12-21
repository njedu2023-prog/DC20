"""Read-only checks for the current DC20 formal daily chain (Shanghai time)."""
import csv
import hashlib
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

BJ = ZoneInfo("Asia/Shanghai")
BASE = "outputs/decision/"
PROFIT = BASE + "candidate_profit_v1/"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def session(rows, now):
    """Late slots check the most recently due session, never a future one."""
    local = now.astimezone(BJ)
    today = local.strftime("%Y%m%d")
    sessions = [r for r in rows if r["exchange"] == "SSE"]
    dates = [r["cal_date"] for r in sessions]
    require(today in dates and dates == sorted(set(dates)), "SSE coverage or ordering")
    require(all(r["is_open"] in ("0", "1") for r in sessions), "SSE flags")
    active = [r["cal_date"] for r in sessions if r["is_open"] == "1"]
    if today not in active:
        return None
    # A late morning retry must not demand a new list just after the close.
    if 1500 <= local.hour * 100 + local.minute < 2016:
        return None
    i = active.index(today) - int(local.hour < 15)
    require(0 <= i and i+2 < len(active), "D/T/U calendar extension required")
    d, t, u = active[i:i+3]
    first = datetime.strptime(d, "%Y%m%d")
    last = datetime.strptime(u, "%Y%m%d")
    require((last - first).days == dates.index(u)-dates.index(d), "SSE missing calendar day")
    return d, t, u


def digest(body):
    return hashlib.sha256(body).hexdigest()


def due_gaps(summary, d):
    # An open position may be held beyond U. Only flag a missing *review*.
    overdue = []
    for group in ("candidate_top1", "candidate_top2"):
        for row in summary["groups"][group]["daily_sequence"]:
            status = row["status"]
            if status not in ("PENDING_T", "PENDING_T_NOT_DUE", "PENDING_T1",
                              "MISSING_OUTCOME_LEDGER"):
                continue
            due = row["exit_date"] if status == "PENDING_T1" else row["exec_date"]
            if due <= d and (row["ledger_as_of_date"] or "") < d:
                overdue.append((row["signal_date"], row["slot"], status))
    return overdue


def check_chain(read, dates, public):
    d, t, u = dates
    pointer = json.loads(read(BASE + "primary_d_runtime_index.json"))
    require([pointer["latest_" + field + "_date"] for field in ("signal","exec","exit")]
            == [d, t, u], "P0 date not ready")
    primary = BASE + "three_rank_top10_" + d + ".json"
    p0 = read(primary)
    require(pointer["latest_three_rank_json_url"] == primary
            and pointer["latest_three_rank_json_sha256"] == digest(p0), "P0 digest")
    day_path = PROFIT + "day_" + d + ".json"
    day_bytes = read(day_path)
    day = json.loads(day_bytes)
    index = json.loads(read(PROFIT + "index.json"))
    require(index["enabled"] and index["latest_signal_date"] == d, "Ridge not ready")
    entries = [x for x in index["days"] if x["signal_date"] == d]
    require(len(entries) == 1 and entries[0]["path"] == day_path
            and entries[0]["sha256"] == digest(day_bytes), "Ridge day digest")
    p = json.loads(p0)
    for data in (p, day):
        require((data["signal_date"], data["exec_date"], data["exit_date"]) == (d,t,u),
                "wrong trading session")
    require(day["p0_file_sha256"] == entries[0]["p0_file_sha256"] == digest(p0),
            "ranking source mismatch")
    rc = day["rc25"]
    codes = [r["ts_code"] for r in day["rows"]]
    final = rc["final_codes"]
    require(rc["model_id"] == "hunter1_rc25_v1" and rc["signal_date"] == d
            and rc["ridge_snapshot_sha256"] == day["snapshot_file_sha256"]
            == entries[0]["snapshot_file_sha256"], "RC25 snapshot")
    allowed = {"INSUFFICIENT_POOL"} if len(codes)<3 else {"CONFIRMED_THIRD","KEEP_SECOND","FALLBACK_D"}
    require(rc["decision"] in allowed, "RC25 decision")
    expected = codes.copy()
    if rc["decision"] == "CONFIRMED_THIRD":
        expected[1], expected[2] = expected[2], expected[1]
    require(len(codes) == day["candidate_count"] == len(set(codes))
            and set(codes).issubset({r["ts_code"] for r in p["rows"]})
            and final == expected, "RC25 seat mismatch")
    summary_path = PROFIT+"summary.json"
    summary_bytes = read(summary_path)
    summary = json.loads(summary_bytes)
    require(summary["as_of_date"] == d and d in summary["published_signal_dates"],
            "summary date missing")
    revision = json.loads(public("revision.json"))
    require(revision["signal_date"] == d and revision["primary_d_status"] == "READY",
            "public revision")
    for path, expected in ((primary, p0), (day_path, day_bytes), (summary_path, summary_bytes)):
        require(public(path) == expected, "public bytes differ: " + path)
    return {"d":d, "t":t, "u":u, "final_seats":final[:2], "overdue":due_gaps(summary, d)}


def public_bytes(path):
    with urlopen("https://njedu2023-prog.github.io/DC20/"+path+"?verify="+str(time.time_ns()),
                 timeout=18) as response:
        body = response.read(8*1024*1024+1)
    require(0 < len(body) <= 8*1024*1024, "empty or oversized public file")
    return body


def main():
    from check_candidate_profit_freshness import inspect
    root = Path.cwd()
    with (root/"data/market/trade_cal_sse.csv").open(encoding="utf-8-sig") as stream:
        dates = session(csv.DictReader(stream), datetime.now(BJ))
    if dates is None:
        print("Closed session or before the evening publication window")
        return 0
    result = check_chain(lambda p:(root/p).read_bytes(), dates, public_bytes)
    result["journal"] = inspect(root)
    print(json.dumps(result, ensure_ascii=False))
    if result["overdue"] or result["journal"]["stale"]:
        print("::error::Ledger or published summary requires reconciliation")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
