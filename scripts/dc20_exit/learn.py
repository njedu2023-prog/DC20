"""Edition-specific challenger. No order, live-price or promotion code.

A multi-output Ridge estimates the incremental net return of each executable
limit path against the original opening-break/hold policy. Only ledger evidence
is used. Prediction never consumes settlement fields or observed T+1 bars.
"""
import base64
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
import re

import numpy as np

from .inference import CATEGORY, _prices

VERSION = 'dc20-exit-shadow-ridge-v1'
RECIPE = dict(min_rows=120, min_days=20, fold_days=10, penalty=1., actions=153,
              min_hit_days=5, error_blocks=5, se_discount=.5, clip_bp=2000,
              fee_bp=45, budget_fen=10_000_000)
SOURCES = ('replay', 'forward')
# Inputs plus explicit rank/stage indicators. Unranked rows retain rank zero.
P = 104
K = RECIPE['actions']


def _require(ok, why):
    if not ok:
        raise ValueError('EXIT_LEARN_' + why)


def _digest(obj):
    raw = json.dumps(obj, allow_nan=False, sort_keys=True, ensure_ascii=False,
                     separators=(',', ':')).encode()
    return hashlib.sha256(raw).hexdigest()


def _day(day):
    _require(isinstance(day, str) and bool(re.fullmatch('[0-9]{8}', day)), 'DATE')
    datetime.strptime(day, '%Y%m%d')
    return day


def _identity(side, r):
    _require(side in ('formal', 'full') and r['side'] == side, 'EDITION')
    _require(_day(r['d']) < _day(r['t']) < _day(r['u']), 'CLOCK')
    _require(bool(re.fullmatch(r'[0-9]{6}\.(SH|SZ)', r['code'])), 'CODE')
    _require(type(r['rank']) is int and r['rank'] >= 0 and r['stage'] in (2,3), 'RANK')


def _features(r):
    _require(r['category'] in CATEGORY, 'CATEGORY')
    x = r['x']
    _require(len(x) == 100 and all(v is None or type(v) in (int, float) and math.isfinite(v)
                                    for v in x) and None not in x[47:], 'FEATURES')
    _require(all(type(r[k]) is int and r[k] > 0 for k in ('entry_fen','close_fen','shares'))
             and r['shares'] % 100 == 0, 'POSITION')
    # Only T-close quantities. Keep labels out, even if extra fields are supplied.
    return [*x, int(r['rank']==1), int(r['rank']==2), int(r['rank']==0), int(r['stage']==3)]


def _usable(side, samples):
    seen, valid, excluded, sessions = set(), [], Counter(), {}
    for r in samples:
        _identity(side, r)
        _require(r.get('source') in SOURCES, 'SOURCE')
        key = (r['d'],r['code'])
        _require(key not in seen, 'DUPLICATE')
        seen.add(key)
        dates = (r['t'],r['u'],r['source'])
        _require(sessions.setdefault(r['d'],dates) == dates, 'DAY_BINDING')
        if r.get('capacity') != 'VERIFIED':
            excluded['unverified_capacity'] += 1
            continue
        if r.get('state','SETTLED') != 'SETTLED' or any(r.get(k) is None for k in
                ('known','thresholds','base_fen','combo_fen','fixed_fen')):
            excluded['incomplete'] += 1
            continue
        _require(r['u'] <= _day(r['known']), 'FUTURE_LABEL')
        _features(r)
        _require(all(type(r[k]) is int for k in ('base_fen','combo_fen','fixed_fen')), 'CASH')
        _require(len(r['thresholds']) == 3 and all(type(p) is int and 0 <= p <=
                 (110*r['close_fen']+50)//100 for p in r['thresholds']), 'THRESHOLDS')
        valid.append(r)
    return sorted(valid, key=lambda r: (r['d'],r['code'])), dict(excluded)


def _net(r, prices):
    """The first eligible window sells all shares. Otherwise keep the original."""
    for price, cap in zip(prices, r['thresholds'], strict=True):
        if price <= cap:
            qty, buy = r['shares'], r['entry_fen']
            return (price-buy)*qty - (buy*qty*RECIPE['fee_bp'] + 5000)//10000, True
    return r['base_fen'], False


def _targets(r):
    if r['category'] == '偏强':
        return [(0., False)] * K
    notional = r['shares'] * r['entry_fen']
    out = []
    for k in range(K):
        net, hit = _net(r, _prices(r['close_fen'], k))
        out.append(((net-r['base_fen'])*10000/notional, hit))
    return out


def _payload(matrix):
    # Plain little-endian floats, no pickle or executable deserialization.
    _require(np.isfinite(matrix).all(), 'NUMERICS')
    return base64.b64encode(matrix.astype('<f4').tobytes()).decode('ascii')


def _array(blob, shape):
    a = np.frombuffer(base64.b64decode(blob, validate=True), dtype='<f4').reshape(shape)
    _require(np.isfinite(a).all(), 'NONFINITE_WEIGHT')
    return a.astype(float)


def validate(model, side):
    _require(side in ('formal','full') and model['side']==side, 'EDITION')
    _require(model['version']==VERSION and model['recipe']==RECIPE
             and model['shadow_only'] is True, 'VERSION')
    _require(model['sha256']==_digest({k:v for k,v in model.items() if k!='sha256'}), 'CHECKSUM')
    _day(model['known'])
    norm = _array(model['norm'],(2,P))
    _require((norm[1]>0).all(), 'SCALE')
    weights = _array(model['weights'],(P+2,K))
    supported = np.array(model['hit_days'])
    _require(supported.shape==(K,) and supported.dtype.kind in 'iu'
             and (supported>=0).all() and (supported<=model['days']).all(), 'SUPPORT')
    return norm, weights, supported


def _design(x, norm):
    mu, sd = norm
    return np.clip((np.where(np.isfinite(x), x, mu) - mu) / sd, -3., 3.)


def _signal_digest(row):
    return _digest({k:row.get(k) for k in ('side','d','t','u','code','stage','rank',
                      'x','category','capacity','entry_fen','close_fen','shares')})


def _fit(side, rows, x, targets):
    # All stocks together have unit weight per day. Cluster the score discount
    # over consecutive five-day blocks, so a crowded day cannot dominate.
    dates, ids, counts = np.unique([r['d'] for r in rows], return_inverse=True, return_counts=True)
    w = 1. / counts[ids]
    ok = np.isfinite(x)
    mass = np.maximum(w @ ok, 1.e-12)
    mu = w @ np.where(ok,x,0.) / mass
    sd = np.sqrt(w @ np.where(ok,(x-mu)**2,0.) / mass)
    norm = np.stack([mu, np.where(sd<1.e-8,1.,sd)])
    z = _design(x,norm)
    g = np.clip(targets[:,:,0], -RECIPE['clip_bp'],RECIPE['clip_bp'])
    zbar, gbar = w @ z / len(dates), w @ g / len(dates)
    centered = z - zbar
    weighted = centered.T * w
    ridge = weighted @ centered + np.eye(P)*RECIPE['penalty']*len(dates)
    coef = np.linalg.solve(ridge, weighted @ (g - gbar))
    offset = gbar - zbar @ coef
    starts = np.r_[0,counts.cumsum()[:-1]]
    day_hits = np.maximum.reduceat(targets[:,:,1],starts,axis=0).sum(axis=0).astype(int)
    daily = np.add.reduceat(w[:,None] * (g - gbar), starts, axis=0)
    blocks = np.add.reduceat(daily, np.arange(0,len(dates),RECIPE['error_blocks']), axis=0)
    b = len(blocks)
    se = np.sqrt((blocks**2).sum(axis=0)*b/(b-1)) / len(dates)
    model = dict(version=VERSION, recipe=dict(RECIPE), side=side, shadow_only=True,
                 n=len(rows), days=len(dates), known=max(r['known'] for r in rows),
                 first_d=rows[0]['d'], last_d=rows[-1]['d'], sample_sha256=_digest(rows),
                 norm=_payload(norm), weights=_payload(np.vstack((coef,offset,se))),
                 hit_days=day_hits.tolist())
    model['sha256'] = _digest(model)
    return model


def _decision(model, params, row):
    _identity(model['side'], row)
    _require(model['known'] < row['t'], 'LABEL_NOT_KNOWN')
    out = dict(active=False, action=None, prices_fen=[], edge_bp=None, score_bp=None,
               model_sha256=model['sha256'], known=model['known'], version=model['version'],
               signal_sha256=_signal_digest(row))
    if row.get('capacity')!='VERIFIED' or row.get('state') in ('NO_FILL','MISSING','UNKNOWN'):
        return dict(out, reason='UNVERIFIED')
    if row['category']=='偏强':
        return dict(out, reason='PROTECTED')
    norm, weights, hits = params
    z = _design(np.array(_features(row),dtype=float), norm)
    gain = z @ weights[:P] + weights[P]
    score = gain - RECIPE['se_discount']*weights[P+1]
    allowed = hits >= RECIPE['min_hit_days']
    if not allowed.any():
        return dict(out, reason='LOW_SUPPORT')
    k = int(np.argmax(np.where(allowed,score,-np.inf)))
    out.update(edge_bp=round(float(gain[k]),6), score_bp=round(float(score[k]),6))
    if out['score_bp'] <= 0:
        return dict(out, reason='KEEP_BASE')
    return dict(out, active=True, action=k, prices_fen=_prices(row['close_fen'],k), reason='SHADOW')


def predict(model, row):
    """Use only with a verified T observation and results known before that T."""
    return _decision(model, validate(model, row['side']), row)


def _summary(rows):
    daily = Counter()
    for r in rows:
        daily[r['d']] += r['candidate_fen'] - r['combo_fen']
    sums = {k:sum(r[k] for r in rows) for k in ('candidate_fen','combo_fen','base_fen','fixed_fen')}
    for key in ('base','combo','fixed'):
        sums['vs_'+key+'_fen'] = sums['candidate_fen']-sums[key+'_fen']
    ci = None
    if len(daily)>=20:
        values = np.array([daily[d] for d in sorted(daily)])
        n = len(values)
        rng = np.random.default_rng(20261220)
        starts = rng.integers(n,size=(2000,(n+4)//5,1))
        ix = (starts+np.arange(5)).reshape(2000,-1)[:,:n] % n
        ci = np.quantile(values[ix].mean(1),[.025,.975]).round(2).tolist()
    return dict(**sums, n=len(rows), days=len(daily), active=sum(r['active'] for r in rows),
                hits=sum(r['hit'] for r in rows), ci95_vs_combo_fen=ci,
                status='INSUFFICIENT' if ci is None else 'RESEARCH_ONLY')


def report_groups(side, *, legacy=False):
    """Reporting only. Do not add a seat indicator to the frozen model inputs."""
    groups = (('all',0),('seat1',1),('seat2',2))
    return groups + (('seat13',13),) if side == 'full' and not legacy else groups


def _groups(rows, groups):
    return {name:_summary([r for r in rows if not k or r['rank']==k])
            for name,k in groups}


def _result(row, plan):
    net, hit = _net(row,plan['prices_fen']) if plan['active'] else (row['base_fen'],False)
    return dict(d=row['d'],rank=row['rank'],source=row['source'],active=plan['active'],
                hit=hit,candidate_fen=net,base_fen=row['base_fen'],combo_fen=row['combo_fen'],
                fixed_fen=row['fixed_fen'])


def _forward(rows, groups):
    # Walk-forward research on a later re-fit cannot replace the price actually
    # frozen at T. Only the latter can be counted here. Never impute missing plans.
    outcomes, versions = [], Counter()
    for r in rows:
        p = r.get('shadow')
        if r['source'] != 'forward' or p is None:
            continue
        _require(_day(p['known']) < r['t'] and p['signal_sha256']==_signal_digest(r)
                 and re.fullmatch('[a-f0-9]{64}',p['model_sha256']), 'SHADOW_BINDING')
        k = p['action']
        if p['active'] is True:
            _require(type(k) is int and 0 <= k < K and r['category']!='偏强' and
                     p['prices_fen']==_prices(r['close_fen'],k), 'SHADOW_PRICE')
        else:
            _require(p['active'] is False and k is None and p['prices_fen']==[], 'SHADOW_OFF')
        outcomes.append(_result(r,p))
        versions[p['model_sha256']] += 1
    return dict(**_groups(outcomes, groups), model_counts=dict(versions))


def train(side, samples, *, legacy_report=False):
    """Return a shadow-only snapshot and walk-forward receipt, never mutate inputs."""
    _require(side in ('formal','full'), 'EDITION')
    rows, excluded = _usable(side, samples)
    dates = sorted({r['d'] for r in rows})
    report = dict(side=side, version=VERSION, recipe=dict(RECIPE), rows=len(rows), days=len(dates),
                  excluded=excluded, known=max((r['known'] for r in rows), default=None),
                  sample_sha256=_digest(rows), model_sha256=None, status='INSUFFICIENT',
                  folds=[], shadow_only=True, numpy=np.__version__)
    model, scored = None, []
    if len(rows)>=RECIPE['min_rows'] and len(dates)>=RECIPE['min_days']:
        x = np.array([_features(r) for r in rows],dtype=float)
        targets = np.array([_targets(r) for r in rows],dtype=float)
        for start in range(RECIPE['min_days'],len(dates),RECIPE['fold_days']):
            block = dates[start:start+RECIPE['fold_days']]
            test = [r for r in rows if r['d'] in block]
            first_t = min(r['t'] for r in test)
            # A previously selected stock may still be held when this fold starts.
            ix = [i for i,r in enumerate(rows) if r['d']<block[0] and r['known']<first_t]
            past = [rows[i] for i in ix]
            if len(ix)<RECIPE['min_rows'] or len({r['d'] for r in past})<RECIPE['min_days']:
                continue
            challenger = _fit(side,past,x[ix],targets[ix])
            params = validate(challenger,side)
            predictions = []
            for row in test:
                plan = _decision(challenger,params,row)
                predictions.append([row['d'],row['code'],plan['action'],plan['edge_bp']])
                scored.append(_result(row,plan))
            report['folds'].append(dict(start_d=block[0],end_d=block[-1],first_t=first_t,
                known=challenger['known'],train_n=len(ix),test_n=len(test),
                model_sha256=challenger['sha256'],prediction_sha256=_digest(predictions)))
        model = _fit(side, rows,x,targets)
        validate(model,side)
        report.update(status='SHADOW_ONLY',model_sha256=model['sha256'])
    groups = report_groups(side, legacy=legacy_report)
    report['walk_forward'] = _groups(scored, groups)
    report['frozen_forward'] = _forward(rows, groups)
    # The full replay baseline uses all eligible historical positions. A rolling
    # comparison, by construction, has a smaller out-of-fold denominator.
    report['replay'] = {}
    for key, rank in groups:
        cohort=[r for r in rows if r['source']=='replay' and (not rank or r['rank']==rank)]
        delta=lambda name: sum(r['combo_fen']-r[name+'_fen'] for r in cohort)
        report['replay'][key]=dict(n=len(cohort),days=len({r['d'] for r in cohort}),
            vs_base_fen=delta('base'),vs_fixed_fen=delta('fixed'),vs_combo_fen=0)
    report['by_source'] = {}
    for source in SOURCES:
        cohort = [r for r in rows if r['source']==source]
        report['by_source'][source] = dict(rows=len(cohort),days=len({r['d'] for r in cohort}),
            walk_forward=_groups([r for r in scored if r['source']==source], groups))
    report['receipt_sha256'] = _digest(report)
    return model, report
