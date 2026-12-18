"""Append independent T-close plans, then check earlier U-day limit orders once."""
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
import os
from .core import (CN, START, SIDES, BOOK, at, digest, encode, formal, full, freeze,
                   fill, lock_hash, load, check_day, require)


def now():
    return datetime.now(CN)


def slot(client, clock):
    """Never invent a weekday-based T or U. Only T evening and pre-market retries."""
    dates = client.calendar((clock-timedelta(days=35)).strftime('%Y%m%d'),
                            (clock+timedelta(days=35)).strftime('%Y%m%d'))
    for d, t, u in zip(dates, dates[1:], dates[2:]):
        if d >= START and at(t,22) <= clock < at(u,9):
            return d, t, u
    return None


def settle(day, client, clock):
    if clock < at(day['u'],15):
        return
    for code,row in day['rows'].items():
        if not row['active'] or row['check'] not in ('PENDING','REVIEW'):
            continue
        try:
            session = client.session(day['u'], code)
            require((session['date'],session['code']) == (day['u'],code), 'WRONG_EXIT_DAY')
            result = fill(row,session)
        except (ValueError, KeyError, ArithmeticError, TypeError, IndexError) as exc:
            print('::warning::No verified exit minutes',day['u'],code,type(exc).__name__)
            row['check'] = 'REVIEW'
            continue
        row.update(result=result,check='HIT' if result else 'MISS',
                   checked_at=clock.isoformat(timespec='seconds'),session_sha256=digest(encode(session)))
    check_day(day)


def update(book, client, source, clock=now):
    out = deepcopy(book)
    issues=[]
    try:
        eligible = slot(client,clock())
    except (OSError,ValueError) as exc:
        eligible=None
        issues.append(('calendar',type(exc).__name__))
    if eligible:
        d,t,u=eligible
        for side in SIDES:
            old=out[side].get(d)
            if old and all(r['state']!='MISSING' for r in old['rows'].values()):
                continue
            try:
                src=source(side,d)
                require((src['d'],src['t'],src['u'])==eligible,'CALENDAR_BINDING')
                if old:
                    require(old['roster_sha256']==digest(encode(src)), 'FROZEN_ROSTER_CHANGED')
                features=client.prepare(d,t,u,src['stocks'])
                stamp=clock()
                require(at(t,22)<=stamp<at(u,9),'CLOSED_WINDOW')
                plan=freeze(side,src,features,stamp)
                if old:
                    # Repair only missing rows before the first U-day auction. Never reprice.
                    extra={c for c,r in old['rows'].items() if r['state']=='MISSING'
                           and plan['rows'][c]['state']!='MISSING'}
                    merged=deepcopy(old)
                    for c in extra:
                        merged['rows'][c]=dict(plan['rows'][c],recovered_at=plan['frozen_at'],
                                               inputs_sha256=plan['inputs_sha256'])
                    merged['plan_sha256']=lock_hash(merged)
                    plan=merged
                check_day(plan)
                out[side][d]=plan
                missing=sum(r['state']=='MISSING' for r in plan['rows'].values())
                if missing:
                    issues.append((side, 'Missing stocks: '+str(missing)))
            except (ValueError, OSError, KeyError, IndexError, TypeError, ArithmeticError) as exc:
                issues.append((side,type(exc).__name__))
    for side in SIDES:
        for day in out[side].values():
            settle(day,client,clock())
            if any(r.get('check')=='REVIEW' for r in day['rows'].values()):
                issues.append((side,'Minute review '+day['u']))
    return out,issues


def main():
    from .features import Market
    root=Path.cwd()
    original=load(root)
    def source(side,d):
        if side=='formal':
            return formal(root,d)
        return full((root/'pool-source/latest.json').read_bytes(), d)
    out,issues=update(original,Market(),source)
    for name,reason in issues:
        print('::warning::Exit plan issue',name,reason)
    for side in SIDES:
        print(side,'frozen days',len(out[side]),'latest',max(out[side],default='-'))
    if original!=out:
        (root/BOOK).write_bytes(encode(out))
        require(load(root)==out,'READBACK')
    with open(os.environ['GITHUB_OUTPUT'],'a') as fp:
        print('changed='+str(original!=out).lower(),file=fp)
        print('issues='+str(len(issues)),file=fp)


if __name__=='__main__':
    main()
