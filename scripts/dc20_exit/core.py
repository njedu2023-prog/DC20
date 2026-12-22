"""Price plans use only the D roster and completed T features. Simulation is separate."""
from datetime import datetime, timedelta, timezone
import base64
import gzip
import hashlib
import json
from pathlib import Path
import re

CN = timezone(timedelta(hours=8))
START = '20261217'
BOOK = Path('exit-plans/book.json')
SIDES = ('formal', 'full')
WINDOWS = (0, 8, 20, 30)


def require(test, reason):
    if not test:
        raise ValueError(reason)


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                       separators=(',', ':')) + '\n').encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def at(day, hour):
    return datetime.strptime(day, '%Y%m%d').replace(tzinfo=CN, hour=hour)


def valid_dates(d, t, u):
    require(all(re.fullmatch(r'\d{8}', x) for x in (d, t, u))
            and START <= d < t < u and at(d, 0) < at(t, 0) < at(u, 0), 'D_T_U')


def roster(d, t, u, rows):
    valid_dates(d, t, u)
    codes = [x['code'] for x in rows]
    require(len(set(codes)) == len(codes) and all(re.fullmatch(r'\d{6}\.(SH|SZ)', c)
            for c in codes), 'ROSTER_CODES')
    require(all(x['stage'] in (2, 3) and type(x['rank']) is int and x['rank'] >= 0 for x in rows),
            'ROSTER_RANK')
    ranks = [x['rank'] for x in rows if x['rank']]
    require(len(set(ranks)) == len(ranks), 'DUPLICATE_RANK')
    return dict(d=d, t=t, u=u, stocks=sorted(rows, key=lambda x: x['code']))


def formal(root, d):
    from scripts.rc25 import policy
    root = Path(root)
    active, lock = policy.release(lambda p: (root / p).read_bytes())
    base = root / 'outputs/decision'
    idx = json.loads((base / 'candidate_profit_v1/index.json').read_bytes())
    [receipt] = [x for x in idx['days'] if x['signal_date'] == d]
    require(receipt['path'] == 'outputs/decision/candidate_profit_v1/day_' + d + '.json', 'DAY_PATH')
    raw = (root / receipt['path']).read_bytes()
    src = (base / ('three_rank_top10_' + d + '.json')).read_bytes()
    book, p0 = json.loads(raw), json.loads(src)
    require(digest(raw) == receipt['sha256'] and digest(src) == receipt['p0_file_sha256']
            == book['p0_file_sha256'] and book['snapshot_file_sha256'] == receipt['snapshot_file_sha256'],
            'FORMAL_RECEIPT')
    require(book['signal_date'] == d and all(book[k] == p0[k] for k in
            ('signal_date', 'exec_date', 'exit_date')), 'FORMAL_DATE')
    policy.validate(book, lock)
    codes = [x['ts_code'] for x in book['rows']]
    if active and 'rc25' in book:
        codes = book['rc25']['final_codes']
    ranks = {code: i+1 for i, code in enumerate(codes)}
    rows = [dict(code=r['ts_code'], name=r['name'], rank=ranks.get(r['ts_code'], 0),
                 stage=int(r['stage_transition'][0])) for r in p0['rows']]
    require(set(ranks) <= {r['code'] for r in rows}, 'FORMAL_CODES')
    return roster(d, book['exec_date'], book['exit_date'], rows)


def full(raw, d):
    packet = json.loads(raw)
    data = gzip.decompress(base64.b64decode(packet['payload'], validate=True))
    require(digest(data) == packet['sha256'] and packet['version'] == 1, 'POOL_HASH')
    payload = json.loads(data)
    require(payload['side'] == 'full' and packet['asof'] == payload['asof'] >= d, 'POOL_ASOF')
    [day] = [r for r in payload['days'] if r['d'] == d]
    t, u = day['t'], day['scheduled_exit']
    require(day['forward'] is True and datetime.fromisoformat(day['recorded'])
            < at(t, 9) + timedelta(minutes=15), 'POOL_NOT_FROZEN')
    rows = []
    for r in payload['rows']:
        if r['d'] == d:
            require((r['t'], r['scheduled_exit']) == (t, u), 'POOL_DATE')
            rows.append(dict(code=r['code'], name=r['name'], rank=r['rank'] or 0, stage=r['stage']))
    return roster(d, t, u, rows)


def snapshot(rec, pred):
    require(rec['code'] == pred['code'], 'PREDICTION_ALIGNMENT')
    if rec['state'] == 'NO_FILL':
        state = 'NO_FILL'
    elif rec['capacity'] != 'VERIFIED':
        state = 'UNKNOWN'
    elif pred['active']:
        state = 'ACTIVE'
    elif pred['category'] == '偏强':
        state = 'HOLD'
    else:
        state = 'BASE'
    return dict(code=rec['code'], rank=int(rec['rank']), entry_fen=int(rec['entry']),
                close_fen=int(rec['close']), shares=int(rec['shares']) if state not in ('UNKNOWN','NO_FILL') else 0,
                capacity=rec['capacity'], prices_fen=pred['prices_fen'], category=pred['category'],
                score_bp=round(pred['score_bp'], 8), fill_probability=round(pred['fill_probability'], 9),
                state=state, active=state == 'ACTIVE', result=None,
                check='PENDING' if state == 'ACTIVE' else 'BASE')


def lock_hash(day):
    # All decision fields are immutable. Only the minute check and its receipt can change.
    keys = ('check', 'result', 'checked_at', 'session_sha256')
    body = {k:v for k,v in day.items() if k not in ('rows','plan_sha256')}
    body['rows'] = {c: {k:v for k,v in r.items() if k not in keys} for c,r in day['rows'].items()}
    return digest(encode(body))


def freeze(side, src, prepared, timestamp, *, production=None, suspended=()):
    from . import halts
    from .inference import predict, MODEL_VERSION, MODEL_SHA256
    d,t,u = (src[k] for k in ('d','t','u'))
    valid_dates(d, t, u)
    require(side in SIDES and at(t,15) <= timestamp < at(u,9), 'FREEZE_WINDOW')
    records, market, minutes, errors = prepared
    pool = {x['code']:x for x in src['stocks']}
    require(len(pool) == len(records)+len(errors) and set(errors) <= pool.keys(), 'COVERAGE')
    require(not suspended or (side == 'formal' and set(suspended) <= errors.keys()
            and all((t,c) in halts.NOTICES for c in suspended)), 'UNVERIFIED_HALT')
    rows = {}
    weights = production[2] if production else None
    for rec, pred in zip(records, predict(records, market, minutes, weights=weights), strict=True):
        code = rec['code']
        require(code not in rows and code not in errors and
                (rec['d'],rec['t'],rec['u'],rec['rank'],rec['stage']) ==
                (d,t,u,pool[code]['rank'],pool[code]['stage']), 'FEATURE_BINDING')
        rows[code] = snapshot(rec,pred)
    for code in errors:
        rows[code] = dict(code=code, rank=pool[code]['rank'], state='MISSING', active=False, result=None)
        if code in suspended:
            rows[code].update(state='NO_FILL', shares=0, halt=halts.receipt(t, code))
    require(rows.keys() == pool.keys(), 'MISSING_STOCK')
    plan = dict(d=d, t=t, u=u, side=side, frozen_at=timestamp.isoformat(timespec='seconds'),
                model=MODEL_VERSION, model_sha256=MODEL_SHA256, roster_sha256=digest(encode(src)),
                inputs_sha256=digest(encode([records,market,minutes])), rows=rows)
    if production:
        plan.update(model=production[0], model_sha256=production[1])
    plan['plan_sha256'] = lock_hash(plan)
    return plan


def fill(row, session):
    """One sell only. An earlier original exit cuts off orders, including later windows."""
    if not row['active']:
        return None
    require(row['state'] == 'ACTIVE', 'SELL_STATE')
    qty, buy, close = row['shares'], row['entry_fen'], row['close_fen']
    up, down = (110*close+50)//100, (90*close+50)//100
    prices = row['prices_fen']
    require((session['pre_close'],session['up'],session['down']) == (close,up,down), 'PRICE_BAND')
    require(up > prices[0] > prices[1] > prices[2] >= down and qty > 0 and
            qty == 10_000_000*10_000//(buy*100*10_045)*100, 'QUANTITY_OR_PRICE')
    require(len(session['bars']) == 240, 'MINUTE_COVERAGE')
    touched = False
    for j in range(30):
        o,h,l,c,v = map(int,session['bars'][j])
        require(down <= l <= min(o,c) <= max(o,c) <= h <= up and v >= 0, 'BAR')
        k = int(j >= WINDOWS[1]) + int(j >= WINDOWS[2])
        price = prices[k]
        if h > price and v >= 100*qty:
            fee = (buy*qty*45+5000)//10000
            return dict(leg=k+1, minute=f'09:{30+j:02d}', date=session['date'], sell_fen=price,
                        net_fen=(price-buy)*qty-fee, net_return=round(price/buy-1-.0045,12))
        if v and touched and l < up:
            break
        touched = touched or (v > 0 and c == up)
    return None


def check_day(plan):
    from . import halts
    valid_dates(plan['d'],plan['t'],plan['u'])
    require(at(plan['t'],15) <= datetime.fromisoformat(plan['frozen_at']) < at(plan['u'],9),
            'PLAN_TIME')
    require(lock_hash(plan)==plan['plan_sha256'], 'IMMUTABLE_PLAN')
    for code,r in plan['rows'].items():
        require(code == r['code'] and re.fullmatch(r'\d{6}\.(SH|SZ)', code)
                and r['active'] is (r['state']=='ACTIVE'), 'PLAN_BINDING')
        if 'halt' in r:
            require(plan['side']=='formal' and (plan['t'],code) in halts.NOTICES and
                    r['halt']==halts.receipt(plan['t'],code) and r['state']=='NO_FILL' and
                    r['shares']==0 and not any(k in r for k in ('prices_fen','entry_fen','close_fen')),
                    'INVALID_HALT_RECEIPT')
        if r['active']:
            q, p, c = r['shares'], r['prices_fen'], r['close_fen']
            require(r['capacity']=='VERIFIED' and r['category']!='偏强' and
                    q > 0 and q%100==0 and len(p)==3 and all(type(x) is int for x in p)
                    and (110*c+50)//100 > p[0] > p[1] > p[2] >= (90*c+50)//100, 'INVALID_PRICE')
            require(r['check'] in ('PENDING','HIT','MISS','REVIEW') and
                    (r['check']=='HIT') == (r['result'] is not None), 'EXIT_STATE')
            if r['check'] in ('HIT','MISS'):
                require(datetime.fromisoformat(r['checked_at']) >= at(plan['u'],15)
                        and re.fullmatch('[0-9a-f]{64}',r['session_sha256']), 'CHECK_RECEIPT')
            if r['result']:
                h=r['result']
                k=h['leg']-1
                minute=datetime.strptime(h['minute'],'%H:%M')
                buy=r['entry_fen']
                require(0<=k<3 and minute.hour==9 and WINDOWS[k]<=minute.minute-30<WINDOWS[k+1]
                        and h['sell_fen']==p[k] and h['date']==plan['u']
                        and h['net_fen']==(p[k]-buy)*q-(buy*q*45+5000)//10000
                        and h['net_return']==round(p[k]/buy-1-.0045,12), 'EXIT_RESULT')
        else:
            require(r['state'] in ('HOLD','BASE','NO_FILL','UNKNOWN','MISSING') and r['result'] is None,
                    'NO_SYNTHETIC_EXIT')


def load(root):
    book = json.loads((Path(root)/BOOK).read_bytes())
    require(book['version']==1 and book['start']==START, 'BOOK')
    for side in SIDES:
        for d,day in book[side].items():
            require((d,side)==(day['d'],day['side']), 'SIDE')
            check_day(day)
    return book


def overlay(root, html, side):
    # A broken optional projection must not interrupt the D ranking or expose stale orders.
    try:
        from .ui import attach
        # Pages must not import NumPy or read the other edition's account.
        folder = Path(root)/'exit-plans'/side
        if (folder/'book.json').is_file():
            from .store import read_book, training_summary
            book = read_book(folder, side)
            payload = {k: book[k] for k in ('version','start','days','side','ledger','names')}
            payload['training'] = training_summary(folder, side)
        else:
            if not (Path(root)/BOOK).is_file():
                return html
            payload = dict(version=1,start=START,days=load(root)[side])
        return attach(html.decode('utf-8'),side,payload).encode('utf-8')
    except Exception as exc:
        print('::warning::Three-price projection unavailable',side,type(exc).__name__)
        return html
