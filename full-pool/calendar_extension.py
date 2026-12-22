"""Full-pool runner with SHA-pinned SSE calendar extension.

Copy beside the extracted run.py. Use the same CLI. Set FULL_POOL_CALENDAR_SHA256
after reviewing an SSE exchange,cal_date,is_open,pretrade_date CSV. The default
market path is data/market/trade_cal_sse.csv. FULL_POOL_CALENDAR_PATH can change
that path. FULL_POOL_CALENDAR_FILE may supply a local copy with the same digest.
No forecast is made from a guessed T or T+1.
"""
import csv
from datetime import date, datetime, timedelta
import hashlib
import io
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo
import run

require=run.require
KEY='data/market/trade_cal_sse.csv'
FIELDS=['exchange','cal_date','is_open','pretrade_date']

def combine(base,extension):
    """Accept a fully dated append-only calendar. Retain the pinned legacy prefix."""
    def records(raw):
        r=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')),strict=True)
        require(r.fieldnames==FIELDS,'SSE 日历列与既定格式不符')
        items=list(r)
        require(items and all(None not in x and None not in x.values() for x in items),'SSE 日历存在缺列')
        return items
    prior=records(base)
    by_date={r['cal_date']:r for r in prior}
    end=prior[-1]['cal_date']
    last_open=next(r['cal_date'] for r in reversed(prior) if r['is_open']=='1')
    more=records(extension)
    require(more[-1]['cal_date'].endswith('1231') and more[-1]['cal_date']>end,'必须覆盖下一个完整年度')
    prev=None
    for r in more:
        d=r['cal_date']
        require(re.fullmatch('[0-9]{8}',d) and r['exchange']=='SSE' and r['is_open'] in ('0','1'),'SSE 日历字段无效')
        day=date.fromisoformat(d)
        require(prev is None or (day-prev).days==1,'日历日期断档或重复')
        prev=day
        if d<=end:
            require(d in by_date and r==by_date[d],'不得覆盖冻结历史日历 '+d)
            continue
        require(day==date.fromisoformat(prior[-1]['cal_date'])+timedelta(days=1),'扩展日历首日不连续')
        require(r['pretrade_date']==last_open,'上一交易日不一致 '+d)
        if r['is_open']=='1':
            require(day.weekday()<5,'周末开市记录需额外复核')
            last_open=d
        prior.append(r)
    for year in range(int(end[:4])+1,int(prior[-1]['cal_date'][:4])+1):
        n=sum(r['is_open']=='1' and r['cal_date'].startswith(str(year)) for r in prior)
        require(200<=n<=263,'全年交易日数量异常，拒绝使用占位日历')
    output=io.StringIO()
    writer=csv.DictWriter(output,FIELDS,lineterminator='\n')
    writer.writeheader()
    writer.writerows(prior)
    return output.getvalue().encode('utf-8-sig')

def approved(sync,commit):
    expected=os.environ.get('FULL_POOL_CALENDAR_SHA256','').strip().lower()
    if not expected:return None
    require(re.fullmatch('[a-f0-9]{64}',expected),'请填写核准的 SSE 交易日历 SHA-256')
    path=os.environ.get('FULL_POOL_CALENDAR_PATH','').strip() or KEY
    require(re.fullmatch(r'(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.csv',path),'行情仓日历路径不合法')
    try:
        data=sync._get(f'https://raw.githubusercontent.com/{sync.REPO}/{commit}/{path}')
    except OSError:
        data=b''
    if hashlib.sha256(data).hexdigest()!=expected:
        fallback=os.environ.get('FULL_POOL_CALENDAR_FILE','').strip()
        require(fallback,'行情仓日历不存在或未通过核验，需提供已核准的 SSE 日历')
        data=Path(fallback).read_bytes()
    require(hashlib.sha256(data).hexdigest()==expected,'交易日历 SHA-256 核验失败')
    return data

def install(e,feeds,raw):
    """Use one verified local calendar for every reader, never rewrite the model or archive."""
    settlement,defense=feeds.settlement,feeds.defense
    combined=combine(settlement.CAL.read_bytes(),raw)
    artifact=run.ROOT/'approved_sse.csv'
    e.atomic(artifact,combined)
    init=settlement.Market.__init__
    fetch=defense.Source.fetch
    def extended_init(self,raw_root=None,calendar=artifact):
        init(self,raw_root,calendar)
    def extended_fetch(self,key):
        if key!=KEY:return fetch(self,key)
        self.files[key]=dict(sha256=e.sha(combined),source='approved SSE '+e.sha(raw))
        return combined
    settlement.Market.__init__=extended_init
    defense.Source.fetch=extended_fetch
    require(feeds.universe.Archive().dates==defense.Source(e.RAW).cal,'全池日历未统一')
    print('Approved SSE SHA-256',e.sha(raw),'merged',e.sha(combined))

def prepare(e,commit):
    import feeds
    from entry_suspensions import with_entry_evidence
    feeds.settlement.settle = with_entry_evidence(feeds.settlement.settle)
    sync=feeds.market_sync
    extra=approved(sync,commit)
    if extra:install(e,feeds,extra)
    now=datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d%H%M%S')
    cal=feeds.universe.Archive().dates
    require(now[:8]<=cal[-1],'SSE 日历已过期，请核准新版并配置 FULL_POOL_CALENDAR_SHA256。保护原账本并停止出榜')
    days=[d for d in cal if d>feeds.ASOF and d+'150000'<=now]
    if days and days[-1]>cal[-3]:
        print(f'::warning::SSE 交易日历截至 {cal[-1]}，仅对已冻结信号结算。{cal[-3]} 后暂停新 D，待核准后补算。')
    # Hydrate at most the 25-session warmup per unfrozen D plus open outcomes.
    # The entire prior journal stays bound by frozen receipt and signal hashes.
    latest=e.BOOK/'latest.json'
    if latest.exists():
        book=e.read(latest)
        require(book.get('side')=='full','错误账本')
    else:book=e.read(e.ROOT/'replay.json',e.HISTORY)
    first=[days[-1] if days else cal[-1]]
    for x in book['rows']:
        if x['state']=='PENDING' or (x['state']=='UNKNOWN' and str(x['d'])>='20261214'):
            first.append(str(x['t']))
    for d in days:
        if not (e.BOOK/'signals'/(d+'.json')).exists():
            first.append(cal[cal.index(d)-25])
            break
    oldest=min(first)
    for d in days:
        path=e.BOOK/'market'/(d+'.json')
        old=e.read(path) if path.exists() else None
        if old is None:require(not (e.BOOK/'signals'/(d+'.json')).exists(),'缺少冻结行情凭证 '+d)
        else:
            require(sync._identity(d,old['source_commit'])==old['source_commit'] and
                old['receipt_sha256']==sync._digest({k:v for k,v in old.items() if k!='receipt_sha256'}) and
                old['source_repository']==sync.REPO and old['trade_date']==d,'行情凭证核验失败 '+d)
            if d<oldest:continue
        pin=old['source_commit'] if old else commit
        m=sync.sync(e.RAW,d,pin)
        folder=e.RAW/d[:4]/d
        if old:
            ignore={'created_at_utc','receipt_sha256'}
            require({k:v for k,v in old.items() if k not in ignore}=={k:v for k,v in m.items() if k not in ignore},'冻结行情内容变动 '+d)
        else:e.atomic(path,e.encode(m),once=True)
        e.atomic(folder/sync.META,e.encode(old or m))
        sync._local(folder,d,pin)
    print('Calendar',cal[-1],'last covered D',cal[-3],'target',days[-1] if days else feeds.ASOF,flush=True)

if __name__=='__main__':
    run.prepare=prepare
    run.main()
