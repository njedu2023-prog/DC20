"""Optional D-close industry breadth for both daily views. No ranking/ledger inputs."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from pathlib import Path


def _read(root: Path, path: Path, limit: int) -> bytes:
    if (not path.resolve().is_relative_to(root) or path.is_symlink()
            or not path.is_file() or not 0 < path.stat().st_size <= limit):
        raise ValueError("invalid market file")
    return path.read_bytes()


def _day(root: Path, folder: Path) -> list:
    """Verify the dated receipt before counting distinct U names, including first boards."""
    d = folder.name
    meta = json.loads(_read(root, folder / "_sync_meta.json", 2_000_000))
    if meta.get("trade_date") != d or meta.get("resolved_trade_date") != d:
        raise ValueError("wrong session")
    receipt, = [r for r in meta["files"] if r["name"] == "limit_list_d"]
    raw = _read(root, folder / "limit_list_d.csv", 4_000_000)
    if (receipt.get("success") is not True or receipt.get("source_trade_date") != d
            or receipt.get("bytes") != len(raw)
            or receipt.get("sha256") != hashlib.sha256(raw).hexdigest()):
        raise ValueError("unverified limit pool")

    # One dated universe, not a union of the two lists. Keep tickers for exact
    # code + industry matching; no prices, predictions or candidate ranks shipped.
    groups = defaultdict(list)
    seen = set()
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
        if row["trade_date"] != d:
            raise ValueError("mixed session")
        if row["limit_type"] != "U":
            continue
        code = row["ts_code"].strip()
        name = row["industry"].strip()
        if (not re.fullmatch(r"[0-9]{6}\.(?:SH|SZ|BJ)", code) or code in seen
                or name in ("", "未分类", "—", "-", "nan") or len(name) > 32
                or not 0 < float(row["close"]) == float(row["up_limit"]) < float("inf")):
            raise ValueError("invalid U record")
        seen.add(code)
        times = row["limit_times"].strip()
        if times and not re.fullmatch(r"[1-9][0-9]*(?:\.0+)?", times):
            raise ValueError("invalid streak")
        groups[name].append((code, int(float(times)) if times else None))
    if not seen:
        raise ValueError("empty limit pool")

    # Every code contributes once. Streaks are a subset, never a bonus.
    result = []
    for name, members in groups.items():
        runs = sum(level is not None and level >= 2 for _, level in members)
        unknown = sum(level is None for _, level in members)
        result.append([name, len(members), runs, unknown, " ".join(sorted(c for c, _ in members))])
    result.sort(key=lambda a: (-a[1], a[0]))
    peak = result[0][1]
    return [row + [max(1, (200 * row[1] + peak) // (2 * peak))] for row in result]


def market_history(root: Path) -> dict:
    root = root.resolve()
    base = root / "data" / "market"
    calendar = _read(root, base / "trade_cal_sse.csv", 2_000_000)
    sessions = sorted({r["cal_date"] for r in csv.DictReader(io.StringIO(calendar.decode("utf-8-sig")))
                       if r["exchange"] == "SSE" and r["is_open"] == "1"
                       and re.fullmatch(r"20[0-9]{6}", r["cal_date"])})
    days = {}
    for d in sessions:
        folder = base / "raw" / d[:4] / d
        if not folder.is_dir():
            continue
        try:
            days[d] = _day(root, folder)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error):
            print("::warning::Industry heat unavailable for", d)
    # Preserve missing sessions as gaps, not zeroes or the preceding day's scores.
    if days:
        sessions = sessions[max(0, sessions.index(min(days)) - 4):sessions.index(max(days)) + 1]
    return {"sessions": sessions, "days": days}


def _stage_trends(root, history, stocks, stage):
    """A single signal day's stocks and up to 60 sessions, fetched only on open."""
    from scripts.industry_cycle import build_trends
    trends = build_trends(root, history, stocks)
    sessions = history["sessions"]
    files = {}
    for i, d in enumerate(sessions):
        if d < "20260914" or not stocks.get(d):
            continue
        dates = sessions[max(0, i - 59):i + 1]
        bars = {code: [trends[code].get(t) for t in dates]
                for code in sorted(stocks[d]) if code in trends}
        if not bars:
            continue
        raw = json.dumps(dict(version=1, side="full", dates=dates, bars=bars),
                         separators=(",", ":"), allow_nan=False).encode()
        digest = hashlib.sha256(raw).hexdigest()
        stage(f"stock-trend-{digest}.json", raw)
        files[d] = digest
    return files


def _full_cycle(root, history, css, js, stage, board):
    """Install only in full-pool Pages. The original view remains a fallback."""
    from scripts.industry_cycle import build_cycles, industry_phases
    prefix = Path(__file__).with_name("industry_cycle")
    styles = prefix.with_suffix(".css").read_text(encoding="utf-8")
    view = prefix.with_suffix(".js").read_text(encoding="utf-8")
    funds = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
    cycles = build_cycles(root, history)
    stocks = {d: {c: row for c, row in rows.items() if c in board[d]}
              for d, rows in cycles.items() if d in board}
    assets = dict(version=1, side="full", sectors=industry_phases(history),
                  stocks=stocks, funds=funds)
    if board:
        try:
            from scripts.cycle_research import build_frames, public_study
            frames = build_frames(root, history, board, funds)
            assets["study"] = public_study(frames)
        except Exception as exc:
            print("::warning::Phase study unavailable, keeping original rules", type(exc).__name__)
    packet = json.dumps(assets, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    digest = hashlib.sha256(packet).hexdigest()
    entry = "  function show(d, items, chosen) {"
    chip = "()=>show(d,items,item)"
    if js.count(entry) != 1 or js.count(chip) != 1:
        raise ValueError("heat view anchor changed")
    js = js.replace(chip, "()=>show(d,items,item,code)").replace(
        entry, view + "\n  function showBasic(d, items, chosen) {")
    stage(f"cycles-{digest}.json", packet)
    history["cycles"] = digest
    try:
        history["trends"] = _stage_trends(root, history, assets["stocks"], stage)
    except Exception as exc:
        print("::warning::Full-pool stock charts unavailable, keeping cycle panel", type(exc).__name__)
    return css + "\n" + styles, js


def add_industry_heat(root: Path, raw: bytes, side: str, *, stage_cycle=None, board=None) -> bytes:
    """Decorate the verified daily HTML only. Repaint on list and sort changes."""
    if b'id="dc-heat-data"' in raw or b'three-rank-sort' not in raw:
        return raw
    try:
        html = raw.decode("utf-8")
        if side == "formal":
            hooks = [
                ('els.stageContent.querySelectorAll("button[data-three-rank-sort]").forEach(button => {\n          const active',
                 'table, contract.signal_date'),
                ('els.stageContent.querySelectorAll("[data-late-sort]").forEach(button => {',
                 'els.stageContent.querySelector("[data-late-body]"), data.signal_date'),
                ('els.stageContent.querySelectorAll("[data-supplement-sort]").forEach(b=>{',
                 'els.stageContent.querySelector("[data-supplement-body]"), "20260923"'),
            ]
        elif side == "full":
            hooks = [("for(const b of document.querySelectorAll('[data-three-rank-sort]')){",
                      "$('ranks'), days[index].d")]
        else:
            raise ValueError("unknown edition")
        for anchor, args in hooks:
            if html.count(anchor) != 1:
                raise ValueError("daily render anchor changed")
            html = html.replace(anchor, f"window.dc20IndustryHeat?.({args});\n        " + anchor, 1)
        if html.count("</head>") != 1:
            raise ValueError("daily head changed")
        css = Path(__file__).with_suffix(".css").read_text(encoding="utf-8")
        js = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
        history = market_history(Path(root))
        history["edition"] = "正式版" if side == "formal" else "全池版"
        if side == "full" and stage_cycle and history["days"]:
            try:
                css, js = _full_cycle(root, history, css, js, stage_cycle, board or {})
            except Exception as exc:
                print("::warning::Full-pool cycle panel unavailable, keeping heatmap", type(exc).__name__)
        names = {}
        for rows in history["days"].values():
            for row in rows:
                row[0] = names.setdefault(row[0], len(names))
        history["names"] = list(names)
        daily = json.dumps(history, separators=(",", ":"), ensure_ascii=False)
        data = daily.replace("<", r"\u003c")
        block = (f'<style id="dc-heat-css">{css}</style>\n'
                 f'<script type="application/json" id="dc-heat-data">{data}</script>\n'
                 f'<script id="dc-heat-view">{js}</script>\n')
        return html.replace("</head>", block + "</head>", 1).encode("utf-8")
    except (OSError, ValueError, KeyError, TypeError, csv.Error):
        print("::warning::Industry heat view skipped for", side)
        return raw
