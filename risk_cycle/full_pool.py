"""Read-only adapter for DC20 full-pool risk labels and frozen X3 seats."""
import base64
from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo


BOARD = Path(__file__).resolve().parents[1] / 'full-pool'


def _reader():
    # These standalone scripts import 'channel' and 'bundle' by their short names.
    # Do not accidentally reuse scripts/x3/channel or leave our aliases installed.
    names = ('bundle', 'channel')
    saved = {name: sys.modules[name] for name in names if name in sys.modules}
    try:
        for name in (*names, 'risk_dataset'):
            spec = importlib.util.spec_from_file_location('_full_' + name, BOARD / (name + '.py'))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if name in names:
                sys.modules[name] = mod
        return mod
    finally:
        for name in names:
            sys.modules.pop(name, None)
        sys.modules.update(saved)


R = _reader()
PIN = R.PIN
check = R.check
PRESSURE = ['stock', 'cycle', 'link', 'night']
MARKET = ['stage', 'first_clock_min', 'last_clock_min', 'breaks', 'seal', 'turnover',
          'gap', 'ret10', 'vol20', 'peers', 'open_to_close_pct']
TRIALS = {2: 'X3-F2-v1', 13: 'X3-F13-v1'}
FEATURES = {k: list(MARKET) for k in R.TARGETS}
FEATURES.update({f'X3-{n}': list(PRESSURE) for n in (1, *TRIALS)})


def _hash(obj):
    return R.digest(R.dump(obj))


def _clock(s):
    t = datetime.strptime(s, '%H:%M:%S')
    return t.hour * 60 + t.minute + t.second / 60


def _vector(q):
    if (not q['first'] or not q['last'] or not R.positive(q['open']) or not R.positive(q['close'])
            or not all(R.finite(q[k]) for k in MARKET[3:-1])):
        return None
    first, last = _clock(q['first']), _clock(q['last'])
    check(first <= last, 'invalid D seal times')
    return [float(q['stage']), first, last, *[float(q[k]) for k in MARKET[3:-1]],
            100 * (q['close'] / q['open'] - 1)]


def _risk_rows(data, state, out):
    rows = {(str(r['d']), r['code']): r for r in state['latest.json']['rows']}
    labels = {(r['d'], r['code']): r for r in data['labels']}
    check(len(labels) == len(data['labels']) == len(data['features']), 'duplicate risk label')
    for f in data['features']:
        d, code = key = f['d'], f['code']
        check(key in labels, 'duplicate or missing frozen feature')
        q, raw = labels.pop(key), rows[key]
        x = _vector(f)
        for task in R.TARGETS:
            early = task in ('R1', 'R2')
            y = q[task]
            if not early and y is not None:
                check(R.finite(raw['net_fen']) and int(raw['net_fen']) == raw['net_fen'], 'invalid net cents')
            # Only predictors and D evidence belong in the immutable input receipt.
            out[task].append(dict(d=d, code=code, t=q['t'], u=R.date8(raw['scheduled_exit']),
                receipt=data['sources'][d]['signal'], x=x, y=int(y) if y is not None else None,
                known=None if y is None else q['t'] if early else q['known_date'],
                base=f['risk_grade'] in (4, 5) if task == 'R5' and f['risk_grade'] in range(1, 6) else None,
                net_fen=int(raw['net_fen']) if not early and y is not None else None))


def _sealed(path):
    obj = json.loads(path.read_bytes())
    check(_hash(obj['data']) == obj['sha256'], 'X3 seal digest')
    return obj['data'], obj['sha256']


def _stamp(value):
    t = datetime.fromisoformat(value)
    check(t.utcoffset() is not None, 'missing X3 timezone')
    return t.astimezone(ZoneInfo('Asia/Shanghai'))


def _loss(result, row, settled, asof):
    check(type(result['strict']) is bool, 'invalid strict status')
    if not result['strict']:
        check(result['state'] in ('PENDING', 'NO_FILL', 'UNKNOWN') or
              (result['state'] == 'SETTLED' and result['capacity'] != 'VERIFIED'), 'unverified X3 result')
        if result['state'] == 'NO_FILL':
            check(row['state'] == 'NO_FILL' and result['net_fen'] is None, 'X3 no-fill conflict')
        return None, None, None
    check(result['state'] == 'SETTLED' and result['capacity'] == 'VERIFIED'
          and result['evidence']['record_sha256'] == _hash(row), 'X3 exit receipt')
    for k in ('state', 'capacity', 'exit_date', 'known_date', 'entry_price', 'exit_price',
              'net_fen', 'fee_fen', 'notional_fen', 'shares'):
        check(result[k] == row[k], 'X3 result mismatch ' + k)
    known, net = row['known_date'], row['net_fen']
    check(row['scheduled_exit'] <= row['exit_date'] <= known <= result['asof']
          and type(net) is int, 'X3 maturity or money')
    shares, cost, fee = row['shares'], row['notional_fen'], row['fee_fen']
    check(shares > 0 and shares % 100 == 0 and cost == round(row['entry_price']*100)*shares
          and fee == (cost*45 + 5000)//10000 and net == round(row['exit_price']*100)*shares - cost - fee,
          'X3 after-fee amount')
    if result['asof'] > asof:
        return None, None, None
    check(settled is not None and all(settled[k] == row[k] for k in
          ('state', 'capacity', 'net_fen', 'entry_price', 'exit_price', 'notional_fen'))
          and all(R.date8(settled[k]) == row[k] for k in ('t', 'scheduled_exit', 'known_date', 'exit_date')),
          'unverified full-pool exit')
    return result['asof'], int(net < 0), net


def _x3_rows(root, ui, data, state, out):
    cutoff = data['cutoff']
    audit = json.loads((root / 'audit.json').read_bytes())
    indexes = []
    for name in ('latest.json', 'training.json'):
        raw = (root / name).read_bytes()
        check(R.digest(raw) == audit['files'][name], 'X3 index digest')
        indexes.append(json.loads(raw))
    latest, training = indexes
    check(all(a['model'] == 'X3' and a['version'] == 1 for a in (audit, *indexes))
          and audit['actual_execution_claimed'] is training['actual_execution_claimed'] is False
          and len(latest['rows']) == audit['rows'] and len(training['rows']) == audit['candidates'],
          'X3 index schema')
    entries = [r for r in latest['rows'] if r['side'] == 'full' and r['d'] <= cutoff]
    public = {r['d']: r for r in entries}
    check(len(public) == len(entries) and set(public) ==
          {p.stem for p in (root / 'freeze/full').glob('*.json') if p.stem <= cutoff}, 'X3 freeze index')
    rows = {(r['d'], r['code']): r for r in ui['rows']}
    days = {r['d']: r for r in ui['days']}
    evidence = R.evidence(state, cutoff)
    candidates = {}
    for q in training['rows']:
        if q['side'] != 'full' or q['d'] > cutoff or q['rank'] not in (1, *TRIALS):
            continue
        key = q['d'], q['rank']
        check(q['d'] in public and key not in candidates, 'X3 duplicate or unregistered seat')
        candidates[key] = q
    for d, pub in sorted(public.items()):
        if d not in data['sources']:  # Never combine different full-pool model pins.
            continue
        frozen, receipt = _sealed(root / 'freeze/full' / (d + '.json'))
        day = days[d]
        stamp = _stamp(frozen['frozen_at'])
        check(frozen['model'] == 'X3' and frozen['version'] == frozen['seat'] == 1
              and all(frozen[k] == v for k, v in pub.items())
              and frozen['source']['day_sha256'] == _hash(day) and frozen['source']['model'] == ui['model']
              and day['forward'] is True and frozen['recorded'] == day['recorded'] == data['sources'][d]['recorded']
              and _stamp(day['recorded']) <= stamp and stamp.strftime('%Y%m%d') == d
              and (frozen['t'], frozen['u']) == (day['t'], day['scheduled_exit']), 'X3 D binding')
        for rank in (1, *TRIALS):
            q = candidates.get((d, rank))
            matches = [v for v in frozen['candidates'] if v['rank'] == rank]
            check(len(matches) == int(q is not None) and (rank != 1 or q is not None), 'X3 seat index')
            if q is None:
                continue
            src = matches[0]
            check(q['frozen_sha256'] == receipt and all(q[k] == v for k, v in src.items())
                  and all(q[k] == frozen[k] for k in ('t', 'u', 'frozen_at', 'origin'))
                  and q.get('trial_id') == src.get('trial_id'), 'X3 training binding')
            if rank != 1 and 'trial_id' not in src:
                check('trial_result' not in q, 'backdated X3 trial')
                continue
            row = rows[d, q['code']]
            check(all(row[k] == q[k] for k in ('rank', 'base_rank', 'promotion_rank', 'stage', 't'))
                  and row['scheduled_exit'] == q['u'] and row['recorded'] == day['recorded']
                  and row['forward'] is True, 'X3 final seat mismatch')
            x = [q[k] for k in PRESSURE]
            valid = q['verified'] is True and all(R.finite(v) and 0 <= v <= 1 for v in x)
            hit = valid and min(x) >= 2 / 3
            check(q['eligible'] is valid and q['crossed'] is hit and q['flag'] is (rank == 1 and hit),
                  'X3 pressure mismatch')
            if rank == 1:
                check(all(q[k] == frozen[k] for k in ('code', 'flag', 'stage', 'eligible'))
                      and 'trial_id' not in q, 'X3 production seat mismatch')
                result = q['result']
            else:
                check(q['trial_id'] == TRIALS[rank] and q['result'] is None, 'foreign X3 trial')
                result = q['trial_result']
                path = root / f'trial{rank}/full' / (d + '.json')
                if path.exists() or result['strict'] or result['state'] == 'NO_FILL':
                    item, _ = _sealed(path)
                    check(all(item[k] == q[k] for k in ('side', 'd', 'rank', 'trial_id', 'code', 'frozen_sha256'))
                          and item['result'] == result and item['model'] == 'X3' and item['version'] == 1,
                          'X3 trial result mismatch')
            proof = evidence.get((row.get('known_date'), d, q['code']))
            known, y, net = _loss(result, row, proof, cutoff)
            out[f'X3-{rank}'].append(dict(d=d, code=q['code'], t=q['t'], u=q['u'], receipt=receipt,
                x=list(map(float, x)) if valid else None, base=hit if valid else None,
                known=known, y=y, net_fen=net))


def datasets(pool: Path, x3: Path, asof: str) -> dict[str, list[dict]]:
    """Inclusive as-of date. Unsettled rows stay available for D-night predictions."""
    before = (datetime.strptime(R.date8(asof), '%Y%m%d') + timedelta(days=1)).strftime('%Y%m%d')
    files = {k: (pool / k).read_bytes() for k in R.channel.FILES}
    state, _ = R.channel.verify(files)
    market = R.observations(files, BOARD / 'risk-market.json')
    data = R.dataset(state, market, before, PIN)
    out = {task: [] for task in FEATURES}
    _risk_rows(data, state, out)
    ui = json.loads(R.channel.unpack(base64.b64decode(json.loads(files['latest.json'])['payload'])))
    _x3_rows(x3, ui, data, state, out)
    return out
