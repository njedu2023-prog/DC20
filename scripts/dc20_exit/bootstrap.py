"""One-time conversion of the locked December archive, never a live data source.

python -m scripts.dc20_exit.bootstrap ARCHIVE OFFICIAL_JSON FULL_PACKET
The archive contains vendor data. Only derived, position-level facts are retained.
"""
import base64
import csv
import gzip
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
import numpy as np

from . import core, inference, ledger, store
from .core import require, digest, encode


def load_inputs(root):
    def table(name):
        with (root/name).open(encoding='utf-8-sig') as f:
            return list(csv.DictReader(f))
    hashes = store.read(root/'本轮留样校验.json')['sha256']
    for file in ('inputs/data.csv','inputs/tape.npz','inputs/rows.json','inputs/state.csv',
                 'intraday/features.csv','结果/1221逐股补充留样.csv'):
        require(digest((root/file).read_bytes())==hashes[file], 'SOURCE_HASH')
    def vector(row, fields):
        require(row.get('available','True')=='True','NO_MINUTES')
        return dict(d=row['d'],t=row['t'],code=row['code'],**{k:float(row[k]) for k in fields})
    data = table('inputs/data.csv')
    state = table('inputs/state.csv')
    tape = table('intraday/features.csv')
    first = (store.read(root/'inputs/rows.json'),
             [vector(x,inference.MARKET_FIELDS) for x in state[-6:]],
             [vector(x,inference.MINUTE_FIELDS) for x in tape[-6:]],{})
    plots = {(r['D日'],r['代码']):r for r in table('结果/逐笔退出.csv')
             if r['口径'] in ('近期','新增补算')}
    with np.load(root/'inputs/tape.npz',allow_pickle=False) as items:
        bars=items['bars']
    require(len(bars)==len(data),'TAPE_LENGTH')
    history=[]
    for i,x in enumerate(data):
        if x['segment']!='4' or x['capacity']!='VERIFIED':
            continue
        require(str(inference.TRAINING_END)<x['d']<core.START and x['u']<=x['known']<first[0][0]['u'],
                'REPLAY_DATES')
        history.append((x, vector(state[i],inference.MARKET_FIELDS),vector(tape[i],inference.MINUTE_FIELDS),
                        bars[i].astype(int).tolist(),plots[(x['d'],x['code'])]))
    return history,first


def records(side, history, roster, weights):
    lookup = {(str(z['d']),z['code']):z for z in roster['rows']}
    dates = {str(z['d']):(str(z['t']),str(z['scheduled_exit'])) for z in roster['days']}
    require(len(lookup)==len(roster['rows']),'DUPLICATE_SOURCE')
    exclusions=Counter()
    selected=[]
    for x,market,tape,bars,ref in history:
        z = lookup.get((x['d'],x['code']))
        if not z or (side=='formal' and not z['rank']):
            exclusions['outside_ranked_coverage']+=1
            continue
        if z['state']!='SETTLED':
            exclusions['not_reconciled']+=1
            continue
        require(dates[x['d']]==(x['t'],x['u']) and z['stage']==int(x['stage'])
                and z['net_fen']==int(x['net']) and (z['entry_price'] is None or
                    int(Decimal(str(z['entry_price']))*100)==int(x['entry']))
                and abs(z['net_return']-(int(x['sell'])/int(x['entry'])-1-.0045))<1e-9
                and str(int(float(z['exit_date'])))==x['known'],'ACCOUNT_RECONCILIATION')
        selected.append((dict(x,rank=int(z['rank'] or 0)),market,tape,bars,ref))
    inputs=list(zip(*selected))[:3]
    vectors=inference._inputs(*inputs)
    predictions=inference.predict(*inputs,weights=weights)
    rows=[]
    for (x,_,_,bars,ref),vector,pred in zip(selected,vectors,predictions,strict=True):
        qty,buy,fee,close,net=(int(x[k]) for k in ('shares','entry','fee','close','net'))
        require(net==(int(x['sell'])-buy)*qty-fee==int(Decimal(ref['原净额'])*100)
                and fee==(qty*buy*45+5000)//10000 and qty==10_000_000*10_000//(buy*100*10_045)*100,
                'REPLAY_AMOUNT')
        session=dict(bars=bars,up=int(x['t1_up']),down=int(x['t1_down']),pre_close=close,date=x['u'])
        row=dict(shares=qty,entry_fen=buy,close_fen=close,active=False)
        entry=dict(combo=None,base=None,fixed=None)
        stress=ledger._limits(row,entry,session,None,None)
        ledger._advance(row,entry,session)
        fixed=int(Decimal(ref['十点净额'])*100)
        # If the market remained locked after 10:00, both orders must have the
        # same outstanding trigger and verified deferred sale.
        if entry['fixed']:
            require(entry['fixed']['net_fen']==fixed,'FIXED_REPLAY')
        else:
            require(entry['base_signal']==entry['fixed_signal']=='TIME_1000' and fixed==net
                    and x['known']>x['u'],'FIXED_DEFERRED')
        if entry['base']:
            require(entry['base']['net_fen']==net and x['known']==x['u'],'BASE_REPLAY')
        else:
            require(x['known']>x['u'],'BASE_DEFERRED')
        row.update(active=pred['active'],prices_fen=pred['prices_fen'],state='ACTIVE' if pred['active'] else 'BASE')
        hit=core.fill(row,session)
        rows.append(dict(side=side,source='replay',d=x['d'],t=x['t'],u=x['u'],code=x['code'],
            rank=x['rank'],stage=int(x['stage']),x=[float(v) if np.isfinite(v) else None for v in vector],
            category=pred['category'],close_fen=close,entry_fen=buy,shares=qty,capacity=x['capacity'],
            active=pred['active'],prices_fen=pred['prices_fen'],known=x['known'],thresholds=entry['thresholds'],stress=stress,
            combo_fen=hit['net_fen'] if hit else net,base_fen=net,fixed_fen=fixed))
    return sorted(rows,key=lambda r:(r['d'],r['code'])),dict(exclusions)


def migrate(folder, side, src, prepared, day):
    d=core.START
    require(not (folder/'book.json').exists() and day['side']==side and
            day['inputs_sha256']==digest(encode(list(prepared[:3]))),'SEED_BINDING')
    detail=store.evidence(day,src,prepared,revision='locked-20261218')
    book=store.seal(dict(version=1,side=side,start=d,policy=store.POLICY,days={d:day},
        ledger={d:ledger.update(day,None,None,core.at(day['t'],23))},
        names={d:{i['code']:i['name'] for i in src['stocks']}},features={d:digest(encode(detail))}))
    store.validate(book,side)
    store.check_evidence(book,d,detail)
    store.write(folder/'features'/f'{d}.json',detail)
    store.write(folder/'book.json',book)


def build(root,official,packet):
    history,first=load_inputs(root)
    full=json.loads(gzip.decompress(base64.b64decode(store.read(packet)['payload'])))
    lock=core.load('.')
    for side in core.SIDES:
        folder=store.folder_for(side)
        require(not (folder/'book.json').exists() and not (folder/'history.json').exists(), 'ALREADY_IMPORTED')
        src=core.formal('.',core.START) if side=='formal' else core.full(packet.read_bytes(),core.START)
        spec=dict(side=side,features=store.FEATURES,policy=store.POLICY,version=inference.MODEL_VERSION,
                  train_end=str(inference.TRAINING_END),sha256=inference.MODEL_SHA256)
        store.write(folder/'production.json',spec)
        rows,skips=records(side,history,store.read(official) if side=='formal' else full,
                          store.production(folder,side)[2])
        packed=gzip.compress(encode(rows),mtime=0)
        manifest=dict(side=side,schema=store.FEATURES,rows=len(rows),days=len({r['d'] for r in rows}),
                      start=rows[0]['d'],end=rows[-1]['d'],sha256=digest(packed),excluded=skips,
                      production_sha256=spec['sha256'],archive_sha256=digest((root/'本轮留样校验.json').read_bytes()),
                      baseline_sha256=digest((root/'结果/逐笔退出.csv').read_bytes()),
                      roster_sha256=digest((official if side=='formal' else packet).read_bytes()))
        migrate(folder,side,src,first,lock[side][core.START])
        (folder/'history.json.gz').write_bytes(packed)
        store.write(folder/'history.json',manifest)
        print(side,len(rows),manifest['days'],len(packed),skips)


if __name__=='__main__':
    import sys
    build(*map(Path,sys.argv[1:]))
