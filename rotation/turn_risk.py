"""DC20-FULL independent realized-loss research. No trading or ranking changes.

Target: a strictly negative original simulated net (fen), conditional on a
verified fill and exit. The D -> T sector retreat score is an input frozen
on D, never a T observation. Risk scores are not calibrated probabilities.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from statistics import fmean


VERSION = 'turn-risk-v1'
CN = timezone(timedelta(hours=8))
THRESHOLD, DOWN = .60, .50
STAGES = ('启动', '加速', '高潮', '减速', '退潮', '潜伏', '分歧')
FINAL = ('SETTLED', 'NO_FILL')


def _check(ok):
    if not ok:
        raise ValueError('个股亏损研究的时点、冻结输入或成交回执不符')


def _stamp(s):
    value = datetime.fromisoformat(s)
    _check(value.utcoffset() == CN.utcoffset(None))
    return value


def _hash(obj):
    raw = json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def _role(item, sector, count):
    # engine.factors x[0] = board count minus two, x[1] = run inconsistent.
    x = item.get('x') or []
    height = sector.get('height')
    if type(count) is int and count == 1:
        return '行业唯一涨停', '当日行业仅此股涨停'
    if (type(count) is not int or count < 2 or len(x) < 2 or x[1] != 0
            or x[0] not in (0, 1) or type(height) is not int or height < 2 + x[0]):
        return '位置待核', '连板记录或行业高度不足'
    boards = int(2 + x[0])
    role = '达到行业最高板' if boards == height else '低于行业最高板'
    return role, f'本股 {boards} 板，行业最高 {height} 板，可并列'


def _contexts(row):
    rank, stock = row['rank'], row['stock']
    if type(rank) is not int or rank < 1 or stock not in STAGES:
        return ()
    seat = min(rank, 4) if rank <= 10 else 11
    return ((), (seat,), (seat, 'stock', stock), (seat, 'role', row['role']))


def _fit(store, d, stamp):
    """180 mature D cohorts. One vote per D per context, not per stock."""
    stats, residuals = defaultdict(list), [[], []]
    lineage, through = [], None
    now = _stamp(stamp)
    for day in sorted(store['days'], reverse=True):
        if day >= d:
            continue
        old = store['days'][day]['risk']
        _check(old['d'] == day and old['version'] == VERSION)
        bins, errors, sample = defaultdict(list), [[], []], []
        for r in old['rows']:
            receipt = old['outcomes'].get(r['code'], {})
            keys = _contexts(r)
            if (not keys or receipt.get('status') != 'SETTLED' or receipt['known'] >= d
                    or _stamp(receipt['seen']) > now):
                continue
            y = int(receipt['net'] < 0)
            through = max(through or '', receipt['known'])
            sample.append([r['code'], receipt['known'], y])
            for k in keys:
                bins[k].append(y)
            # Out-of-sample residuals of the frozen stock-only model. No actual
            # T retreat label or refitted historical score enters the correction.
            if r['noDown'] is not None and r['down'] is not None:
                errors[int(r['down'] >= DOWN)].append(y - r['noDown'])
        if not sample:
            continue
        lineage.append((day, old['seal'], sample))
        for k, values in bins.items():
            stats[k].append(fmean(values))
        for i, values in enumerate(errors):
            if values:
                residuals[i].append(fmean(values))
        if len(lineage) == 180:
            break
    n = sum(len(s) for _, _, s in lineage)
    meta = dict(id=_hash([VERSION, lineage])[:16], trainedDays=len(lineage), n=n,
                through=through, downDays=[len(x) for x in residuals])
    # Center the high/low residual difference, shrinking towards zero by
    # ten days. If one side has never matured, do not claim a comparison.
    offset = None
    if all(residuals):
        pooled = fmean(residuals[0] + residuals[1])
        offset = [(sum(g) - len(g) * pooled) / (len(g) + 10) for g in residuals]
    return stats, meta, offset


def _predict(row, stats, meta, offset):
    keys = _contexts(row)
    if not keys:
        return None, None, None, '缺证'
    glob, seat, stock, role = keys
    if meta['trainedDays'] < 20 or meta['n'] < 80 or seat not in stats:
        return None, None, None, '待积累'

    def shrink(key, prior):
        values = stats.get(key, ())
        return (sum(values) + 10 * prior) / (len(values) + 10)

    base = round(shrink(seat, fmean(stats[glob])), 6)
    own = round((shrink(stock, base) + shrink(role, base)) / 2, 6)
    if row['down'] is None:
        return base, own, None, '缺证'
    if offset is None:
        return base, own, None, '待积累'
    score = round(max(0., min(1., own + offset[int(row['down'] >= DOWN)])), 6)
    return base, own, score, '预警' if score >= THRESHOLD else '未触发'


def freeze(store, d, frame, event, profit_day, sector_rows, stamp):
    """Read only D evidence. The caller owns the signal day's forward flag."""
    t = event['t']
    local = _stamp(stamp).strftime('%Y%m%d%H%M')
    _check(frame['d'] == event['d'] == profit_day['d'] == d < t == frame['t'] == profit_day['t']
           and local >= d + '1500' and d not in store['days'])
    stats, meta, offset = _fit(store, d, stamp)
    rows = []
    for item in sorted(event['stock'], key=lambda s: (s['rank'] or 10**6, s['id'])):
        code, name = item['id'], item['industry']
        group = sector_rows.get(name) or {}
        sector = frame['sector'].get(name) or {}
        stock = frame['stock'].get(code) or {}
        role, why = _role(item, sector, group.get('n'))
        down = group.get('down')
        _check(down is None or (type(down) in (int, float) and 0 <= down <= 1))
        row = dict(code=code, name=item['name'], industry=name, role=role, roleWhy=why,
                   rank=item['rank'], sector=group.get('phase') or '待确认',
                   stock=stock.get('phase') or '待确认', down=down)
        row['base'], row['noDown'], row['score'], row['flag'] = _predict(row, stats, meta, offset)
        rows.append(row)
    _check(len({r['code'] for r in rows}) == len(rows))
    return dict(version=VERSION, d=d, t=t, created=stamp, rows=rows, outcomes={},
                seal=_hash([VERSION, d, t, meta, rows]), model=meta)


def settle(risk, profit_day, stamp):
    """Append verified cycle_profit receipts only, never its model or estimates."""
    d, t = risk['d'], risk['t']
    now = _stamp(stamp)
    _check(risk['version'] == VERSION and risk['seal'] == _hash([VERSION, d, t, risk['model'], risk['rows']])
           and d == profit_day['d'] and t == profit_day['t'] and _stamp(risk['created']) <= now)
    updates = {}
    for row in risk['rows']:
        code = row['code']
        src = profit_day['outcomes'].get(code)
        if not src or _stamp(src['seen']) > now:
            continue
        status, known, net = src['status'], src.get('known'), src.get('net')
        _check(status in FINAL + ('UNCHECKED', 'UNKNOWN', 'PENDING'))
        if status in FINAL + ('UNCHECKED',):
            _check(isinstance(known, str) and t <= known <= _stamp(src['seen']).strftime('%Y%m%d'))
        if status in ('SETTLED', 'UNCHECKED'):
            _check(type(net) is int and known > t)
        else:
            _check(net is None)
        old = risk['outcomes'].get(code)
        if old:
            _check(_stamp(old['seen']) <= _stamp(src['seen']))
            if (old['status'], old['known'], old['net']) == (status, known, net):
                continue
            _check(old['status'] not in FINAL)
            if old['status'] == 'UNCHECKED':
                _check(status == 'SETTLED' and old['known'] == known and old['net'] == net)
        updates[code] = dict(status=status, known=known, net=net, seen=src['seen'])
    risk['outcomes'].update(updates)


def _ratio(a, b):
    return round(a / b, 7) if b else None


def _summary(sample, key='score'):
    scored = [(d, r) for d, r in sample if r[key] is not None]
    pairs = [(d, r) for d, r in scored if r['status'] == 'SETTLED']
    n = len(pairs)
    alerts = [r['net'] for _, r in pairs if r[key] >= THRESHOLD]
    losses = sum(r['net'] < 0 for _, r in pairs)
    hits = sum(v < 0 for v in alerts)
    avoided, lost = -sum(v for v in alerts if v < 0), sum(v for v in alerts if v > 0)

    def compare(k):
        errors = defaultdict(list)
        change = 0
        for d, r in pairs:
            errors[d].append((r[k] - int(r['net'] < 0)) ** 2)
            if r[k] >= THRESHOLD:
                change -= r['net']
        return change, round(fmean(fmean(a) for a in errors.values()), 7) if errors else None

    base, base_error = compare('base')
    own, own_error = compare('noDown')
    delta, error = compare(key)
    return dict(total=len(sample), scored=len(scored), n=n, dates=len({d for d, _ in pairs}),
                flagged=len(alerts), losses=losses, hits=hits, missed=sum(v > 0 for v in alerts),
                avoided=avoided, lost=lost, delta=delta, baseDelta=base, noDownDelta=own,
                increment=delta-own, brier=error, baseBrier=base_error, noDownBrier=own_error,
                coverage=_ratio(len(alerts), n), precision=_ratio(hits, len(alerts)),
                recall=_ratio(hits, losses))


def public(store):
    result = dict(version=VERSION, threshold=THRESHOLD, downThreshold=DOWN, days={})
    subsets = {'history': [], 'forward': []}
    for d, item in sorted(store['days'].items()):
        risk = item['risk']
        rows = result['days'][d] = []
        for row in risk['rows']:
            out = risk['outcomes'].get(row['code'], {})
            status = out.get('status', 'PENDING')
            rows.append(dict(row, status=status, net=out['net'] if status == 'SETTLED' else None))
        subsets['forward' if item['forward'] is True else 'history'].extend((d, r) for r in rows)
    for key, sample in subsets.items():
        both = [(d, r) for d, r in sample if r['rank'] in (1, 2)]
        result[key] = dict(all=_summary(sample), both=_summary(both),
                           allOwn=_summary(sample, 'noDown'), bothOwn=_summary(both, 'noDown'))
    return result
