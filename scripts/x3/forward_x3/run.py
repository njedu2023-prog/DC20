"""Offline X3 D-night computation only. No network, seat decisions, or outcomes."""
from pathlib import Path
import sys, io, csv, json, math, re, hashlib, argparse, datetime as dt
from types import SimpleNamespace
DATA_ERRORS=(AssertionError,ValueError,TypeError,KeyError,IndexError,OSError,OverflowError,csv.Error,AttributeError)
sys.dont_write_bytecode=True
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
if __package__:
    from . import frozen as F
else:
    import frozen as F

HERE=Path(__file__).resolve().parent
SEED=HERE/'seed'
TZ=dt.timezone(dt.timedelta(hours=8))
KEY=['d','code']
BASE=['stock','cycle','link','night']
MIN=['intra_d_'+f for f in F.MAPPING.values()]
LINK=['peer_link_'+f for f in sorted(F.FIELDS)]
OHLCV=['open','high','low','close','pre_close','vol']
RULE=re.compile(r'(?:60[0135]\d{3}\.SH|00[0123]\d{3}\.SZ)')
CAPS=['trade_date','ts_code','name','limit_times','first_time','last_time','amount','fd_amount','turnover_ratio','open_times','close']
OUTPUT=KEY+['stage','eligible','flag',*BASE,'verified','reason']
def require(ok,message):
    if not ok:raise ValueError(message)
def sha(b):return hashlib.sha256(b).hexdigest()
def normalize(a,fmt=None):
    # Reproduce research-stage serialization, including pandas' default parser and ties.
    return pd.read_csv(io.StringIO(a.to_csv(index=False,float_format=fmt)))
def frame(raw,d,basic=False):
    a=pd.read_csv(io.BytesIO(raw),float_precision='round_trip')
    require(a.ts_code.is_unique and a.ts_code.notna().all(),f'duplicate or missing code {d}')
    if not basic or 'trade_date' in a:require(a.trade_date.eq(d).all(),f'wrong day {d}')
    return a

def daily(raw,d):
    a=frame(raw,d)
    a=a.loc[a.ts_code.str.fullmatch(RULE),['trade_date','ts_code',*OHLCV]]
    a=a[(a[OHLCV]>0).all(axis=1)]
    require(len(a)>2500 and np.isfinite(a[OHLCV]).all().all() and
            (a.high>=a[['open','close']].max(axis=1)).all() and (a.low<=a[['open','close']].min(axis=1)).all(),
            f'incomplete or damaged main market {d}')
    return a

def limits(raw,d):
    a=frame(raw,d)
    require(a.limit_type.eq('U').all() and a.close.eq(a.up_limit).all(),f'bad limit list {d}')
    return a.loc[a.ts_code.str.fullmatch(RULE),CAPS]

def candidates(d,prices,caps,days,basic,suspended):
    """Exact full_pool_lab/universe.build market-only loop, for D candidates only."""
    end=str(d)
    today=prices[(prices.trade_date==d)&prices.close.eq(prices.up_limit)]
    stock=basic.set_index('ts_code')
    events=caps.set_index(['trade_date','ts_code']).to_dict('index')
    index={k:i for i,k in enumerate(days[-26:])}
    records=[]
    for code,frame_ in prices[prices.trade_date.isin(index)&prices.ts_code.isin(today.ts_code)].groupby('ts_code'):
        seq=[]; stage=0; prev=None
        for q in frame_.itertuples(index=False):
            if not q.up_limit>0:continue
            hit=F.cents(q.close)==F.cents(q.up_limit)
            i=index[q.trade_date]
            if prev is not None and not all((k,code) in suspended for k in days[-26:][prev+1:i]):
                stage=0
            prev=i
            stage=stage+1 if hit else 0
            e=events.get((q.trade_date,code),{}) if hit else {}
            amt=F.val(e.get('amount')); fd=F.val(e.get('fd_amount'))
            seq.append(dict(close=q.close,open=q.open,vol=q.vol,ret=q.close/q.pre_close-1,
                spread=(q.high-q.low)/q.pre_close,gap=q.open/q.pre_close-1,up=int(hit),
                first=F.minute(e.get('first_time')),last=F.minute(e.get('last_time')),opens=F.val(e.get('open_times')),
                turnover=F.val(e.get('turnover_ratio')),seal=math.log1p(fd/amt) if amt and amt>0 and fd is not None and fd>=0 else None,
                amount_log=math.log(amt) if amt and amt>0 else None))
        if stage not in (2,3):continue
        require(code in stock.index and pd.notna(stock.at[code,'list_date']),f'listing evidence missing {code}')
        name=str(e.get('name') or stock.at[code,'name'] or code)
        if 'ST' in name.upper() or '退' in name:continue
        if (F.ymd(end)-F.ymd(str(int(stock.at[code,'list_date'])))).days<=14:continue
        if not .095<=q.up_limit/q.pre_close-1<=.105:continue
        records.append(dict(d=d,code=code,stage=stage,**F.features(seq[-20:],stage)))
    return normalize(pd.DataFrame(records,columns=F.USE))

def caps_for_data(caps):
    return caps[(caps.amount>0)&(caps.close>0)&caps.limit_times.notna()]

def cohort(d,days,p,caps):
    today=p[p.trade_date==d]
    arr=today[OHLCV].to_numpy(float)
    o,h,l,c,pre,v=arr.T
    cash=(o+h+l+c)*.25*v
    broad=(d,len(c),cash.sum(),cash[c<o].sum(),cash[c<.95*o].sum(),int(np.sum(c<=.905*pre)),int(np.sum(h>=1.095*pre)))
    quotes=dict(zip(today.ts_code,arr,strict=True))
    valid=caps_for_data(caps)
    earlier,prev,now=[valid[valid.trade_date==k].set_index('ts_code').to_dict('index') for k in days[-3:]]
    group=[]
    for code in sorted(set(prev)|{k for k,u in earlier.items() if u['limit_times']>=2 and k not in prev}):
        a,b,z=prev.get(code,{}),earlier.get(code,{}),now.get(code,{})
        group.append((d,code,a.get('limit_times'),b.get('limit_times'),a.get('close'),a.get('amount'),
                    a.get('open_times'),a.get('first_time'),z.get('limit_times'),z.get('close'),
                    z.get('last_time'),z.get('open_times'),*quotes.get(code,(np.nan,)*6)))
    require(len(group)>0,f'empty previous cohorts {d}')
    return broad,group

def peers(days,p,caps,target):
    if target.empty:return pd.DataFrame(columns=KEY+LINK)
    dates=days[-61:]
    raw=p[p.trade_date.isin(dates)]
    codes=sorted(raw.ts_code.unique())
    idx={code:i for i,code in enumerate(codes)}
    tape=np.full((4,len(dates),len(codes)),np.nan)
    lim=np.zeros((len(dates),len(codes)),bool)
    valid=caps_for_data(caps)
    for i,k in enumerate(dates):
        daily_=raw[raw.trade_date==k]
        o,h,l,c,pre,v=daily_[OHLCV].to_numpy(float).T
        tape[:,i,:][:,[idx[x] for x in daily_.ts_code]]=np.array([c/pre-1,1-c/h,c/o-1,h/pre-1])
        if i>=59:lim[i,[idx[x] for x in valid[valid.trade_date==k].ts_code if x in idx]]=True
    with threadpool_limits(limits=1):
        out=F.generate(np.array(dates),target,{},tape,lim,codes,idx)
    return normalize(out.reindex(columns=KEY+LINK),'%.12g')

def pressure(history,raw,broad,start):
    """Use the frozen wave4 sorted midrank, exactly equivalent to deep.features.midrank."""
    a=history.sort_values(KEY).reset_index(drop=True)
    require(not a.duplicated(KEY).any(),'duplicate key')
    parts=[]
    for _,g in a.groupby('stage'):
        t=g.day_index.to_numpy()
        def rank(v):return F.percentile(np.asarray(v,float),t)
        def press(z):return rank(F.tops(rank(z))[:,None])[:,0]
        fragile=press(np.c_[-g.seal,g.prev_seal-g.seal,g.opens,g.opens-g.prev_opens,
                             g['last'],g['last']-g['first'],g['first']-g.prev_first])
        hot=press(np.c_[g.ret10,g.prior_limits,g.turnover,g.turnover-g.prev_turnover,g.vol_chg,g.volume_ratio])
        rush=press(np.c_[g.gap,g.gap-g.prev_gap,-g.vol_chg,g.prev_turnover-g.turnover])
        out=g[KEY+['stage','verified']].copy()
        out['stock']=rank(np.max(np.c_[fragile,hot,rush],axis=1)[:,None])[:,0]
        out['link']=press(g[LINK])
        parts.append(out)
    values=pd.concat(parts).sort_index()
    values['night']=F.score(a,MIN,a.verified)
    cyc=normalize(F.build(raw,broad)[0])
    seq=pd.Series(np.arange(len(broad)),index=broad.d)
    for _,g in cyc.groupby('stage'):
        t=g.d.map(seq).to_numpy()
        raw_=F.percentile(g.filter(regex='^cycle_').to_numpy(float),t)
        cyc.loc[g.index,'cycle']=F.percentile(F.tops(raw_)[:,None],t)[:,0]
    result=values[values.d>=start].merge(cyc[['d','stage','cycle']],on=['d','stage'],validate='m:1',how='left')
    require(not np.isinf(result[BASE].to_numpy(float)).any(),'nonfinite rank')
    return result

def stamp(s):
    t=dt.datetime.fromisoformat(s.replace('Z','+00:00'))
    require(t.tzinfo is not None,'timezone missing')
    return t.astimezone(TZ)

def day0(d):return dt.datetime.strptime(str(d),'%Y%m%d').replace(tzinfo=TZ)

def sessions(calendar,through,end):
    cal=pd.read_csv(calendar)
    s=cal[(cal.exchange=='SSE')&cal.cal_date.between(through,end)]
    dates=pd.date_range(day0(through),day0(end)).strftime('%Y%m%d').astype(int).tolist()
    require(through<end and s.cal_date.tolist()==dates and s.is_open.isin([0,1]).all(),
            'calendar incomplete or non-forward date')
    open_=s[s.is_open==1]
    days=open_.cal_date.tolist()
    require(days[0]==through and days[-1]==end and days[:-1]==open_.pretrade_date.tolist()[1:],
            'not an open day or unverified prior date')
    return days[1:]

class Evidence:
    """One date's immutable local evidence, supplied by the caller's acquisition process."""
    def __init__(self,root,d,cutoff):
        self.d=d
        choices=[p for p in [root/str(d),root/str(d//10000)/str(d)] if p.is_dir()]
        require(len(choices)==1,f'{d} missing or ambiguous session')
        self.place=choices[0]
        self.date=day0(d)
        self.info={'d':d,'night_ready':False,'inputs':{},'minute_errors':{},'mode':'daily_only'}
        self.live=False
        receipt=next((p for p in [self.place/'receipts.json',root/'receipts.json'] if p.exists()),None)
        prefix=f'data/raw/{d//10000}/{d}/'
        rows=[] if not receipt else [r for r in json.loads(receipt.read_bytes()) if str(r['folder'])==str(d)]
        if not rows:
            data=(self.place/'_sync_meta.json').read_bytes()
            m=json.loads(data)
            require(m['trade_date']==m['resolved_trade_date']==str(d),f'{d} sync date')
            rows=[dict(path=a['source_path'],n=a['bytes'],sha=a['git_blob_sha1'],sha256=a['sha256'],
                    ref=m['source_commit'],ts=m['created_at_utc']) for a in m['files'] if a['success'] and a['source_trade_date']==str(d)]
            self.info['sync_sha256']=sha(data)
        self.files={r['path'][len(prefix):]:r for r in rows if r['path'].startswith(prefix)}
        require(len(self.files)==len(rows),f'{d} repeated or cross-day receipt')
        rec=self.files['daily.csv']
        self.ref=rec['ref']
        self.commit=stamp(rec['ts'])
        require(re.fullmatch('[a-f0-9]{40}',self.ref) and self.date.replace(hour=15)<=self.commit<=cutoff,
                f'{d} invalid or unavailable receipt time')
        self.info.update(ref=self.ref,committed_bj=self.commit.isoformat())
        self.meta=None
        if '_meta.json' in self.files:
            m=json.loads(self.read('_meta.json'))
            self.meta=m
            g=dt.datetime.fromisoformat(m['generated_at_bj'])
            generated=g.replace(tzinfo=TZ) if g.tzinfo is None else g.astimezone(TZ)
            require(m['requested_trade_date']==m['resolved_trade_date']==str(d)
                    and self.date.replace(hour=15)<=generated<=self.commit,f'{d} metadata time/date')
            self.info['generated_bj']=generated.isoformat()
            minute=m.get('minute',{})
            self.live=(self.commit.date()==self.date.date() and minute.get('enabled') is True and minute.get('ok') is True
                and minute.get('freq')=='1min' and minute.get('minute_end')==self.date.strftime('%Y-%m-%d 15:00:00')
                and minute.get('coverage_status')=='complete' and minute.get('required_symbols_failed')==0)
        self.info.update(night_ready=self.live,mode='night_archive' if self.live else 'daily_only')
        self.cutoff=cutoff

    def read(self,name):
        r=self.files[name]
        require(r['ref']==self.ref and stamp(r['ts'])==self.commit,f'{self.d} evidence mismatch {name}')
        paths=list(dict.fromkeys([self.place/name,self.place/Path(name).name]))
        raw=[p.read_bytes() for p in paths if p.is_file()]
        require(raw and len(set(raw))==1,f'{self.d} missing/conflicting {name}')
        b=raw[0]
        require(len(b)==r.get('n',len(b)) and F.blob(b)==r['sha']==r.get('blob_sha',r['sha'])
                and sha(b)==r.get('sha256',sha(b)),f'{self.d} bad hash {name}')
        self.info['inputs'][name]=sha(b)
        return b

    def table(self,key):
        b=self.read(key+'.csv')
        a=frame(b,self.d,key=='stock_basic')
        if self.meta:
            jobs=[j for j in self.meta['jobs'] if j['key']==key]
            require(len(jobs)==1 and jobs[0]['status']=='ok',f'{self.d} missing job {key}')
            n=jobs[0]['rows']
            if key=='limit_list_d':
                pol=self.meta['derived']['limit_list_d_policy']
                require(pol['trade_date']==str(self.d) and pol['policy']=='CLOSE_EQ_UP_LIMIT'
                        and n==pol['input_rows'],f'{self.d} invalid limit metadata')
                n=pol['output_rows']
            require(n==len(a),f'{self.d} row count mismatch {key}')
        if key=='daily':return daily(b,self.d)
        if key=='limit_list_d':return limits(b,self.d)
        require(len(a)>2500,f'{self.d} incomplete {key}')
        return a

    def stock(self,prices,caps,days,paused):
        if 'stock_basic.csv' in self.files:
            self.info['universe']='stock_basic'
            return candidates(self.d,prices,caps,days,self.table('stock_basic'),paused)
        # Optional, trusted D-only full-pool export. Never accept a partial or unlabeled seat subset.
        self.info['universe']='features'
        body=(self.place/'features.csv').read_bytes()
        rec=json.loads((self.place/'features.json').read_bytes())
        moment=stamp(rec['captured_at'])
        require(rec['source_commit']==self.ref and rec['d']==self.d and rec['sha256']==sha(body)
            and self.commit<=moment<=self.cutoff and rec['complete_pool'] is True,'untrusted frozen features')
        self.info.update(features_at=moment.isoformat())
        self.info['inputs']['features.csv']=sha(body)
        if moment.date()!=self.date.date():
            self.live=False
            self.info.update(night_ready=False,mode='daily_only')
        fields=F.USE+['pool','close']
        a=pd.read_csv(io.BytesIO(body),usecols=fields)
        require(len(a)==rec['rows'] and a.pool.eq(len(a)).all() and a.d.eq(self.d).all()
                and a.code.is_unique and a.stage.isin([2,3]).all(),'partial or invalid frozen features')
        p=prices[prices.trade_date==self.d].set_index('ts_code')
        for q in a.itertuples(index=False):
            require(q.close==p.at[q.code,'close']==p.at[q.code,'up_limit'],'frozen price mismatch')
        return a[F.USE]

    def minutes(self,target,p):
        docs=[]
        for code in target.code:
            q=p.loc[code]
            ref=SimpleNamespace(d_open=q.open,d_high=q.high,d_low=q.low,d_close=q.close,d_volume=q.vol)
            row=dict(d=self.d,code=code,verified=False)
            error='missing_or_late_night_source'
            if self.live:
                try:
                    v,_=F.parse(self.read('minute/1min/'+code+'.csv'),code,self.date.strftime('%Y-%m-%d'),ref)
                    row.update(dict(zip(MIN,v,strict=True)),verified=True)
                except DATA_ERRORS as exc:
                    error='minute_missing_or_invalid'
                    self.info['minute_errors'][code]=type(exc).__name__+' '+str(exc)
            if not row['verified']:self.info['minute_errors'].setdefault(code,error)
            docs.append(row)
        return normalize(pd.DataFrame(docs,columns=KEY+['verified']+MIN))

def compute(root,end,calendar=None,asof=None,seed=SEED):
    """Causal replay from the immutable seed. Only evaluates the requested date and its prefixes."""
    require(__debug__,'do not use optimized Python, checks must run')
    root=Path(root)
    manifest=(seed/'manifest.json').read_bytes()
    meta=json.loads(manifest); through=meta['through']
    require(meta['frozen']==sha((HERE/'frozen.py').read_bytes()),'frozen helpers changed')
    for name,digest in meta['inputs'].items():
        require(sha((seed/name).read_bytes())==digest,'corrupt seed '+name)
    cal=Path(calendar) if calendar else seed/'calendar.csv'
    dates=sessions(cal,through,end)
    cutoff=day0(end).replace(hour=23,minute=59,second=59,microsecond=999999)
    if asof:cutoff=min(cutoff,stamp(asof))
    require(cutoff>=day0(end).replace(hour=15),'before close')
    def read(key):return pd.read_csv(seed/(key+'.csv.gz'),float_precision='round_trip')
    hist=read('history'); broad=read('broad'); raw=read('cohort')
    p=read('daily'); caps=read('caps')
    days=broad.d.to_list()
    require(days[-1]==through and p.trade_date.unique().tolist()==days[-60:],'incomplete seed')
    idx=int(hist.day_index.max())
    paused=set()
    for r in json.loads((seed/'suspensions.json').read_bytes()):
        paused.update((k,r['ts_code']) for k in days[-25:] if int(r['start_date'])<=k<int(r['resume_date']))
    audit={'through':through,'asof_bj':cutoff.isoformat(),'d':end,'seed_sha256':sha(manifest),'calendar_sha256':sha(cal.read_bytes()),
           'calculator_sha256':sha(Path(__file__).read_bytes()),'scope':'offline_replay_only','sessions':[]}
    for d in dates:
        e=Evidence(root,d,cutoff)
        day=e.table('daily')
        up=e.table('stk_limit').set_index('ts_code')
        day['up_limit']=day.ts_code.map(up.up_limit)
        ll=e.table('limit_list_d')
        q=day.set_index('ts_code')
        require(all(q.at[r.ts_code,'close']==r.close==q.at[r.ts_code,'up_limit'] for r in ll.itertuples()),
                f'{d} price mismatch')
        days.append(d); idx+=1
        p=pd.concat([p[p.trade_date>=days[-61]],day],ignore_index=True)
        caps=pd.concat([caps[caps.trade_date>=days[-26]],ll],ignore_index=True)
        market,items=cohort(d,days,p,caps)
        raw=pd.concat([raw,normalize(pd.DataFrame(items,columns=raw.columns))],ignore_index=True)
        broad=pd.concat([broad,normalize(pd.DataFrame([market],columns=broad.columns))],ignore_index=True)
        target=e.stock(p,caps,days,paused)
        market_stage=ll.set_index('ts_code').limit_times
        e.info.update(candidates=len(target),stage_disagreements=[r.code for r in target.itertuples()
            if market_stage.get(r.code)!=r.stage])
        if len(target):
            require(not np.isinf(target[F.USE[3:]].to_numpy(float)).any(),'invalid stock data')
            a=target.merge(peers(days,p,caps,target),on=KEY,validate='1:1')
            a=a.merge(e.minutes(target,q),on=KEY,validate='1:1')
            a['day_index']=idx
            require(len(a)==len(target) and a.code.is_unique,f'{d} target mismatch')
            hist=pd.concat([hist,a],ignore_index=True)
        audit['sessions'].append(e.info)
    results=pressure(hist,raw,broad,dates[0])
    results['eligible']=results.verified & np.isfinite(results[BASE]).all(axis=1)
    results['flag']=results.eligible & results[BASE].ge(2/3).all(axis=1)
    results['reason']=['evaluated' if r.eligible else ('minute_missing_or_unverified' if not r.verified else
        'unavailable_'+','.join(k for k in BASE if pd.isna(getattr(r,k)))) for r in results.itertuples()]
    for k in ['eligible','flag','verified']:results[k]=results[k].astype(int)
    return results[OUTPUT],audit

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--day','--date',required=True,type=int)
    parser.add_argument('--input',required=True,type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--calendar',type=Path)
    parser.add_argument('--as-of')
    opt=parser.parse_args()
    results,audit=compute(opt.input,opt.day,opt.calendar,opt.as_of)
    today=results[results.d==opt.day]
    data=today.to_csv(index=False).encode('utf-8')
    audit.update(rows=len(today),eligible=int(today.eligible.sum()),flags=int(today.flag.sum()),csv_sha256=sha(data))
    if opt.output:
        opt.output.mkdir(parents=True,exist_ok=True)
        csv=opt.output/f'{opt.day}.csv'; receipt=csv.with_suffix('.json')
        pairs=[(csv,data),(receipt,(json.dumps(audit,indent=2,ensure_ascii=False)+'\n').encode())]
        for path,b in pairs:
            require(not path.exists() or path.read_bytes()==b,'refusing to replace '+str(path))
        for path,b in pairs:
            if not path.exists():
                with path.open('xb') as f:f.write(b)
    else:sys.stdout.buffer.write(data)
    print(f"{opt.day}  rows={len(today)}  eligible={audit['eligible']}  flags={audit['flags']}  offline_replay_only",file=sys.stderr)
    return 0 if len(today) and audit['eligible'] else 2
if __name__=='__main__':
    try:sys.exit(main())
    except DATA_ERRORS as exc:
        sys.exit('UNAVAILABLE '+type(exc).__name__+' '+str(exc))
