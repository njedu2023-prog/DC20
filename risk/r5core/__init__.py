"""猎锋防守 R5 核心版 · frozen annual inference on the entire D board."""
from functools import lru_cache
import hashlib
import io
import json
import math
from pathlib import Path
import re

import numpy as np
import pandas as pd

from .formulas import PRICE, broad, yesterday, market, make, tape, lagged, cross
from .predict import CUTS, MODEL_SHA, infer

ANCHOR = 20261216
SEED_SHA = 'a3bce6aa2783142be0d3cf8f23b04c98e57e75cf704db0a074f9fbbba2c7b98f'
MAIN = re.compile(r'(?:60[0135]\d{3}\.SH|00[0123]\d{3}\.SZ)')
CAP = ['d', 'code', 'stage', 'first_time', 'last_time', 'amount', 'fd_amount',
       'turnover_ratio', 'open_times', 'd_close']


def _require(ok, why):
    if not ok:
        raise ValueError('R5 ' + why)


@lru_cache(maxsize=1)
def _seed():
    raw = (Path(__file__).parent / 'seed.json').read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == SEED_SHA, 'seed digest')
    seed = json.loads(raw)
    _require(seed['through'] == ANCHOR, 'seed boundary')
    seed['caps'] = pd.read_csv(io.StringIO(seed['caps']), float_precision='round_trip')
    return seed


def _raw(root, d, key):
    folder = Path(root) / 'data/market/raw' / str(d)[:4] / str(d)
    data = (folder / (key + '.csv')).read_bytes()
    if d > ANCHOR:
        meta = json.loads((folder / '_sync_meta.json').read_bytes())
        entries = [r for r in meta['files'] if r['name'] == key]
        _require(meta['trade_date'] == str(d) and len(entries) == 1 and
                 entries[0]['success'] is True and entries[0]['source_trade_date'] == str(d) and
                 entries[0]['sha256'] == hashlib.sha256(data).hexdigest(), f'{d} {key} receipt')
    return data


def _daily(root, d):
    frame = pd.read_csv(io.BytesIO(_raw(root, d, 'daily')), float_precision='round_trip',
                        usecols=['ts_code', 'trade_date', *PRICE])
    _require(frame.trade_date.eq(d).all() and frame.ts_code.notna().all() and
             frame.ts_code.is_unique, f'{d} daily keys')
    q = frame.loc[frame.ts_code.str.fullmatch(MAIN)].set_index('ts_code')[PRICE]
    q = q.loc[(q > 0).all(axis=1)].astype(float)
    _require(len(q) > 2500 and np.isfinite(q.to_numpy()).all(), f'{d} daily scope')
    if d <= ANCHOR:
        # Some historical CSV byte streams had different row order. Bind the exact
        # date, sorted ticker vector and all six raw price/volume fields to the audited version.
        fixed = q.sort_index()
        h = hashlib.sha256(''.join(fixed.index).encode())
        h.update(fixed.to_numpy(dtype='<f8').tobytes())
        _require(h.hexdigest() == _seed()['daily'][str(d)], f'{d} historical daily')
    return q


def _caps(root, d):
    if d <= ANCHOR:
        old = _seed()['caps']
        table = old.loc[old.d == d].copy()
    else:
        raw = pd.read_csv(io.BytesIO(_raw(root, d, 'limit_list_d')), float_precision='round_trip')
        _require(raw.trade_date.eq(d).all() and raw.ts_code.notna().all(), f'{d} limit dates')
        table = raw[raw.limit_type.eq('U') & raw.ts_code.str.fullmatch(MAIN)].rename(columns={
            'ts_code': 'code', 'trade_date': 'd', 'limit_times': 'stage', 'close': 'd_close'})[CAP]
    _require(len(table) and table.code.is_unique, f'{d} limit keys')
    return table.sort_values('code')


def _market_inputs(root, dates, codes):
    """63 daily cross sections incl. D. Seven limit sessions cover the D-5 transition."""
    prior = {}
    wide, cap, prices = [], [], []
    for i, d in enumerate(dates):
        quote = _daily(root, int(d))
        subset = quote[quote.index.isin(codes)].rename_axis('code').reset_index()
        prices.append(subset.assign(d=d))
        if i < len(dates) - 7:
            continue
        ups = _caps(root, int(d))
        cap.append(ups)
        now = ups.set_index('code').stage.to_dict()
        lookup = {k: t for k, t in zip(quote.index, quote.to_numpy()) if k in prior}
        batch = (quote.to_numpy(), None, lookup)
        env = dict(d=d, **broad(batch))
        for label, members in [('first', {k for k, v in prior.items() if v == 1}),
                               ('chain', {k for k, v in prior.items() if v in (2, 3)}),
                               ('tall', {k for k, v in prior.items() if v >= 4})]:
            values = yesterday(batch, members, now)
            for name in ['gap', 'intra', 'close', 'drop', 'crash', 'weak', 'giveback', 'failed_intra']:
                env[f'{label}_{name}'] = values.get(name, np.nan)
        wide.append(env)
        prior = now
    return pd.concat(cap, ignore_index=True), pd.DataFrame(wide), pd.concat(prices, ignore_index=True)


def _roster(day, cap):
    d = int(day['d'])
    rows = sorted(day['rows'], key=lambda r: r['prom'])
    codes = {r['code'] for r in rows}
    pool = day['pool']
    _require(0 < len(rows) == len(codes) <= min(10, pool) and
             [r['prom'] for r in rows] == list(range(1, len(rows)+1)), 'roster keys')
    board = cap.loc[cap.d == d].set_index('code')
    _require(codes <= set(board.index), 'roster missing in verified D limit list')
    records = []
    for row in rows:
        code = row['code']
        r = board.loc[code]
        _require(r.stage == row['stage'] and r.stage in (2, 3), 'stage mismatch')
        for t in [r.first_time, r.last_time]:
            _require(92500 <= t <= 150000 and t == int(t) and t % 100 < 60 and
                     t // 100 % 100 < 60, 'invalid clock')
        _require(r.amount > 0 and r.fd_amount >= 0 and r.turnover_ratio >= 0 and
                 r.open_times >= 0 and r.open_times == int(r.open_times) and
                 r.first_time <= r.last_time, 'input gaps')
        records.append(dict(d=d, code=code, stage=int(r.stage), promotion_rank=row['prom'],
                            focus_pool_size=pool, ready=True, amount=r.amount,
                            seal=r.fd_amount / r.amount, first_time=r.first_time,
                            last_time=r.last_time, open_times=r.open_times, turnover_ratio=r.turnover_ratio))
    return pd.DataFrame(records)


def _prior(a, days, dates):
    """Only already-verified simulated exits released before D enter the rolling sums."""
    d = int(dates[-1])
    first = int(dates[-61])
    history = {(signal, code): (stage, known, net)
               for signal, code, stage, known, net in _seed()['lag'] if first <= known < d}
    seen = set()
    for previous in days:
        signal = int(previous['d'])
        if signal >= d:
            continue
        _require(signal not in seen, 'duplicate lag day')
        seen.add(signal)
        for r in previous['rows']:
            if not r.get('exit') or int(r['exit']) >= d or r.get('fill') is not True:
                continue
            key = (signal, r['code'])
            if key in history or r.get('net') is None:
                continue
            known = r.get('known')
            # Unmodified historical exits through the seed bound are already represented.
            if known is None and int(r['exit']) <= ANCHOR:
                continue
            _require(known is not None, 'missing label availability')
            known = int(known)
            if known <= ANCHOR or known < first or known >= d:
                continue
            _require(signal < int(previous['t']) < int(previous['u']) <= int(r['exit']) <= known and
                     known in dates and r['stage'] in (2, 3) and math.isfinite(r['net']) and
                     key not in history, 'exit clock or identity')
            history[key] = (r['stage'], known, r['net'])
    _require({int(k) for k in dates[:-1] if k > ANCHOR} <= seen, 'prior roster gap')
    rows = [dict(d=sd, stage=stage, graded=True, label_available_date=known, net=net)
            for (sd, _), (stage, known, net) in history.items()]
    _require(rows, 'empty lag source')
    signals = a[['d', 'stage']].assign(graded=False, label_available_date=np.nan, net=np.nan)
    batch = pd.concat([signals, pd.DataFrame(rows)], ignore_index=True)
    return lagged(batch, pd.Index(dates[-61:])).iloc[:len(a)].reset_index(drop=True)


def _matrix(root, day, days, cal):
    d = int(day['d'])
    i = cal.index(str(d))
    dates = np.asarray(cal[max(0, i-62):i+1], dtype=int)
    _require(len(dates) == 63 and np.all(np.diff(dates) > 0) and dates[-1] == d, 'calendar history')
    cap, wide, prices = _market_inputs(root, dates, {r['code'] for r in day['rows']})
    a = _roster(day, cap)
    q = a[['d', 'code', 'stage']]
    path, ok = make(q, dates, cap, prices)
    _require(ok.board_d.all(), 'price and D limit mismatch')
    env = market(cap, wide, dates[-7:], q)
    # The research feature store used pandas CSV conversion between the
    # intermediate feature extraction and the frozen numerical transforms.
    def parsed(df):
        return pd.read_csv(io.StringIO(df.to_csv(index=False)))
    x = pd.concat([tape(parsed(a)), parsed(env).filter(regex='^m_'),
                   parsed(path).filter(regex='^p_'), _prior(a, days, dates)], axis=1)
    x = pd.concat([x, cross(x, a)], axis=1)
    return a.code.tolist(), x


def forecast(root, day, days, cal):
    """Score the exact board, preserving membership. Caller treats exceptions as ungraded."""
    _require(int(day['d']) > ANCHOR, 'use the fingerprint-bound replay for historical dates')
    if not day['rows']:
        return {}
    codes, frame = _matrix(root, day, days, cal)
    value, grade = infer(frame)
    return {code: [int(g), float(v)] for code, g, v in zip(codes, grade, value, strict=True)}

