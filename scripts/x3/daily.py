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
from urllib.request import urlopen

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


def observe(day, upcoming, common):
    waiting = [s for s in L.SIDES if not signed(s, day)]
    if not waiting:
        return
    if len(upcoming) < 2:
        report('::error::SSE 日历尚不能确定 T 和 T+1，禁止产生新预警。')
        return
    try:
        run('engine.py', '--day', day, '--calendar', CAL, '--cache', STORE / 'cache', '--out', CALC)
    except subprocess.CalledProcessError:
        report('::warning::当日行情或分钟证据未齐，保留原始记录，等待重试。')
        return
    for side in waiting:
        if side == 'formal' and not (L.BASE / ('day_' + day + '.json')).exists():
            report('正式版等待当晚名单。')
            continue
        try:
            if side == 'full' and json.loads((POOL / 'latest.json').read_bytes())['asof'] != day:
                report('全池版等待当晚名单。')
                continue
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
                L.require('id="dc20-x3"' in html and 'X 风除' in html and 'x3-data/latest.json' in html, 'X3 entry missing')
                print('Verified public X3 entry', path or 'formal')
                break
            except (OSError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(12)


if __name__ == '__main__':
    {'guard': guard, 'daily': daily, 'pages': check_pages}[sys.argv[1]]()
