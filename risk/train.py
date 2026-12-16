"""Offline only. python -m risk.train history.csv.gz --out candidate
The daily scorer never calls this module and cannot replace its frozen model.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.preprocessing import StandardScaler

if __package__:
    from .score import FEATURES, inputs, score
else:
    from score import FEATURES, inputs, score

CUTOFF = 20261215
AUCTION = 20250115
OFFICIAL = 20260914
QUANTILE = .80
EXTRA = ['ret_10d','volatility_20d','volume_ratio','prior_intra']


def fit(x, y):
    scaler = StandardScaler().fit(x)
    z = scaler.transform(x)
    learner = LogisticRegression(C=.02, max_iter=1500, solver='lbfgs',tol=1e-9).fit(z,y)
    if learner.n_iter_[0] >= 1500:
        raise ValueError('fit did not converge')
    w = learner.coef_[0]/scaler.scale_
    b = learner.intercept_[0] - w @ scaler.mean_
    threshold = np.quantile(learner.predict_proba(z)[:,1], QUANTILE)
    return {'weights':w.tolist(),'intercept':float(b),'threshold':float(threshold),
            'n':len(y),'events':int(y.sum())}


def metrics(target, year, y, p, spec):
    flagged = p >= spec['threshold']
    tp = int((flagged & (y==1)).sum())
    fp = int((flagged & (y==0)).sum())
    n, e = len(y), int(y.sum())
    return dict(id=target,year=year,n=n,events=e,train_n=spec['n'],threshold=spec['threshold'],
                auc=float(roc_auc_score(y,p)) if 0<e<n else None,
                brier=float(brier_score_loss(y,p)),
                brier_base=float(np.mean((y-spec['events']/spec['n'])**2)),
                ap=float(average_precision_score(y,p)) if e else None,
                recall=tp/e if e else None, fpr=fp/(n-e) if n>e else None,
                alerts=int(flagged.sum()),tp=tp,fp=fp,fn=e-tp,tn=n-e-fp)


def predict(x,spec):
    return 1/(1+np.exp(-np.clip(x@spec['weights']+spec['intercept'],-700,700)))


def train(path,out):
    a = pd.read_csv(path)
    assert a.d.max()==CUTOFF and a.d.lt(a.t).all() and a.t.lt(a.t1).all()
    assert not a.duplicated(['d','code']).any() and not a.duplicated(['d','promotion_rank']).any()
    assert a.promotion_rank.between(1,10).all()
    assert not a.loc[a.excluded.eq(1),['R3','R4']].notna().any().any()
    records = a.to_dict(orient='records')
    meta = dict(as_of=str(CUTOFF),version='dc20-risk-1.0',quantile=QUANTILE,
                training_start=str(AUCTION),history_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    model = dict(meta,models={})
    report = dict(meta,n=len(a),days=a.d.nunique(),annual=[],official=[],enhanced=[],coverage=[],
                  features_extra=EXTRA,source_counts=a.groupby('source').size().to_dict())
    replay = []
    for target,names in FEATURES.items():
        x = np.asarray([v if not gaps else [np.nan]*len(names)
                        for v,gaps in (inputs(r,target) for r in records)])
        y = a[target].to_numpy()
        ready = a.t if target=='R2' else a.label_available_date
        assert ready[y==y].le(CUTOFF).all() and ready[y==y].ge(a.t[y==y]).all()
        if target in ('R3','R4'):
            assert ready[y==y].ge(a.actual_exit_date[y==y]).all()
            assert a.actual_exit_date[y==y].ge(a.t1[y==y]).all()
        valid = np.isfinite(x).all(axis=1)&np.isfinite(y)&a.quote_ok.eq(1)
        official = a.d.ge(OFFICIAL)
        report['coverage'].append(dict(id=target,n=int(valid.sum()),labeled=int(np.isfinite(y).sum()),
            official_n=int((valid&official).sum()),official_events=int(y[valid&official].sum())))
        recent = valid & a.d.ge(AUCTION) & ready.le(CUTOFF)
        final = fit(x[recent], y[recent])
        final['features'] = list(names)
        final['last_label'] = str(int(ready[recent].max()))
        model['models'][target] = final
        pred = predict(x[recent],final)
        expected = [score(model,records[i],target)['score'] for i in np.flatnonzero(recent)]
        np.testing.assert_allclose(pred,expected,atol=1e-12,rtol=0)
        for year in range(2022,2027):
            split = year*10000+101
            # Labels must already be known before the first D in the validation year.
            # Purge same-board events straddling the boundary, including T-close features.
            start = AUCTION if year >= 2026 else 20210101
            past = valid & a.d.ge(start) & ready.lt(split) & a.d.lt(split)
            test = valid & a.d.between(split, min(CUTOFF,split+1130)) & a.event.ge(split)
            assert ready[past].max() < a.d[test].min() and not set(a.event[past]) & set(a.event[test])
            spec = fit(x[past],y[past])
            p = predict(x[test],spec)
            m = metrics(target,year,y[test],p,spec)
            m.update(train_start=start,train_last_label=int(ready[past].max()),days=a.d[test].nunique())
            report['annual'].append(m)
            audit = a.loc[test,['d','code','source','promotion_rank']].copy()
            audit['id'],audit['label'],audit['score'],audit['threshold'] = target,y[test],p,spec['threshold']
            replay.append(audit)
            if year==2026:
                sub = official[test].to_numpy()
                report['official'].append(metrics(target,year,y[test][sub],p[sub],spec))
            if target!='R4':
                # Exploratory paired ablation only, never exported to production weights.
                rich = np.column_stack((x,a[EXTRA].to_numpy()))
                ok = np.isfinite(rich).all(axis=1)
                train_i,test_i = past&ok,test&ok
                base = fit(x[train_i],y[train_i])
                alt = fit(rich[train_i],y[train_i])
                report['enhanced'].append(dict(id=target,year=year,n=int(test_i.sum()),
                    base_auc=float(roc_auc_score(y[test_i],predict(x[test_i],base))),
                    enhanced_auc=float(roc_auc_score(y[test_i],predict(rich[test_i],alt)))))
    out.mkdir(parents=True,exist_ok=True)
    for name,obj in [('model',model),('validation',report)]:
        (out/(name+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    pd.concat(replay).to_csv(out.parent/'annual_scores.csv.gz',index=False,
                             compression={'method':'gzip','mtime':0})
    print(pd.DataFrame(report['annual'])[['id','year','n','events','auc','brier','recall','fpr']])
    print(pd.DataFrame(report['official'])[['id','n','events','auc','brier','recall','fpr']])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('history',type=Path)
    parser.add_argument('--out',type=Path,default=Path('candidate'))
    args = parser.parse_args()
    train(args.history,args.out)
