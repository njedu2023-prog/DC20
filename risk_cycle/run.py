"""Build one isolated research ledger. Only a verified new D-night can emit forecasts."""
import argparse
from datetime import datetime
from zoneinfo import ZoneInfo
import hashlib
import json
from pathlib import Path
import re

from core import date, digest, encode, inputs, require, run_task

SYSTEM = 'DC20-FULL'
HEADER = dict(schema=1,system=SYSTEM)
BJ = ZoneInfo('Asia/Shanghai')
TASKS = ('R1','R2','R4','R5','X3-1','X3-2','X3-13')


def policy(task, features, pin):
    # Policy values are a preregistered research design, not the live R5/X3 rule.
    loss=task.startswith('X3-')
    return dict(version='FULL-r1',pin=pin,features=list(features),maturity='t' if task in ('R1','R2') else 'u',
                objective='loss' if loss else 'event',
                minimum=dict(rows=100,days=60,positive=10,negative=10),
                tail=0.10 if loss else 0.40 if task=='R5' else 0.20,score_floor=0.80 if loss else 0.,
                precision_floor=0.80,gain_floor=0.02,check_days=60,check_alerts=20,stop_days=120,cooldown=20)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def previous(root, recipe):
    if root is None:
        return dict(asof='',tasks={},samples={}),[],{}
    files=json.loads((root/'audit.json').read_bytes())
    require(files['system']==SYSTEM and files['schema']==1, 'foreign ledger')
    history,models=[],{}
    state=None
    for name,h in sorted(files['files'].items()):
        require(re.fullmatch(r'(?:state|latest|models/[a-f0-9]{64}|frozen/[0-9]{8})\.json',name), 'archive path')
        raw=(root/name).read_bytes()
        require(sha(raw)==h, 'previous receipt mismatch')
        obj=json.loads(raw)
        require(all(obj.get(k)==v for k,v in HEADER.items()), 'archive scope')
        if name.startswith('models/'):
            require(name=='models/'+digest(obj)+'.json','modified model')
            models[digest(obj)]=obj
        elif name.startswith('frozen/'):
            require(name=='frozen/'+date(obj['d'])+'.json' and obj['policy']==recipe,'foreign forecast')
            history.append(obj)
        elif name=='state.json':
            state=obj
    require(state and state['policy']==recipe and set(state['tasks'])==set(TASKS)
            and state['asof']==files['asof'] and 'latest.json' in files['files'], 'policy needs a separate ledger')
    return state,history,models


def verify_transition(past,rows):
    """Allow only the addition of new D samples and maturation of unresolved outcomes."""
    new={(q['d'],q['code']):q for q in rows}
    for old in past:
        key=(old['d'],old['code'])
        row=new.get(key)
        require(row and inputs(old)==inputs(row), 'D evidence changed '+str(key))
        if old['y'] is not None:
            require(row==old,'resolved label changed '+str(key))


def build(samples, specs, d, root, dest, now, signed):
    require(set(samples)==set(specs)==set(TASKS),'incomplete task registry')
    require(now.tzinfo is not None,'clock needs timezone')
    clock=now.astimezone(BJ)
    today=clock.strftime('%Y%m%d')
    require(date(d)<=today,'future batch')
    key=digest(specs)
    old,history,models=previous(root,key)
    require(old['asof']<=d,'stale input')
    seal=next((day for day in history if day['d']==d),None)
    on_time=(d==today and clock.hour>=15 and signed)
    advance=on_time and seal is None
    state=dict(**HEADER,asof=d,policy=key,definitions=specs,tasks={},samples=samples)
    packet=dict(**HEADER,asof=d,policy=key,tasks={},latest_frozen=None,actual_execution_claimed=False)
    calls={}
    for task in TASKS:
        rows=samples[task]
        verify_transition(old['samples'].get(task,[]),rows)
        status,summary,new=run_task(SYSTEM,task,specs[task],rows,d,old['tasks'].get(task),history,models,advance)
        state['tasks'][task]=status
        calls[task]=new if advance else seal['tasks'][task] if seal else []
        predictions=[s for s in calls[task] if s['scores']]
        summary.update(predicted=len(predictions),alerts=sum(bool(s['research_alert']) for s in predictions),
                       candidate_alerts=sum(bool(s['scores'].get(status['challenger'],{}).get('alert')) for s in predictions))
        packet['tasks'][task]=summary
    if advance:
        seal=dict(**HEADER,d=d,at=clock.isoformat(),policy=key,tasks=calls)
        history.append(seal)
    if history:
        packet['latest_frozen']=history[-1]['d']
    packet['signed_today']=bool(seal)
    packet['forecasts']=calls
    dest.mkdir(parents=True,exist_ok=False)
    files={}
    def write(path,obj):
        data=encode(obj)
        p=dest/path
        p.parent.mkdir(exist_ok=True)
        with p.open('xb') as f:
            f.write(data)
        files[path]=sha(data)
    for record in history:
        write('frozen/'+record['d']+'.json',record)
    for mid,model in models.items():
        write('models/'+mid+'.json',model)
    write('state.json',state)
    write('latest.json',packet)
    write('audit.json',dict(**HEADER,asof=d,files=files))
    return packet


def main():
    from full_pool import datasets, FEATURES, PIN
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--pool',type=Path,required=True)
    a.add_argument('--x3',type=Path,required=True)
    a.add_argument('--previous',type=Path)
    a.add_argument('--out',type=Path,required=True)
    args=a.parse_args()
    d=date(json.loads((args.pool/'audit.json').read_bytes())['asof'])
    samples=datasets(args.pool,args.x3,d)
    specs={task:policy(task,FEATURES[task],PIN) for task in TASKS}
    # Only use a completed full-pool X3 handoff. A lagging handoff may refresh labels,
    # but cannot consume today's one chance to record a candidate forecast.
    signed=False
    for folder in ('freeze','no_seat'):
        path=args.x3/folder/'full'/(d+'.json')
        if path.is_file():
            record=json.loads(path.read_bytes())
            obj=record['data']
            at=datetime.fromisoformat(obj['frozen_at']).astimezone(BJ)
            require(obj['side']=='full' and obj['d']==d and obj['model']=='X3' and obj['version']==1
                    and sha(encode(obj).rstrip(b'\n'))==record['sha256']
                    and at.strftime('%Y%m%d')==d and at.hour>=15 and at<=datetime.now(BJ),'invalid X3 handoff')
            signed=True
    report=build(samples,specs,d,args.previous,args.out,datetime.now(BJ),signed)
    if report['signed_today'] and (args.previous is None or not (args.previous/'frozen'/(d+'.json')).exists()):
        require(datetime.now(BJ).strftime('%Y%m%d')==d,'crossed D-night window')
    print('Research only',d,'sealed',report['signed_today'])
    for k,r in report['tasks'].items():
        print(k,r['stage'],r['ready'],'mature;',r['days'],'days;',r['positive'],'events;',r['predicted'],'forecasts')


if __name__=='__main__':
    main()
