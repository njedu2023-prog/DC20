"""Independent DC20-FULL close-to-close event rankings. No production hooks."""
from math import exp, fsum, isfinite
from statistics import fmean

from engine import PROJECT, CN, digest, dump, strong, check

VERSION = 'radar-v1'
TASKS = ('top', 'start', 'fast', 'down', 'strong', 'hold')
PHASES = {'start':'启动', 'fast':'加速', 'down':'退潮'}
MIN_DAYS, MIN_CLASS, WINDOW = 20, 5, 180
LIMIT = 3


def features(event, frame, history):
    """Only the trailing 20 dates including D, never the T membership or the fund packet."""
    dates = sorted(history)
    check(len(dates) == 20 and dates[-1] == event['d'] == frame['d'] and
          frame['t'] == event['t'], '观察窗口或交易日不符')
    today = history[dates[-1]]
    past = list(map(history.get, dates))
    names = {r['id'] for r in event['sector']}
    check(set(today['by']) <= names and names == set(frame['targets']['sector']), '行业池覆盖异常')
    result = {}
    for name in sorted(names):
        f = frame['sector'][name]
        check('added' in f and f.get('volume') is None and f.get('flowDays') is None, '阶段缺档或误入资金')
        counts = [len(x['by'].get(name, ())) for x in past]
        shares = [n / len(x['all']) for n,x in zip(counts, past)]
        strong_days = [strong(n,len(x['all'])) for n,x in zip(counts,past)]
        n, s = counts[-1], shares[-1]
        hot, recent = strong_days[-1], any(strong_days[-3:])
        eligible = ['top', 'strong', 'fast' if recent else 'start']
        # The T rule needs D to be weak and (s_D+s_T)/2 <= 0.4*peak.
        # Even a zero T share cannot rescue an infeasible D.
        if (not hot and any(strong_days[-5:]) and s <= .8*max(shares[-5:])+1e-12
                and f['phase'] not in ('退潮','待确认')):
            eligible.append('down')
        if hot:
            eligible.append('hold')
        breadth = f['breadth']
        x = [n/6, s*10, 10*fmean(shares[-3:]), 12*fmean(shares[-5:]), 15*fmean(shares),
             10*(s-shares[-2]), 8*(s-max(shares[-6:-1])), fmean(strong_days[-5:]),
             f['added']/5, f['continued']/4, (f['height'] or 0)/5,
             2*breadth-1 if breadth is not None else 0,
             1-f['top'] if f['top'] is not None else 0]
        result[name] = dict(name=name, n=n, phase=f['phase'], change=n-counts[-2],
                            breadth=breadth, added=f['added'], kept=f['continued'],
                            eligible=eligible, avg=fmean(shares),
                            x=[round(min(1,max(-1,v)),6) for v in x])
    return result


def money_reference(funds, dates, name):
    """Display only. Endpoint-selected history must never enter targets or feature vectors."""
    def valid(v):
        return type(v) in (int,float) and isfinite(v)
    try:
        calendar = funds['dates']
        i = calendar.index(dates[-1])
        if calendar != sorted(set(calendar)):
            return None, None
        row = funds['by'][name]
        amt, net = row['turn'][i], row['net'][i]
        flow = net if valid(amt) and amt > 0 and valid(net) and abs(net) <= amt else None
        if not i or calendar[i-1] != dates[-2]:
            return None, flow
        a,b = row['share'][i-1:i+1]
        delta = round(b-a,3) if all(valid(v) and 0 <= v <= 100 for v in (a,b)) else None
        return delta, flow
    except (KeyError, ValueError, IndexError, TypeError, AttributeError):
        return None, None


def simple(key, rows):
    def ordering(k):
        r = rows[k]
        prior = -r['change'] if key in ('start','fast') else r['change'] if key=='down' else 0
        return prior, -r['n'], k
    return sorted((k for k,r in rows.items() if key in r['eligible']), key=ordering)


def fit(days, key, d):
    """Regularized diagonal discriminant. Each day contributes total weight one."""
    groups = []
    for s in sorted(days, reverse=True):
        day = days[s]
        if s >= d or day['actual'][key] is None or day['known'][key] > d:
            continue
        target = set(day['actual'][key])
        missing = set(day['unresolved'].get(key, ()))
        rows = [(row['x'], int(k in target)) for k,row in sorted(day['rows'].items())
                if key in row['eligible'] and k not in missing]
        if rows:
            groups.append((s, rows))
        if len(groups) >= WINDOW:
            break
    n = len(groups)
    samples = [(x, y, 1/len(rows)) for _,rows in groups for x,y in rows]
    classes = [[(x,w) for x,y,w in samples if y == j] for j in (0,1)]
    meta = dict(days=n, counts=[len(c) for c in classes], first=groups[-1][0] if n else None,
                last=groups[0][0] if n else None)
    if n < MIN_DAYS or min(meta['counts']) < MIN_CLASS:
        return meta, None
    width = len(samples[0][0])
    moments = []
    for part in classes:
        weight = fsum(w for _, w in part)
        a, b = [0.]*width, [0.]*width
        for x,w in part:
            for j,v in enumerate(x):
                a[j] += w*v
                b[j] += w*v*v
        # Squaring via libm pow can change the last bit across platforms.
        # The model fingerprint covers the exact floating-point coefficients.
        means = [v / weight for v in a]
        moments.append([(m, max(0, u / weight - m*m)) for m,u in zip(means,b)])
    params = [((a+b)/2, (b-a)/(.15+(va+vb)/2)) for (a,va),(b,vb) in zip(*moments)]
    return meta, params


def rank_score(x, params):
    check(len(x)==len(params), '特征数目变化')
    z = sum((v-center)*coef for v,(center,coef) in zip(x,params))/len(params)**.5
    return round(1/(1+exp(-max(-30,min(30,z)))),7)


def forecast(days, d, rows):
    picks, bases, models, ref20 = {}, {}, {}, {}
    for key in TASKS:
        meta, params = fit(days,key,d)
        models[key] = dict(meta, weights=params)
        ordered = simple(key, rows)
        limit = 1 if key=='hold' else LIMIT
        bases[key] = ordered[:limit]
        ref20[key] = sorted(ordered,key=lambda k:(-rows[k]['avg'],k))[:limit]
        for row in rows.values():
            row[key] = rank_score(row['x'],params) if params and key in row['eligible'] else None
        picks[key] = (sorted(ordered,key=lambda k:-rows[k][key])[:limit] if params else [])
    return dict(rows=rows, picks=picks, base=bases, ref20=ref20, models=models,
                id=digest(dump([PROJECT,VERSION,models]))[:16])


def hot_names(market):
    return {k for k,v in market['by'].items() if strong(len(v),len(market['all']))}


def fractional(values):
    """Expected membership if numeric ties at the seat cutoff are resolved uniformly."""
    if len(values) <= LIMIT:
        return dict.fromkeys(values,1.)
    cutoff = sorted(values.values(), reverse=True)[LIMIT-1]
    above = sum(v>cutoff for v in values.values())
    weight = (LIMIT-above)/sum(v==cutoff for v in values.values())
    return {k:1. if v>cutoff else weight for k,v in values.items() if v>=cutoff}


def verify(day, frame, market, stamp):
    """Resolve on the first close available. A new entrant outside yesterday's pool is a miss."""
    d = frame['d']
    actual = day['actual']
    if day['t'] == d and actual['top'] is None:
        by = market[d]['by']
        labels = {k:v['phase'] for k,v in frame['sector'].items()}
        check(set(by) | set(day['rows']) <= set(labels), 'T 日缺少行业分类')
        actual['top'] = sorted(by,key=lambda k:(-len(by[k]), k))[:LIMIT]
        target = fractional({k:len(v) for k,v in by.items()})
        if day['picks']['top']:
            day['ties'] = {}
            for key,metric in [('hit','top'), ('base','n'), ('ref20','avg')]:
                selected = fractional({k:r[metric] for k,r in day['rows'].items()})
                day['ties'][key] = sum(target.get(k,0)*v for k,v in selected.items())
        actual['strong'] = sorted(hot_names(market[d]))
        for key,label in PHASES.items():
            def applicable(k):
                return key != 'down' or (k in day['rows'] and 'down' in day['rows'][k]['eligible'])
            actual[key] = sorted(k for k,v in labels.items() if v==label and applicable(k))
            day['unresolved'][key] = sorted(k for k,v in labels.items() if v=='待确认' and applicable(k))
        for key in TASKS:
            if key!='hold':
                day['known'][key] = d
        day['confirmed'] = stamp
    if day['next3'][-1] == d and actual['hold'] is None:
        hot = [hot_names(market[t]) for t in day['next3']]
        actual['hold'] = sorted(k for k,r in day['rows'].items()
                                if 'hold' in r['eligible'] and sum(k in h for h in hot)>=2)
        day['known']['hold'] = d
        day['holdConfirmed'] = stamp


def compare(day,key):
    selected, ref, actual = day['picks'][key],day['base'][key],day['actual'][key]
    if not selected or actual is None:
        return None
    average = day['ref20'][key]
    check(len(selected)==len(ref)==len(average), '基准席数不符')
    missing = set(day['unresolved'].get(key,()))
    if missing.intersection(selected+ref+average):
        return {}
    hit = len(set(actual).intersection(selected))
    return dict(days=1,hit=hit,total=len(selected),base=len(set(actual).intersection(ref)),
                actual=len(actual),covered=sum(k in day['rows'] and key in day['rows'][k]['eligible']
                                             for k in actual),any=int(hit>0),
                ref20=len(set(actual).intersection(average)))


def aggregate(days,key):
    counts = dict.fromkeys(('days','hit','total','base','actual','covered','any','ref20','invalid'),0)
    for day in days:
        row = compare(day,key)
        if row is None:
            continue
        if not row:
            counts['invalid'] += 1
        for k,value in row.items():
            counts[k] += value
    if key=='top':
        counts['ties'] = {k:round(sum(day['ties'][k] for day in days if day.get('ties')),2)
                          for k in ('hit','base','ref20')}
    return counts


def review(store, stamp):
    """Only forward events can enter the research review. No production switches."""
    from phase_learning import _review
    for key in TASKS:
        rows = [compare(day,key) for _,day in sorted(store['days'].items()) if day['forward']]
        rows = [r for r in rows if r]
        last = store['reviews'][key]
        start = last[-1]['days']+20 if last else 60
        for n in range(start,len(rows)+1,20):
            window = rows[n-60:n]
            refs = ['base','ref20']
            results = [_review([(r[k]-r['hit'])/r['total'] for r in window]) for k in refs]
            last.append(dict(days=n, stamp=stamp, passed=all(t[0] for t in results),
                             upper=[t[1] for t in results], digest=digest(dump(window))))


def money_test(day):
    # Point-in-time comparison on the fixed intersection of D with valid net and share data.
    rows = day['rows']
    keys = [k for k,r in rows.items() if r['money'] is not None and r['flow'] is not None]
    if not day['forward'] or len(keys)<6:
        return None
    order = sorted(keys,key=lambda k:(-rows[k]['n'],k))
    ranks = [sorted(keys,key=lambda k:(-rows[k][metric],k)) for metric in ('money','flow')]
    pick = sorted(order,key=lambda k:sum(s.index(k) for s in ranks))[:3]
    actual = day['actual']['top']
    return dict(picks=pick,base=order[:3],n=len(order),
                hit=None if actual is None else len(set(pick)&set(actual)),
                ref=None if actual is None else len(set(order[:3])&set(actual)))


def earnings(days, risk, d, stamp):
    """Ablation with identical maturity, input universe and zero threshold across four arms."""
    import cycle_profit as cp
    def inputs(r):
        return [r['code'], r['name'], r['rank'], r['sector'], r['stock']]
    train = {s:dict(forecast=[inputs(r) for r in day['risk']['rows']],
                    outcomes=day['risk']['outcomes']) for s,day in days.items() if s<d}
    stats, meta = cp.fit(train,d,stamp)
    predictions = {}
    for r in risk['rows']:
        _, _, rank, sector, stock = inputs(r)
        base, joint = cp.predict(stats,rank,sector,stock)[:2]
        if base is None:
            continue
        glob, seat, a, b, _ = cp.keys(rank,sector,stock)
        def shrunk(key, prior, weight):
            total,n,_ = stats.get(key,(0,0,0))
            return (total+weight*prior)/(n+weight)
        rank_mean = shrunk(seat,stats[glob][0]/stats[glob][1],5)
        predictions[r['code']] = dict(rank=base,sector=round(shrunk(a,rank_mean,12)),
                                      stock=round(shrunk(b,rank_mean,12)),joint=joint)
    return dict(model=meta, predictions=predictions)


def compare_earnings(days,both):
    total = dict.fromkeys(('days','n','fills','all','rank','sector','stock','joint'),0)
    for day in days:
        seen = False
        for r in day['risk']['rows']:
            c = r['code']
            estimates = day['ablation']['predictions'].get(c)
            receipt = day['risk']['outcomes'].get(c,{})
            if not estimates or (both and r['rank'] not in (1,2)) or receipt.get('status') not in ('NO_FILL','SETTLED'):
                continue
            seen = True
            total['n'] += 1
            if receipt['status']=='SETTLED':
                total['fills'] += 1
                total['all'] += receipt['net']
                for k,estimate in estimates.items():
                    if estimate >= 0:
                        total[k] += receipt['net']
        total['days'] += int(seen)
    return total


def seal(day):
    return digest(dump({k:day[k] for k in ('d','t','next3','created','forward','source','board',
                                            'rows','models','id','picks','base','ref20','ablation')}))


def update(store, frames, events, market, funds, profit, source, now, clock=None):
    import turn_risk
    if not store:
        store.update(project=PROJECT,version=VERSION,days={},reviews={k:[] for k in TASKS})
    check(store['project']==PROJECT and store['version']==VERSION,'研究系统或版本不符')
    days, ordered = store['days'], sorted(events)
    check(sorted(days)==ordered[:len(days)] and sorted(profit)==ordered,'研究日期断档')
    check([f['d'] for f in frames]==ordered[len(days):],'新信号日期不符')
    stamp = now.astimezone(CN).isoformat(timespec='seconds')
    cal = sorted(market)
    for d,day in sorted(days.items()):
        check(day['seal']==seal(day) and day['board']==events[d]['inputs']
              and day['created'] <= stamp,'已冻结预测变化')
        turn_risk.settle(day['risk'],profit[d],stamp)
    for frame in frames:
        d = frame['d']
        event = events[d]
        t = event['t']
        check(event['next3'][0]==t and len(event['next3'])==3 and
              (not days or days[max(days)]['t']==d),'T 时间错位')
        for s in sorted(days)[-3:]:
            verify(days[s],frame,market,stamp)
        i = cal.index(d)
        dates = cal[i-19:i+1]
        rows = features(event, frame, {s:market[s] for s in dates})
        day = forecast(days,d,rows)
        risk = turn_risk.freeze(store,d,frame,event,profit[d],rows,stamp)
        day['ablation'] = earnings(days,risk,d,stamp)
        for name,row in rows.items():
            row['money'], row['flow'] = money_reference(funds,dates,name)
        finished = (clock() if clock else now).astimezone(CN)
        stamp = finished.isoformat(timespec='seconds')
        point = finished.strftime('%Y%m%d%H%M')
        check(d+'1500'<=point and event['created']<=stamp and profit[d]['created']<=stamp, '收盘时间异常')
        forward = bool(d==ordered[-1] and event['forward'] and frame['forward'] and
                       profit[d]['forward'] and point<t+'0915')
        turn_risk.settle(risk,profit[d],stamp)
        day.update(d=d,t=t,next3=event['next3'],created=stamp,board=event['inputs'],forward=forward,
                   source=source,actual=dict.fromkeys(TASKS),unresolved={},known={},risk=risk)
        day['seal'] = seal(day)
        days[d] = day
    review(store,stamp)


def public(store):
    import turn_risk
    records, money = [], []
    for d,day in sorted(store['days'].items()):
        record = {k:day[k] for k in ('d','t','created','id','forward','actual','unresolved','picks','base','ref20')}
        record['trained'] = {k:v['days'] for k,v in day['models'].items()}
        record['rows'] = [{k:v for k,v in row.items() if k not in ('eligible','x','avg','change')}
                          for _,row in sorted(day['rows'].items(),key=lambda pair:(-pair[1]['n'],pair[0]))]
        record['fundTest'] = money_test(day)
        if record['fundTest'] and record['fundTest']['hit'] is not None:
            money.append(record['fundTest'])
        records.append(record)
    scores = {label:{k:aggregate([r for r in store['days'].values() if r['forward']==fw],k)
                     for k in TASKS} for label,fw in [('history',False),('forward',True)]}
    ablation = {}
    for label,fw in [('history',False),('forward',True)]:
        sample = [r for r in store['days'].values() if r['forward']==fw]
        ablation[label] = dict(all=compare_earnings(sample,False),both=compare_earnings(sample,True))
    last = records[-1]
    return dict(version=VERSION, d=last['d'], t=last['t'], forward=last['forward'], created=last['created'],
                days=records, scores=scores, reviews={k:v[-1] if v else None for k,v in store['reviews'].items()},
                funds=dict(days=len(money),hit=sum(v['hit'] for v in money),base=sum(v['ref'] for v in money)),
                risk=turn_risk.public(store),ablation=ablation)
