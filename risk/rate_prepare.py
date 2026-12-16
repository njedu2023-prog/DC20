"""Compile the locked roll_core replay, never fit a model or read Ridge outcomes to select grades.
Offline only: python -m risk.rate_prepare /path/to/risk_v2_local /path/to/output.json
"""
from pathlib import Path
from bisect import bisect_right
import argparse
import json
import math

from .archive import encode, sha
from .rates import empty, add
from .levels import MODEL, CUTS, FIRST, START, ENGINE

def prepare(archive, root):
    import pandas as pd
    spec=archive/'stability/roll_core2026.json'
    assert sha(spec.read_bytes())==MODEL
    cfg=json.loads(spec.read_bytes())
    assert cfg['variant']=='core' and cfg['cuts']==list(CUTS) and int(cfg['last_label'])==20251231
    keys=['d','code']
    panel=archive/'panel.csv.gz'
    scores=archive/'stability/core_scores.csv.gz'
    refs={fn:val for val,fn in (line.split(maxsplit=1) for line in (archive/'SHA256SUMS').read_text().splitlines())}
    for f in (panel,scores):
        assert sha(f.read_bytes())==refs[str(f.relative_to(archive))]
    x=pd.read_csv(panel,usecols=keys+['net','ready','stage','promotion_rank','focus_pool_size'],float_precision='round_trip')
    x=x.merge(pd.read_csv(scores,usecols=keys+['roll_core','roll_core_g'],float_precision='round_trip'),
              on=keys,validate='1:1',how='left')
    x=x.loc[x.d.between(20260101,int(START)-1)]
    assert len(x)==1898 and x.ready.sum()==1862 and x.ready.eq(x.roll_core_g.notna()).all()
    days={}
    window=empty()
    for d,g in x.groupby('d'):
        day=str(d)
        if day<FIRST:
            window['days']+=1
        else:
            assert g.ready.all()
            raw=(root/f'outputs/decision/three_rank_top10_{day}.json').read_bytes()
            doc=json.loads(raw)
            assert doc['signal_date']==day and len(doc['rows'])==len(g)
            assert {r['ts_code']:(r['promotion_rank'],int(r['stage_transition'][0]),doc['promotion_pool_size'])
                    for r in doc['rows']}=={v.code:(v.promotion_rank,v.stage,v.focus_pool_size) for v in g.itertuples()}
            days[day]=dict(board_sha=sha(raw),bundle=doc['bundle_sha256'],scores={})
        for r in g.itertuples():
            grade=None
            if r.ready:
                assert math.isfinite(r.roll_core)
                grade=1+bisect_right(CUTS,r.roll_core)
                assert grade==r.roll_core_g
            if day<FIRST:
                add(window,grade,r.net if pd.notna(r.net) else None)
            else:
                days[day]['scores'][r.code]=[int(r.promotion_rank),grade,r.roll_core]
    assert window['days']==169 and len(days)==62 and sum(len(v['scores']) for v in days.values())==519
    return dict(schema='dc20_r5_replay_v1',model=MODEL,engine=ENGINE,variant='roll_core',
                first_d=str(x.d.min()),last_d='20260911',through=max(days),year=window,days=days,
                inputs={str(f.relative_to(archive)):sha(f.read_bytes()) for f in (panel,scores,spec)})

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    args.output.write_bytes(encode(prepare(args.archive,Path.cwd()))+b'\n')

