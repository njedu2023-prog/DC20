"""DC20 independent risk v1. Inference requires the Python standard library only."""
import math

BASE = ('stage','promotion_rank','log_pool','first_min','span_min','log_breaks','log_seal')
FEATURES = {
    'R1': BASE + ('log_turnover','log_amount'),
    'R2': BASE,
    'R3': BASE + ('log_turnover','log_amount'),
    'R4': ('stage','t_open_gap','t_intra','t_limit_down'),
}


def _minutes(v):
    if not v.is_integer():
        raise ValueError
    hh, mm, ss = int(v)//10000, int(v)//100 % 100, int(v)%100
    if not (92500 <= v <= 150000 and mm < 60 and ss < 60):
        raise ValueError
    return hh*60 + mm + ss/60 - 565


def inputs(row, target):
    """Return transformed values in training order and explicit input gaps."""
    missing = []

    def number(k, positive=False, integer=False):
        try:
            v = float(row[k])
            if (not math.isfinite(v) or v < 0 or (positive and not v)
                    or (integer and not v.is_integer()) or isinstance(row[k], bool)):
                raise ValueError
            return v
        except (TypeError, KeyError, ValueError, OverflowError):
            missing.append(k)
            return 1.

    stage = number('stage')
    if stage not in (2, 3) and 'stage' not in missing:
        missing.append('stage')
    if target == 'R4':
        op, close, pre, down = [number(k, positive=True) for k in
                                ('t_open','t_close','t_preclose','t_down_limit')]
        if not missing and (down >= pre or min(op,close) < down):
            missing.append('t_down_limit')
        return [stage,op/pre-1,close/op-1,float(close == down)], missing

    rank = number('promotion_rank', True, True)
    pool = number('focus_pool_size', True, True)
    if not missing and rank > min(10,pool):
        missing.append('promotion_rank')
    times = []
    for k in ('first_time','last_time'):
        try:
            times.append(_minutes(number(k)))
        except ValueError:
            if k not in missing:
                missing.append(k)
            times.append(0.)
    first, last = times
    if not missing and first > last:
        missing.append('last_time')
    vals = [stage,rank,math.log1p(pool),first,last-first,
            math.log1p(number('open_times', integer=True)),math.log1p(number('seal'))]
    if target in ('R1','R3'):
        vals.extend((math.log1p(number('turnover_ratio')),math.log(number('amount', True))))
    return vals, missing


def score(model, row, target):
    spec = model['models'][target]
    if tuple(spec['features']) != FEATURES[target] or len(spec['weights']) != len(FEATURES[target]):
        raise ValueError('incompatible risk model')
    vals, absent = inputs(row, target)
    if absent:
        return {'status':'missing', 'missing':absent}
    z = spec['intercept'] + math.fsum(a*b for a,b in zip(spec['weights'], vals))
    if not math.isfinite(z):
        raise ValueError('invalid model or inputs')
    result = 1/(1 + math.exp(-max(-700., z)))
    threshold = spec['threshold']
    return {'status':'ok', 'score':result, 'threshold':threshold, 'alert':result >= threshold}
