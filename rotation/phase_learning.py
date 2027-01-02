"""Independent D -> T rule-phase research. No rankings, fills or trade signals.

Only D targets are scored. T labels come from the full T observation map,
including yesterday's targets that have left the list. A label is a future
rule output, not a ground-truth market phase. All metrics weight dates equally.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import random

VERSION = 'transition-v1'
PROJECT = 'DC20-FULL'
LABELS = ('启动', '加速', '高潮', '减速', '退潮', '潜伏', '分歧')
TRACKS = ('sector', 'stock')
CN = timezone(timedelta(hours=8))
K = len(LABELS)
WINDOW = 180


def _id(value):
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def _vector(values):
    if not isinstance(values, (tuple, list)) or not 0 < len(values) <= 128:
        return None
    if any(type(v) not in (int, float) or not -1e20 <= v <= 1e20 for v in values):
        return None
    # Compress outliers without using any future feature statistics.
    return [round(math.asinh(v), 7) for v in values]


def _prob(raw):
    total = sum(raw)
    p = [round(v / total, 7) for v in raw]
    # Do not create a spurious winning label by rounding a tied maximum.
    peak = max(p)
    if p.count(peak) > 1:
        return [v / sum(p) for v in p]
    p[p.index(peak)] = round(peak + 1 - sum(p), 7)
    return p


def _fit(groups, width):
    """Smoothed transition prior plus a shrunk diagonal linear discriminant.

    Each observed day carries unit mass. Shrink each transition's feature
    centroid by one day toward the current-phase mean. Pool within-phase
    variances across states. Neither calendar gaps nor unknown labels are rows.
    """
    counts = [[0.] * K for _ in LABELS]
    sums = [[[0.] * width for _ in LABELS] for _ in LABELS]
    squares = [0.] * width
    n = 0
    for _, rows, _ in groups:
        weight = 1 / len(rows)
        n += len(rows)
        for p, x, y in rows:
            counts[p][y] += weight
            target = sums[p][y]
            for j, v in enumerate(x):
                target[j] += weight * v
                squares[j] += weight * v * v
    totals = [sum(column) for column in zip(*counts)]
    prior = [(v + 1) / (len(groups) + K) for v in totals]
    base = [_prob([v + prior[y] for y, v in enumerate(row)]) for row in counts]
    if len(groups) < 20 or n < 80 or sum(v > 0 for v in totals) < 2:
        return base, {}, n
    centers = {}
    for p, row in enumerate(counts):
        mass = sum(row)
        if mass:
            centers[p] = [sum(a) / mass for a in zip(*sums[p])]
            for j, avg in enumerate(centers[p]):
                squares[j] -= mass * avg * avg
    sd = [math.sqrt(max(1e-8, v / len(groups))) for v in squares]
    params = {}
    for p, center in centers.items():
        offsets = [[(v - counts[p][y] * center[j]) / (1 + counts[p][y]) / sd[j]
                    for j, v in enumerate(column)] for y, column in enumerate(sums[p])]
        params[p] = (center, sd, offsets)
    return base, params, n


def _score(prior, params, x):
    if params is None or x is None:
        return None
    center, sd, offsets = params
    z = [max(-3., min(3., (v - m) / s)) for v, m, s in zip(x, center, sd)]
    raw = []
    for prob, coef in zip(prior, offsets):
        # Limit the combined influence of overlapping indicators.
        shift = sum(w * (value - w / 2) for w, value in zip(coef, z)) / math.sqrt(len(z))
        raw.append(prob * math.exp(max(-3., min(3., shift))))
    return _prob(raw)


def _brier(probs, y):
    return sum((p - (i == y)) ** 2 for i, p in enumerate(probs))


def _review(deltas):
    """Every 20 paired forward dates after 60, using a 5-day block bootstrap."""
    if len(deltas) != 60:
        raise ValueError('复核须有60个配对前向日')
    blocks = [sum(deltas[j:j + 5]) for j in range(56)]
    rng = random.Random(3472)
    upper = sorted(sum(rng.choices(blocks, k=12)) / 60 for _ in range(2000))[1949]
    active = (upper < 0 and sum(deltas[:30]) < 0 and sum(deltas[30:]) < 0
              and sum(deltas) - min(deltas) < 0)
    return active, round(upper, 9)


def _summarize(pairs):
    days = len(pairs)
    def avg(i):
        return round(sum(row[i] for row in pairs) / days, 9) if days else None
    return dict(days=days, n=sum(row[0] for row in pairs), base=avg(1), score=avg(2),
                labels=[sum(row[4][i] for row in pairs) for i in range(K)],
                delta=round(sum(r[2] - r[1] for r in pairs) / days, 9) if days else None)


def _verify(store, day, frame, stamp):
    """Append the first T outcome receipt. Never edit scores or prior receipts."""
    event = store['days'][day]
    if event['t'] != frame['d'] or 'confirmed' in event:
        raise ValueError('周期核验交易日错位或重复')
    event['confirmed'] = stamp
    event['outcomes'] = {}
    for key in TRACKS:
        labels = {}
        pairs = []
        matched = [0] * K
        for name, row in event[key].items():
            phase = (frame[key].get(name) or {}).get('phase')
            if phase not in LABELS:
                continue
            y = LABELS.index(phase)
            labels[name] = y
            if row['score'] is not None:
                matched[y] += 1
                pairs.append((_brier(row['base'], y), _brier(row['score'], y)))
        event['outcomes'][key] = labels
        if not pairs:
            continue
        ledger = store['ledger'][key]
        paired = ledger['forward' if event['forward'] else 'history']
        paired.append([len(pairs), *(sum(column) / len(pairs) for column in zip(*pairs)), day, matched])
        n = len(paired)
        if event['forward'] and n >= 60 and n % 20 == 0:
            active, upper = _review([row[2] - row[1] for row in paired[-60:]])
            ledger['reviews'].append(dict(day=day, checked=stamp, days=n, active=active, upper=upper))


def _groups(store, key, asof):
    groups = []
    for d in sorted(store['days'], reverse=True):
        event = store['days'][d]
        if event['t'] > asof or 'confirmed' not in event:
            continue
        rows = [(r['p'], r['x'], event['outcomes'][key][name])
                for name, r in sorted(event[key].items())
                if r['x'] is not None and name in event['outcomes'][key]]
        if rows:
            groups.append((d, rows, event['inputs'][key]))
            if len(groups) == WINDOW:
                break
    return groups[::-1]


def _freeze(store, frame, forward, stamp):
    event = dict(d=frame['d'], t=frame['t'], forward=forward, created=stamp, models={}, inputs={})
    for key in TRACKS:
        targets = sorted(set(frame['targets'][key]))
        inputs = {}
        for name in targets:
            row = frame[key].get(name) or {}
            if row.get('phase') not in LABELS:
                continue
            x = _vector(row.get('features'))
            if x is not None and store['width'].setdefault(key, len(x)) != len(x):
                raise ValueError('周期特征维度变化，需独立版本')
            inputs[name] = dict(p=LABELS.index(row['phase']), x=x)
        event['inputs'][key] = _id(inputs)
        groups = _groups(store, key, frame['d'])
        base, params, n = _fit(groups, store['width'].get(key, 0))
        train_labels = [0] * K
        for _, samples, _ in groups:
            for _, _, y in samples:
                train_labels[y] += 1
        ledger = store['ledger'][key]
        paired = ledger['forward']
        gate = ledger['reviews'][-1] if ledger['reviews'] else {}
        rows = event[key] = inputs
        for r in rows.values():
            r['base'] = base[r['p']]
            r['score'] = _score(r['base'], params.get(r['p']), r['x'])
        # Include the input and outcome lineage without exposing factor values.
        ident = _id([PROJECT, VERSION, key, [(d, digest, store['days'][d]['outcomes'][key])
                                           for d, _, digest in groups]])
        event['models'][key] = dict(
            id=ident, trainedDays=len(groups), n=n, labels=train_labels, through=groups[-1][0] if groups else None,
            fitted=bool(params), active=bool(forward and params and gate.get('active')),
            days=len(paired), delta=_summarize(paired[-60:])['delta'],
            checkDays=gate.get('days', 0), upper=gate.get('upper'),
            history=_summarize(ledger['history']), forward=_summarize(paired))
    store['days'][frame['d']] = event


def classification(store):
    """Read-only row counts. Ties have no unique top label and earn no hit."""
    def counts():
        return dict(chosen=[0]*K, hits=[0]*K, tied=0)
    def block():
        return dict(actual=[0]*K, base=counts(), score=counts())
    result = {key:dict(history=block(), forward=block()) for key in TRACKS}
    for event in store['days'].values():
        for key, labels in event.get('outcomes', {}).items():
            part = result[key]['forward' if event['forward'] else 'history']
            for name, y in labels.items():
                row = event[key][name]
                if row['score'] is None:
                    continue
                part['actual'][y] += 1
                for model in ('base','score'):
                    probs = row[model]
                    best = max(probs)
                    if probs.count(best) != 1:
                        part[model]['tied'] += 1
                        continue
                    i = probs.index(best)
                    part[model]['chosen'][i] += 1
                    if i == y:
                        part[model]['hits'][i] += 1
    return result


def _public(event):
    out = dict(version=VERSION, labels=list(LABELS), d=event['d'], t=event['t'],
               forward=event['forward'], created=event['created'], models=event['models'])
    for key in TRACKS:
        out[key] = {}
        for name, r in event[key].items():
            use = r['score'] if event['models'][key]['active'] and r['score'] is not None else r['base']
            top = LABELS[use.index(max(use))] if use.count(max(use)) == 1 else None
            out[key][name] = dict(phase=LABELS[r['p']], base=r['base'], score=r['score'],
                                  use=use, next=top)
    return deepcopy(out)


def update(store, frames, now):
    """Advance a JSON-serializable independent store in place, in signal-date order."""
    if now.tzinfo is None:
        raise ValueError('需提供带时区的实际生成时间')
    now = now.astimezone(CN)
    stamp = now.isoformat(timespec='seconds')
    if not store:
        store.update(project=PROJECT, version=VERSION, days={}, width={},
                     ledger={key: dict(history=[], forward=[], reviews=[]) for key in TRACKS})
    if store.get('project') != PROJECT or store.get('version') != VERSION:
        raise ValueError('独立阶段研究项目或版本不符')
    days = store['days']
    last = max(days, default='')
    pending = {event['t']: d for d, event in days.items() if 'confirmed' not in event}
    prior = ''
    for i, frame in enumerate(frames):
        d, t = frame['d'], frame['t']
        if not prior < d < t or len(d) != 8 or len(t) != 8:
            raise ValueError('周期学习日期不递增')
        prior = d
        close = datetime.strptime(d + '1500', '%Y%m%d%H%M').replace(tzinfo=CN)
        cutoff = datetime.strptime(t + '0915', '%Y%m%d%H%M').replace(tzinfo=CN)
        if close > now:
            break
        if d in pending:
            _verify(store, pending.pop(d), frame, stamp)
        if d <= last:
            continue
        forward = i == len(frames) - 1 and frame.get('forward') is True and now < cutoff
        _freeze(store, frame, forward, stamp)
        pending[t] = d
        last = d
    return _public(days[last]) if last else {}
