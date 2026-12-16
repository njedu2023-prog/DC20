"""Read-only audit of the published daily column, historical rates and seat identity."""
import csv
from copy import deepcopy
import json
from pathlib import Path

if __package__:
    from .archive import START, require, sha, unpack
    from .build import FIRST, HERE, MODEL_SHA, RATE_BASE_SHA, board, checked, ranks
    from .levels import SCHEMA, ENGINE, MODEL, VARIANT, daily_levels
    from .rates import performance
else:
    from archive import START, require, sha, unpack
    from build import FIRST, HERE, MODEL_SHA, RATE_BASE_SHA, board, checked, ranks
    from levels import SCHEMA, ENGINE, MODEL, VARIANT, daily_levels
    from rates import performance


def check(root, folder):
    def read(name):
        return json.loads((folder / name).read_bytes())

    version, obs = read('revision.json'), read('observations.json')
    bands = checked(folder/'levels.json', (folder/'levels.sha256').read_text('ascii').strip())
    book = unpack(read('state.json'), MODEL_SHA)
    base = checked(HERE/'rate_base.json', RATE_BASE_SHA)
    out = root / 'outputs/decision'
    pointer = json.loads((out/'profit_research/latest.json').read_bytes())
    last = version['primary_d_signal_date']
    require(obs['asof']==last==obs['rates']['asof']==bands['asof']==pointer['as_of_date']
            and bands['research_sha256']==pointer['sha256'] and obs['modelSha']==MODEL_SHA
            and obs['r5Model']==bands['model']==MODEL and obs['r5Variant']==bands['variant']==VARIANT
            and bands['engine']==ENGINE and bands['schema']==SCHEMA and obs['changesRankings'] is False,
            'risk release mismatch')
    html = (folder/'index.html').read_bytes()
    require(sha(html)==version['rc25_release']['html_sha256'] and b'dc20-risk-column' in html
            and MODEL.encode() in html, 'daily column unavailable')
    with (root/'data/market/trade_cal_sse.csv').open(encoding='utf-8-sig') as file:
        sessions = [r['cal_date'] for r in csv.DictReader(file) if r['exchange']=='SSE' and r['is_open']=='1']
    days = sessions[sessions.index(FIRST):sessions.index(last)+1]
    require(days==[x['d'] for x in obs['days']], 'incomplete date range')
    require(set(bands['days'])<=set(days) and set(book)<=set(days), 'unknown date')
    profits = out/'candidate_profit_v1'
    entries = json.loads((profits/'index.json').read_bytes())['days']
    index = {p['signal_date']:p for p in entries}
    require(len(index)==len(entries), 'duplicate profit date')
    count = 0
    for day in obs['days']:
        d = day['d']
        i = sessions.index(d)
        raw = (out / f'three_rank_top10_{d}.json').read_bytes()
        doc = board(raw,d,sessions[i+1],sessions[i+2])
        if d==last:
            require(version['primary_d_bundle_sha256']==doc['bundle_sha256']
                    and version['primary_d_top10_count']==len(doc['rows']), 'latest board mismatch')
        require(len(day['rows'])==len(doc['rows']), d+' board size mismatch')
        if not doc['rows']:
            require(not bands['days'].get(d,{}).get('rows'),d+' unexpected extra grades')
            continue
        require(day['kind']==('forward' if d>=START else 'replay'),d+' invalid signal type')
        expected = deepcopy(day)
        for row in expected['rows']:
            row.update(r5_level=None,r5_score=None)
        entry = daily_levels(expected,doc,sha(raw),base,book,None)
        require(entry and bands['days'].get(d)==entry and day==expected,d+' grades unavailable or stale')
        rows = {r['code']:r for r in day['rows']}
        require(len(rows)==len(entry['rows'])==len(doc['rows']),d+' ungraded stocks')
        ridge,profit = ranks(profits,index.get(d),sha(raw),doc)
        for code,r in rows.items():
            require(r['ridge']==ridge.get(code) and r['profit']==profit.get(code)
                    and 'r3' not in r and 'r3_level' not in r, d+' '+code+' inconsistent ranks or obsolete signal')
            count += 1
    require(obs['rates']==performance(base,obs['days'],last), 'inconsistent R5 rates')
    print('Verified R5 through',last,'for',len(days),'days and',count,'stocks')


if __name__=='__main__':
    check(Path.cwd(),Path.cwd())
