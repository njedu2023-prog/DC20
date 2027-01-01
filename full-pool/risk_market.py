"""Read-only market evidence for full-pool risk research, independent of rank and exits.

The historical seed was recomputed from the fixed a-share-top3-data archive.
A daily build consumes only the existing full-pool runtime. No API calls.
D features stop at D. tOpen and tClose are outcome fields, never D inputs.
"""
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import statistics


REPO = 'njedu2023-prog/a-share-top3-data'
ARCHIVE = '3eff1081ecd6277259b7241db36945bb30699a9f'
HISTORY_END = '20261216'


def check(ok, message):
    if not ok:
        raise ValueError('full-pool risk market: ' + message)


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def number(raw, *, positive=False):
    try:
        x = float(raw)
    except (TypeError, ValueError):
        return None
    if math.isfinite(x) and (x > 0 if positive else x >= 0):
        return x
    return None


def clock_time(value):
    value = number(value, positive=True)
    if value is None or not value.is_integer():
        return None
    stamp = str(int(value)).zfill(6)
    if ('091500' <= stamp <= '150000' and len(stamp) == 6
            and stamp[2:4] < '60' and stamp[4:] < '60'):
        return f'{stamp[:2]}:{stamp[2:4]}:{stamp[4:]}'
    return None


def features(window, limit, sectors):
    # Strict 10/20 exchange sessions including D. A suspended session is missing,
    # not a zero return. Ratios are expressed in percentage units (5 means 5%).
    def ratio(bar):
        close, pre = bar[1:]
        return close / pre if close and pre else None

    op, close, pre = window[-1]
    ratios = list(map(ratio, window))
    fd = number(limit.get('fd_amount'))
    amt = number(limit.get('amount'), positive=True)
    n = number(limit.get('open_times'))
    industry = (limit.get('industry') or '').strip() or None
    return dict(
        first=clock_time(limit.get('first_time')), last=clock_time(limit.get('last_time')),
        breaks=int(n) if n is not None and n.is_integer() else None,
        seal=round(100 * fd / amt, 5) if fd is not None and amt else None,
        turnover=number(limit.get('turnover_ratio')),
        gap=round(100 * (op / pre - 1), 5) if op and pre else None,
        ret10=round(100 * (math.prod(ratios[-10:]) - 1), 5)
        if len(ratios) >= 10 and None not in ratios[-10:] else None,
        vol20=round(100 * statistics.pstdev(ratios), 5)
        if len(ratios) == 20 and None not in ratios else None,
        open=op, close=close, sector=industry,
        peers=sectors[industry] - 1 if industry else None,
    )


class Quotes:
    def __init__(self, root):
        self.root = root
        self.audit = root / 'DC20/pool_audit_1217'
        tree = json.loads((self.audit / 'a-share-top3-data.tree.json').read_bytes())
        check(tree['sha'] == ARCHIVE, 'wrong historical market archive')
        self.blobs = {r['path']: r['sha'] for r in tree['tree'] if r['type'] == 'blob'}
        self.meta = {}

    def identity(self, d):
        if d <= HISTORY_END:
            return ARCHIVE, None
        if d not in self.meta:
            meta = json.loads((self.root / 'state/market' / (d + '.json')).read_bytes())
            check(meta['trade_date'] == d and meta['source_repository'] == REPO
                  and re.fullmatch('[0-9a-f]{40}', meta['source_commit'])
                  and meta['source_repo']['resolved_commit'] == meta['source_commit']
                  and meta['receipt_sha256'] == digest({k: v for k, v in meta.items()
                                                        if k != 'receipt_sha256'}), 'receipt ' + d)
            self.meta[d] = meta
        m = self.meta[d]
        return m['source_commit'], m['receipt_sha256']

    def pin(self, d, roster):
        if d <= HISTORY_END:
            return None
        seal = json.loads((self.root / 'state/signals' / (d + '.json')).read_bytes())
        snap = seal['snapshot']
        key = f'DC20/full_pool_lab/incoming/{d[:4]}/{d}/_sync_meta.json'
        check(seal['digest'] == digest(snap) and str(snap['day']['d']) == d
              and sorted(r['code'] for r in snap['rows']) == sorted(roster)
              and re.fullmatch('[0-9a-f]{64}', snap['pin'])
              and snap['inputs'][key] == digest(self.meta[d]), 'frozen inputs ' + d)
        return snap['pin']

    def read(self, d, name, codes):
        self.identity(d)
        path = f'data/raw/{d[:4]}/{d}/{name}.csv'
        if d <= HISTORY_END:
            raw = (self.audit / 'market/source' / d / (name + '.csv')).read_bytes()
            blob = hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest()
            check(self.blobs.get(path) == blob, 'historical blob ' + path)
        else:
            raw = (self.root / 'DC20/full_pool_lab/incoming' / d[:4] / d / (name + '.csv')).read_bytes()
            entry, = [f for f in self.meta[d]['files'] if f['name'] == name]
            check(entry['source_path'] == path and entry['success']
                  and entry['source_trade_date'] == d
                  and entry['sha256'] == hashlib.sha256(raw).hexdigest(), 'market file ' + path)
        rows = {}
        for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
            code = r['ts_code']
            check(r['trade_date'] == d, 'quote date ' + path)
            if name == 'daily' and code not in codes:
                continue
            if name == 'limit_list_d' and r['limit_type'] not in ('U', 'UP', '涨停'):
                continue
            check(code not in rows, 'duplicate quote ' + path)
            rows[code] = tuple(number(r[key], positive=True) for key in ('open', 'close', 'pre_close')) \
                if name == 'daily' else r
        return rows


def build_market(root, seed=None):
    """Return a complete sidecar from work/ and a historical JSON file or dict.

    Without a seed the caller stages the entire pinned archive, with at least
    19 warmup sessions and its tree in DC20/pool_audit_1217/. With a seed only
    history through 20261216 is reused. Recompute all later D and newly known T.
    """
    root = Path(root)
    data = json.loads((root / 'state/latest.json').read_bytes())
    check(data['side'] == 'full', 'wrong account')
    asof = str(data['asof'])
    calendar = root / 'approved_sse.csv'
    if not calendar.exists():
        calendar = root / 'DC20/r5_release/site/data/market/trade_cal_sse.csv'
    with calendar.open(encoding='utf-8-sig') as f:
        dates = [r['cal_date'] for r in csv.DictReader(f) if r['is_open'] == '1']
    check(dates == sorted(set(dates)) and asof in dates, 'calendar')
    pos = {d: i for i, d in enumerate(dates)}
    roster = defaultdict(set)
    targets = {str(day['d']): str(day['t']) for day in data['days']}
    check(len(targets) == len(data['days']), 'duplicate D')
    for r in data['rows']:
        d, code = str(r['d']), r['code']
        check(d in targets and str(r['t']) == targets[d] and code not in roster[d], 'roster ' + d)
        roster[d].add(code)
    if seed is not None:
        if not isinstance(seed, dict):
            seed = json.loads(Path(seed).read_bytes())
        check(seed['schema'] == 1, 'seed schema')
    quotes = Quotes(root)
    output = dict(schema=1, asof=asof, days={})
    required = defaultdict(set)
    jobs = {}
    for d, t in sorted(targets.items()):
        i = pos[d]
        check(i >= 19 and d <= asof and t > d and
              (dates[i+1] == t if i+1 < len(dates) else t > asof), 'D/T ' + d)
        source, receipt = quotes.identity(d)
        t_source, t_receipt = quotes.identity(t) if t <= asof else (None, None)
        item = dict(t=t, source=source, receipt=receipt, pin=quotes.pin(d, roster[d]),
                    tSource=t_source, tReceipt=t_receipt)
        if seed is not None and d <= HISTORY_END:
            old = seed['days'][d]
            check(all(old[k] == v for k, v in item.items())
                  and set(old['rows']) == roster[d], 'wrong historical seed ' + d)
            output['days'][d] = old
            continue
        item['rows'] = {}
        output['days'][d] = item
        jobs[d] = dates[i-19:i+1]
        for date in jobs[d]:
            required[date].update(roster[d])
        if t <= asof:
            required[t].update(roster[d])

    daily = {d: quotes.read(d, 'daily', codes) for d, codes in required.items() if codes}
    missing = (None, None, None)
    for d, window in jobs.items():
        item = output['days'][d]
        limits = quotes.read(d, 'limit_list_d', roster[d])
        sectors = Counter((row.get('industry') or '').strip() for row in limits.values())
        for code in sorted(roster[d]):
            bars = [daily[date].get(code, missing) for date in window]
            hit = limits.get(code, {})
            if hit and bars[-1][1]:
                check(number(hit['close']) == bars[-1][1], 'limit/daily mismatch ' + d + ' ' + code)
            row = features(bars, hit, sectors)
            # Outcomes from the next trading day. A missing daily bar stays null.
            row['tOpen'], row['tClose'], _ = daily.get(item['t'], {}).get(code, missing)
            item['rows'][code] = row
    return output
