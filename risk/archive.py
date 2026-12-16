"""Prospective evidence is append-only. No offline operation can back-date a live day."""
from datetime import datetime,timedelta,timezone
import hashlib
import json
import os
import re
import urllib.request
import urllib.error
from pathlib import Path

TZ=timezone(timedelta(hours=8))
START='20261216'
URL='https://njedu2023-prog.github.io/DC20/risk/state.json'
SCHEMA='dc20-independent-observation-v2'
CAP=32*1024*1024

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def encode(data):
    return json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def date_at(d,hhmm):
    return datetime.strptime(d+hhmm,'%Y%m%d%H%M').replace(tzinfo=TZ)

def timely(now,day,next_day):
    return date_at(day,'1500') <= now < date_at(next_day,'0910')

def pack(book,model_sha):
    data={'schema':SCHEMA,'model':model_sha,'days':book}
    return dict(data,sha256=sha(encode(data)))

def unpack(data,model_sha):
    book=data['days']
    require(isinstance(book,dict) and data==pack(book,model_sha),'invalid risk archive digest or model')
    for d,day in book.items():
        require(re.fullmatch(r'[0-9]{8}',d) and START<=d<day['t']<day['u'],'invalid D')
        require(timely(datetime.fromisoformat(day['stamp']),d,day['t']),'late D')
        require(1<=len(day['scores'])<=10 and re.fullmatch('[0-9a-f]{64}',day['list']),'invalid list')
        require(sha(encode(day['evidence']))==day['factors'] and
                day['evidence'].keys()==day['scores'].keys(),'D evidence mismatch')
        for key,values in day['scores'].items():
            require(re.fullmatch(r'\d{6}\.(SH|SZ|BJ)',key) and len(values)==2 and
                    all(type(v) is bool for v in values),'invalid signals')
        if 'r5' in day:
            if __package__:
                from .levels import validate_snapshot
            else:
                from levels import validate_snapshot
            validate_snapshot(day['r5'],day,d)
        if 'hold' in day:
            hold=day['hold']
            require(timely(datetime.fromisoformat(hold['stamp']),day['t'],day['u']),'late T')
            require(hold['scores'].keys()==day['scores'].keys() and
                    all(v is None or type(v) is bool for v in hold['scores'].values()),'invalid T')
    return book

def restore(root,model_sha,asof,issues):
    # A verified backup can be placed here for recovery. Never count a replay as forward.
    path=root/'risk/recovery.json'
    recovered=unpack(json.loads(path.read_bytes()),model_sha) if path.is_file() else {}
    if asof<START:
        return recovered
    for i in range(3):
        try:
            url=URL+'?read='+str(os.environ.get('GITHUB_RUN_ID',''))+'-'+str(i)
            with urllib.request.urlopen(url,timeout=6) as res:
                raw=res.read(CAP+1)
                require(len(raw)<=CAP,'excessive archive length')
            # First deployment: recovery.json already contains only the two retained
            # D signals from the exact pre-cutover snapshot. Never re-import old alerts.
            if sha(raw)=='3b92767a7a0103b2c705fcd4639637ac765699b84365866d9f76937e31af37dc':
                return recovered
            prior=unpack(json.loads(raw),model_sha)
            for d,snapshot in prior.items():
                existing=recovered.get(d,{})
                require(all(snapshot.get(k)==v for k,v in existing.items() if k not in ('hold','r5')),'archive conflict')
                if 'hold' in existing:
                    require(snapshot.get('hold',existing['hold'])==existing['hold'],'T archive conflict')
                if 'r5' in existing:
                    require(snapshot.get('r5',existing['r5'])==existing['r5'],'R5 archive conflict')
                recovered[d]={**existing,**snapshot}
            return recovered
        except (OSError,TimeoutError):
            continue
    issues.append('前次线上快照暂不可读，仅统计已核验的留档。可从独立备份恢复，缺口不补计。')
    return recovered

def capture(book,day,source,predictions,t_predictions,clock,live):
    """Join by D and code, not position. Snapshot T independently of realized fills."""
    d,t,u=day['d'],day['t'],day['u']
    replay=d<START
    complete=bool(predictions) and all(all(type(x) is bool for x in v) for v in predictions.values())
    if live and not replay and d not in book and complete and timely(clock,d,t):
        book[d]=dict(t=t,u=u,stamp=clock.isoformat(timespec='seconds'),scores=predictions,
                     run=os.environ.get('GITHUB_RUN_ID',''),revision=os.environ.get('GITHUB_SHA',''),**source)
    record=book.get(d)
    if record is None:
        day['kind']='replay' if replay or not live else ('late' if complete else 'partial')
        day['stamp']='历史复算' if day['kind']=='replay' else '未按时完整冻结'
        return predictions,t_predictions if day['kind']=='replay' else {},None
    if (record['t'],record['u'],record['list'],set(record['scores']))!=(t,u,source['list'],set(predictions)):
        day.update(kind='partial',stamp='原榜指纹冲突',issue='榜单或交易日发生变化，原记录保留，暂停当日核验。')
        return {},{},None
    if source['factors']!=record['factors'] or predictions!=record['scores']:
        day['input_conflict']=True
        day['issue']='D 日原始资料变化，继续采用首次风险快照，最新因子不替代原输入。'
    day.update(kind='forward',stamp=record['stamp'])
    if live and 'hold' not in record and timely(clock,t,u) and any(v is not None for v in t_predictions.values()):
        record['hold']=dict(stamp=clock.isoformat(timespec='seconds'),scores=t_predictions,run=os.getenv('GITHUB_RUN_ID',''))
    hold=record.get('hold',{})
    return record['scores'],hold.get('scores',{}),hold.get('stamp')

