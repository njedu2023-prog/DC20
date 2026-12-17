"""Read-only decision inside the existing full-pool concurrency group."""
import csv
import io
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import channel

ZONE = ZoneInfo("Asia/Shanghai")


def sessions(root, source):
    # Use the identical, checksum-locked calendar and extension as the forecast.
    import sys
    sys.path.insert(0, str(root.resolve()))
    import run
    run.integrity()
    import calendar_extension
    import market_sync

    raw = (root / "DC20/r5_release/site/data/market/trade_cal_sse.csv").read_bytes()
    extra = calendar_extension.approved(market_sync, source)
    if extra:
        raw = calendar_extension.combine(raw, extra)
    return [r["cal_date"] for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
            if r["is_open"] == "1"]


def target(cal, now):
    stamp = now.astimezone(ZONE).strftime("%Y%m%d%H%M%S")
    channel.check(stamp[:8] <= cal[-1], "SSE calendar expired")
    # A very late timer must not pre-freeze another day's newly closed market.
    if stamp[:8] in cal and "150000" <= stamp[8:] < "211000":
        return None
    return max(d for d in cal if d + "211000" <= stamp)


def inspect(state, audit, cal):
    book = state["latest.json"]
    rows = book["rows"]
    asof = str(book["asof"])
    last = str(book["days"][-1]["d"])
    gaps = sum(r.get("reason") == "PENDING_EXIT_MISSING_MINUTES" for r in rows)
    counts = dict(asof=asof, d=last, days=len(book["days"]), rows=len(rows),
                  scored=sum(r["rank"] is not None for r in rows), gaps=gaps)
    channel.check(all(audit.get(k) == v for k, v in counts.items()), "audit counters differ")
    channel.check(asof in cal and last in cal, "non-session in snapshot")
    ordered = [str(x["d"]) for x in book["days"]]
    channel.check(ordered == [d for d in cal if "20260914" <= d <= last],
                  "missing signal day in full-pool history")
    groups = {d: [] for d in ordered}
    for row in rows:
        groups[str(row["d"])].append(row["promotion_rank"])
    for day in book["days"]:
        d = str(day["d"])
        i = cal.index(d)
        channel.check(cal[i+1:i+3] == [str(day["t"]), str(day["scheduled_exit"])],
                      "calendar mismatch " + d)
        channel.check(sorted(groups[d]) == list(range(1, len(groups[d])+1)),
                      "promotion ranks incomplete " + d)
    unresolved = sum(r["state"] == "UNKNOWN" and str(r["d"]) > channel.BASE for r in rows)
    return counts, unresolved


def needed(state, audit, cal, expected):
    summary, unresolved = inspect(state, audit, cal)
    channel.check(summary["asof"] <= expected, "refusing to rewind full pool")
    return (summary["asof"] != expected or summary["d"] != min(expected, cal[-3])
            or bool(summary["gaps"] or unresolved))


def main():
    # Push is replay only. Manual dispatch remains available for explicit repair.
    compute = True
    if os.environ["GITHUB_EVENT_NAME"] == "schedule":
        delivery = Path("delivery")
        parent = channel.sha((delivery / "parent").read_text().strip())
        cal = sessions(Path("work"), (delivery / "source").read_text().strip())
        expected = target(cal, datetime.now(ZONE))
        if expected is None:
            print("Delayed timer deferred until 21:10 Shanghai time")
            compute = False
        else:
            state, audit = channel.verify(channel.remote(parent))
            compute = needed(state, audit, cal, expected)
            channel.check(parent == channel.head(), "data moved while checking")
            print("Checked", parent, "target", expected, "stored", audit, "run:", compute)
            if expected > cal[-3]:
                print("::warning::SSE calendar extension required for new signals; settlements only")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        print("compute=" + str(compute).lower(), file=out)


if __name__ == "__main__":
    main()
