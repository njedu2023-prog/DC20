"""Independent T-close support estimates. Only the Python standard library is needed."""
import base64
import json
import math
import zlib
from functools import lru_cache
from pathlib import Path

import pricing

GRID = list(range(-9, 10))
SHIFTS = [(a,b) for a in (0,2,4,6) for b in (8,12,16,20)]
WINDOWS = SHIFTS + [(b,30) for b in (8,12,16,20)] + [(30,44),(40,59),(60,74),(90,119),(105,119)]
SIZE = len(WINDOWS) * len(GRID)


def units(entry):
    return (10_000_000 * 10_000 // (entry * 100 * 10_045)) * 100


def predictors(row, source):
    x = pricing.features(row)[:47 if source == 'flow' else 33]
    n = units(int(row['entry']))
    if n <= 0:
        raise ValueError('insufficient nominal budget')
    def count(name, multiplier):
        number = row.get(name)
        return math.log(float(number) * multiplier / n) if number and float(number) > 0 else None
    return x + [count('d_vol',100),count('t_vol',100),count('t_auction_vol',1)]


def location(a, b, k):
    return WINDOWS.index((a,b)) * len(GRID) + GRID.index(k)


def profile(x, model):
    # Honest trees store only aggregated survival frequencies and mean run lengths.
    sums = [0] * (2*SIZE)
    for tree in model['trees']:
        node = tree
        while isinstance(node, list):
            feature, split, left, right = node
            node = left if x[feature] <= split else right
        leaf = model['leaves'][node]
        sums = [a+b for a,b in zip(sums, leaf, strict=True)]
    scale = 10000 * len(model['trees'])
    return [v/scale for v in sums[:SIZE]], [v*10/scale for v in sums[SIZE:]]


def scores(row, model, kind):
    x = predictors(row, kind)
    z = [max(-4,min(4,((v if v is not None else mid)-mean)/sd))
         for v,mid,mean,sd in zip(x,model['mid'],model['mean'],model['sd'],strict=True)]
    prob, run = profile(z, model)
    return z, prob, run


def decode(data):
    model = json.loads(zlib.decompress(base64.b64decode(data,validate=True)))
    if model['version']!=1 or model['windows'] != [list(p) for p in WINDOWS] or model['grid']!=GRID:
        raise ValueError('support model schema mismatch')
    for kind in ('flow','volume'):
        spec = model[kind]
        if not spec['trees'] or not spec['leaves']:
            raise ValueError('incomplete parameters')
    return model


@lru_cache(maxsize=1)
def load():
    return decode(Path(__file__).with_name('support.b64').read_bytes().strip())


def predict(row, models, plan):
    if not all(row.get(d+'_'+key) and float(row[d+'_'+key])>0 for d in ('d','t') for key in ('amount','vol')):
        return None
    kind = 'flow' if all(row.get(d+'_'+key) is not None for d in ('d','t')
                         for key in ('net_mf_amount','large_net')) else 'volume'
    model = models[kind]
    z,p,r = scores(row,model,kind)
    return describe(int(row['close']), plan, kind, p, r)


def describe(ref, plan, kind, prob, run):
    """Measure the original policy as given. Do not change its prices or flags."""
    def at(clock):
        h,m = map(int,clock.split(':'))
        return 60*h+m-570
    a,b = at(plan['a']),at(plan['b'])
    use3 = plan['c'] is not None
    if use3:
        c,e = at(plan['c']),at(plan['end'])
        observation = plan['p3']
    else:
        c,e = max(WINDOWS[-5:],key=lambda w:prob[location(*w,0)])
        observation = ref/100
    legs = []
    for start,end,price in [(a,b,plan['p1']),(b,30,plan['p2']),(c,e,observation)]:
        band = [(pricing.at_price(ref,k),location(start,end,k)) for k in GRID]
        level,j = max(((q,i) for q,i in band if prob[i]>=.5),default=(None,None))
        i = next((i for q,i in band if q==round(price*100)),None)
        if i is None:
            raise ValueError('outside prediction grid')
        legs.append(dict(start=pricing.stamp(start),end=pricing.stamp(end),price=price,
                         minutes=round(run[i],2),prob=round(100*prob[i],2),
                         level=(level/100 if j is not None else None),
                         levelMinutes=(round(run[j],2) if j is not None else None),
                         levelProb=(round(100*prob[j],2) if j is not None else None)))
    return dict(source=kind,legs=legs,use3=use3)
