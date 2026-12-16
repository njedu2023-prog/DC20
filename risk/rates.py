"""One set of R5 grades for D boards, official-date rates and forward observation."""
from copy import deepcopy
import math

if __package__:
    from .archive import require
    from .levels import MODEL, FIRST, START, VARIANT, ENGINE, grade
else:
    from archive import require
    from levels import MODEL, FIRST, START, VARIANT, ENGINE, grade


def empty():
    return dict(days=0,groups=[dict(rows=0,closed=0,wins=0,severe=0,net_sum=0.) for _ in range(6)])


def add(window,band,net):
    require(band is None or (type(band) is int and 1<=band<=5),'invalid band')
    g=window['groups'][band or 0]
    g['rows']+=1
    if net is not None:
        require(type(net) in (float,int) and math.isfinite(net),'invalid net')
        g['closed']+=1
        g['wins']+=int(net>0)
        g['severe']+=int(net<=-.08+1e-12)
        g['net_sum']+=net


def performance(base,days,asof):
    require(base['schema']=='dc20_r5_replay_v1' and base['model']==MODEL and
            base['variant']==VARIANT and base['engine']==ENGINE and base['last_d']<FIRST,
            'unexpected R5 history')
    current=dict(year=deepcopy(base['year']),official=empty())
    future=empty()
    seen=set()
    dates=[d['d'] for d in days]
    require(dates==sorted(set(dates)) and dates[0]==FIRST and dates[-1]==asof,'missing signal dates')
    for day in days:
        d=day['d']
        windows=[current['official']]
        if d<='20261231':
            windows.append(current['year'])
        if day.get('r5_kind')=='forward':
            require(d>=START and day['kind']=='forward','R5 forward mismatch')
            windows.append(future)
        for w in windows:
            w['days']+=1
        for r in day['rows']:
            k=(d,r['code'])
            require(k not in seen,'duplicate risk observation')
            seen.add(k)
            band=r.get('r5_level')
            if band is not None:
                require(day['r5_kind']==('replay' if d<START else 'forward')
                        and grade(r['r5_score'])==band,'grade drift')
            closed=(r['fill'] is True and r['status']=='已模拟退出' and r['exit'] is not None
                    and day['u']<=r['exit']<=asof and r['pnl'] is not None)
            net=r['net'] if closed else None
            if closed:
                require(net is not None and (net>0)==(r['pnl']>0),'inconsistent profit sign')
            for w in windows:
                add(w,band,net)
    return dict(asof=asof,start=base['first_d'],official_start=FIRST,r5Model=MODEL,
                forward_start=START,current=current,forward=future)

