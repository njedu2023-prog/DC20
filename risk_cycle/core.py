"""Portable risk-only learner. No market I/O, execution, calendar or production defaults."""
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
import re


def require(condition, description):
    if not condition:
        raise ValueError(description)


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf8') + b'\n'


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


def date(s):
    require(isinstance(s, str) and re.fullmatch('[0-9]{8}', s), 'invalid day')
    datetime.strptime(s, '%Y%m%d')
    return s


def validate(rows, spec, asof):
    keys = set()
    for q in rows:
        key = date(q['d']), q['code']
        require(key not in keys and isinstance(key[1], str) and key[1], 'duplicate or missing name')
        keys.add(key)
        require(q['d'] <= asof and q['d'] < date(q['t']) < date(q['u']), 'invalid session order')
        require(re.fullmatch('[0-9a-f]{64}', q['receipt']), 'receipt')
        require(q['base'] is None or type(q['base']) is bool, 'baseline type')
        if q['x'] is not None:
            require(len(q['x']) == len(spec['features']) and
                    all(type(v) in (int, float) and math.isfinite(v) for v in q['x']), 'bad D input')
        if q['y'] is None:
            require(q['known'] is None and q['net_fen'] is None, 'partial label')
        else:
            require(type(q['y']) is int and q['y'] in (0, 1), 'binary target')
            require(q[spec['maturity']] <= date(q['known']) <= asof, 'invalid outcome time')
            if spec['objective']=='loss':
                require(type(q['net_fen']) is int and q['y']==int(q['net_fen'] < 0), 'net loss target')


def counts(rows):
    n = len(rows)
    hits = sum(r['y'] for r in rows)
    return dict(ready=n, positive=hits, negative=n-hits, days=len({r['d'] for r in rows}))


def sufficient(c, spec):
    m = spec['minimum']
    return c['ready'] >= m['rows'] and all(c[k] >= m[k] for k in ('days','positive','negative'))


def normalize(values, mean, scale):
    return [max(-4., min(4., (a-b)/s)) for a,b,s in zip(values, mean, scale)]


def score(weights, x):
    z = weights[0]+sum(w*v for w,v in zip(weights[1:], x))
    return 1/(1+math.exp(-max(-35., min(35., z))))


def fit(system, task, spec, train, d):
    """One fixed regularized logistic classifier. No threshold search on the validation set."""
    require(sufficient(counts(train),spec) and all(r['known'] < d for r in train), 'immature training set')
    n = len(train)
    cols = list(zip(*(r['x'] for r in train)))
    mean = [sum(x)/n for x in cols]
    scale = [max(1e-8, math.sqrt(sum((v-u)**2 for v in x)/n)) for u,x in zip(mean,cols)]
    x = [normalize(r['x'],mean,scale) for r in train]
    pos = sum(r['y'] for r in train)
    weights = [math.log(pos/(n-pos))]+[0.]*len(mean)
    for _ in range(180):
        err = [score(weights, v)-r['y'] for v,r in zip(x,train)]
        gradient = [sum(err)/n]+[sum(e*v for e,v in zip(err,col))/n + 0.05*w
                                for col,w in zip(zip(*x),weights[1:])]
        weights = [w-0.35*g for w,g in zip(weights,gradient)]
    # A fixed upper-tail share per endpoint. The score is not a calibrated probability.
    levels = sorted(score(weights,v) for v in x)
    cut = max(spec['score_floor'], levels[math.ceil(n*(1-spec['tail']))-1])
    require(all(math.isfinite(v) for v in weights+mean+scale+[cut]), 'invalid fit')
    return dict(schema=1,system=system,task=task,recipe=digest(spec),trained_on=d,
                last_label=max(r['known'] for r in train),sample=digest(train),counts=counts(train),
                features=spec['features'],mean=mean,scale=scale,weights=weights,threshold=cut)


def predict(model, system, task, spec, d, x):
    require(model['system']==system and model['task']==task and model['recipe']==digest(spec)
            and model['last_label'] < model['trained_on'] <= d, 'foreign or future model')
    value = score(model['weights'],normalize(x,model['mean'],model['scale']))
    return dict(score=value,alert=value>=model['threshold'])


def evaluate(samples, spec):
    """Use paired, out-of-time alerts, holding out each stock and each month in turn."""
    n = len(samples)
    hits = sum(r['alert'] and r['y'] for r in samples)
    alerts = sum(r['alert'] for r in samples)
    positives = sum(r['y'] for r in samples)
    days = len({r['d'] for r in samples})
    report = dict(days=days,rows=n,alerts=alerts,hits=hits,precision=hits/alerts if alerts else None,
                  minimum_days=spec['check_days'],minimum_alerts=spec['check_alerts'],passed=False,
                  missed=positives-hits,false_alarms=alerts-hits)
    if not alerts or positives==0 or positives==n:
        return report
    base_hits = sum(r['base'] and r['y'] for r in samples)
    base_n = sum(r['base'] for r in samples)
    report.update(base_hits=base_hits,base_alerts=base_n,prevalence=positives/n,
                  recall=hits/positives,base_recall=base_hits/positives)
    if spec['objective']=='loss':
        # Compare net avoidance on the same opportunities. No substitute trades.
        gains = [-r['net_fen']*(r['alert']-r['base']) for r in samples]
        report.update(delta_fen=sum(gains),skip_fen=-sum(r['net_fen'] for r in samples if r['alert']))
        quality = (hits/alerts >= spec['precision_floor'] and hits/alerts > positives/n and
                   report['skip_fen'] > 0 and hits >= base_hits and
                   (not base_n or hits/alerts >= base_hits/base_n))
    else:
        # Gain in balanced accuracy using the full comparison set's fixed class weights.
        gains = [(r['alert']-r['base'])*(.5/positives if r['y'] else -.5/(n-positives)) for r in samples]
        report['balanced_gain'] = sum(gains)
        quality = hits>=base_hits and hits/alerts > positives/n and sum(gains)>=spec['gain_floor']
    robust = True
    for key, groups in [('month',[r['d'][:6] for r in samples]),('stock',[r['code'] for r in samples])]:
        by_group = Counter()
        for group,gain in zip(groups,gains):
            by_group[group]+=gain
        remainder = sum(gains)-max(by_group.values())
        report['without_top_'+key] = remainder
        robust &= len(by_group)>1 and remainder>1e-8
    report['passed'] = (days>=spec['check_days'] and alerts>=spec['check_alerts'] and quality and robust)
    return report


def paired(history, task, model_id, observations, before, since=''):
    rows = []
    for day in history:
        if not since <= day['d'] < before:
            continue
        for item in day['tasks'].get(task,[]):
            call = item.get('scores',{}).get(model_id)
            if call is None:
                continue
            actual = observations.get((day['d'],item['code']))
            require(actual and item['proof']==digest(inputs(actual)), 'changed frozen predictor')
            if actual['y'] is None or actual['known'] >= before:
                continue
            rows.append(dict(d=day['d'],code=item['code'],y=actual['y'],alert=call['alert'],
                             base=call['against'],net_fen=actual['net_fen']))
    return rows


def inputs(row):
    return {k:row[k] for k in ('d','code','t','u','receipt','x','base')}


def run_task(system, task, spec, rows, d, previous, history, models, advance):
    """Advance only on a new D-night seal. A repeat may refresh labels, never predictions."""
    date(d)
    require(all(h['system']==system and h['d']<=d for h in history),'wrong forecast series')
    require(len(history)==len({h['d'] for h in history}) and
            (not advance or all(h['d']<d for h in history)), 'duplicate seal')
    identity=dict(system=system,task=task,recipe=digest(spec))
    require(not previous or all(previous.get(k)==v for k,v in identity.items()),'incompatible registry')
    validate(rows,spec,d)
    obs = {(r['d'],r['code']):r for r in rows}
    mature = sorted((r for r in rows if r['x'] is not None and r['y'] is not None),
                    key=lambda r:(r['d'],r['code']))
    train = [r for r in mature if r['known']<d]
    ready = counts(mature)
    state = dict(previous or dict(**identity,active=None,challenger=None,events=[],next_after=0))
    state['events'] = list(state['events'])
    def event(kind, model, stats):
        state['events'].append(dict(d=d,action=kind,model=model,validation=stats))
    active, candidate = state['active'], state['challenger']
    for key in (active,candidate):
        if key:
            require(key in models and digest(models[key])==key, 'missing or modified model')
    def check(key,since=''):
        return evaluate(paired(history,task,key,obs,d,since) if key else [],spec)
    evidence = check(candidate)
    live = check(active,state.get('activated',''))
    if advance:
        # A degraded research model falls back to the original signal. Never edit its past calls.
        checked = (live['days']>=spec['check_days'] and live['alerts']>=spec['check_alerts']
                   or live['days']>=spec['stop_days'])
        if active and checked and not live['passed']:
            event('rollback',active,live)
            if candidate:
                event('retire',candidate,evidence)
            active=candidate=None
            state['next_after']=len(train)+spec['cooldown']
        elif candidate and evidence['days']>=spec['check_days']:
            if evidence['passed']:
                event('promote',candidate,evidence)
                active,candidate=candidate,None
                state['activated']=d
                state['next_after']=len(train)+spec['cooldown']
            elif evidence['days']>=spec['stop_days']:
                event('reject',candidate,evidence)
                candidate=None
                state['next_after']=len(train)+spec['cooldown']
        if (not candidate and (not active or live['passed']) and len(train)>=state['next_after'] and sufficient(counts(train),spec)
                and any(r['d']==d and r['x'] is not None for r in rows)):
            model=fit(system,task,spec,train,d)
            candidate=digest(model)
            models[candidate]=model
            event('train',candidate,{})
            evidence=check(candidate)
    state.update(active=active,challenger=candidate)
    calls=[]
    if advance:
        for q in sorted((q for q in rows if q['d']==d),key=lambda r:r['code']):
            scores={}
            base=bool(q['base'])
            if q['x'] is not None:
                for key in (active,candidate):
                    if key:
                        scores[key]=dict(**predict(models[key],system,task,spec,d,q['x']),against=base)
                        base=scores[key]['alert']
            calls.append(dict(code=q['code'],proof=digest(inputs(q)),scores=scores,
                              baseline=q['base'],research_alert=(scores[active]['alert'] if active in scores else q['base'])))
    stage='challenger' if candidate else 'active' if active else 'paused' if state['events'] else 'collecting'
    reasons=dict(collecting='积累已核标签，达到门槛后用下一信号日前的数据试训。',challenger='候选已锁定，使用后续独立模拟记录验证。',
                 active='已通过研究准入，继续监测。原榜规则不变。',paused='候选未通过或已回退，等待新样本。')
    review = evidence if candidate else check(active,state.get('activated','')) if active else check(None)
    summary=dict(**ready,rows=len(rows),minimum=spec['minimum'],stage=stage,active=active,challenger=candidate,
                 validation=review,reason=reasons[stage],pending=sum(r['y'] is None for r in rows),
                 missing=sum(r['x'] is None for r in rows),last_event=state['events'][-1] if state['events'] else None)
    return state,summary,calls

