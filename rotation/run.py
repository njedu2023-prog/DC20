"""Read-only collection, model update, evaluation and rendering. Writes only the staging directory."""
from pathlib import Path
from datetime import datetime
from http.client import HTTPException
import csv,gzip,json,os,sys,copy
from engine import PROJECT,VERSION,TRACKS,digest,dump,check,close_cycle,empty,rt_eligible
from adapter import board,calendar,market,basket,closes,clock,nowcn
import channel,minute
from evidence import history

ROOT=Path('data/market')
def view(event,status,now):
    snap=event['ticks'][max(event['ticks'])] if event['ticks'] else None
    out=dict(project=PROJECT,version=VERSION,d=event['d'],t=event['t'],created=now.isoformat(timespec='seconds'),
             minute={k:v for k,v in snap.items() if k not in ('sector_rt','stock_rt','closing')} if snap else None,
             review=event.get('review'),status=status,models={k:{a:b for a,b in v.items() if a not in ('coef','intercept','rates')} for k,v in event['models'].items()})
    for key in ('stock','sector'):
        live={r['id']:r for r in snap[key+'_rt']} if snap else {}
        out[key]=[]
        for row in event[key]:
            rt=live.get(row['id'],{})
            info={k:v for k,v in row.items() if k not in ('x','y','ledger','confirmed','three')}
            out[key].append(dict(info,live=rt.get('live'),breadth=rt.get('breadth'),rtScore=rt.get('score'),rtUse=rt.get('use'),rtBase=rt.get('ref')))
    return out

def markdown(doc):
    def esc(x):return str(x).replace('|','｜').replace('<','＜').replace('>','＞').replace('\n',' ')
    def score(x):return '—' if x is None else f'{x:.3f}'
    m=doc['minute']
    lines=['# 全池版 · 行业和个股轮动观察','',f"D {doc['d']}　→　T {doc['t']}　·　{doc['created']}",'',doc['status'],'']
    if m:lines.extend([f"**{m['kind']}快照　{m['date']} {m['time']}**　同分钟覆盖 {m['hit']}/{m['total']} 只。超过下一闭合点 5 分钟请按历史看待。",''])
    if doc.get('review'):
        v=doc['review']
        lines+=['**16:00 盘后复核**　'+v['result']+f"　覆盖 {v['covered']}/8　缺档 "+('、'.join(v['missing']) or '无'),'']
    lines.extend(['仅用于独立研究。GitHub 页面为快照。分数未经概率校准，盘中分按可用样本更新，不构成交易指令。','',
                  '## 榜内个股','','|盈|个股|所属行业|路径与量能|剔除后阶段|续强 / 回流 / 新进|收盘基准|候选|分钟状态|盘中采用|同刻基准|盘中候选|',
                  '|---:|---|---|---|---|---:|---:|---:|---|---:|---:|---:|'])
    for r in doc['stock']:
        lines.append('|'+ '|'.join(map(esc,[r['rank'] or '—',r['name'],r['industry'],r['phase'],r['peer'],
             f"{r['keep']} / {r['returned']} / {r['fresh']}",score(r['base']),score(r['score']),r['live'] or '—',score(r['rtUse']),score(r['rtBase']),score(r['rtScore'])]))+'|')
    lines.extend(['','## 行业周期','','|行业|D 涨停|阶段|任务|收盘基准|候选|活跃样本盘中状态|盘中采用|同刻基准|盘中候选|','|---|---:|---|---|---:|---:|---|---:|---:|---:|'])
    for r in doc['sector']:
        lines.append('|'+ '|'.join(map(esc,[r['id'],r['n'],r['phase'],r['route'],score(r['base']),
            score(r['score']),r['live'] or '—',score(r['rtUse']),score(r['rtBase']),score(r['rtScore'])]))+'|')
    lines.extend(['','## 训练与复核','','|模型|训练行数|有效前向日|候选减基准误差|采用|','|---|---:|---:|---:|---|'])
    for key,label in zip(TRACKS,['行业','个股','盘中行业','盘中个股']):
        r=doc['models'][key]
        lines.append(f"|{label}|{r['n']}|{r['days']}|{score(r['delta'])}|"+('候选' if r['active'] else '基准')+'|')
    lines.extend(['','仅比较 T 日收盘行业强度和个股晋级。尚无报价时留空，成交及盈亏独立核验。推荐使用自动刷新的本地观察页。'])
    return ('\n'.join(lines)+'\n').encode()

def stage(dest,parent,state,event,status,now):
    doc=view(event,status,now)
    doc['history']=history(state)
    report=state.get('phaseReport') or {}
    if report.get('d')==doc['d'] and report.get('t')==doc['t']:
        from phase_learning import classification
        doc['transition']=dict(report,classification=classification(state['phaseStudy']))
    if state.get('profitStudy') and not state.get('profitPending'):
        try:
            from cycle_profit import public
            profit=public(state['profitStudy'])
            check((profit['d'],profit['t'])==(doc['d'],doc['t']),'组合预测时点不符')
            dump(profit)
            doc['cycleProfit']=profit
        except Exception as exc:
            print('::warning::组合盈利展示待核',type(exc).__name__)
    if state.get('radarStudy') and not state.get('radarPending'):
        try:
            import radar
            snapshot=radar.public(state['radarStudy'])
            check((snapshot['d'],snapshot['t'])==(doc['d'],doc['t']),'热点预测时点不符')
            dump(snapshot)
            doc['radar']=snapshot
        except Exception as exc:
            print('::warning::热点预测展示待核',type(exc).__name__)
    b={'latest.json':dump(doc),'state.json.gz':gzip.compress(dump(state),compresslevel=5,mtime=0),'README.md':markdown(doc)}
    receipt=dict(project=PROJECT,version=VERSION,parent=parent,created=doc['created'],d=doc['d'],t=doc['t'],
                 files={name:digest(v) for name,v in b.items()})
    b['audit.json']=dump(receipt)
    dest.mkdir(parents=True,exist_ok=True)
    for name,data in b.items():(dest/name).write_bytes(data)
    print(status,doc['d'],doc['t'],'行业',len(doc['sector']),'个股',len(doc['stock']),'存档字节',len(b['state.json.gz']))

def outputs(**params):
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a') as file:
            for k,v in params.items():print(k+'='+str(v),file=file)

def reconcile(prev,mk,cal,d,rev,now):
    """Check the frozen 15:00 snapshot against T's independent daily archive."""
    if not prev or not prev.get('forward') or prev.get('t')!=d or 'nightly' in prev:return
    try:
        ticks=prev['ticks']
        tick=ticks.get('15:00')
        matched=None
        if tick:
            daily=closes(channel.file(f'data/market/raw/{d[:4]}/{d}/daily.csv',rev),d)
            members=basket(mk,cal,prev['d'])
            actual=minute.signature({c:daily[c] for c in members if c in daily})
            matched=tick['closing']==actual
        prev['nightly']=dict(checked=now.isoformat(timespec='seconds'),
            matched=matched,covered=len(ticks),review_received=bool(prev.get('review')))
    except (RuntimeError,OSError,HTTPException,ValueError,KeyError,TypeError,csv.Error):
        # Missing receipt means quarantine. Later runs may retry, never refit a frozen D.
        print('::warning::盘中收盘归档未通过独立核验，隔离本日盘中样本')

def phase_frames(state, root, *, with_funds=True):
    from scripts.industry_heat import market_history
    from scripts.cycle_research import build_frames
    events=state['days']
    board={d:{r['id'] for r in e['stock']} for d,e in events.items()}
    funds=json.loads((root/'scripts'/'industry_cycle.json').read_bytes()) if with_funds else {}
    frames=build_frames(root,market_history(root),board,funds,events)
    check([f['d'] for f in frames]==sorted(events),'周期研究日期不一致')
    return frames

def phase_update(state, root, now=None):
    """Commit the independent study only as a complete unit, after computing D."""
    from phase_learning import update
    events=state['days']
    store=copy.deepcopy(state.get('phaseStudy',{}))
    frames=phase_frames(state,root)
    report=update(store,frames,now or nowcn())
    check(report['d']==max(events) and report['t']==events[max(events)]['t'],'周期预测时点不符')
    state.update(phaseStudy=store,phaseReport=report)

def profit_update(state, root, book, source):
    """Recheck even on the same D. A late exit must not refit an old prediction."""
    import cycle_profit
    store=copy.deepcopy(state.get('profitStudy',{}))
    frozen=store.get('days',{})
    frames=[] if book['asof'] in frozen else [
        f for f in phase_frames(state,root) if f['d'] not in frozen]
    cycle_profit.update(store,frames,state['days'],book,nowcn(),source,clock=nowcn)
    dump(cycle_profit.public(store))
    state['profitStudy']=store
    state.pop('profitPending',None)

def radar_update(state, root, mk, source):
    """Do not let a backfilled industry universe select event labels or features."""
    import radar
    check(not state.get('profitPending'),'原规则成交凭据待核')
    store=copy.deepcopy(state.get('radarStudy',{}))
    frozen=store.get('days',{})
    frames=[] if max(state['days']) in frozen else [
        f for f in phase_frames(state,root,with_funds=False) if f['d'] not in frozen]
    try:
        funds=json.loads((root/'scripts'/'industry_cycle.json').read_bytes()) if frames else {}
    except (OSError,ValueError):
        funds={}
    radar.update(store,frames,state['days'],mk,funds,state['profitStudy']['days'],source,nowcn(),clock=nowcn)
    dump(radar.public(store))
    state['radarStudy']=store
    state.pop('radarPending',None)

def run():
    now=nowcn();date=now.strftime('%Y%m%d')
    flags,cal=calendar((ROOT/'trade_cal_sse.csv').read_bytes())
    schedule=os.environ.get('SCHEDULE','')
    kind,point=clock(now,flags,schedule)
    if kind=='错过本轮':
        print('::warning::调度到达过晚，保留缺档，不回填',point);return
    manual=os.environ.get('GITHUB_EVENT_NAME') in ('push','workflow_dispatch')
    if kind in ('休市','非采集时间') and not manual:
        print(date,kind,'跳过');return
    live=kind in ('盘中','收盘','午休','盘后')
    if os.environ.get('GITHUB_EVENT_NAME')=='push':live=False
    rev=channel.sha(os.environ['GITHUB_SHA'])
    parent,old=channel.restore()
    state=old or empty()
    source=channel.head('full-pool-data')
    book=board(channel.file('latest.json',source),channel.file('audit.json',source),cal)
    d=book['asof'];t=book['dates'][d]['t']
    check(d<=date,'拒绝未来信号')
    if live:check(t==date,'上一个交易日榜单未就绪')
    # 23 consecutive sessions are needed for a three-board stock plus its prior 20.
    start=cal[cal.index(min(book['dates']))-22]
    mk=market(ROOT/'raw',cal,start,d)
    before=digest(dump(state))
    prev=state['days'].get(cal[cal.index(d)-1])
    if not live:reconcile(prev,mk,cal,d,rev,now)
    event=close_cycle(state,book,mk,cal,now,{'market':rev,'full':source,'packet':book['sha']})
    status='收盘研究已就绪，等待下一交易日' if event['forward'] else '历史复算，不计前向'
    issue=False
    if live:
        check(event['forward'] and 'models' in event,'没有盘前封存记录')
        members=basket(mk,cal,d)
        if kind=='盘后':
            issue=not minute.review(event,members,now)
            status='16:00 盘后复核 · '+event['review']['result']
            now=nowcn()
        else:
            if point in event['ticks']:return
            refs=closes(channel.file(f'data/market/raw/{d[:4]}/{d}/daily.csv',rev),d)
            try:
                limits,bars=minute.collect(members,date)
                now=nowcn()
                if not minute.update(event,members,refs,limits,bars,now,kind,point):
                    print('已冻结过该时点');return
                snap=event['ticks'][point]
                status=f"30 分钟闭合已核验，涨停参考覆盖 {snap['reference']}/{snap['hit']}，其余用前收观察"
            except (ValueError,KeyError,TypeError,TimeoutError):
                print('::warning::半小时接收、覆盖或时间检查未通过')
                status=point+' 未通过采集检查，保留前次有效快照，请检查时间'
                issue=True
    else:
        if not manual:
            expected=max(s for s in cal if s<date or (s==date and now.hour>=20))
            check(d==expected,'全池尚未更新至预期信号日，将在下一轮补验')
        if prev and prev.get('forward') and not rt_eligible(prev):
            print('::warning::前一轮收盘或盘后复核不完整，请检查对应 T 日')
            status+=f" · {d} 盘后待核，覆盖 {len(prev['ticks'])}/8"
        if state.get('phaseReport',{}).get('d')!=d:
            try:
                phase_update(state,ROOT.resolve().parents[1])
            except Exception as exc:
                print('::warning::周期研究未通过核验，保留原观察与冻结记录',type(exc).__name__)
                status+=' · 周期迁移待核'
                issue=True
            now=nowcn()
        try:
            profit_update(state,ROOT.resolve().parents[1],book,source)
        except Exception as exc:
            print('::warning::组合盈利未通过核验，保留既有研究与账本',type(exc).__name__)
            status+=' · 组合盈利待核'
            state['profitPending']=True
            issue=True
        try:
            radar_update(state,ROOT.resolve().parents[1],mk,dict(market=rev,full=source))
        except Exception as exc:
            print('::warning::热点预测待核，既有档案不变',type(exc).__name__)
            status+=' · 热点预测待核'
            state['radarPending']=True
            issue=True
        now=nowcn()
        if before==digest(dump(state)) and not manual:
            print('无新增收盘信息');return
    stage(Path('delivery'),parent,state,event,status,now)
    outputs(publish='yes',degraded='yes' if issue else 'no')

if __name__=='__main__':
    sys.path.insert(1,str(Path(__file__).resolve().parents[1]))
    run()
