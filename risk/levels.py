"""Display-only 猎锋防守 R5. Pin the 2026 rolling core and never refit at publication."""
import math
import re
from bisect import bisect_right

if __package__:
    from .archive import require, timely
else:
    from archive import require, timely

SCHEMA='dc20_r5_levels_v1'
MODEL='f6d10dc27c0e4c376bc926dc9d33f08b0e75ffd41c59857ce61d00ee8af81e05'
ENGINE='9af9086adc8bd2af3e6bcd65025a72b40336c406d97c95945fdcdc23ff9a132f'
CUTS=(0.3649903506362817,0.48991768035335226,0.6226459234955065,0.7280782705447247)
FIRST='20260914'
START='20261217'
VARIANT='roll_core'


def grade(value):
    require(type(value) in (int,float) and math.isfinite(value),'invalid R5 score')
    return 1+bisect_right(CUTS,value)


def validate_snapshot(snapshot,record,d):
    from datetime import datetime
    require(d>=START and snapshot['model']==MODEL and snapshot['engine']==ENGINE
            and snapshot['variant']==VARIANT and snapshot['board_sha']==record['list']
            and re.fullmatch('[a-f0-9]{64}',snapshot['bundle'])
            and timely(datetime.fromisoformat(snapshot['stamp']),d,record['t'])
            and snapshot['stamp']>=record['stamp'] and set(snapshot['scores'])<=set(record['scores']),
            'invalid R5 snapshot')
    for rank,level,score in snapshot['scores'].values():
        require(type(rank) is int and 1<=rank<=10 and type(level) is int and grade(score)==level,
                'invalid R5 grade')


def daily_levels(day,doc,board_sha,base,book,now,forecast=None):
    """Replay by verified original board hash. Future observations are append-only."""
    d=day['d']
    require(d==doc['signal_date'] and d>=FIRST and re.fullmatch('[a-f0-9]{64}',doc['bundle_sha256']),
            'invalid R5 board')
    by_code={s['ts_code']:s['promotion_rank'] for s in doc['rows']}
    require(len(by_code)==len(day['rows'])==len(doc['rows']) and
            by_code=={r['code']:r['prom'] for r in day['rows']},'R5 membership changed')
    if not by_code:
        return None
    candidate=None
    if d<START:
        require(base['model']==MODEL and base['variant']==VARIANT and base['engine']==ENGINE,
                'unexpected R5 replay')
        snap=base['days'][d]
        require(set(snap['scores'])==set(by_code),'incomplete R5 replay')
        kind='replay'
    else:
        kind='forward'
        record=book.get(d)
        if day['kind']!='forward' or not record or record['list']!=board_sha:
            return None
        snap=record.get('r5')
        if snap is None:
            if not forecast or not timely(now,d,day['t']) or day.get('input_conflict'):
                return None
            fresh=forecast()
            if not fresh:
                return None
            require(isinstance(fresh,dict) and set(fresh)<=set(by_code),'unexpected R5 securities')
            scores={c:[by_code[c],int(g),float(v)] for c,(g,v) in fresh.items()}
            snap=candidate=dict(model=MODEL,engine=ENGINE,variant=VARIANT,stamp=now.isoformat(timespec='seconds'),
                                scores=scores,board_sha=board_sha,bundle=doc['bundle_sha256'])
        validate_snapshot(snap,record,d)
    require(snap['bundle']==doc['bundle_sha256'] and snap['board_sha']==board_sha,'R5 fingerprint mismatch')
    rows={}
    for r in day['rows']:
        code=r['code']
        if code not in snap['scores']:
            continue
        prom,key,value=snap['scores'][code]
        require(type(prom) is int and prom==r['prom'] and type(key) is int and grade(value)==key,
                'R5 rank or level mismatch')
        rows[code]=[key,prom,r['r1'],r['r2'],r['ridge']]
    if candidate is not None:
        record['r5']=candidate
    day['r5_kind']=kind
    day['r5_stamp']=snap.get('stamp')
    for r in day['rows']:
        c=r['code']
        if c in rows:
            r['r5_level']=rows[c][0]
            r['r5_score']=snap['scores'][c][2]
    return dict(board_sha=board_sha,bundle=snap['bundle'],kind=kind,rows=rows)

