"""Edition-local append-only facts. Safe to read in Pages without numerical dependencies."""
import json
import re
import math
from datetime import datetime
from pathlib import Path

from . import core, ledger
from .core import digest, encode, require, START, SIDES

FEATURES = 'dc20-t-close-100-v1'
POLICY = 'three-limit-break-hold-v1'
ROOT = Path('exit-plans')


def folder_for(side):
    require(side in SIDES, 'EDITION')
    return ROOT / side


def production(folder, side):
    from . import inference
    spec = read(folder/'production.json')
    require(spec['side']==side and spec['features']==FEATURES and spec['policy']==POLICY
            and spec['version'] == inference.MODEL_VERSION and spec['train_end']==str(inference.TRAINING_END)
            and re.fullmatch('[a-f0-9]{64}',spec['sha256']), 'PRODUCTION_CONTRACT')
    return spec['version'],spec['sha256'],inference._load(folder/'production.npz',spec['sha256'])


def read(path):
    return json.loads(path.read_bytes())


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode(obj))


def seal(book):
    book['sha256'] = digest(encode({k:v for k,v in book.items() if k!='sha256'}))
    return book


def validate(book, side):
    require(side in SIDES and book['version']==1 and book['side']==side and
            book['start']==START and book['policy']==POLICY, 'BOOK_ID')
    require(book['sha256']==digest(encode({k:v for k,v in book.items() if k!='sha256'})), 'BOOK_DIGEST')
    require(book['days'].keys()==book['ledger'].keys()==book['names'].keys()
            ==book['features'].keys() and START in book['days'], 'BOOK_DAYS')
    for d, day in book['days'].items():
        require((day['side'],day['d'])==(side,d) and day['rows'].keys()==book['names'][d].keys()
                and re.fullmatch('[a-f0-9]{64}',book['features'][d]), 'DAY_ID')
        ledger.validate(day,book['ledger'][d])


def read_book(folder, side):
    doc=read(folder/'book.json')
    validate(doc,side)
    return doc


def training_summary(folder, side):
    try:
        report=read(folder/'training.json')
        require(report['side']==side and report['shadow_only'] is True, 'TRAIN_SIDE')
        # No NumPy and no model deserialization in the static page builder.
        body={k:v for k,v in report.items() if k!='receipt_sha256'}
        require(report['receipt_sha256']==digest(encode(body).rstrip(b'\n')), 'TRAIN_RECEIPT')
        return dict(samples=report['rows'],known=report['known'],ready=bool(report['model_sha256']),
                    replay=report['replay'],walk=report['walk_forward'],forward=report['frozen_forward'])
    except (OSError, ValueError, KeyError, TypeError):
        return dict(samples=0,known=None,ready=False)


def matrix(prepared):
    from .inference import _inputs
    records, market, intraday, _ = prepared
    if not records:
        return {}
    x = _inputs(records,market,intraday)
    return {r['code']:[float(v) if math.isfinite(v) else None for v in a]
            for r,a in zip(records,x,strict=True)}


def example(day, code, stage, x):
    row = day['rows'][code]
    return dict(side=day['side'],d=day['d'],t=day['t'],u=day['u'],code=code,rank=row['rank'],
                stage=stage,category=row['category'],x=x,close_fen=row['close_fen'],
                entry_fen=row['entry_fen'],shares=row['shares'],capacity=row['capacity'],source='forward')


def evidence(day, src, prepared, model=None, revision=None):
    """Freeze T-only factors and the optional challenger in the same commit as prices."""
    vectors = matrix(prepared)
    rows = {}
    for item in src['stocks']:
        code=item['code']
        record=day['rows'][code]
        value=dict(stage=item['stage'],rank=record['rank'],x=vectors.get(code),shadow=None)
        if 'halt' in record:
            value['halt']=record['halt']
        elif record['state']=='MISSING':
            reason=prepared[3][code]
            value['missing']=reason if re.fullmatch('[A-Z_0-9]{1,64}',reason) else 'INVALID_INPUT'
        elif (model and model['known'] < day['t'] and record['state'] in ('ACTIVE','BASE','HOLD')):
            from . import learn
            value['shadow']=learn.predict(model,example(day,code,item['stage'],vectors[code]))
        rows[code]=value
    return dict(side=day['side'],d=day['d'],t=day['t'],u=day['u'],schema=FEATURES,
                roster=src,revision=revision,inputs_sha256=day['inputs_sha256'],
                model_sha256=day['model_sha256'],rows=rows)


def check_evidence(book, d, data):
    day=book['days'][d]
    require(digest(encode(data))==book['features'][d] and data['schema']==FEATURES and
            all(data[k]==day[k] for k in ('side','d','t','u','inputs_sha256','model_sha256'))
            and data['rows'].keys()==day['rows'].keys(), 'FEATURE_RECEIPT')
    source=data['roster']
    require(source==core.roster(day['d'],day['t'],day['u'],source['stocks']) and
            digest(encode(source))==day['roster_sha256'] and
            all(source[k]==day[k] for k in ('d','t','u')) and
            {r['code']:r['name'] for r in source['stocks']}==book['names'][d], 'FROZEN_ROSTER')
    for r in source['stocks']:
        c=r['code']
        data_row=data['rows'][c]
        x=data_row['x']
        if 'halt' in day['rows'][c] or 'halt' in data_row:
            from . import halts
            require(day['side'] in SIDES and (day['t'], c) in halts.NOTICES and
                    day['rows'][c]['state']=='NO_FILL' and
                    data_row.get('halt')==day['rows'][c].get('halt')==halts.receipt(day['t'],c) and
                    x is None and data_row['shadow'] is None and 'missing' not in data_row,
                    'HALT_EVIDENCE')
            if day['rows'][c].get('halt_archive') or data_row.get('halt_archive'):
                revision = data_row.get('revision')
                require(day['side']=='formal' and day['rows'][c].get('halt_archive') is data_row.get('halt_archive') is True
                        and 'recovered_at' in data_row and isinstance(revision,dict)
                        and isinstance(revision.get('halt_archive'),dict)
                        and re.fullmatch('[0-9a-f]{40}',revision.get('main','')), 'HALT_ARCHIVE_PROOF')
                hashes = revision['halt_archive']
                paths = {f"data/market/raw/{day[k][:4]}/{day[k]}/{name}.csv" for k, name in
                         (('d','daily'),('t','daily'),('t','stk_auction'),('t','limit_list_d'))}
                require(hashes.keys()==paths and all(re.fullmatch('[0-9a-f]{64}',v) for v in hashes.values())
                        and digest(encode(hashes))==data_row['inputs_sha256'], 'HALT_ARCHIVE_BINDING')
        no_features = day['rows'][c]['state']=='MISSING' or 'halt' in day['rows'][c]
        require(data_row['rank']==r['rank']==day['rows'][c]['rank'] and data_row['stage']==r['stage']
                and ((x is None and no_features) or
                     (isinstance(x,list) and len(x)==100 and None not in x[47:]
                      and all(v is None or type(v) in (float,int) and math.isfinite(v) for v in x)
                      and not no_features)), 'FEATURE_BINDING')
        require(('recovered_at' in data_row)==('recovered_at' in day['rows'][c]),'REPAIR_RECEIPT')
        if 'recovered_at' in data_row:
            require(data_row['recovered_at']==day['rows'][c]['recovered_at'] and
                    data_row['inputs_sha256']==day['rows'][c]['inputs_sha256'], 'REPAIR_BINDING')


def transition(old, new, clock):
    """Whitelist new data only. The seed is historical evidence, not a publication shortcut."""
    side=old['side']
    validate(old,side)
    validate(new,side)
    require(old['days'].keys() <= new['days'].keys(), 'LOST_HISTORY')
    for d, day in new['days'].items():
        prior=old['days'].get(d)
        if not prior:
            require(core.at(day['t'],22) <= datetime.fromisoformat(day['frozen_at']) <= clock
                    < core.at(day['u'],9), 'LATE_PLAN')
            continue
        require(old['names'][d]==new['names'][d] and prior.keys()==day.keys()
                and prior['rows'].keys()==day['rows'].keys()
                and all(prior[k]==day[k] for k in prior.keys()-{'rows','plan_sha256'}), 'FROZEN_DAY')
        repaired=False
        for code, r in prior['rows'].items():
            after=day['rows'][code]
            if after==r:
                continue
            if r['state']=='MISSING' and after['state']!='MISSING':
                require(r['rank']==after['rank'] and core.at(day['t'],22) <=
                        datetime.fromisoformat(after['recovered_at']) <= clock < core.at(day['u'],9),
                        'REPAIR_TIME')
                repaired=True
                continue
            mutable={'check','result','checked_at','session_sha256'}
            require(r['active'] and r['check'] in ('PENDING','REVIEW') and clock>=core.at(day['u'],15)
                    and all(after.get(k)==r.get(k) for k in (r.keys()|after.keys())-mutable), 'REPRICE')
        require(repaired or old['features'][d]==new['features'][d], 'NEW_FEATURES')
        ledger.transition(old['ledger'][d],new['ledger'][d])
