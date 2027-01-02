"""DC20-FULL D-close regime observations, separate from ranking and settlement.

Pass only verified market sessions ending at D. The same builder serves the
public cycle card and the independent next-stage experiment. No rank, future
membership or realized return is used as a feature.
"""
from __future__ import annotations

import math
from collections import defaultdict
from statistics import median, mean

from scripts.industry_cycle import _BAD, _day, _sector
from scripts.stock_cycle_research import classify_stock


def clip(v):
    return round(max(-1., min(1., v)), 5)


def unknown(why):
    return dict(phase='待确认', why=why, features=[])


def market_phase(days):
    if len(days) < 21 or any(not d['all'] for d in days[-21:]):
        return unknown('市场连续记录不足 21 日')
    sizes = [len(d['all']) for d in days[-21:]]
    today = days[-1]
    close = today['daily']
    if len(close) < 3000:
        return unknown('全市场日线覆盖不足')
    up = sum(v[1] > 0 for v in close.values()) / len(close)
    n = sizes[-1]
    ratio = n / median(sizes[:-1])
    change = n / sizes[-2] - 1
    follow = len(today['all'] & days[-2]['all']) / sizes[-2]
    if ratio >= 1.55 and up >= .6:
        phase = '过热'
    elif ratio <= .65 and up <= .35:
        phase = '冰点'
    elif ratio >= 1.1 and up >= .55 and change >= -.1:
        phase = '主升'
    elif change <= -.25 and up < .45:
        phase = '退潮'
    elif change >= .15 and up >= .45:
        phase = '修复'
    else:
        phase = '分歧' if abs(up-.5) > .1 or abs(change) >= .2 else '震荡'
    return dict(phase=phase, why=f'市场涨停 {n} 家，前 20 日中位数的 {ratio:.2f} 倍，涨幅为正 {up:.1%}',
                features=[clip(ratio-1), clip(change), clip(2*up-1), clip(follow)])


def fund_signals(data, sessions, name):
    """Exact date only. Never carry forward an expired index or assign net flow to peers."""
    try:
        dates = data['dates']
        i = dates.index(sessions[-1])
        if dates != sorted(set(dates)) or i < 1 or len(sessions)<2 or dates[i-1] != sessions[-2]:
            return None, None
        row = data['by'][name]
        def num(k, j):
            v = row[k][j]
            return v if type(v) in (float, int) and math.isfinite(v) else None
        cur, prev = num('share', i), num('share', i-1)
        delta = cur-prev if None not in (cur, prev) and 0 <= min(cur, prev) <= max(cur, prev) <= 100 else None
        turn = num('turn', i)
        contiguous = i >= 2 and len(sessions)>=3 and dates[i-2] == sessions[-3]
        net = [num('net', j) for j in range(i-2 if contiguous else i, i+1)]
        pressure = None
        if turn and turn > 0 and net[-1] is not None and abs(net[-1]) <= turn:
            pressure = (net[-1]/turn, sum(v>0 for v in net) if len(net)==3 and None not in net else None)
        return delta, pressure
    except (TypeError, KeyError, IndexError, ValueError, AttributeError):
        return None, None


def basket(days):
    # Prior 20 sessions, excluding today's new entrants from the breadth denominator.
    last = {}
    for day in days[-21:-1]:
        for name, members in day['by'].items():
            for code in members:
                last[code] = name
    groups = defaultdict(set)
    for code, name in last.items():
        groups[name].add(code)
    return groups


def sector_phase(days, name, active, flow=(None, None), exclude=None):
    days = days[-21:]
    if len(days) != 21:
        return unknown('行业连续记录不足 21 日')
    skip = {exclude} if exclude else set()
    pool = [day['by'].get(name, set()) - skip for day in days]
    totals = [len(day['all'] - skip) for day in days]
    if not min(totals):
        return unknown('市场涨停分母不足')
    today, yesterday = pool[-1], pool[-2]
    n = len(today)
    shares = [len(group)/total for group, total in zip(pool, totals)]
    s, prev = shares[-1], shares[-2]
    was_strong = [len(g)>=3 and len(g)*20>=m for g,m in zip(pool,totals)]
    added, kept = len(today-yesterday), len(today & yesterday)
    bars = days[-1]['daily']
    peers = active - skip
    seen = [bars[c][1] for c in sorted(peers) if c in bars]
    breadth = sum(r > 0 for r in seen)/len(seen) if len(seen) >= max(5,.8*len(peers)) else None
    amounts = [days[-1]['amt'].get(c,0) for c in sorted(today)]
    concentration = max(amounts)/sum(amounts) if amounts and min(amounts)>0 else None
    leaders = [days[-1]['levels'].get(c) for c in today]
    height = max(leaders) if leaders and None not in leaders else None
    delta, pressure = (None,None) if exclude else flow
    state = _sector(days, name, exclude)
    peak = max(shares[-6:-1])
    recent = any(was_strong[-6:-1])
    reason = {
        '高潮':'涨停集中爆发，明显高于前 20 日水平',
        '加速':'强势延续，涨停占比与短期动量同步抬升',
        '启动':'近期首次达到强势标准，多股加入',
        '减速':'近期强势，涨停家数与占比同步回落',
        '退潮':'强势消退，近两日占比降至前期高点四成以内',
    }.get(state)
    if not reason:
        if not recent and not was_strong[-1] and n <= 2 and max(shares[-3:]) < .05:
            state, reason = '潜伏', '近 6 日无强日，近 3 日涨停占比均不足 5%'
        elif was_strong[-1] and recent and s > prev and sum(shares[-3:]) <= sum(shares[-6:-3]):
            state, reason = '分歧', '今日回升，但近 3 日涨停占比合计未超过此前 3 日'
        elif was_strong[-1] and (s <= prev or added < 2):
            state, reason = '分歧', '达到强势标准，但涨停占比未升或新增不足 2 家'
        elif was_strong[-1]:
            state, reason = '分歧', '已达强势标准，突破幅度或持续性仍不足'
        elif recent and s < peak and (s > prev or kept):
            state, reason = '分歧', '仍有延续或回升，但未回到近期强势水平'
        elif not recent and n >= 3 and s < .05:
            state, reason = '分歧', '有多股涨停，市场涨停占比仍低于 5%'
        elif not recent and n < 3 and s >= .05:
            state, reason = '分歧', '占比达到 5%，但涨停不足 3 家'
        elif not recent and n <= 2 and s < .05:
            state, reason = '潜伏', '近 6 日无强日，今天涨停家数与占比均较低'
        else:
            reason = '近期曾强，现有信号不足以区分整理和转弱'
    if state in ('启动','加速') and breadth is not None and breadth < .35 and (kept == 0 or (delta is not None and delta < 0)):
        state, reason = '分歧', '涨停扩张，但行业活跃样本中上涨不足 35%，接力或成交占比走弱'
    if state == '潜伏' and breadth is not None and breadth >= .75 and delta is not None and delta >= .25:
        state, reason = '分歧', '涨停稀少，但活跃样本普涨且行业成交占比抬升'
    vector = [n/10, s*8, (s-prev)*10, mean(shares[-3:])*10, (s-peak)*8,
              added/6, kept/4, kept/max(1,len(yesterday)), sum(was_strong[-5:])/5,
              (height or 0)/5, height is None, concentration or 0, concentration is None,
              2*breadth-1 if breadth is not None else 0, breadth is None, delta or 0, delta is None,
              pressure[0]*5 if pressure else 0, pressure is None,
              (pressure[1]-1.5)/1.5 if pressure and pressure[1] is not None else 0,
              not pressure or pressure[1] is None]
    return dict(phase=state, why=reason, features=[clip(v) for v in vector] if state!='待确认' else [],
                breadth=round(breadth,4) if breadth is not None else None,
                top=round(concentration,4) if concentration is not None else None,
                height=height, continued=kept, added=added, volume=round(delta,3) if delta is not None else None,
                flowDays=pressure[1] if pressure else None)


def pair_label(industry, stock):
    if '待确认' in (industry, stock):
        return '证据不足'
    if '分歧' in (industry, stock):
        return '行业与个股均有分歧' if stock==industry else ('个股分歧' if stock=='分歧' else '行业分歧')
    if stock == industry:
        return '同步' + stock
    if industry in ('启动','加速','高潮'):
        if stock in ('减速','退潮'):
            return '行业强，个股转弱'
        return '行业先行' if stock in ('启动','潜伏') else '共同走强'
    if stock in ('启动','加速','高潮'):
        return '个股先行' if industry=='潜伏' else '个股逆势走强'
    return '不同步'


def build_frames(root, history, board, funds, events=None):
    """D-only observations. Previous targets are also measured for T verification."""
    dates = history['sessions']
    if not board:
        return []
    begin, end = min(board), max(board)
    start = max(0, dates.index(begin)-24) if begin in dates else 0
    tape, frames = [], []
    recent_boards, prev_sectors = [], set()
    for d in dates[start:]:
        if d > end:
            break
        try:
            obs = _day(root,d,history['days'][d])
            obs['d'] = d
            tape = (tape + [obs])[-25:]
        except _BAD:
            tape = []
        if d < begin:
            continue
        market = market_phase(tape)
        ctx = market['features'] or [0.]*4
        current = tape[-1]['by'] if tape else {}
        keys = {c:k for k, codes in current.items() for c in codes}
        e = (events or {}).get(d, {})
        people = set(board.get(d, ()))
        sectors = set(current) | (set(tape[-2]['by']) if len(tape)>1 else set())
        for day in tape[-5:]:
            for k in day['by']:
                if sum(len(x['by'].get(k,())) for x in tape[-5:])>=3:
                    sectors.add(k)
        groups = basket(tape)
        industry = {}
        sessions = [day['d'] for day in tape[-3:]]
        for k in sorted(sectors | prev_sectors):
            row = sector_phase(tape,k,groups[k],fund_signals(funds,sessions,k))
            if row['features']:
                row['features'] += ctx + [int(not market['features'])]
            industry[k] = row
        stocks = {}
        for code in sorted(people.union(*recent_boards)):
            item = classify_stock(code, tape[-21:])
            # Current attributes only. A stock leaving the list is still classified
            # at T for evaluation, without using its T label to revise D.
            if code in people and code in keys:
                k = keys[code]
                peer = sector_phase(tape,k,groups[k],exclude=code)
                item.update(peer=peer['phase'],peerWhy=peer['why'],
                            pair=pair_label(industry[k]['phase'],item['phase']))
                states = [(tape[i]['d'],classify_stock(code,tape[i-20:i+1])['phase'])
                          for i in range(max(20,len(tape)-5),len(tape)-1)]
                item['trail'] = states+[(d,item['phase'])]
                if item['features']:
                    item['features'] += ctx+[int(not market['features'])]+(peer['features'][:8] or [0.]*8)+[int(not peer['features'])]
            elif code in people:
                item = unknown('当日股票或行业未通过核验')
            stocks[code] = item
        targets = dict(stock=sorted(people),sector=sorted(r['id'] for r in e.get('sector',())) if e else sorted(sectors))
        if e and not set(targets['sector']).issubset(industry):
            raise ValueError('研究台行业清单未通过同日核对')
        frames.append(dict(d=d,t=e.get('t'),forward=e.get('forward') is True,targets=targets,
                           market=market,sector=industry,stock=stocks))
        recent_boards = (recent_boards+[people])[-5:]
        prev_sectors = set(targets['sector'])
    return frames


def public_study(frames):
    days = {}
    def public(r):
        return {k:v for k,v in r.items() if k!='features'}
    for frame in frames:
        def rows(key):
            return {c:public(frame[key][c]) for c in frame['targets'][key] if c in frame[key]}
        # Record five sessions after a name leaves the board, on those dates only.
        days[frame['d']] = dict(market=public(frame['market']),sectors=rows('sector'),stocks=rows('stock'),
            offList={c:r['phase'] for c,r in frame['stock'].items() if c not in frame['targets']['stock']})
    return dict(version=1,days=days)
