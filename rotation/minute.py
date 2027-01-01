"""Completed 30-minute bars only. Raw quotes and credentials stay in runner memory."""
from collections import Counter,defaultdict
from datetime import datetime,timedelta
import json,math,os,re,time,urllib.request
from engine import CN,check,score
from adapter import nowcn,POINTS

class Reject(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):
        raise ValueError('禁止重定向')

def tushare(api,params,fields=''):
    token=os.environ.get('TUSHARE_TOKEN','')
    check(re.fullmatch('[A-Za-z0-9_-]{32,256}',token),'分钟凭据不可用')
    payload=json.dumps(dict(api_name=api,params=params,fields=fields,token=token)).encode()
    request=urllib.request.Request('https://api.tushare.pro',payload,{'Content-Type':'application/json'})
    try:
        with urllib.request.build_opener(Reject()).open(request,timeout=12) as f:b=f.read(6000001)
        check(len(b)<=6000000 and token.encode() not in b,'响应异常')
        obj=json.loads(b);check(obj.get('code')==0,'接口拒绝')
        h=obj['data']['fields']
        check(len(h)==len(set(h)),'字段异常')
        return [dict(zip(h,row,strict=True)) for row in obj['data']['items']]
    except Exception:
        raise ValueError(api+' 请求未取到有效数据') from None

def collect(members,day,query=tushare,clock=nowcn,wait=time.sleep):
    codes=sorted(members);limits={};bars=[]
    try:
        rows=query('stk_limit',{'trade_date':day},'trade_date,ts_code,up_limit,pre_close')
        for r in rows:
            c=r['ts_code']
            if c not in members or r.get('trade_date')!=day:continue
            u=float(r.get('up_limit') or 0);v=float(r.get('pre_close') or 0)
            if 0<v<u and math.isfinite(u) and c not in limits:limits[c]=(v,u)
    except (ValueError,TypeError,KeyError):
        limits={}
    for j in range(0,len(codes),250):
        wait(1.5)
        batch=codes[j:j+250]
        items=query('rt_min',dict(ts_code=','.join(batch),freq='30MIN'))
        arrival=clock()
        for r in items:
            c=r.get('ts_code') or r.get('code')
            check(c in batch and not (r.get('ts_code') and r.get('code') and r['code']!=c),'分钟代码不匹配')
            bars.append((c,r,arrival))
    return limits,bars

def aligned(bars,members,now,tm):
    check(tm in POINTS,'非法半小时时点')
    expected=now.replace(hour=int(tm[:2]),minute=int(tm[-2:]),second=0,microsecond=0)
    check(expected<=now<expected+timedelta(minutes=30),'错过指定闭合时段')
    matrix=defaultdict(dict)
    for c,r,received in bars:
        if c not in members or str(r.get('freq','30MIN')).upper()!='30MIN':continue
        try:
            ts=datetime.fromisoformat(str(r['time']))
            ts=ts.replace(tzinfo=CN) if ts.tzinfo is None else ts.astimezone(CN)
            a,b,h,l,v,amount=(float(r[x]) for x in ('open','close','high','low','vol','amount'))
        except (ValueError,TypeError,KeyError):continue
        if (ts!=expected or ts>received or received>now or
            not all(map(math.isfinite,(a,b,h,l,v,amount))) or not (0<l<=a<=h and l<=b<=h and v>0 and amount>0)):continue
        group=matrix[tm]
        check(c not in group or group[c][0]==b,'同一分钟报价冲突')
        group.setdefault(c,(b,received))
    valid=[tm for tm,g in matrix.items() if len(g)>=.8*len(members)]
    check(valid,'无覆盖八成的同一闭合分钟')
    return max(valid),matrix[max(valid)]

def update(event,members,closes,limits,bars,now,kind,point):
    day=now.strftime('%Y%m%d')
    check(event['t']==day and event['forward'],'没有盘前封存的全池信号')
    check(kind in ('盘中','午休','收盘'),'非交易时段')
    tm,matched=aligned(bars,members,now,point)
    if tm=='11:30':kind='午休'
    if tm=='15:00':kind='收盘'
    if event['ticks'] and tm<=max(event['ticks']):return False
    groups=defaultdict(set);ident={};breadth={}
    for c,k in members.items():
        groups[k].add(c)
        if c not in matched:continue
        b=matched[c][0]
        ref,u=limits.get(c,(closes.get(c),None))
        if not ref or (u and b>u+.0001):continue
        ident[c]=b/ref-1
        if u:breadth[c]=max(0,(u-b)/u)
    check(len(ident)>=len(members)*.8,'可比行情覆盖不足')
    hit=len(ident);stamp=now.isoformat(timespec='seconds')
    snap=dict(date=day,time=tm,kind=kind,hit=hit,total=len(members),received=stamp,
              first=min(v[1] for v in matched.values()).isoformat(timespec='seconds'),
              reference=len(breadth),stock_rt=[],sector_rt=[])
    for key in ('stock','sector'):
        rt=key+'_rt';model=event['models'][rt]
        for row in event[key]:
            ident_key=row['id'];k=row.get('industry',ident_key)
            pool=groups[k]-{ident_key};peers=[ident[c] for c in sorted(pool) if c in ident]
            enough=len(peers)>=max(5,.8*len(pool))
            width=round(sum(x>0 for x in peers)/len(peers),3) if enough else None
            high=round(sum(x>=.03 for x in peers)/len(peers),3) if enough else None
            x=[width or 0,high or 0,int(not enough),int(tm<='10:30'),int(tm>='13:00'),int(tm>='14:30')]
            if key=='stock':
                if ident_key not in ident:continue
                ret=ident[ident_key];gap=breadth.get(ident_key)
                live=('涨停价' if gap==0 else '距板≤3%' if gap is not None and gap<=.03
                      else '涨幅≥3%' if ret>=.03 else '上涨' if ret>0 else '平盘' if ret==0 else '下跌')
                # Quantized market features only. No raw licensed prices in the public channel.
                category='unknown' if gap is None else ('limit' if gap==0 else 'below')
                x+= [min(1,max(-1,round(ret*10,1))),int(gap is None),int(gap==0),min(1,round((gap or 0)*10,1))]
            else:
                if not enough:continue
                live='广泛走强' if width>=.7 else '多数走弱' if width<=.3 else '分化'
                category=live
            slot=tm+'/'+category
            ref=model.get('rates',{}).get(slot,{}).get('rate') if kind!='收盘' and category!='unknown' else None
            obs=dict(id=ident_key,point=tm,x=x,base=row['use'],live=live,breadth=width,slot=slot,ref=ref)
            obs['score']=score(model,obs) if kind in ('盘中','午休') else None
            obs['use']=obs['score'] if model.get('active') and obs['score'] is not None and ref is not None else ref
            snap[rt].append(obs)
    check(snap['stock_rt'] or snap['sector_rt'],'没有可用板块或个股')
    if tm=='15:00':snap['closing']=signature({c:v[0] for c,v in matched.items()})
    event['ticks'][tm]=snap
    return True

def signature(values):
    from engine import digest,dump
    return digest(dump(sorted((c,round(price,4)) for c,price in values.items())))

def review(event,members,now,query=tushare):
    """Independent post-close check against the T daily file. No invented 16:00 candle."""
    day=now.strftime('%Y%m%d')
    check(day==event['t'] and now.hour>=16,'盘后复核时间无效')
    previous=event.get('review',{})
    if previous.get('complete') and previous.get('match') is True and not previous['missing']:return True
    ticks=event['ticks']
    missing=[pt for pt in POINTS if pt not in ticks]
    data=dict(date=day,time='16:00',received=now.isoformat(timespec='seconds'),missing=missing,
              covered=len(POINTS)-len(missing),complete=False,match=None)
    try:
        rows=query('daily',dict(trade_date=day),'trade_date,ts_code,close,vol')
        valid={}
        for r in rows:
            c=r['ts_code']
            if c not in members or r.get('trade_date')!=day or float(r.get('vol') or 0)<=0:continue
            price=float(r['close'])
            check(c not in valid and math.isfinite(price) and price>0,'重复或无效收盘价')
            valid[c]=price
        check(len(valid)>=len(members)*.8,'盘后日线未齐')
        data.update(daily=len(valid))
        if '15:00' in ticks:
            same=signature(valid)==ticks['15:00']['closing']
            data.update(match=same,result='收盘价及样本一致' if same else '收盘价或覆盖有差异，待核')
        else:data['result']='取得盘后日线，缺少 15:00 快照，不回填'
    except (ValueError,KeyError,TypeError,TimeoutError):
        data['result']='日线未齐或不可用，等待晚间复验'
    data['complete']=data['match'] is True and not missing
    if previous and not data['complete'] and previous.get('daily') and not data.get('daily'):return False
    event['review']=data
    return data['complete'] and data['match'] is True and not missing
