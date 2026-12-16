"""Offline only. python -m risk.rate_prepare history.csv.gz rate_base.json"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .levels import MODEL, CUTS
from .rates import add, empty
from .score import inputs, FEATURES
from .train import AUCTION, fit, predict


def prepare(path):
    raw = Path(__file__).with_name('model.json').read_bytes()
    model = json.loads(raw)
    assert hashlib.sha256(raw).hexdigest() == MODEL
    assert hashlib.sha256(path.read_bytes()).hexdigest() == model['history_sha256']
    a = pd.read_csv(path)
    assert not a.duplicated(['d','code']).any() and not a.duplicated(['d','promotion_rank']).any()
    assert a.promotion_rank.between(1,10).all()
    features = FEATURES['R3']
    x = np.asarray([v if not gaps else [np.nan]*len(features)
                    for v,gaps in (inputs(r,'R3') for r in a.to_dict('records'))])
    valid = np.isfinite(x).all(axis=1) & a.quote_ok.eq(1)
    training = (valid & a.R3.notna() & a.d.between(AUCTION,20251231) &
                a.label_available_date.le(20251231))
    y = a.R3.to_numpy()
    assert training.sum()==1416
    assert a.actual_exit_date[training].le(a.label_available_date[training]).all()
    assert not set(a.event[training]) & set(a.event[a.d.ge(20260101)])
    control = fit(x[training], y[training])
    control['features'] = list(features)
    cuts = np.quantile(predict(x[training],control),[.2,.6,.8,.95]).tolist()
    cuts[2] = control['threshold']
    locked = dict(models={'R3':control}, cuts=cuts,
                  last_label=str(int(a.label_available_date[training].max())))
    q = a.d.between(20260101,20260913)
    days = int(a.loc[q,'d'].nunique())
    assert days == 169 and int(q.sum()) == 1379
    base = dict(model_sha=MODEL, history_sha=model['history_sha256'], cuts=list(CUTS),
                first_d=str(a.d[q].min()), last_d=str(a.d[q].max()), control=locked)
    for key,spec,edges in [('current',model['models']['R3'],CUTS), ('prior',control,cuts)]:
        part = empty()
        part['days'] = days
        scores = predict(x,spec)
        for i in np.flatnonzero(q):
            level = 1+int(np.searchsorted(edges,scores[i],side='right')) if valid[i] else None
            ret = None
            if np.isfinite(y[i]):
                row = a.iloc[i]
                assert row.t1 <= row.actual_exit_date <= row.label_available_date <= 20261215
                assert row.label_status.startswith('SETTLED_') and row.excluded==0
                if level:
                    assert row.entry_price == row.t_open > 0
                ret = float(row.slot_net_return)
                assert (ret <= -.08+1e-12) == bool(y[i])
            add(part,level,ret)
        base[key] = part
    return base


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('history',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(prepare(args.history),allow_nan=False,sort_keys=True,indent=2)+'\n')

