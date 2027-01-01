"""D-night observation controller. Late recovery may settle or replay, never backdate."""
from datetime import datetime, timedelta
from pathlib import Path
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from urllib.request import urlopen

if __package__:
    from . import ledger as L
else:
    import ledger as L

HERE = Path(__file__).resolve().parent
CAL = Path('data/market/trade_cal_sse.csv')
WORK = Path('.x3')
STORE = WORK / 'store'
POOL = WORK / 'pool'
CALC = WORK / 'calc'
BOOT = '20261221'
REPLAY_HASH = '9566f790221548411a0c46344847fa4a07582294e0a8446d3da414a9084d7c8f'


def output(key, value):
    if 'GITHUB_OUTPUT' in os.environ:
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            print(key + '=' + str(value), file=f)


def report(message):
    print(message, flush=True)
    if 'GITHUB_STEP_SUMMARY' in os.environ:
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            print(message, file=f)
            print(file=f)


def session(now):
    days = L.calendar(CAL)
    d = now.strftime('%Y%m%d')
    with CAL.open(encoding='utf-8-sig') as f:
        last = max(x['cal_date'] for x in csv.DictReader(f) if x['exchange'] == 'SSE')
    L.require(BOOT <= d <= last, '未覆盖当日的 SSE 日历，禁止推测交易日')
    return days, d, d in days and now.hour >= 15


def guard():
    now = datetime.now(L.BJ)
    days, d, live = session(now)
    event = os.environ['GITHUB_EVENT_NAME']
    verify = event in ('push', 'workflow_dispatch')
    morning = event == 'schedule' and now.hour < 12 and (now-timedelta(days=1)).strftime('%Y%m%d') in days
    run = live or morning or verify
    output('run', str(run).lower())
    print('Beijing', now.isoformat(), 'trade day', d in days, 'D window', live, 'run', run)
    if days[-1] <= (now + timedelta(days=14)).strftime('%Y%m%d'):
        print('::warning::SSE 日历即将到期，最后可完整确认 T 及 T+1 的信号日为 ' + days[-3])


def run(script, *args, **kwargs):
    return subprocess.run([sys.executable, '-B', str(HERE / script), *map(str, args)], check=True, **kwargs)


def replay():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        run('engine.py', '--day', BOOT, '--calendar', CAL, '--cache', folder / 'cache', '--out', folder)
        data = (folder / (BOOT + '.csv')).read_bytes()
        L.require(L.sha(data) == REPLAY_HASH, 'X3 replay differs from the original observation')
        for side in L.SIDES:
            f = L.checked(STORE / 'freeze' / side / (BOOT + '.json'))
            L.require(f['evidence']['csv_sha256'] == REPLAY_HASH, 'Bootstrap source mismatch')
            q = L.one(csv.DictReader(data.decode().splitlines()), code=f['code'])
            L.require(f['eligible'] == bool(int(q['eligible'])) and f['flag'] == bool(int(q['flag'])),
                      'Bootstrap mismatch')
        report('12 月 21 日双版原始观察与 8 只候选的复算摘要一致。')


def signed(side, day):
    return any((STORE / k / side / (day + '.json')).exists() for k in ('freeze', 'no_seat'))


def verified_seat(side, day, upcoming, clock):
    """Check the frozen D inputs before spending time on any X3 factors."""
    L.require(side in L.SIDES and clock.astimezone(L.BJ).strftime('%Y%m%d') == day,
              '仅限本交易日登记')
    if side == 'full':
        audit, _ = L.read(POOL / 'audit.json')
        if L.date(audit['d']) < day:
            raise FileNotFoundError('全池尚未发布当日数据')
    seat, rows, source = L.select_source(Path('.'), POOL, side, day)
    L.require([seat['t'], seat['u']] == upcoming and
              L.close(day) <= L.instant(seat['recorded']) <= clock, '冻结日期或时刻不符')
    L.require(sorted(r['promotion_rank'] for r in rows) == list(range(1, len(rows) + 1)),
              '晋级名次不连续')
    if side == 'formal':
        pointer, _ = L.read(L.BASE.parent / 'primary_d_runtime_index.json')
        p0, digest = L.read(L.BASE.parent / f'three_rank_top10_{day}.json')
        index, _ = L.read(L.BASE / 'index.json')
        binding = L.one(index['days'], signal_date=day)
        L.require(index['enabled'] is True and index['latest_signal_date'] ==
                  pointer['latest_signal_date'] == p0['signal_date'] == day and
                  [p0['exec_date'], p0['exit_date']] == upcoming and
                  digest == pointer['latest_three_rank_json_sha256'] == binding['p0_file_sha256'] and
                  p0['models']['promotion']['status'] == 'READY', '晋级来源、日期或指纹不符')
        L.require(sorted((r['ts_code'], r['promotion_rank']) for r in p0['rows']) ==
                  sorted((r['code'], r['promotion_rank']) for r in rows), '晋级名单与盈利来源不符')
        frozen, _ = L.read(L.BASE / f'day_{day}.json')
        L.require(frozen['rc25']['ridge_snapshot_sha256'] == source['snapshot_sha256'],
                  'RC25 与 Ridge 快照不符')
    else:
        # The full-pool archive has its own rank fields, not the formal decision codes.
        L.require(audit['d'] == day and 'RC25' in source['model'] and 'Ridge' in source['model'],
                  '全池当日榜单或模型不符')
        pairs = sorted((r['base_rank'], r['rank']) for r in rows
                       if r['base_rank'] is not None or r['rank'] is not None)
        base = list(range(1, len(pairs) + 1))
        allowed = [base]
        if len(base) >= 3:
            allowed.append([1, 3, 2, *base[3:]])
        L.require([a for a, _ in pairs] == base and [b for _, b in pairs] in allowed,
                  '全池 Ridge 与 RC25 最终名次不符')
    return seat


def observe(day, upcoming, common):
    if len(upcoming) < 2:
        report('::error::SSE 日历尚不能确定 T 和 T+1，禁止产生新预警。')
        return
    ready = []
    clock = datetime.now(L.BJ)
    for side in L.SIDES:
        if signed(side, day):
            continue
        try:
            seat = verified_seat(side, day, upcoming, clock)
        except FileNotFoundError:
            report(f'{side} 等待 {day} 冻结名单。')
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError,
                ArithmeticError, EOFError, zlib.error) as exc:
            report(f'::warning::{side} {day} 冻结未通过核验，其他版本继续。{type(exc).__name__}')
        else:
            ready.append(side)
            report(f"{side} {day} 已核验最终席位 {seat.get('code') or '无盈1'}。")
    if not ready:
        return
    try:
        run('engine.py', '--day', day, '--calendar', CAL, '--cache', STORE / 'cache', '--out', CALC)
    except subprocess.CalledProcessError:
        report('::warning::当日行情或分钟证据未齐，保留原始记录，等待重试。')
        return
    for side in ready:
        try:
            run('ledger.py', *common, '--day', day, '--side', side, '--calc', CALC)
        except (subprocess.CalledProcessError, OSError, KeyError, ValueError):
            report('::warning::' + side + ' 未取得可登记的当夜记录，其他版本继续。')


def daily():
    now = datetime.now(L.BJ)
    days, d, live = session(now)
    if not os.environ['X3_PARENT']:
        shutil.copytree(HERE / 'bootstrap/freeze', STORE / 'freeze')
    for side in L.SIDES:
        key = Path('freeze') / side / (BOOT + '.json')
        L.require((STORE / key).read_bytes() == (HERE / 'bootstrap' / key).read_bytes(), 'Bootstrap changed')
    if os.environ['GITHUB_EVENT_NAME'] in ('push', 'workflow_dispatch') or not os.environ['X3_PARENT']:
        replay()
    common = ['--root', '.', '--pool', POOL, '--calendar', CAL, '--store', STORE]
    if live:
        observe(d, days[days.index(d)+1:days.index(d)+3], common)
    run('ledger.py', *common, '--refresh-only')
    audit = json.loads((STORE / 'audit.json').read_bytes())
    latest = json.loads((STORE / 'latest.json').read_bytes())
    due = max(day for day in days if day < d or (day == d and live))
    late = not live or (now.hour, now.minute) >= (23, 15)
    issues = []
    report('### X3 · ' + due + ' · 北京时间 ' + now.strftime('%Y-%m-%d %H:%M'))
    for side, label in zip(L.SIDES, ('正式版', '全池版')):
        a = audit['sides'][side]
        rows = [r for r in latest['rows'] if r['side'] == side and r['d'] == due]
        state = '无盈1' if signed(side, due) else '等待当日名单或行情'
        if rows:
            row, = rows
            state = row['code'] + (' · 红色' if row['flag'] else ' · 未触发' if row['eligible'] else ' · 待核')
        report(f"{label} {state}，累计留档 {a['days']} 日，标红 {a['flags']} 次，严格结算 {a['strict_settled']} 笔。")
        if a['missing']:
            report('::warning::' + label + ' 未登记的历史日期 ' + ','.join(a['missing']))
        if late and (not signed(side, due) or (rows and not rows[0]['eligible'])):
            issues.append(side)
    for rank, trial in audit.get('full_trials', {}).items():
        marks = trial['marked']
        report(f"全池盈{rank} 独立试验 · 已冻结 {trial['frozen']}，可判断 {trial['eligible']}，"
               f"触发 {trial['crossed']}，已核触发 {marks['n']}，其中亏损 {marks['hits']}。")
        if trial['unresolved']:
            report(f"::warning::全池盈{rank} 试验待核 " + ','.join(trial['unresolved']))
    if audit['gaps']:
        report('待核项 ' + str(len(audit['gaps'])) + ' 条，详见 x3-data/audit.json。')
        for gap in audit['gaps']:
            row = gap['result']
            due_exit = days[days.index(gap['d']) + 2]
            if late and due >= due_exit and (
                    row.get('error') or row['state'] == 'UNKNOWN'
                    or (row['state'] == 'SETTLED' and row['capacity'] == 'UNKNOWN')
                    or (row['state'] == 'PENDING' and (row.get('asof') or '') < due_exit)):
                issues.append('settlement')
                break
    output('issues', ','.join(issues))


def check_pages():
    url = 'https://raw.githubusercontent.com/njedu2023-prog/DC20/x3-data/'
    for attempt in range(4):
        try:
            def fetch(key):
                with urlopen(url + key + '?x3=' + str(int(time.time())), timeout=25) as r:
                    return r.read(20_000_000)
            raw = fetch('latest.json')
            audit = json.loads(fetch('audit.json'))
            public = json.loads(raw)
            L.require(L.sha(raw) == audit['files']['latest.json'] and public['model'] == 'X3'
                      and public['version'] == 1 and len(public['rows']) == audit['rows'], 'Stale public X3 index')
            break
        except (KeyError, OSError, ValueError):
            if attempt == 3:
                raise
            time.sleep(12)
    for path in ('', 'full-pool/'):
        for attempt in range(3):
            try:
                with urlopen('https://njedu2023-prog.github.io/DC20/' + path + '?x3=' + str(int(time.time())), timeout=25) as r:
                    html = r.read(15_000_000).decode()
                title = 'X3 极致预警' if path else 'X 风除'
                L.require('id="dc20-x3"' in html and title in html and 'x3-data/latest.json' in html, 'X3 entry missing')
                print('Verified public X3 entry', path or 'formal')
                break
            except (OSError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(12)


if __name__ == '__main__':
    {'guard': guard, 'daily': daily, 'pages': check_pages}[sys.argv[1]]()
