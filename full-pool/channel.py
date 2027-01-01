"""Atomic full-pool data channel. The write job never runs the forecasting package."""
import base64, gzip, hashlib, json, os, re, sys, time
from pathlib import Path
from urllib import request, error
from bundle import packet

REPO = 'njedu2023-prog/DC20'
MARKET = 'njedu2023-prog/a-share-top3-data'
REF = 'full-pool-data'
FILES = {'latest.json', 'state.json.gz', 'audit.json'}
STATE_PATH = re.compile(r'(?:latest|(?:signals|evidence|market)/[0-9]{8})\.json')
BASE = '20261216'

def check(ok, what):
    if not ok:
        raise ValueError(what)

def dump(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',',':'), allow_nan=False).encode()

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def unpack(raw):
    check(len(raw)<32_000_000,'oversized packet')
    return gzip.decompress(raw)

def api(route, data=None, method=None, *, market=False, absent=False):
    repo = MARKET if market else REPO
    if data is not None:
        check(not market and (route in ('git/trees','git/blobs','git/commits','git/refs') or
              route == 'git/refs/heads/'+REF), 'unexpected write route')
        if route.startswith('git/refs'):
            check(data.get('ref','refs/heads/'+REF)=='refs/heads/'+REF and not data.get('force'), 'unsafe ref')
    url='https://api.github.com/repos/'+repo+'/'+route
    req=request.Request(url, data=dump(data) if data is not None else None, method=method,
        headers={'Content-Type':'application/json','Accept':'application/vnd.github+json','User-Agent':'DC20-full-pool'})
    req.add_unredirected_header('Authorization','Bearer '+os.environ['GITHUB_TOKEN'])
    for i in range(4):
        try:
            with request.urlopen(req, timeout=40) as response:
                return json.load(response)
        except error.HTTPError as e:
            if absent and e.code == 404: return None
            if e.code < 500 or i==3: raise
        except (TimeoutError,error.URLError):
            if i==3: raise
        time.sleep(3*(i+1))

def sha(value):
    check(re.fullmatch('[0-9a-f]{40}',value),'invalid git id')
    return value

def head():
    ref=api('git/ref/heads/'+REF,absent=True)
    if ref is None: return ''
    check(ref['ref']=='refs/heads/'+REF,'unexpected data branch')
    return sha(ref['object']['sha'])

def remote(parent):
    tree=api('git/trees/'+sha(api('git/commits/'+sha(parent))['tree']['sha']))
    check(not tree['truncated'] and {f['path'] for f in tree['tree']}==FILES,'unexpected data tree')
    files={}
    for obj in tree['tree']:
        check(obj['mode']=='100644' and obj['type']=='blob' and obj['size']<32_000_000,'unsafe state object')
        raw=base64.b64decode(api('git/blobs/'+sha(obj['sha']))['content'])
        check(hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()==obj['sha'],'git checksum')
        files[obj['path']]=raw
    return files

def date8(v):
    if isinstance(v,float) and v.is_integer():
        v=int(v)
    check(re.fullmatch('[0-9]{8}',str(v)),'invalid date')
    return str(v)

def validate(data):
    check(data['side']=='full' and len(data['days'])>=62 and len(data['rows'])>=756,'short / foreign account')
    check(str(data['days'][61]['d'])==BASE and str(data['days'][0]['d'])=='20260914','bad seed')
    groups={}
    last=''
    for day in data['days']:
        d,t,u=[str(day[k]) for k in ('d','t','scheduled_exit')]
        check(last<d<t<u and d<=str(data['asof']),'D T T+1 mismatch')
        groups[d]=(t,u,set(),set())
        last=d
    for r in data['rows']:
        t,u,codes,ranks=groups[str(r['d'])]
        check(r['code'] not in codes and str(r['t'])==t and str(r['scheduled_exit'])==u,'duplicate key or date mismatch')
        codes.add(r['code'])
        check(r['stage'] in (2,3) and r['risk_grade'] in range(6),'bad grade or board')
        if r['rank'] is not None:
            check(r['rank'] not in ranks,'duplicate rank')
            ranks.add(r['rank'])
        check(r['state'] in ('PENDING','UNKNOWN','SETTLED','NO_FILL'),'unknown state')
        check(r['state']=='SETTLED' or (r.get('net_return') in (None,0) and r.get('net_fen') in (None,0)),'unearned P&L')
        if r['state']=='SETTLED':
            check(u<=date8(r.get('exit_date') or r.get('known_date'))<=str(data['asof']),'bad exit date')
    for _,_,codes,ranks in groups.values():
        check(ranks==set(range(1,len(ranks)+1)),'non-contiguous rank')
    return last

def check_new_freeze(data, previous):
    """A timely start alone cannot qualify a late snapshot as today's delivery."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    day = data['days'][-1]
    if str(day['d']) != str(data['asof']) or str(day['d']) <= str(previous['days'][-1]['d']):
        return  # Settlement only. Historical replays keep their original labels.
    recorded = datetime.fromisoformat(day['recorded'])
    check(recorded.utcoffset() is not None, 'missing freeze timezone')
    stamp = recorded.astimezone(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d%H%M%S')
    check(day['mode'] == '前向冻结' and str(day['d'])+'191000' <= stamp < str(day['t'])+'091500',
          'new D frozen outside delivery window; no late publication')

def verify(files, previous=None):
    check(set(files)==FILES,'unapproved output')
    audit=json.loads(files['audit.json'])
    for key in FILES-{'audit.json'}:
        check(digest(files[key])==audit['files'][key],'output digest '+key)
    archive=json.loads(unpack(files['state.json.gz']))
    check(all(STATE_PATH.fullmatch(k) for k in archive),'foreign state path')
    data=archive['latest.json']
    last=validate(data)
    packet_data=json.loads(files['latest.json'])
    raw=unpack(base64.b64decode(packet_data['payload'],validate=True))
    check(packet_data['version']==1 and digest(raw)==packet_data['sha256'],'bad public checksum')
    ui=json.loads(raw)
    check(validate(ui)==last and str(data['asof'])==ui['asof']==packet_data['asof']==audit['asof'],'asof mismatch')
    def index(d):
        return {(str(r['d']),r['code']):r for r in d['rows']}
    rows=index(data)
    projected=index(ui)
    check(rows.keys()==projected.keys() and len(rows)==audit['rows'],'stock mismatch')
    static='name stage rank base_rank score promotion_rank promotion_prob risk_grade risk_score'.split()
    result='state net_return net_fen exit_date'.split()
    for key,row in rows.items():
        for k in static+result:
            if k=='exit_date' or row['state']!='SETTLED' and k in ('net_fen','net_return'):continue
            check(row.get(k)==projected[key].get(k),f'public row mismatch {key} {k}')
        if row.get('exit_date'):
            check(date8(row['exit_date'])==projected[key]['exit_date'],'exit mismatch')
    # A successful run must prove both the market receipt and each frozen name.
    for day in data['days'][62:]:
        d=date8(day['d'])
        seal=archive[f'signals/{d}.json']
        snap=seal['snapshot']
        check(seal['digest']==digest(dump(snap)) and snap['day']==day, 'unverified frozen D')
        market=archive[f'market/{d}.json']
        check(market['source_repository']==MARKET and market['trade_date']==d
              and market['source_repo']['resolved_commit']==sha(market['source_commit']),'wrong market identity')
        check(market['receipt_sha256']==digest(dump({k:v for k,v in market.items() if k!='receipt_sha256'})),
              'bad market receipt')
        source=f'DC20/full_pool_lab/incoming/{d[:4]}/{d}/_sync_meta.json'
        check(snap['inputs'].get(source)==digest(dump(market)), 'signal not bound to market receipt')
        frozen=index(snap)
        check(len(frozen)==len(snap['rows']) and set(frozen)=={k for k in rows if k[0]==d},'signal roster changed')
        for key,r in frozen.items():
            for k in static+['anchor','t','scheduled_exit']:
                check(r.get(k)==rows[key].get(k),f'published signal drift {key} {k}')
    if previous:
        old=json.loads(unpack(previous['state.json.gz']))
        prev=old['latest.json']
        check(str(prev['asof'])<=str(data['asof']) and data['days'][:len(prev['days'])]==prev['days'],'history rollback')
        check_new_freeze(data, prev)
        for name,body in old.items():
            check(name in archive and (not name.startswith(('market/','signals/')) or body==archive[name]),'changed seal '+name)
        for key,row in index(prev).items():
            for k in static+(result if row['state'] in ('NO_FILL','SETTLED') else []):
                check(rows[key].get(k)==row.get(k),f'changed frozen row {key} {k}')
    return archive,audit

def restore(root,out,initial):
    parent=head()
    if parent:
        snapshot,_=verify(remote(parent))
        for name,data in snapshot.items():
            path=root/'state'/name
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(dump(data))
    else:
        check(initial,'no state ref, refusing to recreate outside launch')
    out.mkdir(exist_ok=True)
    (out/'parent').write_text(parent or 'NEW')
    if not initial:
        market=sha(api('commits/main',market=True)['sha'])
        (out/'source').write_text(market)
        print('Pinned market revision',market)
    print('Restored',parent or 'launch seed')

def stage(root,out):
    archive={}
    for path in (root/'state').rglob('*'):
        check(not path.is_symlink(),'symlink in state')
        if path.is_dir():continue
        name=path.relative_to(root/'state').as_posix()
        check(STATE_PATH.fullmatch(name),'unexpected file')
        archive[name]=json.loads(path.read_bytes())
    data=archive['latest.json']
    last=validate(data)
    if (out/'source').exists():
        import csv
        from datetime import datetime
        from zoneinfo import ZoneInfo
        calendar=root/'approved_sse.csv'
        if not calendar.exists():
            calendar=root/'DC20/r5_release/site/data/market/trade_cal_sse.csv'
        with calendar.open(encoding='utf-8-sig') as f:
            sessions=[r['cal_date'] for r in csv.DictReader(f) if r['is_open']=='1']
        now=datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d%H%M%S')
        check(now[:8]<=sessions[-1], 'expired trade calendar')
        expected=max(d for d in sessions if d+'150000'<=now)
        check(str(data['asof'])==expected and last==min(expected,sessions[-3]),'upstream data incomplete or stale')
        for day in data['days']:
            i=sessions.index(str(day['d']))
            check([str(day['t']),str(day['scheduled_exit'])]==sessions[i+1:i+3], 'market calendar mismatch')
    files={'state.json.gz':gzip.compress(dump(archive),mtime=0),
           'latest.json':packet((root/'public/index.html').read_text()).encode()}
    # Rebuild observations from the already pinned local D files. Never
    # change state/, the sealed model inputs or the settlement calculation.
    if (root/'DC20/full_pool_lab/incoming').is_dir():
        try:
            from risk_market import build_market
            market = build_market(root, Path(__file__).with_name('risk-market.json'))
            check(market['schema'] == 1 and market['asof'] == str(data['asof']), 'risk supplement asof')
            # Older observations are packaged only on the risk page. Keep the
            # shared daily feed small, including when replaying the first 62 D.
            book = {d: v for d, v in market['days'].items() if d > BASE}
            check(set(book) == {str(day['d']) for day in data['days'][62:]}, 'risk dates')
            for d, batch in book.items():
                snap = archive[f'signals/{d}.json']['snapshot']
                check(batch['pin'] == snap['pin'] and batch['t'] == str(snap['day']['t'])
                      and batch['receipt'] == archive[f'market/{d}.json']['receipt_sha256']
                      and set(batch['rows']) == {r['code'] for r in snap['rows']}, 'risk D mismatch')
            # Bind the displayed counts to the same point-in-time evidence as
            # the offline export. Do not expose settlement fields as D inputs.
            from risk_dataset import evidence, labels
            proof = evidence(archive, market['asof'])
            targets = {}
            for r in data['rows']:
                d, code = str(r['d']), r['code']
                if d in book:
                    y = labels(r, book[d]['rows'][code], proof, market['asof'])
                    targets.setdefault(d, {})[code] = {k: y[k] for k in ('R1', 'R2', 'R4', 'R5')}
            package = json.loads(files['latest.json'])
            ui = json.loads(unpack(base64.b64decode(package['payload'])))
            ui['riskBook'] = dict(schema=1, asof=market['asof'], days=book, targets=targets)
            body = dump(ui)
            check(not re.search(rb'<[a-z!/?]', body, re.I), 'unsafe supplemental text')
            package.update(sha256=digest(body), payload=base64.b64encode(gzip.compress(body, mtime=0)).decode())
            enriched = dump(package)
            check(len(enriched) < 32_000_000, 'oversized risk packet')
            files['latest.json'] = enriched
            print('Full-pool risk observations:', len(book), 'signal days')
        except Exception as exc:
            print('::warning::Full-pool risk observations omitted:', type(exc).__name__)
    audit=dict(files={k:digest(v) for k,v in files.items()},asof=str(data['asof']),d=last,days=len(data['days']),
               rows=len(data['rows']),scored=sum(r['rank'] is not None for r in data['rows']),
               gaps=sum(r.get('reason')=='PENDING_EXIT_MISSING_MINUTES' for r in data['rows']))
    files['audit.json']=dump(audit)
    verify(files)
    for name,raw in files.items():
        (out/name).write_bytes(raw)
    print('Validated',audit)

def publish(out):
    expected=(out/'parent').read_text().strip()
    parent=head()
    check((parent or 'NEW')==expected,'concurrent data change')
    files={k:(out/k).read_bytes() for k in FILES}
    previous=remote(parent) if parent else None
    prior=verify(previous)[0] if previous else None
    next_state,audit=verify(files,previous)
    if previous==files:
        print('Verified unchanged',parent,audit)
    else:
        tree=[]
        for name,raw in sorted(files.items()):
            blob=api('git/blobs',dict(encoding='base64',content=base64.b64encode(raw).decode()))
            tree.append(dict(path=name,mode='100644',type='blob',sha=sha(blob['sha'])))
        tree_id=sha(api('git/trees',dict(tree=tree))['sha'])
        commit=sha(api('git/commits',dict(tree=tree_id,parents=[parent] if parent else [],
            message='Full pool data '+audit['asof']+' · '+os.environ['GITHUB_SHA'][:12]))['sha'])
        check(remote(commit)==files,'read-back failed before publication')
        check(head()==parent,'state advanced during run')
        if parent:
            api('git/refs/heads/'+REF,dict(sha=commit,force=False),'PATCH')
        else:
            api('git/refs',dict(ref='refs/heads/'+REF,sha=commit))
        check(head()==commit and remote(commit)==files,'published ref verification failed')
        print('Published',commit,audit)
    check(not audit['gaps'],'new signals preserved, missing minute evidence requires retry')
    # Keep unresolved legacy exceptions separate from newly missing evidence.
    if prior:
        known={(str(r['d']),r['code']) for r in prior['latest.json']['rows'] if r['state']=='UNKNOWN'}
        issues=[(str(r['d']),r['code'],r['reason']) for r in next_state['latest.json']['rows']
                if r['state']=='UNKNOWN' and (str(r['d'])>BASE or (str(r['d']),r['code']) not in known)]
        check(not issues, 'new signals preserved, verify unresolved outcomes '+str(issues[:12]))

if __name__=='__main__':
    mode,work,folder=sys.argv[1:]
    if mode=='restore':restore(Path(work),Path(folder),os.environ['GITHUB_EVENT_NAME']=='push')
    elif mode=='stage':stage(Path(work),Path(folder))
    elif mode=='publish':publish(Path(folder))
    else:raise ValueError(mode)
