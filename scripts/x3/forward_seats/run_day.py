"""X3 seat verification subset of wave8/forward_seats/run_day.py. No network or writes."""
from pathlib import Path
import base64,csv,gzip,hashlib,io,json,re
from datetime import datetime,timezone,timedelta
from decimal import Decimal

APP='njedu2023-prog/DC20'
FIELDS='side seat d code stage t u name recorded published_at source_sha256 seat_sha256 source_verified publication_verified state exit_date capacity fen strict asof result_sha256 gap'.split()
BJ=timezone(timedelta(hours=8))
SIDES=['正式','全池']

def require(ok,why):
    if not ok:raise ValueError(why)

def sha(b):return hashlib.sha256(b).hexdigest()

def one(seq,**keys):
    g=[r for r in seq if all(r.get(k)==v for k,v in keys.items())]
    require(len(g)==1,'缺失或重复记录 '+str(keys))
    return g[0]

def decode(raw):
    def unique(pairs):
        d=dict(pairs)
        require(len(d)==len(pairs),'重复 JSON 键')
        return d
    def reject(x):raise ValueError('非法 JSON 数值 '+x)
    return json.loads(raw,object_pairs_hook=unique,parse_constant=reject)

def read(p):
    require(p is not None,'缺少路径')
    b=p.read_bytes()
    return decode(b),sha(b)

def date(s):
    require(isinstance(s,str) and re.fullmatch(r'\d{8}',s),'日期格式错误')
    datetime.strptime(s,'%Y%m%d')
    return s

def instant(s):
    x=datetime.fromisoformat(s.replace('Z','+00:00'))
    require(x.tzinfo is not None,'时间缺时区')
    return x.astimezone(BJ)

def new(side,d,n):
    return dict.fromkeys(FIELDS,'')|dict(side=side,seat=n,d=d,source_verified=0,publication_verified=0,strict=0)

def note(row,text):
    if text:row['gap']=' | '.join(filter(None,[row['gap'],text]))

def seat(side,d,n,c,stage,t,u,name,stamp,pub,digest,verified):
    require(date(d)<date(t)<date(u),'D/T/T+1 日期错误')
    require(type(stage)==int and stage in [2,3] and re.fullmatch(r'\d{6}\.(SH|SZ)',c),'代码或板位不符')
    row=new(side,d,n)
    row.update(code=c,stage=stage,t=t,u=u,name=name,recorded=stamp,published_at=pub,source_sha256=digest)
    cutoff=datetime.strptime(t+'0915','%Y%m%d%H%M').replace(tzinfo=BJ)
    start=datetime.strptime(d+'1500','%Y%m%d%H%M').replace(tzinfo=BJ)
    timely=bool(stamp and start<=instant(stamp)<cutoff)
    row['source_verified']=int(verified and timely)
    row['publication_verified']=int(bool(verified and timely and pub and instant(stamp)<=instant(pub)<cutoff))
    identity=[side,d,n,c,stage,t,u,stamp]
    row['seat_sha256']=sha(json.dumps(identity,ensure_ascii=False,separators=(',',':')).encode())
    if not verified:note(row,'没有文件摘要凭证')
    if not timely:note(row,'冻结时间缺失或逾期')
    if not row['publication_verified']:note(row,'未核实开盘前发布时点')
    return row

def formal(a):
    d=a.date
    day,h=read(a.formal_day)
    rc=day['rc25']
    require(day['signal_date']==rc['signal_date']==d and rc['model_id']=='hunter1_rc25_v1','正式 RC25 日期或模型错误')
    require(day['status']=='FROZEN_FORMAL_PROFIT_FORWARD_VALIDATION','正式榜未冻结')
    codes=rc['final_codes']
    ridge=[r['ts_code'] for r in day['rows']]
    require(rc['decision'] in ('KEEP_SECOND','FALLBACK_D','CONFIRMED_THIRD','INSUFFICIENT_POOL'),'不识别的 RC25 决策')
    if rc['decision']=='CONFIRMED_THIRD':
        require(len(ridge)>=3,'缺少被提名第三名')
        ridge[1],ridge[2]=ridge[2],ridge[1]
    # observation_T may have another observation-only leader; it never determines a final seat.
    require(len(codes)==len(set(codes)) and codes==ridge,'最终榜与 RC25 决策不一致')
    verified=False;pub=''
    if a.index:
        idx,ih=read(a.index)
        bind=one(idx['days'],signal_date=d)
        require(bind['path']==f'outputs/decision/candidate_profit_v1/day_{d}.json' and bind['sha256']==h,'正式榜摘要不符')
        require(all(day[k]==bind[k] for k in ('p0_file_sha256','snapshot_file_sha256')),'正式绑定不符')
        verified=True
        if a.revision:
            rev,_=read(a.revision)
            require(rev['repository']==APP and rev['branch']=='main' and rev['candidate_profit_index_sha256']==ih,'正式发布与索引不符')
            require(rev['primary_d_signal_date']==idx['latest_signal_date'] and rev['primary_d_status']=='READY','发布状态无效')
            pub=rev.get('published_at_utc','')
    out=[]
    for n,c in enumerate(codes[:2],1):
        rec=one(day['original_rows'],ts_code=c)
        out.append(seat('正式',d,n,c,rec['board_stage'],day['exec_date'],day['exit_date'],rec['name'],rc.get('frozen_at_utc',''),pub,h,verified))
    return out,day

def packet(path,audit=None):
    raw=path.read_bytes()
    wrap=decode(raw)
    h=sha(raw)
    require(wrap['version']==1 and len(wrap['payload'])<30_000_000,'全池包版本不符或过大')
    with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(wrap['payload'],validate=True))) as z:
        body=z.read(64_000_001)
    require(len(body)<=64_000_000 and sha(body)==wrap['sha256'],'全池解压摘要不符')
    x=decode(body)
    require(x['side']=='full' and x['asof']==date(wrap['asof']),'全池版本日期不一致')
    verified=False
    if audit:
        check,_=read(audit)
        check=check.get('online_audit',check)
        require(check['asof']==x['asof'] and check['files']['latest.json']==h and check['rows']==len(x['rows']) and check['days']==len(x['days']),'全池分支审计文件不符')
        verified=True
    return x,h,verified

def full_day(x,d):
    day=one(x['days'],d=d)
    require(d<=x['asof'],'全池数据早于信号日')
    records=[z for z in x['rows'] if z['d']==d]
    require(len({z['code'] for z in records})==len(records),'全池重复股票')
    ranks=[z['rank'] for z in records if z['rank'] is not None]
    require(sorted(ranks)==list(range(1,len(ranks)+1)),'全池最终榜名次错误')
    for z in records:
        require(all(day[k]==z[k] for k in ('t','scheduled_exit','forward','recorded')),'全池日期或冻结时刻矛盾')
    return day,[one(records,rank=n) for n in (1,2) if n in ranks]

def pool(a):
    x,h,verified=packet(a.pool,a.pool_audit)
    day,records=full_day(x,a.date)
    pub=''
    rows=[seat('全池',a.date,r['rank'],r['code'],r['stage'],r['t'],r['scheduled_exit'],r['name'],r['recorded'],pub,h,
               verified or bool(pub)) for r in records]
    if day['forward'] is not True:
        for row in rows:
            row.update(source_verified=0,publication_verified=0)
            note(row,'全池历史复算')
    return rows,x

def auction(root,t,c,entry):
    if not root:return 'UNKNOWN'
    folder=root/t[:4]/t
    if not (folder/'_sync_meta.json').is_file():return 'UNKNOWN'
    meta,_=read(folder/'_sync_meta.json')
    require(meta['trade_date']==meta['resolved_trade_date']==t,'竞价凭证日期不符')
    def stock(field):
        raw=(folder/(field+'.csv')).read_bytes()
        info=one(meta['files'],name=field)
        require(info['success'] is True and info['sha256']==sha(raw),'竞价源摘要不符')
        return one(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))),trade_date=t,ts_code=c)
    day,order=stock('daily'),stock('stk_auction')
    p,v,amt=(Decimal(order[k]) for k in ('price','vol','amount'))
    require(Decimal(day['pre_close'])>0 and Decimal(day['open'])==p and p>0 and v==int(v)>0 and amt>0 and abs(p*v-amt)<=Decimal('.02'),'竞价价量额不一致')
    if entry is not None:require(Decimal(str(entry))==p,'买入价与竞价不符')
    return 'VERIFIED' if amt>=10_000_000 else 'INSUFFICIENT'

def label_for(folder,day,c):
    if not folder:return None
    d=day['signal_date']
    p=folder/d/(c+'.json')
    if not p.exists():return None
    v,h=read(p)
    require(v['schema_version']=='dc20_research_counterfactual_label_v1' and v['signal_date']==d and v['ts_code']==c
            and v['actual_execution_claimed'] is False and v['collector_test_only'] is False
            and v['snapshot_sha256']==day['snapshot_file_sha256'] and v['model_sha256']==day['model_canonical_sha256']
            and all(v[k]==day[k] for k in ('entry_policy_id','exit_policy_id','round_trip_cost_rate')),'正式同股标签绑定不符')
    require(day['exec_date']<=date(v['label_available_date'])<=date(v['as_of_date']),'标签可用时点不符')
    receipts={(r['date'],r['api']) for r in v['request_receipts'] if r['ts_code']==c}
    e=v['entry_observation']
    cap='UNKNOWN'
    if (e.get('auction_request_receipt_observed') is True and e.get('daily_open_cent_match') is True
        and e.get('capacity_reason')=='PRICE_VOLUME_AMOUNT_ARITHMETIC_CONSISTENT'
        and {(day['exec_date'],k) for k in ['daily','stk_auction']}<=receipts and e.get('capacity_amount')):
        amt=Decimal(str(e['capacity_amount']))
        require(amt>0 and amt==Decimal(str(e['reported_auction_amount'])),'标签金额冲突')
        cap='VERIFIED' if amt>=10_000_000 else 'INSUFFICIENT'
    return v,h,cap
