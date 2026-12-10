"""Collect completed P0 exit sessions only. Persist immutable, validated pairs using GitHub's non-forced ref update."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from functools import lru_cache
from datetime import timezone
from scripts.settle_primary_observations import build, observation_row, EXIT_1000_POLICY_ID
from top10decision.decision.executable_profit_shadow_settlement import _strict_open_dates, _find_market_file, _market_rows
from top10decision.data.tushare_minute import TushareClient
from top10decision.decision.shadow_exit_continuous_truth import (
    load_exit_minutes, minute_paths, request_parameters, source_bytes, FIELDS, _safe_path)

from top10decision.decision.shadow_exit_continuous_truth import exit_minute_path_is_valid


def collect(manifest):
    from top10decision.decision.executable_profit_shadow_settlement import _find_market_file, _market_rows
    date = json.loads((ROOT/"outputs/decision/primary_d_runtime_index.json").read_bytes())["latest_signal_date"]
    close = datetime.strptime(date + "1500", "%Y%m%d%H%M").replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    if close > datetime.now(close.tzinfo):
        raise ValueError("close has not occurred")
    for name in ("daily", "stk_limit"):
        path = _find_market_file(ROOT, date, name)
        if path is None or not _market_rows(path, date):
            raise ValueError(f"missing committed {name} for {date}")
    _, rows = build(ROOT, date)
    dates = _strict_open_dates(ROOT)
    @lru_cache(None)
    def tables(day, name):
        path = _find_market_file(ROOT, day, name)
        return _market_rows(path, day) if path else {}
    paths, attempted = {}, set()
    client = TushareClient.from_env(timeout_seconds=20)
    def minutes(day, code):
        envelope = load_exit_minutes(ROOT, day, code)
        if envelope or (day, code) in attempted:
            return envelope
        if day > date or day not in dates:
            raise ValueError("invalid session requested")
        if len(attempted) >= 240:
            return None
        attempted.add((day, code))
        try:
            frame = client.call("stk_mins", request_parameters(day, code, continuous_only=True), FIELDS)
            if len(frame.columns) != len(FIELDS) or set(frame.columns) != set(FIELDS):
                raise ValueError("unexpected fields")
            pair = source_bytes(frame.to_dict("records"), day, code,
                                fetched_at_utc=datetime.now(timezone.utc).isoformat(), continuous_only=True)
        except Exception as exc:
            print(f"::warning::Missing exact minute evidence {day}/{code}: {type(exc).__name__}")
            return None
        for path, raw in zip(minute_paths(ROOT, day, code), pair, strict=True):
            _safe_path(ROOT, path)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as handle:
                handle.write(raw)
        envelope = load_exit_minutes(ROOT, day, code)
        for item in envelope["source_files"]:
            paths[item["path"]] = item["sha256"]
        return envelope
    unresolved = []
    for row in reversed(rows):
        if (row.get("exit_policy_id") == EXIT_1000_POLICY_ID and row.get("proxy_fill") == 1
                and row.get("actual_net_return") is None and row["exit_date"] <= date):
            verified = observation_row(row, row["signal_date"], row["exec_date"], row["exit_date"],
                                       date, tables, dates, minutes)
            if verified.get("actual_net_return") is None:
                unresolved.append((row["signal_date"],row["ts_code"],verified.get("exit_validation_status")))
    print("Pending after replay:", unresolved)
    manifest.write_text(json.dumps(paths))
    print(f"{date}: collected {len(paths)//2} exact stock/day pairs")


def publish(manifest):
    paths = json.loads(manifest.read_bytes())
    if not paths:
        return
    def api(method, suffix, payload=None):
        req = Request(os.environ["GITHUB_API_URL"] + "/repos/" + os.environ["GITHUB_REPOSITORY"] + "/" + suffix,
                      method=method, headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                      "Content-Type": "application/json"}, data=json.dumps(payload).encode() if payload else None)
        with urlopen(req, timeout=90) as response:
            return json.load(response)
    base = subprocess.check_output(["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip()
    if api("GET","git/ref/heads/main")["object"]["sha"] != base:
        raise ValueError("main changed; retry from fresh inputs")
    tree = api("GET", "git/commits/"+base)["tree"]["sha"]
    entries = []
    for path, digest in sorted(paths.items()):
        if not exit_minute_path_is_valid(path):
            raise ValueError("unexpected publication path")
        if subprocess.run(["git","cat-file","-e",base+":"+path],cwd=ROOT,stderr=subprocess.DEVNULL).returncode == 0:
            raise ValueError("immutable source already exists")
        raw = (ROOT/path).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("source changed")
        entries.append(dict(path=path, mode="100644",type="blob",content=raw.decode()))
    newtree = api("POST","git/trees",dict(base_tree=tree,tree=entries))["sha"]
    sha = api("POST","git/commits",dict(message="Archive verified primary exit minute evidence",tree=newtree,parents=[base]))["sha"]
    api("PATCH","git/refs/heads/main",dict(sha=sha,force=False))
    with open(os.environ["GITHUB_OUTPUT"],"a") as out:
        print("head="+sha,file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode",choices=["collect","publish"])
    parser.add_argument("manifest",type=Path)
    args=parser.parse_args()
    (collect if args.mode=="collect" else publish)(args.manifest)
