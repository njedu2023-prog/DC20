"""Frozen after-close policy for research. No broker or market access."""
import json,math
from pathlib import Path
def ratio(a,b):
    if a is None or b is None or b<=0 or not math.isfinite(a+b):return None
    return a/b
def log(x):
    return math.log(x) if x is not None and x>0 else None
def log1(x):
    return math.log1p(x) if x is not None and x>=0 else None
def double(a,b):
    return a*b if a is not None and b is not None else None
def minute(n):
    if not n or not math.isfinite(n):return None
    h=int(n)//10000;m=int(n)//100%100
    if not (9<=h<=15 and m<60):return None
    return (h*60+m-570-(90 if h>=13 else 0))/240
def features(row):
    p,o,h,l,c,up=[int(row[k]) for k in ('prev','entry','high','low','close','limit')]
    if not (p>0 and 0<l<=min(c,o)<=max(c,o)<=h<=up and int(row['stage']) in (2,3)):
        raise ValueError('invalid OHLC or stage')
    x=[o/p-1,c/o-1,c/p-1,h/o-1,l/o-1,(c-l)/max(h-l,1),h/c-1,(h-l)/p,
       float(c==up),float(h==up),float(int(row['stage'])==3),math.log(c)]
    def read(k):
        a=row.get(k)
        return float(a) if a is not None and a!='' and math.isfinite(float(a)) else None
    d,t,vd,vt,td,tt,auc,aq,fd,tf,do,to,first,last=map(read,
        'd_amount t_amount d_vol t_vol d_turn t_turn t_auction t_auction_vol d_fd t_fd d_opens t_opens d_first d_last'.split())
    # amount in thousands of yuan, volume in lots. All references end with T.
    vwap=ratio(double(t,1000),vt)
    above=log(ratio(c,vwap))
    volume=log(ratio(vt,vd))
    cash=log(ratio(t,d))
    auction=log(ratio(auc,double(t,1000)))
    strength=log1(ratio(fd,double(d,1000)))
    flows=[log(t),cash,volume,log1(tt),log(ratio(tt,td)),log(auc),auction,log(ratio(aq,double(vt,100))),
        above,strength,minute(first),minute(last),log1(do),log1(ratio(tf,double(t,1000))) if c==up else 0.,
        log1(to) if c==up else 0.,double(above,volume),double(cash,c/o-1),double(auction,o/p-1),
        double(strength,c/o-1),double(above,(c-l)/max(h-l,1)),double(log1(tt),c/o-1)]
    def money(day,kind,amount):
        return ratio(double(read(day+'_'+kind),10.),amount)
    dn,tn=money('d','net_mf_amount',d),money('t','net_mf_amount',t)
    dl,tl=money('d','large_net',d),money('t','large_net',t)
    def sub(a,b):return a-b if a is not None and b is not None else None
    return x+flows+[dn,tn,dl,tl,sub(tn,dn),sub(tl,dl),sub(tl,tn),
        double(tn,volume),double(tl,above),double(tl,c/o-1),double(tn,auction),
        double(tn,tl),double(tl,log1(tt)),double(tn,(c-l)/max(h-l,1))]
def stamp(k):
    return '%02d:%02d'%divmod(570+k,60)
def at_price(c,k):
    return min((c*110+50)//100-1,max((c*90+50)//100+1,(c*(100+k)+50)//100))
def make(row,model):
    x=features(row)[:len(model['mid'])]
    if len(x)!=len(model['mid']):raise ValueError('schema')
    z=[max(-4,min(4,((v if v is not None else mid)-mean)/sd))
        for v,mid,mean,sd in zip(x,model['mid'],model['mean'],model['sd'],strict=True)]
    z+=[1.,float(int(row.get('rank') or 0) in (1,2))]
    def dot(coef):return sum(a*b for a,b in zip(z,coef,strict=True))
    def merit(item):
        return dot(item[1])-(model['hurdle'] if item[0][2] else 0)
    action,score,fill,edge=max(model['items'],key=merit)
    a,b,c,e,k1,k2,k3=action
    ref=int(row['close'])
    return dict(code=row['code'],close=ref/100,a=stamp(a),b=stamp(b),c=stamp(c) if c else None,end=stamp(e) if c else None,
        p1=at_price(ref,k1)/100,p2=at_price(ref,k2)/100,p3=at_price(ref,k3)/100 if c else None,
        prob=round(100*max(0.,min(1.,dot(fill))),2),edge=round(dot(edge)*100,4))
def load():
    return json.loads(Path(__file__).with_name('policy.json').read_text(encoding='utf-8'))
