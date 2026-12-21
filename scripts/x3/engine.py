"""Run observation-only X3 on a complete SSE session. Never write seat decisions.

Persistent state is one compressed, digest-linked factor snapshot per open day.
The optional disposable quote cache holds three price inputs only. Minute files
are read at a fixed upstream commit and removed before any output is published.
"""
import argparse
import datetime as dt
import gzip
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

sys.dont_write_bytecode = True
import numpy as np
import pandas as pd
import requests
if __package__:
    from .forward_x3 import run as R
else:
    from forward_x3 import run as R

require, sha = R.require, R.sha
REPO = "njedu2023-prog/a-share-top3-data"
API = f"https://api.github.com/repos/{REPO}"
RAW = f"https://raw.githubusercontent.com/{REPO}"
QUOTES = ("daily.csv", "stk_limit.csv", "limit_list_d.csv")
FILES = ("_meta.json", *QUOTES, "stock_basic.csv")
SEED_HASH = "1409bb93314e8b558996d20b85ceed5bf79bfdc5f017ac94f256b3f320bdc161"
RUN_HASH = "1d58a5e3b14a87d699f2904cd1fff631699c2392c5d97696b72c04201c4a0793"
BOOT = R.HERE / "bootstrap"
FROZEN = {
    20261217: "4c4ba5256f072814b93a3800d3f86f4fbff649112ff04b06c588719a2fb77559",
    20261218: "dd1d1311f97b65c468fa3846f75c21ba7cf01cd1a5b15e33b9b82905948428ac",
    20261221: "cbd8f631b9dcc9f90ebfabdbae5ae133636160d939ebbe488150eddda07b4941",
}


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def end_of_day(d):
    return R.day0(d).replace(hour=23, minute=59, second=59, microsecond=999999)


def path_for(d):
    return f"data/raw/{d // 10000}/{d}"


def write_once(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        require(path.read_bytes() == body, f"immutable file conflict {path}")
        return
    with path.open("xb") as handle:
        handle.write(body)


class Upstream:
    """Only allow public pinned raw downloads. Auth is limited to GitHub REST."""
    def __init__(self, quotes=Path(".x3/quotes"), mirror=Path("data/market/raw")):
        self.quotes, self.mirror = quotes, mirror
        self.client = requests.Session()

    def get(self, url, params=None):
        headers = {"User-Agent": "DC20-X3-observer"}
        token = os.environ.get("MARKET_TOKEN")
        if token and url.startswith(API + "/"):
            headers["Authorization"] = "Bearer " + token
        for attempt in range(4):
            try:
                res = self.client.get(url, params=params, headers=headers, timeout=(6, 30),
                                      allow_redirects=False)
                if res.status_code == 200:
                    return res
                if res.status_code not in (408, 429, 500, 502, 503, 504):
                    raise ValueError(f"upstream HTTP {res.status_code} {url}")
            except requests.RequestException:
                pass
            if attempt < 3:
                time.sleep(2 ** attempt)
        raise ValueError(f"upstream unavailable {url}")

    def pin(self, d, cutoff):
        until = cutoff.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = self.get(API + "/commits", {"sha": "main", "per_page": 1,
                        "until": until, "path": path_for(d)}).json()
        require(len(rows) == 1, f"{d} no same-night market commit")
        ref = rows[0]["sha"]
        ts = rows[0]["commit"]["committer"]["date"]
        require(re.fullmatch("[a-f0-9]{40}", ref) and
                R.day0(d).replace(hour=15) <= R.stamp(ts) <= min(cutoff, end_of_day(d)),
                f"{d} invalid market commit")
        return ref, ts

    def directory(self, path, ref):
        rows = self.get(f"{API}/contents/{path}", {"ref": ref}).json()
        require(isinstance(rows, list) and len(rows) < 1000, f"incomplete directory {path}")
        return {v["path"]: v for v in rows if v["type"] == "file"}

    def read(self, d, ref, name, check):
        suffix = Path(str(d // 10000)) / str(d) / name
        # Never trust a filename, a cache hit or main's copy without pinned bytes.
        if name in QUOTES:
            for root in (self.mirror, self.quotes):
                path = root / suffix
                if path.is_file():
                    b = path.read_bytes()
                    if check(b):
                        return b
        b = self.get(f"{RAW}/{ref}/{path_for(d)}/{name}").content
        require(check(b), f"{d} upstream hash mismatch {name}")
        if name in QUOTES:
            where = self.quotes / suffix
            where.parent.mkdir(parents=True, exist_ok=True)
            where.write_bytes(b)
        return b

    def prior(self, info):
        """Recover only the 60-session price window needed for a new calculation."""
        d = info["d"]
        def load(name):
            return self.read(d, info["ref"], name, lambda b: sha(b) == info["inputs"][name])
        day = R.daily(load("daily.csv"), d)
        up = R.frame(load("stk_limit.csv"), d).set_index("ts_code")
        day["up_limit"] = day.ts_code.map(up.up_limit)
        return day, R.limits(load("limit_list_d.csv"), d)

    def evidence(self, root, d, cutoff):
        ref, ts = self.pin(d, cutoff)
        prefix = path_for(d)
        dst = root / str(d)
        dst.mkdir()
        def download(name, index):
            path = f"{prefix}/{name}"
            require(path in index, f"{d} missing {name}")
            rec = index[path]
            b = self.read(d, ref, name, lambda body: len(body) == rec["size"] and
                          R.F.blob(body) == rec["sha"])
            write_once(dst / name, b)
            return dict(path=path, sha=rec["sha"], ts=ts, folder=d, ref=ref, n=len(b), sha256=sha(b))
        index = self.directory(prefix, ref)
        rows = [download(name, index) for name in FILES]
        write_once(dst / "receipts.json", canonical(rows))
        ev = R.Evidence(root, d, cutoff)
        def fetch(codes):
            if not len(codes) or not ev.live:
                return
            by_name = self.directory(prefix + "/minute/1min", ref)
            for code in codes:
                require(R.RULE.fullmatch(code), f"{d} invalid minute symbol")
                key = f"minute/1min/{code}.csv"
                if f"{prefix}/{key}" in by_name:
                    ev.files[key] = download(key, by_name)
        return ev, fetch


def validate_seed():
    require(__debug__, "Python assertions must be enabled")
    manifest = (R.SEED / "manifest.json").read_bytes()
    require(sha(manifest) == SEED_HASH, "wrong X3 seed")
    meta = json.loads(manifest)
    require(sha((R.HERE / "run.py").read_bytes()) == RUN_HASH, "X3 calculator changed")
    require(sha((R.HERE / "frozen.py").read_bytes()) == meta["frozen"], "frozen X3 helpers changed")
    for name, expected in meta["inputs"].items():
        require(sha((R.SEED / name).read_bytes()) == expected, "corrupt seed " + name)
    return meta["through"]


def make_record(ev, fetch, days, p, caps, paused, idx, broad_cols, cohort_cols, prev):
    """Identical normalization, universe, cohort, peer and minute functions to wave 8."""
    d = ev.d
    day = ev.table("daily")
    up = ev.table("stk_limit").set_index("ts_code")
    day["up_limit"] = day.ts_code.map(up.up_limit)
    ll = ev.table("limit_list_d")
    q = day.set_index("ts_code")
    require(all(q.at[r.ts_code, "close"] == r.close == q.at[r.ts_code, "up_limit"]
                for r in ll.itertuples()), f"{d} price mismatch")
    p, caps = append_prices(p, caps, days, day, ll)
    market, items = R.cohort(d, days, p, caps)
    target = ev.stock(p, caps, days, paused)
    stages = ll.set_index("ts_code").limit_times
    ev.info.update(candidates=len(target), stage_disagreements=[
        r.code for r in target.itertuples() if stages.get(r.code) != r.stage])
    factors = ""
    if len(target):
        require(not np.isinf(target[R.F.USE[3:]].to_numpy(float)).any(), "invalid stock data")
        a = target.merge(R.peers(days, p, caps, target), on=R.KEY, validate="1:1")
        fetch(target.code)
        a = a.merge(ev.minutes(target, q), on=R.KEY, validate="1:1")
        a["day_index"] = idx
        require(len(a) == len(target) and a.code.is_unique, f"{d} target mismatch")
        # Keep a genuinely unverified minute record out of both the reference
        # distribution and the alert population, exactly as in wave 8.
        factors = a.to_csv(index=False)
    # These are the small, fixed X3 D-day feature tables, not source CSVs.
    record = dict(version=1, prev=prev, info=ev.info, factors=factors,
                  market=R.normalize(pd.DataFrame([market], columns=broad_cols)).to_csv(index=False),
                  cohort=R.normalize(pd.DataFrame(items, columns=cohort_cols)).drop(columns="vol").to_csv(index=False))
    return record, p, caps


def append_prices(p, caps, days, day, ll):
    p = pd.concat([p[p.trade_date >= days[-61]], day], ignore_index=True)
    caps = pd.concat([caps[caps.trade_date >= days[-26]], ll], ignore_index=True)
    return p, caps


def pack(record):
    b = canonical(record)
    return gzip.compress(sha(b).encode() + b"\n" + b, mtime=0)


def unpack(source, d, prev, cutoff):
    digest, b = gzip.decompress(source).split(b"\n", 1)
    require(sha(b) == digest.decode(), f"{d} corrupt factor cache")
    rec = json.loads(b)
    info = rec["info"]
    require(rec["version"] == 1 and rec["prev"] == prev and info["d"] == d,
            f"{d} broken factor history")
    require(re.fullmatch("[a-f0-9]{40}", info["ref"]) and
            R.day0(d).replace(hour=15) <= R.stamp(info["generated_bj"]) <=
            R.stamp(info["committed_bj"]) <= cutoff and
            isinstance(info["night_ready"], bool), f"{d} unverified factor source")
    require(set(FILES).issubset(info["inputs"]) and
            all(re.fullmatch("[a-f0-9]{64}", v) for v in info["inputs"].values()),
            f"{d} incomplete evidence")
    return rec, sha(b)


def table(record, key, d):
    frame = pd.read_csv(io.StringIO(record[key]), float_precision="round_trip")
    require(len(frame) and frame.d.eq(d).all(), f"{d} invalid {key}")
    return frame


def ready(info, cutoff):
    # Never close an early, incomplete minute archive as a non-trigger. The final
    # scheduled retry can retain explicit per-symbol gaps in an otherwise complete
    # archive. A missing full archive is only usable as history on a later date.
    d = info["d"]
    require(info["night_ready"], f"{d} incomplete minute archive")
    require(not info["minute_errors"] or cutoff >= R.day0(d).replace(hour=23, minute=15),
            f"{d} minute gaps, retry before closing the record")


def score(hist, raw, broad, d):
    result = R.pressure(hist, raw, broad, d)
    result["eligible"] = result.verified & np.isfinite(result[R.BASE]).all(axis=1)
    result["flag"] = result.eligible & result[R.BASE].ge(2 / 3).all(axis=1)
    result["reason"] = ["evaluated" if r.eligible else (
        "minute_missing_or_unverified" if not r.verified else
        "unavailable_" + ",".join(k for k in R.BASE if pd.isna(getattr(r, k))))
        for r in result.itertuples()]
    for key in ("eligible", "flag", "verified"):
        result[key] = result[key].astype(int)
    return result[R.OUTPUT]


def calculate(day, calendar, cache, source=None, now=None):
    through = validate_seed()
    dates = R.sessions(calendar, through, day)
    now = now or dt.datetime.now(R.TZ)
    require(now >= R.day0(day).replace(hour=15), "before close")
    cutoff = min(now, end_of_day(day))
    source = source or Upstream()
    def seed(key):
        return pd.read_csv(R.SEED / (key + ".csv.gz"), float_precision="round_trip")
    hist, broad, raw = (seed(k) for k in ("history", "broad", "cohort"))
    p, caps = seed("daily"), seed("caps")
    days = broad.d.tolist()
    require(days[-1] == through and p.trade_date.unique().tolist() == days[-60:], "seed window")
    paused = set()
    for row in json.loads((R.SEED / "suspensions.json").read_bytes()):
        paused.update((k, row["ts_code"]) for k in days[-25:]
                      if int(row["start_date"]) <= k < int(row["resume_date"]))
    audit = dict(through=through, asof_bj=cutoff.isoformat(), computed_bj=now.isoformat(), d=day,
                 seed_sha256=SEED_HASH, calculator_sha256=RUN_HASH, engine_sha256=sha(Path(__file__).read_bytes()),
                 calendar_sha256=sha(calendar.read_bytes()), sessions=[],
                 scope="offline_replay_only" if now > cutoff else "x3_observation")
    prev = SEED_HASH
    idx = int(hist.day_index.max())
    paths = [(BOOT if d in FROZEN else cache) / f"{d}.json.gz" for d in dates]
    needs = {i for i, path in enumerate(paths) if not path.is_file()}
    pending = []
    for i, (d, path) in enumerate(zip(dates, paths, strict=True)):
        days.append(d)
        idx += 1
        limit = min(cutoff, end_of_day(d))
        if d in FROZEN:
            require(path.is_file() and sha(path.read_bytes()) == FROZEN[d], f"{d} bootstrap changed")
        if i in needs:
            with tempfile.TemporaryDirectory(prefix="x3-") as td:
                ev, fetch = source.evidence(Path(td), d, limit)
                rec, p, caps = make_record(ev, fetch, days, p, caps, paused, idx,
                                           broad.columns, raw.columns, prev)
            blob = pack(rec)
        else:
            blob = path.read_bytes()
        rec, prev = unpack(blob, d, prev, limit)
        info = rec["info"]
        if d == day:
            ready(info, limit)
        if i not in needs and any(i < j <= i + 60 for j in needs):
            p, caps = append_prices(p, caps, days, *source.prior(info))
        cohort = table(rec, "cohort", d)
        market = table(rec, "market", d)
        require(len(market) == 1 and not cohort.code.duplicated().any(), f"{d} invalid market")
        raw = pd.concat([raw, cohort], ignore_index=True)
        broad = pd.concat([broad, market], ignore_index=True)
        if rec["factors"]:
            a = table(rec, "factors", d)
            require(len(a) == info["candidates"] and a.day_index.eq(idx).all() and
                    a.code.is_unique and a.verified.dtype == bool and a.stage.isin([2, 3]).all() and
                    set(a.code[~a.verified]) == set(info["minute_errors"]) and
                    (info["night_ready"] or not a.verified.any()) and
                    all(f"minute/1min/{k}.csv" in info["inputs"] for k in a.code[a.verified]),
                    f"{d} invalid candidate evidence")
            hist = pd.concat([hist, a], ignore_index=True)
        else:
            require(info["candidates"] == 0, f"{d} missing factors")
        audit["sessions"].append(info)
        if i in needs:
            pending.append((path, blob))
    today = score(hist, raw, broad, day)
    require(len(today) == audit["sessions"][-1]["candidates"], "today candidate count")
    data = today.to_csv(index=False).encode()
    audit.update(rows=len(today), eligible=int(today.eligible.sum()), flags=int(today.flag.sum()),
                 csv_sha256=sha(data), state_sha256=prev)
    for path, blob in pending:
        write_once(path, blob)
    return data, audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", required=True, type=int)
    for name in ("calendar", "cache", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    data, audit = calculate(args.day, args.calendar, args.cache)
    write_once(args.out / f"{args.day}.csv", data)
    write_once(args.out / f"{args.day}.json", (json.dumps(audit, indent=2, ensure_ascii=False) + "\n").encode())
    print(f"X3 {args.day} rows={audit['rows']} eligible={audit['eligible']} flags={audit['flags']} {audit['scope']}")


if __name__ == "__main__":
    try:
        main()
    except R.DATA_ERRORS as exc:
        sys.exit("X3 unavailable: " + str(exc))
