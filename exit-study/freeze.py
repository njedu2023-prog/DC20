"""Freeze one T-day research packet, never touch rankings, orders or account returns."""
from __future__ import annotations
import base64,hashlib,json,os,re,sys
from datetime import datetime,timezone,timedelta
from pathlib import Path
from urllib import request,error
import pricing,source,support,ceiling

DIR=Path(__file__).resolve().parent
TZ=timezone(timedelta(hours=8))
REF='exit-plan-data'
def ensure(ok,msg):
    if not ok:raise ValueError(msg)
def pack(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(x):
    return hashlib.sha256(pack(x)).hexdigest()
def target(now):
    stamp=now.astimezone(TZ)
    if stamp.hour>=22:return stamp.strftime('%Y%m%d')
    if stamp.hour<9:return (stamp-timedelta(days=1)).strftime('%Y%m%d')
    return None
def valid_window(b,now):
    ensure(not b.get('fixture_only'),'fixture forbidden')
    day=target(now)
    ensure(b['t']==day and source._date(b['d'])<day<source._date(b['u']),'outside D/T/T+1 window')
    ensure(now.astimezone(TZ).strftime('%Y%m%d%H%M')<b['u']+'0930','late plan')
    for key in ('signal','market'):ensure(re.fullmatch('[a-f0-9]{40}',b[key]),'bad source hash')
def assemble(batch,now):
    valid_window(batch,now)
    primary=json.loads((DIR/'price.json').read_text());fund=pricing.load()
    ensure(str(max(primary['cutoff'],fund['cutoff']))<batch['d'],'training boundary')
    stats=support.load()
    ensure(str(stats['cutoff'])<batch['d'],'support training boundary')
    frontier=ceiling.load()
    ensure(str(frontier['cutoff'])<batch['d'],'ceiling training boundary')
    output=[]
    for x in sorted(batch['rows'],key=lambda r:r['code']):
        ensure(x['d']==batch['d'] and x['t']==batch['t'],'mixed dates')
        p=pricing.make(x,primary)
        have=all(x.get(y+'_'+k) is not None for y in ('d','t') for k in ('net_mf_amount','large_net'))
        if have:
            f=pricing.make(x,fund)
            p['fund']={k:f[k] for k in ('a','b','c','end','p1','p2','p3','prob','edge')}
        estimate=support.predict(x,stats,p)
        if estimate is not None:
            p['support']=estimate
            p['ceiling']=ceiling.predict(x,frontier,estimate)
        output.append(p)
    ensure(len(set(p['code'] for p in output))==len(output),'duplicate code')
    return dict(d=batch['d'],t=batch['t'],u=batch['u'],market=batch['market'],signal=batch['signal'],
        frozen=now.astimezone(TZ).isoformat(timespec='seconds'),models=[digest(primary),digest(fund),digest(stats),digest(frontier)],
        evidence=digest(batch['rows']),rows=output,unavailable=batch.get('unavailable',[]))
def call(route,body=None,method=None):
    if body is None:
        return json.loads(source._read(source.API+source.SIGNAL+'/'+route))
    ensure(route in ('git/trees','git/commits','git/refs','git/refs/heads/'+REF),'write target')
    if route.startswith('git/refs'):
        ensure(body.get('ref','refs/heads/'+REF)=='refs/heads/'+REF and not body.get('force'),'invalid ref')
    req=request.Request(source.API+source.SIGNAL+'/'+route,data=pack(body),method=method or 'POST',
        headers={'User-Agent':'DC20-exit-study','Accept':'application/vnd.github+json','Content-Type':'application/json'})
    req.add_unredirected_header('Authorization','Bearer '+os.environ['GITHUB_TOKEN'])
    with request.build_opener(source._NoRedirect()).open(req,timeout=40) as response:
        return json.load(response)
def read_book():
    try:head=source._head(source.SIGNAL,REF)
    except error.HTTPError as exc:
        if exc.code!=404:raise
        return None,dict(version=1,days=[])
    book=json.loads(source._read(source.API+source.SIGNAL+'/contents/latest.json?ref='+head,raw=True))
    ensure(book['version']==1 and isinstance(book['days'],list),'bad history')
    keys=[source._date(x['t']) for x in book['days']]
    ensure(keys==sorted(set(keys)),'duplicate T')
    return head,book
def publish(parent,book,record):
    days=book['days']
    ensure(not days or days[-1]['t']<record['t'],'no overwrites or backfills')
    body=dict(version=1,days=days+[record])
    tree=call('git/trees',{'tree':[dict(path='latest.json',mode='100644',type='blob',content=pack(body).decode())]})['sha']
    sha=call('git/commits',dict(tree=tree,parents=[parent] if parent else [],message='Freeze DC20 research exits for T '+record['t']))['sha']
    if parent:call('git/refs/heads/'+REF,dict(sha=sha,force=False),'PATCH')
    else:call('git/refs',{'ref':'refs/heads/'+REF,'sha':sha})
    remote,checked=read_book()
    ensure(remote==sha and checked==body,'published plan mismatch')
    return sha
def main():
    ensure(os.environ.get('GITHUB_REPOSITORY')==source.SIGNAL and os.environ.get('GITHUB_REF')=='refs/heads/main'
           and os.environ.get('GITHUB_EVENT_NAME') in ('schedule','workflow_dispatch'),'main schedule or dispatch only')
    t=target(datetime.now(TZ))
    if not t:print('Outside publication window');return
    parent,book=read_book()
    if any(r['t']==t for r in book['days']):print('Already frozen',t);return
    batch=source.fetch(t)
    if not batch:print('No positions due',t);return
    if batch['rows']:
        try:source.add_flow(batch)
        except (ValueError,TimeoutError,ConnectionError):
            print('::warning::Money flow unavailable. Keep the independent price policy only.')
    entry=assemble(batch,datetime.now(TZ))
    print('Verified',publish(parent,book,entry),'D',entry['d'],'T',t,'exit',entry['u'],
          'prices',len(entry['rows']),'fund comparisons',sum('fund' in r for r in entry['rows']),
          'support estimates',sum('support' in r for r in entry['rows']),
          'ceiling estimates',sum('ceiling' in r for r in entry['rows']))
if __name__=='__main__':main()
