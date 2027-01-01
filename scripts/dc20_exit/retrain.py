"""Offline, per-edition shadow rebuild from validated strategy facts only."""
import gzip
import json
import math
import re
from datetime import datetime
from pathlib import Path

import numpy as np

from . import learn, ledger, store
from .core import CN, SIDES, START, digest, encode, require


def _history(folder, side):
    meta = store.read(folder / 'history.json')
    blob = (folder / 'history.json.gz').read_bytes()
    require(meta['side'] == side and meta['schema'] == store.FEATURES and
            meta['sha256'] == digest(blob), 'HISTORY_RECEIPT')
    rows = json.loads(gzip.decompress(blob))
    require(isinstance(rows, list) and type(meta['rows']) is int and len(rows) == meta['rows'],
            'HISTORY_SIZE')
    dates = sorted({r['d'] for r in rows})
    if dates:
        for k, value in [('start', dates[0]), ('end', dates[-1]), ('days', len(dates))]:
            require(meta.get(k, value) == value, 'HISTORY_DATES')
    ranks = set()
    for r in rows:
        require(r['side'] == side and r['source'] == 'replay' and r['d'] < START
                and r['capacity'] == 'VERIFIED' and r.get('state', 'SETTLED') == 'SETTLED'
                and r.get('shadow') is None, 'REPLAY_ORIGIN')
        if r['rank']:
            key = (r['d'], r['rank'])
            require(key not in ranks, 'REPLAY_RANK')
            ranks.add(key)
        qty, buy, close = r['shares'], r['entry_fen'], r['close_fen']
        require(buy > 0 and qty > 0 and qty == 10_000_000 * 10_000 // (buy * 100 * 10_045) * 100,
                'REPLAY_SIZE')
        fee = (buy * qty * 45 + 5000) // 10000
        for k in ledger.PATHS:
            gross = r[k + '_fen'] + fee + buy * qty
            require(gross > 0 and gross % qty == 0, 'REPLAY_AMOUNT')
        down, up = (90 * close + 50) // 100, (110 * close + 50) // 100
        require(len(r['thresholds']) == 3 and all(v == 0 or down <= v < up
                for v in r['thresholds']), 'REPLAY_BOUNDS')
        require({'active','prices_fen','stress'}<=r.keys(),'REPLAY_POLICY')
        ledger.validate_stress(r['stress'],r['thresholds'],down)
        a, b, c = r['prices_fen']
        require(type(r['active']) is bool and (not r['active'] or r['category'] != '偏强')
                and all(type(p) is int for p in (a, b, c)) and down <= c < b < a < up,
                'REPLAY_PRICE')
        combo = learn._net(r, r['prices_fen'])[0] if r['active'] else r['base_fen']
        require(combo == r['combo_fen'], 'REPLAY_COMBO')
    return rows, digest(encode(meta))


def _model(folder, side, sha):
    require(re.fullmatch('[a-f0-9]{64}', sha), 'MODEL_KEY')
    model = store.read(folder / 'models' / (sha + '.json'))
    require(model['sha256'] == sha, 'MODEL_BINDING')
    return model, learn.validate(model, side)


def _verify_prediction(plan, expected):
    # Different BLAS backends may change the last decimal of a diagnostic.
    for k in ('edge_bp', 'score_bp'):
        if expected[k] is not None:
            require(math.isclose(plan[k], expected[k], abs_tol=2e-6), 'SHADOW_SCORE')
            expected[k] = plan[k]
    require(plan == expected, 'SHADOW_DECISION')


def _forward(folder, side):
    book = store.read_book(folder, side)
    models = {}
    for d, day in sorted(book['days'].items()):
        data = store.read(folder / 'features' / (d + '.json'))
        store.check_evidence(book, d, data)
        for code, entry in book['ledger'][d].items():
            frozen = data['rows'][code]
            plan = frozen['shadow']
            if entry['plan_state'] not in ('ACTIVE', 'BASE', 'HOLD'):
                require(plan is None, 'INELIGIBLE_SHADOW')
                continue
            row = store.example(day, code, frozen['stage'], frozen['x'])
            learn._features(row)
            if plan is not None:
                sha = plan['model_sha256']
                if sha not in models:
                    models[sha] = _model(folder, side, sha)
                _verify_prediction(plan, learn._decision(*models[sha], row))
            if entry['state'] != 'SETTLED':
                continue
            sessions = entry['sessions']
            stamp = datetime.fromisoformat(sessions[max(sessions)]['checked_at']).astimezone(CN)
            require(stamp.strftime('%Y%m%d') == entry['known_date'], 'FORWARD_CLOCK')
            row.update(known=entry['known_date'], thresholds=entry['thresholds'], shadow=plan,
                       active=day['rows'][code]['active'],prices_fen=day['rows'][code]['prices_fen'],
                       stress=sessions[day['u']]['stress'])
            row.update({k + '_fen': entry[k]['net_fen'] for k in ledger.PATHS})
            yield stamp.isoformat(), d + '/' + code, row


def _cohort(folder, side, old=None):
    rows, archive = _history(folder, side)
    settled = list(_forward(folder, side))
    # A later nightly settlement, even on the same date, must not invalidate
    # a weekly receipt. Reconstruct the exact population at its last timestamp.
    if old is not None:
        cutoff = old['inputs']['through']
        boundary = set(old['inputs']['boundary'])
        settled = [(s, key, r) for s, key, r in settled
                   if s < cutoff or (s == cutoff and key in boundary)]
    latest = max((s for s, _, _ in settled), default='')
    last = sorted(key for s, key, _ in settled if s == latest)
    inputs = dict(history_receipt_sha256=archive, through=latest, boundary=last)
    rows.extend(r for _, _, r in settled)
    return rows, inputs


def stress_results(rows, *, groups=None):
    """Replay participation and delay on the frozen production orders only."""
    if groups is None:
        groups = learn.report_groups(rows[0]['side'] if rows else None)
    out={}
    for key,rank in groups:
        positions=[r for r in rows if 'stress' in r and (not rank or r['rank']==rank)]
        group={}
        for rule in ('normal', *ledger.STRESS):
            delta=hits=0
            for r in positions:
                if not r['active']:
                    continue
                thresholds=r['thresholds'] if rule=='normal' else r['stress'][rule]
                amount,hit=learn._net(dict(r,thresholds=thresholds),r['prices_fen'])
                delta+=amount-r['base_fen']
                hits+=int(hit)
            group[rule]=dict(n=len(positions),hits=hits,vs_base_fen=delta)
        out[key]=group
    return out


def _comparable(report):
    # Content hashes of floating-point outputs can differ across architectures.
    # Compare every realized amount, sample hash, fold date and count exactly.
    r = dict(report)
    for key in ('receipt_sha256', 'model_sha256', 'numpy'):
        r.pop(key)
    r['folds'] = [dict(fold) for fold in report['folds']]
    for fold in r['folds']:
        for key in ('model_sha256', 'prediction_sha256'):
            require(re.fullmatch('[0-9a-f]{64}', fold.pop(key)), 'FOLD_DIGEST')
    return r


def _verify(folder, side, old, model, report):
    require(_comparable(old) == _comparable(report), 'TRAIN_REPLAY_MISMATCH')
    if model is None:
        require(old['model_sha256'] is None, 'UNEXPECTED_MODEL')
        return
    saved, params = _model(folder, side, old['model_sha256'])
    omit = ('sha256', 'norm', 'weights')
    require({k:v for k,v in saved.items() if k not in omit} ==
            {k:v for k,v in model.items() if k not in omit}, 'MODEL_REPLAY_MISMATCH')
    for a, b in zip(params, learn.validate(model, side), strict=True):
        require(np.allclose(a, b, rtol=1e-6, atol=1e-7), 'MODEL_WEIGHTS_MISMATCH')


def run(side, folder, check=False):
    """Return changed files for publication. Check mode never writes any file."""
    require(side in SIDES, 'EDITION')
    folder = Path(folder)
    path = folder / 'training.json'
    old = store.read(path) if path.exists() or check else None
    if old is not None:
        require(old['side'] == side and old['shadow_only'] is True and
                old['receipt_sha256'] == learn._digest({k:v for k,v in old.items()
                    if k != 'receipt_sha256'}), 'TRAIN_RECEIPT')
    samples, inputs = _cohort(folder, side, old if check else None)
    # Regenerate the original layout for pre-seat13 receipts only. _verify still
    # compares every reported group, including empty cohorts and stress results.
    legacy = check and side == 'full' and set(old['replay']) == {'all', 'seat1', 'seat2'}
    model, report = learn.train(side, samples, legacy_report=legacy)
    require(report['rows'] == len(samples), 'INVALID_TRAIN_SAMPLE')
    report.pop('receipt_sha256')
    report['inputs'] = inputs
    groups = learn.report_groups(side, legacy=legacy)
    report['stress']={key:stress_results([r for r in samples if r['source']==key], groups=groups)
                      for key in learn.SOURCES}
    report['receipt_sha256'] = learn._digest(report)
    if check:
        _verify(folder, side, old, model, report)
        return []

    changed = []
    if model is not None:
        artifact = folder / 'models' / (model['sha256'] + '.json')
        if artifact.exists():
            require(store.read(artifact) == model, 'IMMUTABLE_MODEL')
        else:
            artifact.parent.mkdir(parents=True, exist_ok=True)
            with artifact.open('xb') as f:
                f.write(encode(model))
            changed.append(artifact)
    if old != report:
        store.write(path, report)
        changed.append(path)
    return changed
