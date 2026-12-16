"""Independent R3 performance. The primary ranking and model never consume this module."""
from bisect import bisect_right
from copy import deepcopy
import math

if __package__:
    from .score import score
    from .archive import require
    from .levels import MODEL, CUTS
else:
    from score import score
    from archive import require
    from levels import MODEL, CUTS

FIRST = '20260914'
YEAR_END = '20261231'


def empty():
    # Slot zero records ungraded names separately and never enters the five bands.
    return dict(days=0, groups=[dict(rows=0, closed=0, wins=0, severe=0, net_sum=0.0)
                               for _ in range(6)])


def add(window, band, net):
    require(band is None or (type(band) is int and 1 <= band <= 5), 'invalid band')
    group = window['groups'][band or 0]
    group['rows'] += 1
    if net is not None:
        require(type(net) in (float,int) and math.isfinite(net), 'invalid net')
        group['closed'] += 1
        group['wins'] += int(net > 0)
        group['severe'] += int(net <= -.08 + 1e-12)
        group['net_sum'] += net


def control_band(control, evidence, stock, pool):
    x = dict(evidence, stage=stock['stage'], promotion_rank=stock['prom'], focus_pool_size=pool)
    result = score(control, x, 'R3')
    require(result['status']=='ok', 'missing control inputs')
    return 1 + bisect_right(control['cuts'], result['score'])


def performance(model, base, days, seed, book, asof):
    """Roll only verified D-day grades forward. Keep the two models' assignments separate."""
    require(base['model_sha']==MODEL and base['cuts']==list(CUTS)
            and base['history_sha']==model['history_sha256']
            and base['last_d'] < FIRST and base['control']['last_label'] < '20260101',
            'unexpected history version')
    periods = {kind:dict(year=deepcopy(base[kind]), official=empty()) for kind in ('current','prior')}
    future = empty()
    seen = set()
    dates = [day['d'] for day in days]
    require(dates==sorted(set(dates)) and dates[0]==FIRST and dates[-1]==asof, 'missing signal dates')
    for day in days:
        d = day['d']
        active = ['official'] + (['year'] if d<=YEAR_END else [])
        for windows in periods.values():
            for key in active:
                windows[key]['days'] += 1
        frozen = day['kind']=='forward'
        if frozen:
            future['days'] += 1
        for r in day['rows']:
            code = r['code']
            require((d,code) not in seen, 'duplicate risk observation')
            seen.add((d,code))
            grade = r.get('r3_level')
            other = None
            if grade is not None:
                require(day['kind'] in ('replay','forward') and (grade>=4) is r['r3'], 'invalid observation')
                evidence = book[d]['evidence'][code] if frozen else seed[d]['rows'][code]
                other = control_band(base['control'],evidence,r,day['pool'])
            closed = (r['fill'] is True and r['status']=='已模拟退出' and r['exit'] is not None
                      and day['u'] <= r['exit'] <= asof and r['pnl'] is not None)
            net = r['net'] if closed else None
            if closed:
                require(net is not None and (net>0)==(r['pnl']>0), 'inconsistent profit sign')
            for key in active:
                add(periods['current'][key],grade,net)
                add(periods['prior'][key],other,net)
            if frozen:
                add(future,grade,net)
    return dict(asof=asof, start=base['first_d'], official_start=FIRST,
                current=periods['current'], prior=periods['prior'], forward=future)

