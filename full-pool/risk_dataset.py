"""Export point-in-time, forward-only research samples. No training or network access.

python -B full-pool/risk_dataset.py DATA_DIR --before 20270104 --output samples.json

Join features and labels on (d, code) within a single pin. Null labels must be
excluded for that target. Quote percentages are in points, net_return is a ratio.
R1 and R2 mature on the recorded T date, R4 and R5 on known_date.
The exported D fields are an auditable subset, not the full R5 design matrix.
"""
import argparse
import base64
from collections import Counter
from datetime import date, datetime, timedelta
import json
import math
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import channel
from channel import check, date8, digest, dump

PIN = 'f902d3d03fe79406b68654516cc31c278b8515389baa5456ea0c7231cf69c5b4'
FROZEN = 'stage promotion_rank promotion_prob rank base_rank score risk_grade risk_score strong weak'.split()
MARKET = 'first last breaks seal turnover gap ret10 vol20 open close sector peers'.split()
TARGETS = ('R1', 'R2', 'R4', 'R5')


def finite(v):
    return type(v) in (int, float) and math.isfinite(v)


def positive(v):
    return finite(v) and v > 0


def observations(files, seed):
    packet = json.loads(files['latest.json'])
    ui = json.loads(channel.unpack(base64.b64decode(packet['payload'])))
    days = {}
    if seed.is_file():
        raw = seed.read_bytes()
        check(digest(raw) == seed.with_suffix('.sha256').read_text().strip(), 'market checksum')
        base = json.loads(raw)
        check(base['schema'] == 1, 'market schema')
        days.update(base['days'])
    if 'riskBook' in ui:
        live = ui['riskBook']
        check(live['schema'] == 1 and live['asof'] == ui['asof'], 'riskBook version')
        days.update(live['days'])
    return days


def evidence(state, cutoff):
    result = {}
    for name, block in state.items():
        if not name.startswith('evidence/'):
            continue
        asof = date8(block['asof'])
        check(name == f'evidence/{asof}.json', 'evidence date')
        if asof <= cutoff:
            for row in block['evidence']:
                key = (asof, date8(row['d']), row['code'])
                check(key not in result, 'duplicate evidence')
                result[key] = row
    return result


def labels(row, quotes, proof, cutoff):
    d, t, u = (date8(row[k]) for k in ('d', 't', 'scheduled_exit'))
    code = row['code']
    out = dict(d=d, code=code, R1=None, R2=None, R4=None, R5=None, t=t,
               known_date=None, exit_date=None, net_return=None, reason='WAIT_T')
    if t > cutoff:
        return out
    entry = proof.get((t, d, code), {})
    if entry:
        check(date8(entry['t']) == t and date8(entry['scheduled_exit']) == u, 'entry dates')
        if entry['state'] == 'NO_FILL' and date8(entry['known_date']) == t:
            out['R1'] = True
        elif (entry['reason'] == 'PENDING_T1' and entry['capacity'] == 'VERIFIED'
              and positive(entry['entry_price'])):
            out['R1'] = False
    op, close = quotes.get('tOpen'), quotes.get('tClose')
    if positive(op) and positive(close):
        out['R2'] = close / op <= .95 + 1e-12
    known = date8(row['known_date']) if row.get('known_date') else None
    if not known or known > cutoff:
        return dict(out, reason='WAIT_EVIDENCE')
    if row['state'] != 'SETTLED':
        return dict(out, reason=row['state'])
    exit_day = date8(row['exit_date'])
    check(u <= exit_day <= known, 'settlement chronology')
    settled = proof.get((known, d, code))
    if not settled:
        return dict(out, reason='MISSING_RECEIPT')
    for k in ('state', 'capacity', 'entry_price', 'exit_price', 'net_fen', 'notional_fen', 'net_return'):
        check(row[k] == settled[k], 'settlement mismatch: ' + k)
    for k in ('t', 'scheduled_exit', 'exit_date', 'known_date'):
        check(date8(row[k]) == date8(settled[k]), 'settlement mismatch: ' + k)
    if row['capacity'] != 'VERIFIED':
        return dict(out, reason='CAPACITY_UNVERIFIED')
    check(out['R1'] is not True, 'conflicting entry evidence')
    if positive(close) and positive(row['exit_price']):
        out['R4'] = row['exit_price'] / close <= .95 + 1e-12
        out.update(known_date=known, exit_date=exit_day)
    if row['risk_grade'] not in range(1, 6) or not finite(row['risk_score']):
        return dict(out, reason='UNGRADED')
    net = row['net_return']
    check(finite(net) and finite(row['net_fen']) and positive(row['notional_fen'])
          and abs(net * row['notional_fen'] - row['net_fen']) <= 1, 'invalid net return')
    return dict(out, known_date=known, exit_date=exit_day, net_return=net,
                R5=net <= -.08 + 1e-12, reason='READY')


def progress(features, outcomes):
    # The count check in R5-FULL-01 r5_refit._sufficient is only a technical floor.
    ready = [r for r in outcomes if r['R5'] is not None]
    n = len(ready)
    tail = sum(r['R5'] for r in ready)
    loss = sum(r['net_return'] <= 0 for r in ready)
    minimum = min(tail, n - tail, loss, n - loss)
    return dict(rows=len(features), days=len({r['d'] for r in features}),
                complete_market_rows=sum(all(r[k] is not None for k in MARKET) for r in features),
                label_counts={k: sum(r[k] is not None for r in outcomes) for k in TARGETS},
                events={k: sum(r[k] is True for r in outcomes) for k in TARGETS},
                r5_days=len({r['d'] for r in ready}), r5_reasons=Counter(r['reason'] for r in outcomes),
                r5_nonpositive=loss, r5_min_class=minimum, r5_count_floor_met=n >= 100 and minimum >= 5)


def dataset(state, market, before, pin=PIN):
    data = state['latest.json']
    check(re.fullmatch('[0-9a-f]{64}', pin), 'invalid model pin')
    prior = date.fromisoformat(date8(before)) - timedelta(days=1)
    cutoff = min(date8(data['asof']), prior.strftime('%Y%m%d'))
    proof = evidence(state, cutoff)
    rows = {(date8(r['d']), r['code']): r for r in data['rows']}
    x, y, sources = [], [], {}
    for day in data['days']:
        d, t = date8(day['d']), date8(day['t'])
        if d <= channel.BASE or d > cutoff or day['mode'] != '前向冻结':
            continue
        seal = state[f'signals/{d}.json']
        snap = seal['snapshot']
        if snap['pin'] != pin:
            continue
        recorded = datetime.fromisoformat(day['recorded'])
        check(recorded.utcoffset() is not None, 'freeze timezone')
        stamp = recorded.astimezone(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d%H%M%S')
        check(d + '191000' <= stamp < t + '091500', 'freeze time')
        if stamp[:8] > cutoff:
            continue
        source = state[f'market/{d}.json']
        sources[d] = dict(signal=seal['digest'], recorded=day['recorded'],
                          commit=source['source_commit'], receipt=source['receipt_sha256'])
        batch = market.get(d)
        if batch is not None:
            check(batch['pin'] == pin and batch['t'] == t and batch['source'] == source['source_commit']
                  and batch['receipt'] == source['receipt_sha256']
                  and set(batch['rows']) == {r['code'] for r in snap['rows']}, 'market D identity')
            if t <= cutoff and batch.get('tReceipt'):
                target = state[f'market/{t}.json']
                check(batch['tSource'] == target['source_commit'] and batch['tReceipt'] == target['receipt_sha256'],
                      'market T identity')
                sources[d]['tReceipt'] = batch['tReceipt']
        for frozen in snap['rows']:
            code = frozen['code']
            q = batch['rows'][code] if batch is not None else {}
            x.append(dict(d=d, code=code, **{k: frozen.get(k) for k in FROZEN},
                          **{k: q.get(k) for k in MARKET}))
            y.append(labels(rows[d, code], q if 'tReceipt' in sources[d] else {}, proof, cutoff))
    return dict(schema=1, side='full', pin=pin, before=before, cutoff=cutoff, sources=sources,
                features=x, labels=y, progress=progress(x, y))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path, help='Verified full-pool-data directory')
    parser.add_argument('--before', required=True, help='Exclusive prediction date YYYYMMDD')
    parser.add_argument('--pin', default=PIN, help='Select one frozen model receipt SHA-256')
    parser.add_argument('--market', type=Path, default=Path(__file__).with_name('risk-market.json'))
    parser.add_argument('--output', type=Path, required=True, help='New research file outside the data branch')
    args = parser.parse_args()
    files = {name: (args.data / name).read_bytes() for name in channel.FILES}
    state, audit = channel.verify(files)
    result = dataset(state, observations(files, args.market), args.before, args.pin)
    result['audit'] = audit
    if args.market.is_file():
        result['market_sha256'] = digest(args.market.read_bytes())
    with args.output.open('xb') as stream:
        stream.write(dump(result))
    print(json.dumps(result['progress'], sort_keys=True))


if __name__ == '__main__':
    main()
