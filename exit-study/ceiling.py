"""T-close distribution of the maximum whole-position limit cleared in a window."""
import base64
import json
import math
import zlib
from functools import lru_cache
from pathlib import Path

import support

WINDOWS=[(0,30),(0,237)]+support.WINDOWS
TARGETS=(50,70,80)
SCALE=2000

def bounds(c):
    return (90*c+50)//100+1,(110*c+50)//100-1

def fen(c,relative):
    if relative<0:return None
    low,high=bounds(c)
    return low+((high-low)*relative+SCALE//2)//SCALE

def transform(row,spec,kind):
    values=support.predictors(row,kind)
    return [max(-4,min(4,((v if v is not None else mid)-mean)/sd))
            for v,mid,mean,sd in zip(values,spec['mid'],spec['mean'],spec['sd'],strict=True)]

def neighbors(x,spec):
    ids=[]
    for tree in spec['trees']:
        node=tree
        while isinstance(node,list):
            j,split,left,right=node
            node=left if x[j]<=split else right
        ids.append(node)
    return ids

def quotes(c,spec,ids,index,seat):
    values=sorted(v for j in ids for v in spec['leaves'][j][index])
    cuts=spec['seats'] if seat else spec['pool']
    result=[]
    for cut in cuts:
        p=fen(c,values[cut])
        result.append(None if p is None else p/100)
    return result

def predict(row,models,estimate):
    kind=estimate['source']
    spec=models[kind]
    ids=neighbors(transform(row,spec,kind),spec)
    c=int(row['close'])
    seat=int(row.get('rank') or 0) in (1,2)
    def index(t):
        h,m=map(int,t.split(':'))
        return h*60+m-570
    def solve(j):
        return quotes(c,spec,ids,j,seat)
    legs=[solve(WINDOWS.index((index(t['start']),index(t['end'])))) for t in estimate['legs']]
    return dict(source=kind,early=solve(0),day=solve(1),legs=legs)

def decode(data):
    model=json.loads(zlib.decompress(base64.b64decode(data,validate=True)))
    if (model['version']!=1 or model['windows']!=[list(w) for w in WINDOWS] or
        model['scale']!=SCALE or model['targets']!=list(TARGETS)):
        raise ValueError('ceiling schema')
    for kind in ('flow','volume'):
        spec=model[kind]
        for tag in ('seats','pool'):
            cuts=spec[tag]
            if len(cuts)!=3 or cuts!=sorted(cuts,reverse=True) or cuts[-1]<0 or cuts[0]>=len(spec['trees'])*len(spec['leaves'][0][0]):
                raise ValueError('ceiling cuts')
    return model

@lru_cache(maxsize=1)
def load():
    return decode(Path(__file__).with_name('ceiling.b64').read_bytes().strip())
