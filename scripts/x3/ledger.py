"""DC20 X3. Append D-night evidence and independently verify subsequent simulated outcomes.

Only final 盈1 is a signal. Other candidates are controls, never substitute orders.
The CLI has no clock override. Backfills cannot enter the forward register.
"""
import argparse
import csv
import io
import json
import re
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

if __package__:
    from .forward_seats import run_day as seats
else:
    from forward_seats import run_day as seats

HERE = Path(__file__).resolve().parent
require, sha, read, one = seats.require, seats.sha, seats.read, seats.one
date, instant, BJ = seats.date, seats.instant, seats.BJ
SIDES = ('formal', 'full')
FACTORS = ('stock', 'cycle', 'link', 'night')
BASE = Path('outputs/decision/candidate_profit_v1')
MODEL = {'version': 1, 'model': 'X3'}
START = '20261221'
TRIALS = {2: 'X3-F2-v1', 13: 'X3-F13-v1'}


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return sha(encode(value))


def write_once(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as f:
        f.write(encode(dict(data=data, sha256=digest(data))) + b'\n')


def checked(path):
    obj, _ = read(path)
    require(digest(obj['data']) == obj['sha256'], '不可覆盖记录校验失败 ' + str(path))
    return obj['data']


def close(day):
    return datetime.strptime(date(day) + '1500', '%Y%m%d%H%M').replace(tzinfo=BJ)


def calendar(path):
    days, prev = [], None
    with path.open(encoding='utf-8-sig') as f:
        for row in sorted(csv.DictReader(f), key=lambda r: r['cal_date']):
            d = row['cal_date']
            if row['exchange'] != 'SSE' or d < '20261216':
                continue
            require(row['is_open'] in ('0', '1') and (not prev or close(d) - close(prev) == timedelta(days=1)), '日历缺档')
            if row['is_open'] == '1':
                require(not days or days[-1] == row['pretrade_date'], '交易日历前序错误')
                days.append(d)
            prev = d
    require(days[:4] == ['20261216', '20261217', '20261218', START], '缺少初始日历')
    return days


def select_source(root, pool, side, d, revision=None):
    """Verify the published ranking, including its original pre-RC25 order."""
    if side == 'formal':
        folder = root / BASE
        rows, day = seats.formal(argparse.Namespace(date=d, formal_day=folder / f'day_{d}.json',
                                                     index=folder / 'index.json', revision=revision))
        require(day['shadow_notional_cny'] == 100000 and day['round_trip_cost_rate'] == 0.0045
                and day['actual_execution_claimed'] is False, '正式版模拟口径改变')
        final = day['rc25']['final_codes']
        require((len(final) < 3) == (day['rc25']['decision'] == 'INSUFFICIENT_POOL')
                and len(final) == day['candidate_count'], 'RC25 候选数与决策矛盾')
        ridge = {x['ts_code']: i for i, x in enumerate(day['rows'], 1)}
        require(all(x['candidate_rank'] == i for i, x in enumerate(day['rows'], 1)), 'Ridge 名次错位')
        rank = [dict(code=x['ts_code'], stage=x['board_stage'], name=x['name'], promotion_rank=x['promotion_rank'],
                     rank=final.index(x['ts_code']) + 1 if x['ts_code'] in final else None,
                     base_rank=ridge.get(x['ts_code'])) for x in day['original_rows']]
        info = dict(model=day['model_canonical_sha256'], decision=day['rc25']['decision'],
                    snapshot_sha256=day['snapshot_file_sha256'], day_sha256=sha((folder / f'day_{d}.json').read_bytes()),
                    index_sha256=sha((folder / 'index.json').read_bytes()))
        empty = dict(recorded=day['rc25']['frozen_at_utc'], t=day['exec_date'], u=day['exit_date'])
    else:
        rows, packet = seats.pool(argparse.Namespace(date=d, pool=pool / 'latest.json', pool_audit=pool / 'audit.json'))
        day, _ = seats.full_day(packet, d)
        require(packet['asof'] == d and day['forward'] is True, '全池仅限实时冻结日')
        records = [r for r in packet['rows'] if r['d'] == d]
        require(all(r['state'] == 'PENDING' and r.get('entry_price') is None and r.get('net_fen') is None
                    for r in records if r['rank'] is not None), '全池已有成交信息')
        rank = [{k: x[k] for k in ('code', 'stage', 'name', 'promotion_rank', 'rank', 'base_rank')} for x in records]
        info = dict(model=packet['model'], decision=day['decision'], day_sha256=digest(day),
                    packet_sha256=sha((pool / 'latest.json').read_bytes()), audit_sha256=sha((pool / 'audit.json').read_bytes()))
        empty = dict(recorded=day['recorded'], t=day['t'], u=day['scheduled_exit'])
    require(len(rank) == len(set(x['code'] for x in rank)), '原榜股票重复')
    if not rows:
        require(all(r['rank'] is None for r in rank), '未取得已存在的盈1')
        return dict(**empty, seat=None, published_at=''), rank, info
    require(rows[0]['seat'] == 1 and rows[0]['source_verified'] == 1, '无可核盈1')
    return rows[0], rank, info


def pressure(row, session):
    require(row['d'] == str(session['d']) and re.fullmatch(r'\d{6}\.(SH|SZ)', row['code'])
            and row['stage'] in ('2', '3'), 'X3 候选日期、代码或板位无效')
    require(all(row[k] in ('0', '1') for k in ('eligible', 'verified', 'flag')), 'X3 标志非法')
    values = {k: float(row[k]) if row[k] else None for k in FACTORS}
    require(all(v is None or 0 <= v <= 1 for v in values.values()), 'X3 分位数无效')
    verified = row['verified'] == '1'
    if verified:
        path = 'minute/1min/' + row['code'] + '.csv'
        require(re.fullmatch('[a-f0-9]{64}', session['inputs'].get(path, ''))
                and row['code'] not in session['minute_errors'], '分钟凭证缺失或无效')
    eligible = verified and None not in values.values()
    crossed = eligible and min(values.values()) >= 2 / 3
    require(eligible == (row['eligible'] == '1') and crossed == (row['flag'] == '1'), 'X3 四项压力判定不一致')
    return dict(**values, code=row['code'], stage=int(row['stage']), eligible=eligible, verified=verified,
                crossed=crossed, reason=row['reason'])


def features(calc, d, days, cal_hash, clock):
    audit, h = read(calc / (d + '.json'))
    raw = (calc / (d + '.csv')).read_bytes()
    require(audit['d'] == int(d) and audit['csv_sha256'] == sha(raw)
            and audit['calendar_sha256'] == cal_hash and audit['through'] == 20261216, 'X3 计算摘要不符')
    for key, name in [('calculator_sha256', 'forward_x3/run.py'), ('seed_sha256', 'forward_x3/seed/manifest.json')]:
        require(audit[key] == sha((HERE / name).read_bytes()), '冻结版本不符 ' + key)
    if 'engine_sha256' in audit:
        require(audit['engine_sha256'] == sha((HERE / 'engine.py').read_bytes()), '引擎摘要不符')
    sessions = audit['sessions']
    require([str(z['d']) for z in sessions] == days[1:days.index(d) + 1], 'X3 历史日历不符')
    today = sessions[-1]
    require(today['night_ready'] is True and re.fullmatch('[a-f0-9]{40}', today['ref'])
            and close(d) <= instant(today['generated_bj']) <= instant(today['committed_bj'])
            <= instant(audit['asof_bj']) <= clock, '缺当夜行情或越过冻结时间')
    for name in ('_meta.json', 'daily.csv', 'stk_limit.csv', 'limit_list_d.csv', 'stock_basic.csv'):
        require(re.fullmatch('[a-f0-9]{64}', today['inputs'].get(name, '')), '行情凭证缺失 ' + name)
    rows = [pressure(r, today) for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))]
    require(len(rows) == len(set(x['code'] for x in rows)) == audit['rows'] == today['candidates']
            and sum(x['eligible'] for x in rows) == audit['eligible']
            and sum(x['crossed'] for x in rows) == audit['flags'], 'X3 计数错误')
    evidence = {k: v for k, v in audit.items() if k != 'sessions'}
    evidence.update(audit_sha256=h, session=today, prior_sessions_sha256=digest(sessions[:-1]))
    return rows, evidence


def build(args, days, clock, revision=None):
    d, side = args.day, args.side
    require(side in SIDES and START <= d == clock.astimezone(BJ).strftime('%Y%m%d') and close(d) <= clock,
            '仅限信号日收盘后至北京时间当晚，禁止补签')
    original, ranking, source = select_source(args.root, args.pool, side, d, revision)
    i = days.index(d)
    require(days[i + 1:i + 3] == [original['t'], original['u']], 'T、T+1 与日历不符')
    require(close(d) <= instant(original['recorded']) <= clock, '非当夜榜单')
    if original['published_at']:
        require(original['publication_verified'] == 1 and instant(original['published_at']) <= clock, '发布时间不符')
    signals, evidence = features(args.calc, d, days, sha(args.calendar.read_bytes()), clock)
    candidates = {x['code']: dict(**x, rank=None, base_rank=None, promotion_rank=None, name='') for x in signals}
    for r in ranking:
        item = candidates.setdefault(r['code'], dict.fromkeys(FACTORS) | dict(eligible=False, verified=False,
                                   crossed=False, reason='missing_X3_candidate'))
        require(item.get('stage', r['stage']) == r['stage'], 'X3 与榜单板位不符')
        item.update(r)
    for item in candidates.values():
        item['flag'] = item['rank'] == 1 and item['crossed']
        # Record study membership before T. Prior frozen controls never acquire an ID.
        if side == 'full' and item['rank'] in TRIALS:
            item['trial_id'] = TRIALS[item['rank']]
    if original['seat'] is None:
        return dict(**MODEL, d=d, side=side, seat=None, t=original['t'], u=original['u'], code=None,
                    recorded=original['recorded'], frozen_at=clock.isoformat(), eligible=False, flag=False,
                    reason='no_seat', origin='online', source=source, evidence=evidence,
                    candidates=sorted(candidates.values(), key=lambda x: x['code']))
    q = one(candidates.values(), rank=1)
    require(q['code'] == original['code'] and q['stage'] == original['stage'], '盈1 对应错误')
    reason = ('triggered' if q['flag'] else 'below_threshold') if q['eligible'] else q['reason']
    return dict(**MODEL, d=d, side=side, seat=1, code=q['code'], stage=q['stage'], t=original['t'], u=original['u'],
                recorded=original['recorded'], frozen_at=clock.isoformat(), eligible=q['eligible'], flag=q['flag'],
                reason=reason, origin='online', original=original, source=source, evidence=evidence,
                candidates=sorted(candidates.values(), key=lambda x: x['code']))


def money(entry, exit_price):
    """10 万元、整手、买入金额 × 0.45% 一次扣费，金额统一用分。"""
    def fen(price):
        x = Decimal(str(price)) * 100
        require(x.is_finite() and x > 0 and int(x) == x, '成交价精度无效')
        return int(x)
    buy, sell = fen(entry), fen(exit_price)
    qty = (10_000_000 * 10000 // (buy * 100 * 10045)) * 100  # fee reserve included
    require(qty > 0, '不足一手')
    notional = qty * buy
    fee = int((Decimal(notional) * Decimal('0.0045')).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return dict(shares=qty, notional_fen=notional, fee_fen=fee, net_fen=(sell - buy) * qty - fee)


def formal_result(args, f):
    d, code, t = f['d'], f['code'], f['t']
    folder = args.root / BASE
    rows, day = seats.formal(argparse.Namespace(date=d, formal_day=folder / f'day_{d}.json',
                                                 index=folder / 'index.json', revision=None))
    require(rows[0]['seat_sha256'] == f['original']['seat_sha256']
            and rows[0]['source_sha256'] == f['original']['source_sha256'], '原正式盈1 被修改')
    summary, h = read(folder / 'summary.json')
    require(summary['schema_version'] == 'dc20_candidate_formal_shadow_summary_v1'
            and summary['actual_execution_claimed'] is False and summary['test_only'] is False
            and all(summary[k] == day[k] for k in ('model_canonical_sha256', 'round_trip_cost_rate',
                    'shadow_notional_cny', 'entry_policy_id', 'exit_policy_id')), '正式汇总口径不符')
    r = one(summary['groups']['candidate_top1']['daily_sequence'], signal_date=d)
    require(r['slot'] == r['candidate_rank'] == 1 and r['ts_code'] == day['rows'][0]['ts_code'] == code
            and r['exec_date'] == t and r['exit_date'] == f['u']
            and r['snapshot_file_sha256'] == day['snapshot_file_sha256'], '正式结算非原盈1')
    status, asof, entry, ex = r['status'], date(summary['as_of_date']), r.get('entry_price'), r.get('actual_exit_date')
    state = next((x for x in ('PENDING', 'SETTLED', 'NO_FILL') if status.startswith(x)), 'UNKNOWN')
    proof = dict(summary_sha256=h, record_sha256=digest(r), terminal_sha256=r.get('terminal_economic_source_sha256'))
    capacity = 'UNKNOWN'
    if asof >= t and state == 'SETTLED':
        require(r['proxy_fill'] == 1 and r['entry_price_source'] == 'TUSHARE_STK_AUCTION'
                and re.fullmatch('[a-f0-9]{64}', proof['terminal_sha256'] or ''), '正式成交来源不符')
        raw = args.market_root or args.root / 'data/market/raw'
        capacity = seats.auction(raw, t, code, entry)
        if capacity != 'UNKNOWN':
            proof['market_meta_sha256'] = sha((raw / t[:4] / t / '_sync_meta.json').read_bytes())
        label = seats.label_for(args.root / 'outputs/decision/profit_research/labels', day, code)
        if label:
            lab, proof['label_sha256'], cap = label
            require(lab['as_of_date'] <= asof and lab['status'] == status and lab.get('actual_exit_date') == ex,
                    '正式标签结果或日期冲突')
            if cap != 'UNKNOWN':
                require(capacity in ('UNKNOWN', cap), '正式标签与竞价不符')
                capacity = cap
    return dict(state=state, status=status, asof=asof, capacity=capacity, exit_date=ex, known_date=r.get('label_available_date'),
                entry_price=entry, exit_price=r.get('exit_price'), evidence=proof)


def pool_result(args, f, *, rank=1):
    packet, h, _ = seats.packet(args.pool / 'latest.json', args.pool / 'audit.json')
    # full_day validates ALL ranks, but its convenience list ends at rank 2.
    day, _ = seats.full_day(packet, f['d'])
    r = one(packet['rows'], d=f['d'], rank=rank)
    require(digest(day) == f['source']['day_sha256'] and day['forward'] is True and packet['model'] == f['source']['model']
            and (r['code'], r['stage'], r['recorded'], r['t'], r['scheduled_exit'])
            == (f['code'], f['stage'], f['recorded'], f['t'], f['u']), f'全池结算非原盈{rank}')
    if r['state'] == 'SETTLED':
        require(all(r[k] == v for k, v in money(r['entry_price'], r['exit_price']).items()), '全池模拟净额复算不符')
    else:
        require(r.get('net_fen') in (None, 0), '全池未结算记录含净额')
    return dict(state=r['state'], status=r.get('reason'), asof=packet['asof'], capacity=r.get('capacity') or 'UNKNOWN',
                exit_date=r.get('exit_date'), known_date=r.get('known_date'), entry_price=r.get('entry_price'),
                exit_price=r.get('exit_price'), evidence=dict(packet_sha256=h, record_sha256=digest(r),
                audit_sha256=sha((args.pool / 'audit.json').read_bytes())))


def verify_result(f, row, days, clock):
    state, asof = row['state'], date(row['asof'])
    require(asof in days and f['d'] <= asof and close(asof) <= clock, '结算批次日期异常')
    require(state in ('PENDING', 'SETTLED', 'NO_FILL', 'UNKNOWN')
            and row['capacity'] in ('UNKNOWN', 'VERIFIED', 'INSUFFICIENT'), '未知结算口径')
    result = dict(**row, strict=False, net_fen=None)
    if state in ('PENDING', 'UNKNOWN'):
        require(not row['exit_date'] and row['exit_price'] is None, '非结算记录含退出结果')
        return result
    require(asof >= f['t'], 'T 尚未到达')
    if state == 'NO_FILL':
        require(not row['exit_date'] and row['exit_price'] is None, '未成交记录含退出结果')
        return result
    require(f['u'] <= date(row['exit_date']) <= date(row['known_date']) <= asof
            and row['exit_date'] in days and row['known_date'] in days, 'T+1 退出日或结果可用日错误')
    result.update(money(row['entry_price'], row['exit_price']))
    result['strict'] = result['capacity'] == 'VERIFIED'
    return result


def settle(args, f, days, clock, *, trial=None):
    folder, source = 'results', formal_result if f['side'] == 'formal' else pool_result
    extra = {}
    key = digest(f)
    if trial is not None:
        require(f['side'] == 'full' and trial in TRIALS, '试验席位错误')
        q = one(f['candidates'], rank=trial)
        require(q.get('trial_id') == TRIALS[trial] and q['flag'] is False, '未冻结的试验或错误红标')
        # Keep the binding to the whole original D-night record.
        folder = f'trial{trial}'
        extra = dict(trial_id=TRIALS[trial], rank=trial)
        f = dict(f, code=q['code'], stage=q['stage'])
        source = lambda a, item: pool_result(a, item, rank=trial)
    path = args.store / folder / f['side'] / (f['d'] + '.json')
    if path.exists():
        item = checked(path)
        require(item['frozen_sha256'] == key and item['code'] == f['code']
                and item['side'] == f['side'] and item['d'] == f['d']
                and all(item.get(k) == v for k, v in extra.items()), '结算未绑定原信号')
        return item['result']
    if clock < close(f['t']):
        return dict(state='PENDING', status='PENDING_T', strict=False, net_fen=None, capacity='UNKNOWN')
    row = verify_result(f, source(args, f), days, clock)
    if row['strict'] or row['state'] == 'NO_FILL':
        write_once(path, dict(**MODEL, **extra, d=f['d'], side=f['side'], code=f['code'], frozen_sha256=key,
                              checked_at=clock.isoformat(), result=row))
    return row


def stats(outcomes):
    values = [x['net_fen'] for x in outcomes if x['strict']]
    n = len(values)
    hits = sum(x < 0 for x in values)
    return dict(n=n, hits=hits, precision=hits / n if n else None,
                delta_fen=-sum(values) if n else None,
                avoided_fen=-sum(min(0, x) for x in values), missed_fen=sum(max(0, x) for x in values))


def trial_report(training, rank):
    rows = [q for q in training if q['side'] == 'full' and q['rank'] == rank]
    live = [q for q in rows if q.get('trial_id') == TRIALS[rank]]
    valid = [q for q in live if q['eligible']]
    marked = [q['trial_result'] for q in valid if q['crossed']]
    return dict(trial_id=TRIALS[rank], prior_controls=len(rows)-len(live), frozen=len(live),
                eligible=len(valid), crossed=len(marked), marked=stats(marked),
                baseline=stats([q['trial_result'] for q in valid]),
                unresolved=[q['d'] for q in live if not q['eligible'] or q['trial_result']['state'] == 'UNKNOWN'
                            or (q['trial_result']['state'] == 'SETTLED' and not q['trial_result']['strict'])])


def indexes(args, days, clock):
    store = args.store
    public, training, gaps, summary = [], [], [], {}
    for side in SIDES:
        marked, all_results, present, empty = [], [], set(), []
        for path in sorted((store / 'no_seat' / side).glob('*.json')):
            f = checked(path)
            d = date(path.stem)
            require(f['d'] == d and f['side'] == side and f['reason'] == 'no_seat'
                    and f['seat'] is None and not f['flag'] and d in days, '无席位登记冲突')
            empty.append(d)
            for item in f['candidates']:
                training.append(dict(**item, side=side, d=d, t=f['t'], u=f['u'], frozen_at=f['frozen_at'],
                                     origin=f['origin'], frozen_sha256=digest(f), result=None))
        for path in sorted((store / 'freeze' / side).glob('*.json')):
            f = checked(path)
            d = date(path.stem)
            require(f['d'] == d and f['side'] == side and f['model'] == 'X3' and f['version'] == f['seat'] == 1
                    and f['t'] in days and f['u'] in days and f['d'] in days, '信号归档位置或日历错误')
            i = days.index(d)
            require(days[i + 1:i + 3] == [f['t'], f['u']] and close(d) <= instant(f['frozen_at']) < close(d) + timedelta(hours=9)
                    and instant(f['frozen_at']) <= clock, '历史信号时点不符')
            q = one(f['candidates'], rank=1)
            require(all(q[k] == f[k] for k in ('code', 'stage', 'eligible', 'flag'))
                    and (not f['flag'] or (f['eligible'] and q['verified'] and min(q[k] for k in FACTORS) >= 2/3)),
                    '无效的历史信号')
            present.add(d)
            try:
                row = settle(args, f, days, clock)
            except (ValueError, OSError, KeyError, ArithmeticError, TypeError, EOFError) as err:
                # Settlement lag or bad evidence must not suppress the other version's D-night signal.
                row = dict(state='UNKNOWN', status='UNVERIFIED', strict=False, net_fen=None,
                           capacity='UNKNOWN', error=str(err))
            if (not f['eligible'] or row['state'] == 'UNKNOWN'
                    or (row['state'] == 'SETTLED' and not row['strict'])
                    or (row['state'] == 'PENDING' and close(f['u']) <= clock)):
                gaps.append(dict(d=d, side=side, code=f['code'], reason=f['reason'], result=row))
            all_results.append(row)
            if f['flag']:
                marked.append(row)
            public.append({k: f[k] for k in ('d', 'side', 'code', 'stage', 'seat', 'recorded', 'frozen_at',
                                             'eligible', 'flag', 'reason')})
            for item in f['candidates']:
                rank = item['rank']
                if side == 'full' and rank in TRIALS and item.get('trial_id') == TRIALS[rank]:
                    try:
                        trial_result = settle(args, f, days, clock, trial=rank)
                    except (ValueError, OSError, KeyError, ArithmeticError, TypeError, EOFError) as err:
                        trial_result = dict(state='UNKNOWN', status='UNVERIFIED', strict=False,
                                            capacity='UNKNOWN', net_fen=None, error=str(err))
                    item = dict(item, trial_result=trial_result)
                training.append(dict(**item, side=side, d=d, t=f['t'], u=f['u'], frozen_at=f['frozen_at'],
                                     origin=f['origin'], frozen_sha256=digest(f),
                                     result=row if item['rank'] == 1 else None))
        # D still has a chance to arrive until midnight. A gap never creates a backdated prediction.
        require(not present.intersection(empty), '同日同时存在盈1和无席位记录')
        missing = [d for d in days if START <= d < clock.astimezone(BJ).strftime('%Y%m%d')
                   and d not in present and d not in empty]
        summary[side] = dict(days=len(present), latest=max(present, default=None), missing=missing,
                             no_seat=empty, flags=len(marked),
                             strict_settled=sum(x['strict'] for x in all_results),
                             no_fill=sum(x['state'] == 'NO_FILL' for x in all_results),
                             pending=sum(x['state'] == 'PENDING' for x in all_results), marked=stats(marked))
    public.sort(key=lambda x: (x['d'], x['side']))
    latest = encode(dict(**MODEL, rows=public)) + b'\n'
    data = encode(dict(**MODEL, actual_execution_claimed=False, rows=training)) + b'\n'
    audit = dict(**MODEL, actual_execution_claimed=False, sides=summary, gaps=gaps,
                 full_trials={str(r): trial_report(training, r) for r in TRIALS},
                 rows=len(public), candidates=len(training), calendar_end=days[-1],
                 unique_stock_days=len({(x['d'], x['code']) for x in public}),
                 files={'latest.json': sha(latest), 'training.json': sha(data)})
    store.mkdir(parents=True, exist_ok=True)
    for name, body in [('training.json', data), ('latest.json', latest), ('audit.json', encode(audit) + b'\n')]:
        temp = store / ('.' + name + '.tmp')
        temp.write_bytes(body)
        temp.replace(store / name)
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('root', 'pool', 'calendar', 'store'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--market-root', type=Path)
    parser.add_argument('--day', type=date)
    parser.add_argument('--side', choices=SIDES)
    parser.add_argument('--calc', type=Path)
    parser.add_argument('--refresh-only', action='store_true')
    args = parser.parse_args()
    days = calendar(args.calendar)
    if not args.refresh_only:
        if not all((args.side, args.day, args.calc)):
            parser.error('登记需 --day --side --calc')
        dest = args.store / 'freeze' / args.side / (args.day + '.json')
        empty = args.store / 'no_seat' / args.side / (args.day + '.json')
        if dest.exists() or empty.exists():
            checked(dest if dest.exists() else empty)
            print('X3 already frozen', args.side, args.day)
        else:
            item = build(args, days, datetime.now(BJ))
            require(item['evidence'].get('scope') == 'x3_observation'
                    and item['evidence'].get('engine_sha256') and
                    close(args.day) <= instant(item['evidence']['computed_bj']) <= instant(item['frozen_at']),
                    '禁止将离线复算或追补登记为当夜前向')
            require(datetime.now(BJ).strftime('%Y%m%d') == args.day, '跨午夜，禁止补签')
            write_once(dest if item['seat'] else empty, item)
            print('X3 frozen', args.side, args.day, item['code'], item['reason'])
    audit = indexes(args, days, datetime.now(BJ))
    print(json.dumps(audit['sides'], ensure_ascii=False))
    if audit['gaps']:
        print('::warning::X3 unresolved evidence, inspect x3-data/audit.json', len(audit['gaps']))


if __name__ == '__main__':
    main()
