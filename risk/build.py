"""Independent observer. Reads the published DC20 board. Writes only the risk site."""
import argparse
import csv
import io
import json
import math
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from statistics import mean

if __package__:
    from .archive import TZ,START,sha,encode,require,capture,pack,restore,unpack,date_at
    from .score import score
    from .outcomes import Outcomes
    from .levels import SCHEMA as LEVELS_SCHEMA, daily_levels, MODEL as R5_MODEL, VARIANT, ENGINE
else:
    from archive import TZ,START,sha,encode,require,capture,pack,restore,unpack,date_at
    from score import score
    from outcomes import Outcomes
    from levels import SCHEMA as LEVELS_SCHEMA, daily_levels, MODEL as R5_MODEL, VARIANT, ENGINE

HERE=Path(__file__).resolve().parent
FIRST='20260914'
MODEL_SHA='2cdec930a899a8e909e22a2d918f3d2080a31bffe866df73512ffc842f0c4120'
SEED_SHA='cb0470c88a6875c2a2eddc640860ab8b2c0ed18d425f6e7946872747963bfbe1'
RATE_BASE_SHA='a3130b45888025c2393aebff727a727ed99311640c18f6752547fbd8c53fbcc3'
TARGETS=['R1','R2','R4']
ERRORS=(OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,OverflowError,csv.Error)

def checked(path,digest):
    raw=path.read_bytes()
    require(sha(raw)==digest,'fingerprint mismatch: '+path.name)
    return json.loads(raw)

def board(raw,d,t,u):
    doc=json.loads(raw)
    require((doc['signal_date'],doc['exec_date'],doc['exit_date'],doc['feature_as_of_date'])==(d,t,u,d),'calendar')
    rows=doc['rows']
    require(doc['schema_version']=='decision_three_rank_top10_v1' and
            len(rows)==doc['top10_count']<=10 and doc['promotion_pool_size']>=len(rows),'invalid pool')
    require(len({x['ts_code'] for x in rows})==len(rows) and
            sorted(x['promotion_rank'] for x in rows)==list(range(1,len(rows)+1)),'ambiguous membership')
    require(all(re.fullmatch(r'\d{6}\.(SH|SZ|BJ)',x['ts_code']) and
                x['stage_transition'] in ('2→3','3→4') for x in rows),'invalid security or stage')
    return doc

def ranks(folder,entry,p0,doc):
    if not entry:
        return {},{}
    d=doc['signal_date']
    require(entry['p0_file_sha256']==p0 and entry['path']==f'outputs/decision/candidate_profit_v1/day_{d}.json','profit binding')
    detail=checked(folder/f'day_{d}.json',entry['sha256'])
    require(all(detail[k]==doc[k] for k in ('signal_date','exec_date','exit_date')) and
            detail['p0_file_sha256']==p0,'profit day')
    ridge={r['ts_code']:r['candidate_rank'] for r in detail['rows']}
    require(len(ridge)==len(detail['rows']) and sorted(ridge.values())==list(range(1,len(ridge)+1)) and
            set(ridge)<={x['ts_code'] for x in doc['rows']},'profit subset')
    if d<'20261214':
        return ridge,ridge
    codes=detail['rc25']['final_codes']
    require(len(codes)==len(ridge) and set(codes)==set(ridge),'RC25 binding')
    return ridge,{code:i for i,code in enumerate(codes,1)}

def number(x):
    try:
        v=float(x)
        if math.isfinite(v) and v>=0:
            return v
    except (TypeError,ValueError,OverflowError):
        pass
    return None

def factor_source(root,d,p0,seed,stages):
    if d<START:
        prior=seed[d]
        require(prior['sha']==p0 and set(prior['rows'])==set(stages),'replay membership')
        return prior['rows']
    folder=root/'data/market/raw'/d[:4]/d
    raw=(folder/'limit_list_d.csv').read_bytes()
    metadata=json.loads((folder/'_sync_meta.json').read_bytes())
    files=[f for f in metadata['files'] if f['name']=='limit_list_d']
    require(metadata['trade_date']==d and len(files)==1 and files[0]['success'] is True and
            files[0]['source_trade_date']==d and sha(raw)==files[0]['sha256'],'limit list receipt')
    result={}
    for f in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        code=f['ts_code']
        if code not in stages or f['limit_type']!='U':
            continue
        require(f['trade_date']==d and code not in result and number(f['limit_times'])==stages[code],'invalid limit row')
        values={k:number(f.get(k)) for k in ('first_time','last_time','open_times','turnover_ratio','amount')}
        fd=number(f.get('fd_amount'))
        values['seal']=fd/values['amount'] if fd is not None and values['amount'] else None
        result[code]=values
    return result

def clock_label(v):
    if v is None or v!=int(v) or not 92500<=v<=150000 or v%100>=60 or v//100%100>=60:
        return None
    x=str(int(v)).zfill(6)
    return x[:2]+':'+x[2:4]+':'+x[4:]

def project(doc,p0,features,ridge,profit,model,outcomes,book,now,live):
    d,t,u=(doc[k] for k in ('signal_date','exec_date','exit_date'))
    rows=[]
    labels=[]
    if not profit and doc['rows']:
        labels.append('无可核验盈利名次，保留全部晋级名单。')
    day=dict(d=d,t=t,u=u,rows=rows,pool=doc['promotion_pool_size'],prev=None,weak=None,issue=None)
    predictions={}
    holds={}
    for stock in doc['rows']:
        code=stock['ts_code']
        stage=int(stock['stage_transition'][0])
        f=features.get(code,{})
        x=dict(f,stage=stage,promotion_rank=stock['promotion_rank'],focus_pool_size=day['pool'])
        # Outcome lookup is deliberately after both auxiliary D-only calls.
        results=[score(model,x,r) for r in TARGETS[:2]]
        predictions[code]=[v.get('alert') for v in results]
        observed=outcomes.get(d,t,u,code)
        h=score(model,dict(stage=stage,**{k:v for k,v in observed.items() if k.startswith('t_')}),'R4')
        # Record for every name with a T close, even if its fill is confirmed only later.
        holds[code]=h.get('alert')
        obs={k:v for k,v in observed.items() if not k.startswith('t_')}
        turn=f.get('turnover_ratio')
        rows.append(dict(code=code,name=stock['name'],industry=stock.get('industry'),stage=stage,
                        prom=stock['promotion_rank'],profit=profit.get(code),ridge=ridge.get(code),
                        seal=f.get('seal'),turn=None if turn is None else turn/100,breaks=f.get('open_times'),
                        first=clock_label(f.get('first_time')),last=clock_label(f.get('last_time')),
                        notice=f.get('notice'),theme=f.get('theme'),why=[],**obs))
    if any(None in v for v in predictions.values()):
        labels.append('部分 D 日因子缺失或未通过核验，缺项保留待核。')
    source={'list':p0,'factors':sha(encode(features)),'evidence':features}
    frozen,held,held_at=capture(book,day,source,predictions,holds,now,live)
    if day['issue']:
        labels.append(day['issue'])
    if day['kind']=='forward':
        for row in rows:
            orig=book[d]['evidence'][row['code']]
            row.update(seal=orig['seal'],turn=orig['turnover_ratio']/100,breaks=orig['open_times'],
                       first=clock_label(orig['first_time']),last=clock_label(orig['last_time']))
    for r in rows:
        code=r['code']
        r['r1'],r['r2']=frozen.get(code,[None]*2)
        r['r4']=held.get(code) if r['fill'] is True else None
        r['heldAt']=(held_at or '历史复算') if r['r4'] is not None else None
        if r['seal'] is not None:
            r['why'].append(f"封单额占成交额 {r['seal']:.2%}")
        if r['breaks'] is not None:
            r['why'].append(f"开板 {r['breaks']:g} 次")
        if r['profit']!=r['ridge'] and r['ridge'] is not None:
            r['why'].append(f"原 Ridge 第 {r['ridge']} 名")
    rows.sort(key=lambda r:(r['profit'] or 99,r['prom']))
    day['issue']=' '.join(labels) or None
    return day

def events(r):
    fill=r['fill']
    return [not fill if fill is False or (fill is True and r['exit']) else None]+[
        r[k]<=threshold+1e-12 if r[k] is not None else None
        for k,threshold in (('oc',-.05),('after',-.05))]

def metrics(days):
    stats=[dict(id=k,n=0,hits=0,events=0,alerts=0,missed=0,falseAlerts=0) for k in TARGETS]
    settled=0
    for day in days:
        complete=True
        for r in day['rows']:
            actual=events(r)
            if actual[0] is None or actual[1] is None or (r['fill'] and None in actual[2:]):
                complete=False
            for item,y in zip(stats,actual):
                alarm=r[item['id'].lower()]
                if y is None or alarm is None:
                    continue
                item['n']+=1
                item['alerts']+=int(alarm)
                item['events']+=int(y)
                item['hits']+=int(alarm and y)
                item['missed']+=int(not alarm and y)
                item['falseAlerts']+=int(alarm and not y)
        settled+=int(complete)
    return dict(n=len(days),settledDays=settled,stats=stats)

def progress(days):
    forward=[d for d in days if d['kind']=='forward']
    result=metrics(forward)
    result['milestones']={}
    for n in (60,120):
        if len(forward)>=n:
            result['milestones'][str(n)]=dict(through=forward[n-1]['d'],**metrics(forward[:n]))
    return result


def write_db(path,rawdata):
    # Derived signals and audited outcomes only. No account state or raw quote files.
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE IF EXISTS risk_daily')
        db.execute('CREATE TABLE risk_daily (d TEXT, code TEXT, kind TEXT, '
                   'prom INTEGER, profit INTEGER, ridge INTEGER, r1 INTEGER, r2 INTEGER, '
                   'r5_level INTEGER, r4 INTEGER, y1 INTEGER, y2 INTEGER, r5_score REAL, y4 INTEGER, '
                   'pnl_fen INTEGER, detail TEXT, PRIMARY KEY(d,code))')
        db.execute('CREATE TABLE IF NOT EXISTS risk_days (d TEXT PRIMARY KEY, t TEXT, u TEXT, '
                   'stamp TEXT, model TEXT, kind TEXT, issue TEXT)')
        db.execute('DELETE FROM risk_daily')
        db.execute('DELETE FROM risk_days')
        for day in rawdata['days']:
            db.execute('INSERT INTO risk_days VALUES(?,?,?,?,?,?,?)',
                       (day['d'],day['t'],day['u'],day.get('r5_stamp'),R5_MODEL,day.get('r5_kind','partial'),day['issue']))
            for r in day['rows']:
                db.execute('INSERT INTO risk_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (day['d'],r['code'],day.get('r5_kind','partial'),r['prom'],r['profit'],r['ridge'],
                            r['r1'],r['r2'],r['r5_level'],r['r4'],*events(r)[:2],r['r5_score'],events(r)[2],
                            None if r['pnl'] is None else round(r['pnl']*100),encode(r).decode()))


def build(root,site,live=False):
    now=datetime.now(TZ)
    model=checked(HERE/'model.json',MODEL_SHA)
    validation=json.loads((HERE/'validation.json').read_bytes())
    require(validation['history_sha256']==model['history_sha256'] and model['as_of']<START,'validation version')
    seed=checked(HERE/'replay.json',SEED_SHA)
    out=root/'outputs/decision'
    pointer=json.loads((out/'primary_d_runtime_index.json').read_bytes())
    asof=pointer['latest_signal_date']
    require(re.fullmatch('[0-9]{8}',asof) and FIRST<=asof,'asof')
    with (root/'data/market/trade_cal_sse.csv').open(encoding='utf-8-sig') as fh:
        cal=[r['cal_date'] for r in csv.DictReader(fh) if r['exchange']=='SSE' and r['is_open']=='1']
    require(cal==sorted(set(cal)) and asof in cal and FIRST in cal,'invalid sessions')
    issues=[]
    days=[]
    bands={}
    try:
        base=checked(HERE/'rate_base.json',RATE_BASE_SHA)
    except ERRORS:
        base={}
        issues.append('猎锋防守 R5 历史版本校验失败，历史标识暂不可用。')
    book=restore(root,MODEL_SHA,asof,issues) if live else {}
    outcomes=Outcomes(root,asof,cal)
    # Register all members before the first quote lookup, including names without profit labels.
    for path in out.glob('three_rank_top10_????????.json'):
        if FIRST<=path.stem[-8:]<=asof:
            try:
                outcomes.codes.update(r['ts_code'] for r in json.loads(path.read_bytes())['rows'])
            except ERRORS:
                pass
    folder=out/'candidate_profit_v1'
    try:
        entries=json.loads((folder/'index.json').read_bytes())['days']
        index={item['signal_date']:item for item in entries}
        require(len(index)==len(entries),'duplicate profit day')
    except ERRORS:
        issues.append('盈利索引待核，按原晋级名单逐股检查。')
        index={}
    for i in range(cal.index(FIRST),cal.index(asof)+1):
        d=cal[i]
        try:
            t,u=cal[i+1:i+3]
            raw=(out/f'three_rank_top10_{d}.json').read_bytes()
            p0=sha(raw)
            if d==asof:
                require(p0==pointer['latest_three_rank_json_sha256'],'latest board')
            doc=board(raw,d,t,u)
            generated=datetime.fromisoformat(doc['generated_at_utc'].replace('Z','+00:00'))
            if live:
                require(date_at(d,'1500')<=generated<=now,'invalid board stamp')
        except ERRORS:
            issues.append(d+' 正式名单或日期未通过核验，未沿用其他日期。')
            days.append(dict(d=d,t=None,u=None,pool=None,kind='partial',issue='正式名单未取得或日期待核。',rows=[],stamp='未取得'))
            continue
        try:
            ridge,profit=ranks(folder,index.get(d),p0,doc)
        except ERRORS:
            ridge,profit={},{}
            issues.append(d+' 盈利指纹或名次未核实。')
        try:
            stages={r['ts_code']:int(r['stage_transition'][0]) for r in doc['rows']}
            features=factor_source(root,d,p0,seed,stages)
        except ERRORS:
            features={}
            issues.append(d+' 涨停数据凭证或名单待核，保留已有快照。')
        day=project(doc,p0,features,ridge,profit,model,outcomes,book,now,live)
        if days and days[-1]['t']==d:
            prev=[r['oc'] for r in days[-1]['rows']]
            if prev and None not in prev:
                day.update(prev=mean(prev),weak=mean(x<=-.05+1e-12 for x in prev))
        days.append(day)
        day['r5_kind']='partial'
        for row in day['rows']:
            row.update(r5_level=None,r5_score=None)
        # Lazy import keeps all labels and pre-cutover audits independent of numeric libraries.
        def infer():
            if __package__:
                from .r5core import forecast, MODEL_SHA as engine_sha, CUTS as model_cuts
                from .levels import CUTS
            else:
                from r5core import forecast, MODEL_SHA as engine_sha, CUTS as model_cuts
                from levels import CUTS
            require(engine_sha==ENGINE and tuple(model_cuts)==CUTS,'R5 parameter mismatch')
            require(outcomes.research_sha and not day.get('input_conflict'),'unconfirmed R5 inputs')
            require(not any(x['kind']=='partial' and not x['t'] for x in days[-62:]),'missing prior list')
            return forecast(root,day,days,cal)
        try:
            entry=daily_levels(day,doc,p0,base,book,now,infer if live and d==asof else None)
            if entry is not None:
                bands[d]=entry
        except Exception as exc:
            print('::warning::R5 unavailable',d,type(exc).__name__,str(exc)[:140])
        n=len(bands.get(d,{}).get('rows',{}))
        if n!=len(day['rows']):
            issues.append(f"{d} 猎锋防守 R5 已核验 {n}/{len(day['rows'])} 条，缺项显示证据不足。")
    issues.extend(outcomes.issues)
    gaps=[day['d'] for day in days if day['d']>=START and day['kind']!='forward' and day['rows']]
    if gaps:
        issues.append('未计入前向日期 '+ '、'.join(gaps)+'。迟到、缺项和本地回放均不补计。')
    issues.append('公告和题材未参与评分。历史回看用当前模型复算，含事后补录。逐年验证只用检验年份之前已知的结果。')
    rawdata=dict(asof=asof,version=model['version'],generated=now.strftime('%Y-%m-%d %H:%M:%S 北京时间'),
                 days=days,progress=progress(days),validation=validation['annual'],official=validation['official'],
                 issues=list(dict.fromkeys(issues)),modelSha=MODEL_SHA,r5Model=R5_MODEL,r5Variant=VARIANT,changesRankings=False)
    try:
        if __package__:
            from .rates import performance
        else:
            from rates import performance
        rawdata['rates']=performance(base,days,asof)
    except (ImportError, *ERRORS) as exc:
        print('::warning::R5 performance unavailable:',type(exc).__name__)
        rawdata['issues'].append('分档盈利率资料不完整，保留原始风险观察。')
    state=pack(book,MODEL_SHA)
    unpack(state,MODEL_SHA)
    template=(HERE/'dashboard.html').read_text(encoding='utf-8')
    require(template.count('__RISK_PAYLOAD__')==1,'template')
    data=encode(rawdata)
    html=template.replace('__RISK_PAYLOAD__',data.decode().replace('<',r'\u003c'))
    site.mkdir(exist_ok=True,parents=True)
    require(not (site/'observations.sqlite').is_symlink(),'invalid observer path')
    (site/'state.json').write_bytes(encode(state))
    (site/'observations.json').write_bytes(data)
    write_db(site/'observations.sqlite',rawdata)
    (site/'index.html').write_text(html,encoding='utf-8')
    try:
        file=encode(dict(schema=LEVELS_SCHEMA,model=R5_MODEL,variant=VARIANT,engine=ENGINE,
                         asof=asof,research_sha256=outcomes.research_sha,days=bands))
        (site/'levels.json').write_bytes(file)
        (site/'levels.sha256').write_text(sha(file)+'\n',encoding='ascii')
    except OSError:
        print('::warning::Risk column data unavailable')
    print('independent-risk',asof,len(days),sum(len(d['rows']) for d in days),'rows,',
          rawdata['progress']['n'],'forward',len(issues)-1,'issues')
    return rawdata

def main():
    ap=argparse.ArgumentParser()
    group=ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--site',type=Path)
    group.add_argument('--check-state',type=Path)
    ap.add_argument('--live',action='store_true')
    args=ap.parse_args()
    if args.check_state:
        book=unpack(json.loads(args.check_state.read_bytes()),MODEL_SHA)
        print('Verified risk archive',len(book),'days')
        return
    root=Path.cwd().resolve()
    if args.live:
        require(os.getenv('GITHUB_ACTIONS')=='true' and os.getenv('GITHUB_REPOSITORY','').lower()=='njedu2023-prog/dc20'
                and os.getenv('GITHUB_REF')=='refs/heads/main' and os.getenv('GITHUB_WORKSPACE')==str(root)
                and args.site.resolve().parent==root/'_site','invalid deployment context')
    build(root,args.site,args.live)

if __name__=='__main__':
    main()
