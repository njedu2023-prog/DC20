"""Read-only post-publication audit. Run after saving the original risk archive."""
import csv
import json
from pathlib import Path

if __package__:
    from .archive import START, require, sha, unpack
    from .build import FIRST, HERE, MODEL_SHA, SEED_SHA, board, checked
    from .levels import SCHEMA, daily_levels
else:
    from archive import START, require, sha, unpack
    from build import FIRST, HERE, MODEL_SHA, SEED_SHA, board, checked
    from levels import SCHEMA, daily_levels


def check(root, folder):
    def read(name):
        return json.loads((folder / name).read_bytes())

    version, obs, bands = read('revision.json'), read('observations.json'), read('levels.json')
    book = unpack(read('state.json'),MODEL_SHA)
    model = checked(HERE/'model.json',MODEL_SHA)
    seed = checked(HERE/'replay.json',SEED_SHA)
    last = version['primary_d_signal_date']
    require(obs['asof']==last==obs['rates']['asof'] and obs['modelSha']==bands['model']==MODEL_SHA
            and bands['schema']==SCHEMA, 'risk release mismatch')
    html = (folder/'index.html').read_bytes()
    require(sha(html)==version['rc25_release']['html_sha256'] and b'dc20-risk-column' in html,
            'daily column unavailable')
    with (root/'data/market/trade_cal_sse.csv').open(encoding='utf-8-sig') as file:
        sessions = [r['cal_date'] for r in csv.DictReader(file) if r['exchange']=='SSE' and r['is_open']=='1']
    days = sessions[sessions.index(FIRST):sessions.index(last)+1]
    require(days==[x['d'] for x in obs['days']], 'incomplete date range')
    require(set(bands['days'])<=set(days), 'unknown date')
    count = 0
    for day in obs['days']:
        d = day['d']
        i = sessions.index(d)
        raw = (root / f'outputs/decision/three_rank_top10_{d}.json').read_bytes()
        doc = board(raw,d,sessions[i+1],sessions[i+2])
        if d==last:
            require(version['primary_d_bundle_sha256']==doc['bundle_sha256']
                    and version['primary_d_top10_count']==len(doc['rows']), 'latest board mismatch')
        require(len(day['rows'])==len(doc['rows']), d+' board size mismatch')
        if not doc['rows']:
            require(not bands['days'].get(d,{}).get('rows'),d+' unexpected extra grades')
            continue
        require(day['kind']==('forward' if d>=START else 'replay'),d+' invalid signal type')
        grade = daily_levels(model,MODEL_SHA,day,doc,sha(raw),seed,book)
        require(grade and bands['days'].get(d)==grade,d+' grades unavailable or stale')
        rows = {r['code']:r for r in day['rows']}
        require(len(rows)==len(grade['rows'])==len(doc['rows']),d+' ungraded stocks')
        for stock in doc['rows']:
            code = stock['ts_code']
            entry = grade['rows'][code]
            require(rows[code]['r3_level']==entry[0] and stock['promotion_rank']==entry[1]
                    and (entry[0]>=4) is rows[code]['r3'], d+' '+code+' inaccurate label')
            count += 1
    print('Verified risk levels through',last,'for',len(days),'days and',count,'stocks')


if __name__=='__main__':
    check(Path.cwd(),Path.cwd())

