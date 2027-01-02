"""Point-in-time D and T research. Inputs are validated by the target adapter."""
from collections import defaultdict
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from statistics import mean
import hashlib, json, math, random

CN=timezone(timedelta(hours=8))
PROJECT="DC20-FULL"
VERSION="0.3"
TRACKS=("sector","stock","sector_rt","stock_rt")
EXPANDING=("启动","加速","高潮")
def check(ok,msg):
    if not ok: raise ValueError(msg)

def dump(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()

def digest(x):
    return hashlib.sha256(x).hexdigest()

def strong(n,m):
    return n>=3 and n*20>=m

def cycle(h):
    """21 points (previous 20 and D). Recompute denominators after removing the code."""
    n,m,added=h[-1]
    prev=h[:-1]
    p=(sum(x[0] for x in prev)+.5)/(sum(x[1] for x in prev)+1)
    var=max(1,m*p*(1-p),sum((a-p*b)**2 for a,b,_ in prev)/20)
    z=(n-m*p)/math.sqrt(var)
    s=n/m
    v=[a/b for a,b,_ in prev]
    hot=[strong(a,b) for a,b,_ in prev]
    recent=any(hot[-3:])
    if n>=6 and s>=.1 and z>=2 and added>=3:return '高潮'
    if (strong(n,m) and recent and added>=2 and s>v[-1] and s>1.25*sum(v[-3:])/3+1e-12
            and sum(v[-2:])+s>sum(v[-5:-2])+1e-12):return '加速'
    if strong(n,m) and not recent and z>=1 and added>=2:return '启动'
    if any(hot[-5:]) and not hot[-1] and not strong(n,m) and (v[-1]+s)/2<=.4*max(v[-5:])+1e-12:return '退潮'
    if recent and s<=.7*max(v[-3:])+1e-12 and s<v[-1] and n<prev[-1][0]:return '减速'
    return '待确认'

def history(win,k,exclude=None):
    prior=set()
    out=[]
    for day in win:
        codes=day['by'].get(k,set())-{exclude}
        market=len(day['all'])-int(exclude in day['all'])
        check(market>0,'缺少市场分母')
        out.append((len(codes),market,len(codes-prior)))
        prior=codes
    return out

def factors(win,rows):
    """Return only D-visible fields. The presentation rank never enters x."""
    check(len(win)>=23,'不足 23 个有效交易日')
    sectors=[];stocks=[]
    for k in sorted(set().union(*(d['by'] for d in win[-5:]))):
        h=history(win[-21:],k)
        n,m,added=h[-1]
        if not n and sum(a for a,b,_ in h[-5:])<3:continue
        hot=[int(strong(a,b)) for a,b,_ in h[-20:]]
        s=[a/b for a,b,_ in h[-20:]]
        recent=sum(hot[-5:])
        route='延续观察' if recent else ('回流观察' if sum(hot) else '冷启动观察')
        # A small prior avoids 0 / 1 baselines in sparse industries.
        f=[min(1,n/10),min(1,s[-1]*8),min(1,mean(s[-5:])*12),min(1,mean(s)*15),
           sum(hot)/20,recent/5,min(1,added/6),min(1,m/100)]
        sectors.append(dict(id=k,n=n,share=round(n/m,6),phase=cycle(h),route=route,
                            base=round((sum(hot)+.5)/21,7),x=[round(v,5) for v in f]))
    for r in rows:
        k,c=r['industry'],r['code']
        stage=int(r['stage']);base=float(r['promotion_prob'])
        check(stage in (2,3) and 0<=base<=1 and c in win[-1]['by'].get(k,()),'全池候选与市场不一致')
        peer=[d['by'].get(k,set())-{c} for d in win[-6:]]
        keep=len(peer[-2]&peer[-1]);fresh=len(peer[-1]-set.union(*peer[:-1]))
        returned=len(peer[-1])-fresh-keep
        h=history(win[-21:],k,c)
        consistent=all(c in d['all'] for d in win[-stage:]) and c not in win[-stage-1]['all']
        prior=sum(c in d['all'] for d in win[-stage-20:-stage])
        a=win[-1]['amt'].get(c,0);b=win[-2]['amt'].get(c,0)
        ratio=a/b if a and b else None
        state=('回流' if prior else '窗口首轮')+'·'+('量缺失' if not ratio else '放量' if ratio>=1.25 else '缩量' if ratio<=.8 else '平量')
        if not consistent:state='连板待核'
        f=[stage-2,int(not consistent),min(1,prior/3) if consistent else 0,max(-1,min(1,math.log(ratio))) if ratio else 0,int(not ratio),
           min(1,keep/3),min(1,returned/3),min(1,fresh/5),min(1,h[-1][0]/h[-1][1]*8)]
        stocks.append(dict(id=c,industry=k,name=r['name'],rank=r['rank'],phase=state,peer=cycle(h),
                           keep=keep,returned=returned,fresh=fresh,base=round(base,7),x=[round(v,5) for v in f]))
    return dict(sector=sorted(sectors,key=lambda r:(-r['n'],r['id'])),
                stock=sorted(stocks,key=lambda r:(r['rank'] or 100000,r['id'])))

def logit(p):
    v=max(.001,min(.999,p))
    return math.log(v/(1-v))

def sigmoid(x):
    return 1/(1+math.exp(-max(-30,min(x,30))))

def train(groups):
    """Fixed L2 logistic residual on top of a pre-existing baseline. Each date weighs one."""
    n=sum(len(g) for g in groups)
    meta=dict(n=n,trainedDays=len(groups),coef=[],intercept=0)
    if len(groups)<20 or n<80:return meta
    pts=[(logit(r['base']),r['x'],r['y'],1/len(g)) for g in groups for r in g]
    if len({r[2] for r in pts})<2:return meta
    b=[0.]*len(pts[0][1]);a=0.
    # Lipschitz bound for x in [-1,1], average of per-day losses.
    step=1/(.25*(len(b)+1)+.035)
    for _ in range(32):
        grad=[0.]*len(b);inter=0.
        for off,x,y,w in pts:
            e=(sigmoid(off+a+sum(v*t for v,t in zip(x,b)))-y)*w
            inter+=e
            for j,v in enumerate(x):grad[j]+=e*v
        a-=step*(inter/len(groups)+.01*a)
        b=[v-step*(z/len(groups)+.035*v) for z,v in zip(grad,b)]
    return dict(meta,coef=[round(v,9) for v in b],intercept=round(a,9))

def score(model,r):
    if not model['coef']:return None
    check(len(model['coef'])==len(r['x']),'特征版本变化')
    return round(sigmoid(logit(r['base'])+model['intercept']+sum(v*w for v,w in zip(r['x'],model['coef']))),7)

def gate(deltas):
    """Entry/review every 20 paired days starting at 60, never on backtests."""
    n=len(deltas);window=deltas[-60:]
    out={'days':n,'delta':round(mean(window),7) if window else None,
         'active':False,'checkDays':0,'upper':None}
    if n<60:return out
    to=n-n%20;w=deltas[to-60:to];rng=random.Random(3472)
    sums=[sum(w[i:i+5]) for i in range(56)]
    high=sorted(sum(rng.choices(sums,k=12))/60 for _ in range(2000))[1949]
    ok=high<0 and sum(w[:30])<0 and sum(w[30:])<0 and sum(w)-min(w)<0
    out.update(active=ok,checkDays=to,upper=round(high,7))
    return out

def same_clock(groups,dates):
    """Only earlier matured outcomes in the identical stock/sector state and half-hour."""
    pools=defaultdict(list)
    for d in dates:
        points=defaultdict(list)
        for row in groups[d]:
            if row.get('slot'):points[row['slot']].append(row['y'])
        for slot,outcomes in points.items():
            pools[slot].append(mean(outcomes))
    # Shrink toward 1/2 with one day of weight. Count dates rather than securities.
    return {k:dict(days=len(v),rate=round((sum(v)+.5)/(len(v)+1),7)) for k,v in pools.items() if len(v)>=10}

def rt_eligible(event,asof=None):
    """Only a fully reconciled T session may enter any intraday learning track."""
    from adapter import POINTS
    try:
        if event['forward'] is not True:return False
        day=event['t'];ticks=event['ticks'];review=event['review'];night=event['nightly']
        if (not isinstance(ticks,dict) or set(ticks)!=set(POINTS)
                or review['date']!=day or review['time']!='16:00'
                or review['complete'] is not True or review['match'] is not True
                or review['missing']!=[] or review['covered']!=len(POINTS)
                or night['matched'] is not True or night['review_received'] is not True
                or night['covered']!=len(POINTS) or not ticks['15:00']['closing']):return False
        received=datetime.fromisoformat(review['received'])
        checked=datetime.fromisoformat(night['checked'])
        if received.tzinfo is None or checked.tzinfo is None or checked<received:return False
        received=received.astimezone(CN)
        if received.strftime('%Y%m%d')!=day or received.hour<16:return False
        if asof is not None:
            cutoff=datetime.fromisoformat(asof) if isinstance(asof,str) else asof
            if cutoff.tzinfo is None:cutoff=cutoff.replace(tzinfo=CN)
            if checked>cutoff:return False
        for point,snap in ticks.items():
            kind={'11:30':'午休','15:00':'收盘'}.get(point,'盘中')
            if snap['date']!=day or snap['time']!=point or snap['kind']!=kind:return False
            if not snap['sector_rt'] and not snap['stock_rt']:return False
            for key in ('sector_rt','stock_rt'):
                if not isinstance(snap[key],list) or any(r['point']!=point for r in snap[key]):return False
        return True
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return False

def learn(state,asof,now):
    """Use labels actually confirmed by this run. No current/future target."""
    groups={k:defaultdict(list) for k in TRACKS}
    tests={k:defaultdict(list) for k in TRACKS}
    for day in sorted(state['days']):
        event=state['days'][day]
        if event['t']>asof:continue
        admitted=rt_eligible(event,now)
        for model in TRACKS:
            if model.endswith('_rt') and not admitted:continue
            items=event.get(model,[]) if not model.endswith('_rt') else [
                r for snap in event['ticks'].values() if snap['kind'] in ('盘中','午休') for r in snap[model]]
            for r in items:
                y=r.get('y')
                if y is None or r['confirmed']>now:continue
                groups[model][day].append(r)
                target=r.get('ref') if model.endswith('_rt') else r['base']
                if ((event['forward'] or model.endswith('_rt')) and r.get('score') is not None and target is not None):
                    tests[model][day].append((r.get('point','close'),(r['score']-y)**2-(target-y)**2))
    out={}
    for k in TRACKS:
        dates=sorted(groups[k])[-180:]
        fit=train([groups[k][d] for d in dates])
        def day_error(items):
            errors=defaultdict(list)
            for point,loss in items:errors[point].append(loss)
            return mean(mean(v) for v in errors.values())
        fit.update(gate([day_error(tests[k][d]) for d in sorted(tests[k])]))
        if k.endswith('_rt'):fit['rates']=same_clock(groups[k],dates)
        fit['through']=dates[-1] if dates else None
        fit['id']=digest(dump([PROJECT,VERSION,k,fit]))[:16]
        out[k]=fit
    return out

def verify(state,market,book,stamp):
    """Never turn a missing label, suspended security or pending exit into a miss."""
    for d,event in state['days'].items():
        t=event['t']
        if t not in market or t>book['asof']:continue
        day=market[t];by=day['by']
        receipts=book['index']
        for r in event['stock']:
            row=receipts.get((d,r['id']))
            if not row:continue
            status=row['state']
            if status not in ('SETTLED','NO_FILL'):
                check('ledger' not in r and status in ('PENDING','UNKNOWN'),'账本状态回退')
                continue
            check(t<=row['known_date']<=book['asof'],'结算记录未成熟')
            ledger=dict(status=status,known=row['known_date'])
            if status=='SETTLED':
                q=row['shares']
                buy,sell=[int(Decimal(str(row[f]))*100) for f in ('entry_price','exit_price')]
                check(type(q)==int and q>0 and q%100==0 and 0<buy*q==row['notional_fen']<=10000000 and
                      sell>0 and row['scheduled_exit']<=row['exit_date']<=row['known_date'],'账本成交或日期异常')
                fee=(buy*q*45+5000)//10000
                check(row['fee_fen']==fee and (sell-buy)*q-fee==row['net_fen'],'账本净额未通过')
                ledger.update(net_fen=row['net_fen'])
            else:check(row['net_fen'] is None,'未买记录含收益')
            check(r.get('ledger',ledger)==ledger,'已结算账本修订，需复核')
            r['ledger']=ledger
        for key in TRACKS:
            records=event.get(key,[]) if not key.endswith('_rt') else [
                r for snap in event['ticks'].values() if snap['kind'] in ('盘中','午休') for r in snap[key]]
            for r in records:
                if key.startswith('stock'):
                    row=receipts.get((d,r['id']))
                    if not row or type(row.get('promoted'))!=bool:
                        check('y' not in r,'已验证晋级记录丢失')
                        continue
                    y=int(row['promoted'])
                    check(y==int(r['id'] in day['all']),'晋级与涨停档案不符')
                else:
                    y=int(strong(len(by.get(r['id'],())),len(day['all'])))
                check(r.get('y',y)==y,'已验证标签修订，需复核')
                if 'y' not in r:r.update(y=y,confirmed=stamp)
        if event['end3'] in market and event['end3']<=book['asof'] and all(s in market for s in event['next3']):
            for r in event['sector']:
                hot=[int(strong(len(market[s]['by'].get(r['id'],())),len(market[s]['all']))) for s in event['next3']]
                paired=int(hot[0] and sum(hot)>=2)
                result={'strong':hot,'sustained':int(sum(hot)>=2),
                        'new_and_sustained':paired if r['route'] in ('回流观察','冷启动观察') else 0,
                        'label_revision':2}
                # Accept only an exact v1 result on the same three verified observations.
                legacy=dict(strong=hot,sustained=int(sum(hot)>=2),new_and_sustained=paired)
                check(r.get('three',result) in (result,legacy),'三日核验变更')
                r['three']=result

def close_cycle(state,book,market,calendar,now,source):
    stamp=now.isoformat(timespec='seconds');d=book['asof']
    check(d<=now.strftime('%Y%m%d') and (d<now.strftime('%Y%m%d') or now.hour>=15),'收盘前拒绝当日标签')
    check(state['project']==PROJECT and state['version']==VERSION,'存档跨系统或版本冲突')
    check(not state['days'] or d>=max(state['days']),'源数据回退')
    events=state['days'];days=sorted(market)
    check(days==calendar[calendar.index(days[0]):calendar.index(d)+1],'市场交易日缺口')
    check(len(days)>22,'市场历史不足')
    signals=[s for s in days[22:] if s in book['dates']]
    check(signals and signals[-1]==d,'缺当日全池榜')
    for s in signals:
        j=calendar.index(s); nxt=calendar[j+1:j+4]
        window=[market[x] for x in calendar[j-22:j+1]]
        inputs=['code','name','industry','stage','rank','promotion_prob']
        fingerprint=digest(dump([book['dates'][s]['t'],[v['sha'] for v in window],
                                 sorted([[r[f] for f in inputs] for r in book['rows'].get(s,[])])]))
        if s in events:
            check(fingerprint==events[s]['inputs'] and nxt==events[s]['next3'],'既有预测输入发生修订，禁止覆盖')
            continue
        check(len(nxt)==3 and book['dates'][s]['t']==nxt[0],'未来交易日历不足或冲突')
        meta=book['dates'][s]
        cutoff=datetime.strptime(nxt[0]+'0915','%Y%m%d%H%M').replace(tzinfo=CN)
        recorded=datetime.fromisoformat(meta['recorded']) if meta['recorded'] else None
        check(all(v['known']<=stamp for v in window) and (not recorded or recorded<=now),'归档时间晚于当前时刻')
        forward=bool(s==d and meta['forward'] is True and recorded and now<cutoff)
        event=dict(d=s,t=nxt[0],next3=nxt,end3=nxt[2],created=stamp,source=source,ticks={},forward=forward,inputs=fingerprint)
        event.update(factors(window,book['rows'].get(s,[])))
        events[s]=event
    verify(state,market,book,stamp)
    today=events[d]
    if 'models' not in today:
        models=learn(state,d,stamp)
        today['models']=models
        for key in ('stock','sector'):
            for r in today[key]:
                r['score']=score(models[key],r)
                r['use']=r['score'] if models[key]['active'] and r['score'] is not None else r['base']
    return today

def empty():
    return dict(project=PROJECT,version=VERSION,days={})
