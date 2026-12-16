"""Display-only R3 bands. Never edit a ranking, a model or the forward book."""
from bisect import bisect_right
import re

if __package__:
    from .score import score
else:
    from score import score

# Frozen R3 training-score quantiles, never recalculated from the displayed names.
# P80 is taken verbatim from the model so the alert and the top two bins agree.
MODEL = 'd5ad51e5fbd4aee1c8aae781129cb520849ad83fbb27352fe3ffef1b59513b7d'
CUTS = (0.18981678283908038, 0.24949839421623532, 0.2902976066439401, 0.37053346684916055)
SCHEMA = 'dc20_r3_levels_v1'


def grade(model, evidence, stock, pool):
    """Validate the D-only forecast against the archived observation. None is ungraded."""
    x = dict(evidence, stage=stock['stage'], promotion_rank=stock['prom'], focus_pool_size=pool)
    result = score(model, x, 'R3')
    if result['status'] != 'ok' or result['alert'] is not stock['r3']:
        return None
    if result['threshold'] != CUTS[2]:
        return None
    return 1 + bisect_right(CUTS, result['score'])


def daily_levels(model, digest, day, doc, board_sha, seed, book):
    d = day['d']
    if (digest != MODEL or doc['signal_date'] != d or
            not re.fullmatch('[0-9a-f]{64}', doc.get('bundle_sha256', ''))):
        return None
    if day['kind'] == 'forward' and d > model['as_of']:
        frozen = book.get(d, {})
        if frozen.get('list') != board_sha:
            return None
        evidence = frozen['evidence']
    elif day['kind'] == 'replay' and d <= model['as_of']:
        history = seed.get(d, {})
        if history.get('sha') != board_sha:
            return None
        evidence = history['rows']
    else:
        return None
    rows = {}
    for r in day['rows']:
        code = r['code']
        key = grade(model, evidence.get(code, {}), r, day['pool'])
        if key is not None:
            rows[code] = [key, r['prom'], r['r1'], r['r2']]
    return dict(bundle=doc['bundle_sha256'], kind=day['kind'], rows=rows)

