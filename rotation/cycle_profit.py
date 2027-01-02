"""Independent DC20-FULL signal P&L experiment. Amounts are integer fen."""
from collections import defaultdict
from datetime import datetime
from statistics import fmean
from random import Random
from engine import PROJECT, CN, check, dump, digest

VERSION = 'cycle-profit-v1'
STAGES = ('潜伏', '启动', '加速', '高潮', '分歧', '减速', '退潮')
WARM_DAYS, WARM_ROWS, WINDOW, SUPPORT = 20, 80, 180, 5
CLIP = 2_000_000
KNOWN = ('SETTLED', 'NO_FILL')


def band(rank):
    if rank is None:
        return None
    check(type(rank) is int and rank > 0, '盈利名次异常')
    return min(rank, 4) if rank <= 10 else 11


def keys(rank, sector, stock):
    r = band(rank)
    return [(), (r,), (r, sector, None), (r, None, stock), (r, sector, stock)]


def fit(days, d, stamp):
    """Each context has one vote per signal day, irrespective of board size."""
    groups = defaultdict(list)
    lineage, through = [], None
    for date in sorted(days, reverse=True):
        if date >= d:
            continue
        day = days[date]
        bins, inputs = defaultdict(list), []
        for row in day['forecast']:
            c, _, rank, sector, stock = row[:5]
            receipt = day['outcomes'][c]
            if (not rank or sector not in STAGES or stock not in STAGES
                    or receipt['status'] not in KNOWN or receipt['known'] >= d
                    or receipt['seen'] > stamp):
                continue
            y = receipt['net'] if receipt['status'] == 'SETTLED' else 0
            inputs.append([c, rank, sector, stock, receipt['known'], y])
            through = max(through or '', receipt['known'])
            for k in keys(rank, sector, stock):
                bins[k].append(min(CLIP, max(-CLIP, y)))
        if inputs:
            lineage.append([date, inputs])
            for k, values in bins.items():
                groups[k].append((fmean(values), len(values)))
        if len(lineage) == WINDOW:
            break
    stats = {k: (sum(a for a, _ in v), len(v), sum(n for _, n in v)) for k, v in groups.items()}
    _, days_used, n = stats.get((), (0, 0, 0))
    meta = dict(id=digest(dump([PROJECT, VERSION, lineage]))[:16],
                trainedDays=days_used, n=n, through=through)
    return stats, meta


def predict(stats, rank, sector, stock):
    if band(rank) is None or sector not in STAGES or stock not in STAGES:
        return [None, None, '缺证', 0, 0]
    glob, seat, sector_seat, stock_seat, cell = keys(rank, sector, stock)
    _, days, n = stats.get(cell, (0, 0, 0))
    total, dates, count = stats.get(glob, (0, 0, 0))
    if dates < WARM_DAYS or count < WARM_ROWS or seat not in stats:
        return [None, None, '待积累', days, n]

    def shrink(k, prior, weight):
        value, size, _ = stats.get(k, (0, 0, 0))
        return (value + prior * weight) / (size + weight)

    base = shrink(seat, total / dates, 5)
    prior = (shrink(sector_seat, base, 12) + shrink(stock_seat, base, 12)) / 2
    estimate = round(shrink(cell, prior, 8))
    flag = '观察' if days < SUPPORT else ('回避' if estimate < 0 else '保留')
    return [round(base), estimate, flag, days, n]


def receipt(row, item, t, asof, stamp, source, old):
    status = item['state']
    check(status in KNOWN + ('PENDING', 'UNKNOWN'), '未知结算状态')
    known, net = None, None
    if status in KNOWN:
        known = item['known_date']
        check(t <= known <= asof, '结算时点异常')
        ledger = row.get('ledger', {})
        check((ledger.get('known'), ledger.get('status'), ledger.get('net_fen')) ==
              (known, status, item['net_fen']), '原账本证据不一致')
        if status == 'SETTLED':
            net = item['net_fen']
            check(type(net) is int and item['capacity'] in ('VERIFIED', 'UNKNOWN'), '成交证据异常')
            if item['capacity'] != 'VERIFIED':
                status = 'UNCHECKED'
        else:
            check(item['net_fen'] is None, '未成交含盈亏')
    value = dict(status=status, known=known, net=net)
    if old:
        check(old['seen'] <= stamp, '结算时间回退')
        if all(old[k] == v for k, v in value.items()):
            return old
        if old['status'] == 'UNCHECKED':
            check(status == 'SETTLED' and old['net'] == net and old['known'] == known, '成交记录变化')
        else:
            check(old['status'] not in KNOWN, '已核结算发生变化')
    return dict(value, seen=stamp, source=source)


def update(store, frames, events, book, now, source, clock=None):
    """Call on a private copy. Never recreate an existing forecast, even for late receipts."""
    if not store:
        store.update(project=PROJECT, version=VERSION, days={}, pairs=[], reviews=[])
    check(store['project'] == PROJECT and store['version'] == VERSION, '组合模型或系统不符')
    days = store['days']
    ordered = sorted(events)
    check(sorted(days) == ordered[:len(days)] and book['asof'] == ordered[-1], '冻结日期缺口')
    check([f['d'] for f in frames] == ordered[len(days):], '待预测日期缺口')
    pending = {f['d']: f for f in frames}
    stamp = now.astimezone(CN).isoformat(timespec='seconds')
    for d in ordered:
        e = events[d]
        t = e['t']
        stocks = sorted(e['stock'], key=lambda r: (r['rank'] or 10**6, r['id']))
        if d not in days:
            f = pending[d]
            check(f['t'] == t and sorted(r['id'] for r in stocks) == sorted(f['targets']['stock']),
                  '当日周期覆盖不一致')
            stats, meta = fit(days, d, stamp)
            forecast = []
            for row in stocks:
                c, industry, rank = row['id'], row['industry'], row['rank']
                sector = f['sector'].get(industry, {}).get('phase', '待确认')
                stock = f['stock'].get(c, {}).get('phase', '待确认')
                forecast.append([c, row['name'], rank, sector, stock,
                                 *predict(stats, rank, sector, stock), industry])
            finish = (clock() if clock else now).astimezone(CN)
            stamp = finish.isoformat(timespec='seconds')
            local = finish.strftime('%Y%m%d%H%M')
            check(d+'1500' <= local and d < t and e['created'] <= stamp, '冻结时点异常')
            forward = (d == book['asof'] and f['forward'] is True and e['forward'] is True
                       and local < t+'0915')
            days[d] = dict(d=d, t=t, forward=forward, created=stamp, source=source,
                           board=e['inputs'], forecast=forecast, outcomes={}, **meta)
            days[d]['seal'] = digest(dump([d, t, meta, forecast]))
        day = days[d]
        model = {k: day[k] for k in ('id', 'trainedDays', 'n', 'through')}
        check(day['seal'] == digest(dump([d, t, model, day['forecast']])), '预测摘要不符')
        check(day['board'] == e['inputs'] and day['t'] == t and day['created'] <= stamp
              and len(day['forecast']) == len(stocks), '组合输入变化')
        for row, frozen in zip(stocks, day['forecast']):
            c = row['id']
            item = book['index'][d, c]
            check(frozen[:3] == [c, row['name'], row['rank']] and frozen[-1] == row['industry']
                  and item['rank'] == row['rank'], '冻结名次或股票变化')
            outcomes = day['outcomes']
            outcomes[c] = receipt(row, item, t, book['asof'], stamp, source, outcomes.get(c))
    record_checks(store, stamp)


def paired(rows, scope):
    for row in rows:
        rank, base, estimate, flag = row[2], row[5], row[6], row[7]
        if base is None or row[10] not in KNOWN or (scope and rank not in scope):
            continue
        y = row[11] if row[10] == 'SETTLED' else 0
        yield (y, row[10] == 'SETTLED', base < 0, flag == '回避',
               abs(base-y), abs(estimate-y), flag != '观察' and base < 0)


def score(days, scope, complete=False):
    n = fills = skipped = avoided = missed = total = base = gated = filtered = 0
    errors, deltas, gated_deltas = [], [], []
    for day in days:
        pairs = list(paired(day['rows'], scope))
        if not pairs or (complete and (len(pairs) != 2 or sorted(
                r[2] for r in day['rows'] if r[2] in scope) != [1, 2])):
            continue
        errors.append([fmean(p[i] for p in pairs) for i in (4, 5)])
        deltas.append(sum(y*(a-b) for y, _, a, b, *_ in pairs))
        gated_deltas.append(sum(y*(g-b) for y, _, _, b, _, _, g in pairs))
        for y, filled, rank_skip, skip, _, _, gated_skip in pairs:
            n += 1
            fills += filled
            total += y
            base += 0 if rank_skip else y
            gated += 0 if gated_skip else y
            filtered += 0 if skip else y
            skipped += skip and filled
            avoided += skip and y < 0
            missed += skip and y > 0
    return dict(n=n, dates=len(errors), fills=fills, skipped=skipped, avoided=avoided,
                missed=missed, rankAll=total, rankOnly=base, rankGated=gated, filtered=filtered,
                exBest=sum(deltas)-max(deltas) if len(deltas)>1 else None,
                exBestGated=sum(gated_deltas)-max(gated_deltas) if len(gated_deltas)>1 else None,
                maeBase=round(fmean(x for x, _ in errors)) if errors else None,
                maeModel=round(fmean(x for _, x in errors)) if errors else None)


def robust(values):
    if min(sum(values[:30]), sum(values[30:]), sum(values)-max(values)) <= 0:
        return False
    blocks = [sum(values[j:j+5]) for j in range(56)]
    rng = Random(200501)
    return sorted(sum(rng.choices(blocks, k=12)) for _ in range(2000))[49] > 0


def result_rows(day):
    for r in day['forecast']:
        outcome = day['outcomes'][r[0]]
        yield [*r[:-1], outcome['status'], outcome['net'], r[-1]]


def record_checks(store, stamp):
    """Append in first-complete order. Backfilled receipts never displace an audited pair."""
    pairs = store['pairs']
    done = {p['d'] for p in pairs}
    for d, day in sorted(store['days'].items()):
        if not day['forward'] or d in done:
            continue
        seats = [r for r in result_rows(day) if r[2] in (1, 2)]
        p = list(paired(seats, (1, 2)))
        if sorted(r[2] for r in seats) != [1, 2] or len(p) != 2:
            continue
        pairs.append(dict(d=d, seen=stamp, changed=any(a != b for _, _, a, b, *_ in p),
                          vsRank=sum(y*(a-b) for y, _, a, b, *_ in p),
                          vsGated=sum(y*(g-b) for y, _, _, b, _, _, g in p),
                          vsAll=sum(-y*b for y, _, _, b, *_ in p)))
        if len(pairs) >= 60 and len(pairs) % 20 == 0:
            window = pairs[-60:]
            changed = sum(r['changed'] for r in window)
            eligible = changed >= 20 and all(robust([r[k] for r in window]) for k in ('vsRank', 'vsAll', 'vsGated'))
            store['reviews'].append(dict(checked=len(pairs), changed=changed, eligible=eligible,
                                         seen=stamp, digest=digest(dump(window))))


def review(store):
    pairs = store['pairs']
    last = store['reviews'][-1] if store['reviews'] else {}
    checked = last.get('checked', 0)
    return dict(days=len(pairs), changed=last.get('changed', sum(p['changed'] for p in pairs)),
                eligible=last.get('eligible', False), checked=checked, next=checked+20 if checked else 60)


def public(store):
    records = []
    for d, day in sorted(store['days'].items()):
        rows = list(result_rows(day))
        records.append(dict(d=d, t=day['t'], forward=day['forward'], id=day['id'], rows=rows))
    last = store['days'][records[-1]['d']]
    scores = {}
    for label, fw in [('history', False), ('forward', True)]:
        sample = [r for r in records if r['forward'] == fw]
        scores[label] = {k: score(sample, scope) for k, scope in
                         [('all', ()), ('one', (1,)), ('two', (2,)), ('both', (1, 2))]}
        scores[label]['complete'] = score(sample, (1, 2), complete=True)
    return dict(version=VERSION, days=records, scores=scores,
                review=review(store),
                **{k: last[k] for k in ('d', 't', 'created', 'forward', 'id', 'trainedDays', 'n', 'through')})
