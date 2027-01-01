"""D-close stock and peer phases for DC20-FULL. No outcome, model or ledger input."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import statistics
from collections import defaultdict
from pathlib import Path

_CODE = re.compile(r'[0-9]{6}\.(?:SH|SZ|BJ)')
_BAD = (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError,
        OverflowError, csv.Error)


def _require(condition):
    if not condition:
        raise ValueError('Inconsistent dated market inputs')


def _read(root, path, limit):
    _require(path.resolve().is_relative_to(root) and not path.is_symlink()
             and path.is_file() and 0 < path.stat().st_size <= limit)
    return path.read_bytes()


def _verified(root, folder, meta, name):
    """Verify the *whole* file. Historical re-sorting may move just one row."""
    receipt, = [item for item in meta['files'] if item['name'] == name]
    raw = _read(root, folder / (name + '.csv'), 4_000_000)
    _require(receipt['success'] is True and receipt['source_trade_date'] == folder.name
             and receipt['bytes'] == len(raw))
    if hashlib.sha256(raw).hexdigest() != receipt['sha256']:
        # In 29 historical daily files the receipted row for 001914.SZ came
        # between 000042 and 000045. Restore its old position in memory only.
        # Neither the values nor the required receipt digest may change.
        _require(name == 'daily' and '20260911' <= folder.name <= '20261106')
        lines = raw.splitlines(keepends=True)
        row, = [line for line in lines if line.startswith(b'001914.SZ,')]
        lines.remove(row)
        pos = next((i for i in range(1, len(lines)) if lines[i][:9] > b'000043.SZ'), len(lines))
        lines.insert(pos, row)
        _require(hashlib.sha256(b''.join(lines)).hexdigest() == receipt['sha256'])
    return raw


def _minute(value):
    if not value:
        return None
    v = int(float(value))
    h, m, s = v // 10000, v // 100 % 100, v % 100
    if m >= 60 or s >= 60:
        return None
    t = h * 60 + m + s / 60
    if 565 <= t <= 690:
        return t - 570
    if 780 <= t <= 900:
        return t - 570 - 90
    return None


def _daily(raw, d, up):
    reader = csv.reader(io.StringIO(raw.decode('utf-8-sig')))
    keys = next(reader, [])
    _require(len(keys) == len(set(keys)))
    indices = [keys.index(x) for x in ('ts_code', 'trade_date', 'amount', 'pct_chg',
                                       'close', 'pre_close')]
    values = {}
    seen = set()
    for row in reader:
        c, date, a, pct, close, prev = (row[i] for i in indices)
        _require(date == d and _CODE.fullmatch(c) and c not in seen)
        seen.add(c)
        if not all((a, pct, close, prev)):
            continue
        amount, change, price, previous = map(float, (a, pct, close, prev))
        if not (amount > 0 and price > 0 and previous > 0 and change > -100
                and all(map(math.isfinite, (amount, change, price, previous)))):
            continue
        if abs(100 * (price / previous - 1) - change) > .00006:
            continue
        if c in up and price != up[c]:
            continue
        values[c] = (amount, change)
    return values


def _day(root, d, rows):
    folder = root / 'data' / 'market' / 'raw' / d[:4] / d
    meta = json.loads(_read(root, folder / '_sync_meta.json', 2_000_000))
    _require(meta['trade_date'] == meta['resolved_trade_date'] == d)
    raw = _verified(root, folder, meta, 'limit_list_d')
    by = defaultdict(set)
    u, levels, amounts, up = {}, {}, {}, {}
    for row in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        _require(row['trade_date'] == d)
        if row['limit_type'] != 'U':
            continue
        c = row['ts_code'].strip()
        k = row['industry'].strip()
        close = float(row['close'])
        _require(k and _CODE.fullmatch(c) and c not in u
                 and 0 < close == float(row['up_limit']) < math.inf)
        up[c] = close
        by[k].add(c)
        levels[c] = int(float(row['limit_times'])) if row['limit_times'].strip() else None
        amounts[c] = float(row['amount'] or 0)
        _require(0 <= amounts[c] < math.inf)
        broken = row['open_times'].strip()
        u[c] = (_minute(row['first_time']), int(float(broken)) if broken else None)
    _require(len(u) > 1 and len(by) == len(rows)
             and dict(by) == {r[0]: set(r[4].split()) for r in rows})
    try:
        daily = _daily(_verified(root, folder, meta, 'daily'), d, up)
    except _BAD:
        # A bad daily file must not disable the independently verified heat map.
        daily = {}
        print('::warning::Stock cycle daily input unavailable for', d)
    return dict(daily=daily, by=dict(by), u=u, levels=levels, amt=amounts, all=set(u))


def _feature(code, window):
    bars = [day['daily'].get(code) for day in window]
    if any(b is None for b in bars):
        return None
    price = [1.]
    for _, change in bars:
        price.append(price[-1] * (1 + change / 100))
    momentum = [(price[i] / price[i - 3] - 1) * 100 for i in range(3, len(price))]
    flags = [day['u'].get(code) for day in window]
    streak = 0
    for hit in reversed(flags):
        if hit is None:
            break
        streak += 1
    later = extra = None
    if streak >= 2:
        today, yesterday = flags[-1], flags[-2]
        if today[0] is not None and yesterday[0] is not None:
            later = today[0] - yesterday[0]
        if today[1] is not None and yesterday[1] is not None:
            extra = today[1] - yesterday[1]
    return dict(r1=bars[-1][1], r2=100 * (price[-1] / price[-3] - 1),
                r5=100 * (price[-1] / price[-6] - 1),
                u=min(6, max(2.5, 1.5 * statistics.median(abs(b[1]) for b in bars[:-1]))),
                high=price[-1] > max(price[-10:-1]), below=price[-1] < statistics.mean(price[-5:]),
                dd=100 * (price[-1] / max(price[-10:]) - 1), yesterday=price[-1] < price[-2],
                prior=max(momentum[-6:-1]), dr=momentum[-1] - momentum[-2],
                priorU=any(flags[-6:-1]), yU=bool(flags[-2]), streak=streak,
                amountRatio=bars[-1][0] / statistics.median(b[0] for b in bars[-6:-1]),
                later=later, extra=extra, broken=flags[-1][1] if flags[-1] else None,
                lastU=sum(bool(r) for r in flags[-3:]))


def _choose(f, shift=1):
    if f is None:
        return '待确认', '连续交易记录不足'
    u = f['u'] * shift
    hot = f['priorU'] or f['prior'] >= 3 * u
    streak = f['streak']
    if hot and f['dd'] <= -2 * u and f['r2'] <= -u and f['below']:
        return '退潮', '高位回撤且跌破 5 日均线'
    if hot and f['yU'] and streak == 0 and f['r1'] < u:
        return '减速', '断板且涨幅回落'
    if hot and f['yesterday'] and f['dr'] < 0:
        return '减速', '近期强势后下跌，3 日动量转弱'
    compare = streak >= 2 and f['later'] is not None and f['extra'] is not None
    if compare and f['later'] >= 30 and f['extra'] > 0:
        return '减速', '首封推迟，炸板次数增加'
    if f['high'] and f['r5'] >= 8 * u and f['lastU'] >= 2:
        if f['amountRatio'] >= 2:
            return '高潮', '高位放量，成交额达前 5 日中位数两倍'
        if (f['broken'] or 0) >= 3:
            return '高潮', '高位反复开板'
        if streak >= 4:
            return '高潮', '高位连续至少 4 板'
    if f['high'] and compare and f['later'] <= 10 and f['extra'] <= 0:
        return '加速', '连板创新高，首封未明显推迟且炸板未增'
    if f['high'] and hot and f['dr'] >= u and f['r1'] >= 2 * u:
        return '加速', '创新高且 3 日动量抬升'
    if f['high'] and not hot and (streak or f['r1'] >= 2 * u) and f['amountRatio'] >= 1:
        return '启动', '前期沉寂后放量突破'
    if streak >= 2:
        if not f['high']:
            return '待确认', '虽已连板，收盘仍未突破近 10 日高点'
        if compare and f['extra'] > 0:
            return '待确认', f"连板创新高，但炸板比上一板多 {int(f['extra'])} 次"
        if compare and f['later'] > 10:
            return '待确认', '连板创新高，但首封明显推迟'
    return '待确认', '当前证据未满足五阶段条件'


def _sector(window, industry, exclude=None):
    series = []
    prior = set()
    for day in window:
        members = day['by'].get(industry, set()) - {exclude}
        market = len(day['all']) - int(exclude in day['all'])
        series.append((len(members), market, len(members - prior)))
        prior = members
    n, m, added = series[-1]
    prev = series[:-1]
    p = (sum(a for a, _, _ in prev) + .5) / (sum(b for _, b, _ in prev) + 1)
    var = max(1, m * p * (1 - p), sum((a - p * b) ** 2 for a, b, _ in prev) / 20)
    z = (n - m * p) / math.sqrt(var)
    s = n / m
    v = [a / b for a, b, _ in prev]
    hot = [a >= 3 and a * 20 >= b for a, b, _ in prev]
    recent = any(hot[-3:])
    strong = n >= 3 and n * 20 >= m
    if n >= 6 and s >= .1 and z >= 2 and added >= 3:
        return '高潮'
    if (strong and recent and added >= 2 and s > v[-1]
            and s > 1.25 * sum(v[-3:]) / 3 + 1e-12
            and sum(v[-2:]) + s > sum(v[-5:-2]) + 1e-12):
        return '加速'
    if strong and not recent and z >= 1 and added >= 2:
        return '启动'
    if (any(hot[-5:]) and not hot[-1] and not strong
            and (v[-1] + s) / 2 <= .4 * max(v[-5:]) + 1e-12):
        return '退潮'
    if recent and s <= .7 * max(v[-3:]) + 1e-12 and s < v[-1] and n < prev[-1][0]:
        return '减速'
    return '待确认'


def _rows(tape):
    day = tape[-1]
    window = tape[-21:]
    result = {}
    for industry, codes in day['by'].items():
        sector = None
        for code in sorted(codes):
            declared = day['levels'][code] or 0
            observed = 0
            for past in reversed(tape):
                if code not in past['all']:
                    break
                observed += 1
            if max(declared, observed) < 2:
                continue
            stage = declared if declared >= 2 else observed
            route = '连板待核'
            if observed == stage and len(tape) >= stage + 20:
                prior = any(code in past['all'] for past in tape[-stage-20:-stage])
                route = '回流' if prior else '窗口首轮'
            a, b = day['amt'][code], tape[-2]['amt'].get(code)
            ratio = a / b if a and b else None
            volume = ('量缺失' if not ratio else '放量' if ratio >= 1.25
                      else '缩量' if ratio <= .8 else '平量')
            peers = [v['by'].get(industry, set()) - {code} for v in tape[-6:]]
            keep = len(peers[-1] & peers[-2])
            fresh = len(peers[-1] - set.union(*peers[:-1]))
            f = _feature(code, window)
            phase, why = _choose(f)
            stable = phase != '待确认' and all(_choose(f, s)[0] == phase for s in (.85, 1.15))
            if sector is None:
                sector = _sector(window, industry)
            result[code] = dict(phase=phase, why=why, stable=stable,
                                r5=round(f['r5'], 2) if f else None,
                                sector=sector, peer=_sector(window, industry, code),
                                keep=keep, returned=len(peers[-1]) - keep - fresh, fresh=fresh,
                                volume=volume, route=route)
    return result


def build_cycles(root: Path, history: dict) -> dict:
    """Pass market_history() before industry names are replaced with indexes.

    Only confirmed or observed multi-day U names are exported. A gap resets
    the lookback. At most 21 daily cross sections remain resident at a time.
    """
    root = Path(root).resolve()
    result = {}
    tape = []
    sessions = history['sessions']
    _require(sessions == sorted(set(sessions)))
    for d in sessions:
        _require(re.fullmatch(r'20[0-9]{6}', d))
        entries = history['days'].get(d)
        if not entries:
            tape.clear()
            continue
        try:
            day = _day(root, d, entries)
        except _BAD:
            print('::warning::Stock cycle limit input unavailable for', d)
            tape.clear()
            continue
        tape.append(day)
        if len(tape) > 21:
            tape[-22].pop('daily')
        if len(tape) >= 21:
            result[d] = _rows(tape)
    return result


def industry_phases(history: dict) -> dict:
    """Include industries with U names today or yesterday, even after a drop to zero."""
    output = {}
    window = []
    previous = set()
    sessions = history['sessions']
    _require(sessions == sorted(set(sessions)))
    for d in sessions:
        rows = history['days'].get(d, [])
        groups = {r[0]: set(r[4].split()) for r in rows}
        codes = set().union(*groups.values())
        observable = set(groups) | previous
        previous = set(groups)
        if codes and len(codes) == sum(len(g) for g in groups.values()):
            window.append(dict(by=groups, all=codes))
            window = window[-21:]
        else:
            window.clear()
        if d >= '20260914':
            output[d] = {
                k: _sector(window, k) if len(window) == 21 else '待确认'
                for k in sorted(observable)
            }
    return output


def _trend_day(root, d, wanted, rows):
    """Read each dated archive once, retaining only the requested symbols."""
    folder = root / 'data' / 'market' / 'raw' / d[:4] / d
    meta = json.loads(_read(root, folder / '_sync_meta.json', 2_000_000))
    _require(meta['trade_date'] == meta['resolved_trade_date'] == d)
    limits = _verified(root, folder, meta, 'limit_list_d')
    up = {}
    for r in csv.DictReader(io.StringIO(limits.decode('utf-8-sig'))):
        _require(r['trade_date'] == d)
        if r['limit_type'] == 'U':
            code = r['ts_code'].strip()
            price = float(r['close'])
            _require(code not in up and 0 < price == float(r['up_limit']) < math.inf)
            up[code] = price
    _require(up and set(up) == {c for row in rows for c in row[4].split()})

    daily = _verified(root, folder, meta, 'daily')
    reader = csv.reader(io.StringIO(daily.decode('utf-8-sig')))
    keys = next(reader, [])
    _require(len(keys) == len(set(keys)))
    symbol, date = keys.index('ts_code'), keys.index('trade_date')
    fields = [keys.index(k) for k in ('close', 'pre_close', 'pct_chg', 'vol', 'amount')]
    seen = set()
    result = {}
    for row in reader:
        code = row[symbol]
        _require(row[date] == d)
        if code not in wanted:
            continue
        _require(code not in seen)
        seen.add(code)
        try:
            close, prev, change, vol, amount = (float(row[i]) for i in fields)
        except (IndexError, ValueError):
            continue
        if not (all(map(math.isfinite, (close, prev, change, vol, amount)))
                and min(close, prev, vol, amount) > 0 and change > -100):
            continue
        if abs(100 * (close / prev - 1) - change) > .00006:
            continue
        if code in up and close != up[code]:
            continue
        result[code] = [close, change, round(amount / 100_000, 6), int(code in up)]
    return result


def build_trends(root: Path, history: dict, cycles: dict) -> dict:
    """Union of the last 60 trading sessions ending on each selected D.

    Each value is [unadjusted close in CNY, daily change in percentage points
    as supplied by daily.csv, turnover in 100 million CNY from thousands,
    member of the verified closing U pool as 0/1]. Omitted entries are gaps
    (including suspensions), never a zero return or carried-forward quote.
    For repeated names each D viewer must slice the union back to its own D.
    The caller passes cycles restricted to actual full-pool codes per D.
    """
    root = Path(root).resolve()
    sessions = history['sessions']
    _require(sessions == sorted(set(sessions)))
    wanted = defaultdict(set)
    for i, d in enumerate(sessions):
        _require(re.fullmatch(r'20[0-9]{6}', d))
        if d < '20260914' or not cycles.get(d):
            continue
        codes = set(cycles[d])
        _require(all(_CODE.fullmatch(c) for c in codes))
        if codes:
            for t in sessions[max(0, i - 59):i + 1]:
                wanted[t].update(codes)
    result = {}
    for d in sorted(wanted):
        rows = history['days'].get(d)
        if not rows:
            continue
        try:
            bars = _trend_day(root, d, wanted[d], rows)
        except _BAD:
            print('::warning::Stock trend archive unavailable for', d)
            continue
        for code, bar in bars.items():
            result.setdefault(code, {})[d] = bar
    return result
