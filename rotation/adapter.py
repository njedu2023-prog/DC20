"""DC20-FULL specific inputs. No feature or model data from another project."""
import base64,csv,gzip,io,json,math,re
from collections import defaultdict
from pathlib import Path
from datetime import datetime
from engine import check,digest,CN

CODE=re.compile(r'^[0-9]{6}\.(?:SZ|SH|BJ)$')
def csvrows(b):
    return csv.DictReader(io.StringIO(b.decode('utf-8-sig')))

def calendar(raw):
    dates={r['cal_date']:int(r['is_open']) for r in csvrows(raw) if r['exchange']=='SSE'}
    check(all(x in (0,1) for x in dates.values()),'交易日历错误')
    return dates,sorted(d for d,v in dates.items() if v)

def board(raw,audit,cal):
    receipt=json.loads(audit)
    check(digest(raw)==receipt['files']['latest.json'],'全池收据校验失败')
    data=json.loads(raw)
    payload=gzip.decompress(base64.b64decode(data['payload'],validate=True))
    check(data['version']==1 and digest(payload)==data['sha256'],'全池归档摘要异常')
    packet=json.loads(payload)
    d=packet['asof'];rows=defaultdict(list);index={}
    check(packet['side']=='full' and d==data['asof']==receipt['asof'] and d in cal,'全池日期异常')
    dates={r['d']:r for r in packet['days']}
    check(len(dates)==len(packet['days']) and sorted(dates)==cal[cal.index(min(dates)):cal.index(d)+1],'原榜交易日不连续')
    check(len(dates)==receipt['days'] and len(packet['rows'])==receipt['rows'] and d==max(dates),'全池记录缺失')
    for row in packet['rows']:
        s=row['d'];c=row['code']
        check(CODE.fullmatch(c) and s in dates and row['t']==dates[s]['t']==cal[cal.index(s)+1]
              and (s,c) not in index,'候选代码或次日标签异常')
        check(row['scheduled_exit']==dates[s]['scheduled_exit']==cal[cal.index(s)+2] and
              row['recorded']==dates[s]['recorded'] and row['forward']==dates[s]['forward'],'候选冻结信息或退出日异常')
        index[s,c]=row;rows[s].append(row)
    return dict(asof=d,rows=rows,index=index,dates=dates,sha=digest(raw))

def market(root,cal,start,end):
    result={}
    for d in cal[cal.index(start):cal.index(end)+1]:
        path=Path(root)/d[:4]/d
        meta=json.loads((path/'_sync_meta.json').read_bytes())
        check(meta['trade_date']==meta['resolved_trade_date']==d,'市场日期异常')
        info,=[x for x in meta['files'] if x['name']=='limit_list_d']
        b=(path/'limit_list_d.csv').read_bytes()
        check(info['success'] and info['source_trade_date']==d and digest(b)==info['sha256'],'涨停收据异常')
        by=defaultdict(set);amount={};codes=set()
        for row in csvrows(b):
            check(row['trade_date']==d,'涨停日期错位')
            if row['limit_type']!='U':continue
            k=row['industry'];c=row['ts_code']
            check(k and CODE.fullmatch(c) and c not in codes and float(row['close'])==float(row['up_limit'])>0,'涨停记录异常')
            by[k].add(c);codes.add(c)
            amount[c]=float(row['amount'] or 0)
            check(math.isfinite(amount[c]) and amount[c]>=0,'金额异常')
        check(len(codes)>1,'空涨停档案')
        result[d]=dict(by=dict(by),all=codes,amt=amount,sha=info['sha256'],
                       known=datetime.fromisoformat(meta['created_at_utc']).astimezone(CN).isoformat(timespec='seconds'))
    return result

def basket(mkt,cal,d):
    q=cal.index(d);members={}
    for s in cal[q-19:q+1]:
        for k,codes in mkt[s]['by'].items():
            for c in sorted(codes):members[c]=k
    return members

def closes(b,d):
    refs={}
    for row in csvrows(b):
        c=row['ts_code']
        check(row['trade_date']==d and c not in refs and CODE.fullmatch(c),'前收行情日期冲突')
        price=float(row['close'])
        check(math.isfinite(price) and price>0,'收盘值异常')
        refs[c]=price
    check(len(refs)>3000,'前收行情缺失')
    return refs

POINTS=('10:00','10:30','11:00','11:30','13:30','14:00','14:30','15:00')
SLOTS={f"{(int(t[-2:])+3)} {int(t[:2])-8} * * 1-5":t for t in POINTS}
SLOTS['0 8 * * 1-5']='16:00'

def clock(now,dates,schedule=''):
    day=now.strftime('%Y%m%d')
    check(day in dates,'未知日历，停止计算')
    if not dates[day]:return '休市',None
    m=now.hour*60+now.minute
    for t in POINTS+('16:00',):
        lag=m-60*int(t[:2])-int(t[3:])
        if 0<=lag<(90 if t=='16:00' else 30):
            if schedule and SLOTS.get(schedule)!=t:continue
            return {'11:30':'午休','15:00':'收盘','16:00':'盘后'}.get(t,'盘中'),t
    if schedule in SLOTS:return '错过本轮',SLOTS[schedule]
    if m<555 or m>=20*60+30:return '夜间',None
    return '非采集时间',None

def nowcn():return datetime.now(CN)
