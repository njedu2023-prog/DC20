"""Pinned, read-only DC20 full-pool signals and D/T market inputs. No T+1 quotes."""
import base64
import csv
import gzip
import hashlib
import io
import json
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from urllib import error, request

SIGNAL = 'njedu2023-prog/DC20'
MARKET = 'njedu2023-prog/a-share-top3-data'
API = 'https://api.github.com/repos/'
RAW = 'https://raw.githubusercontent.com/'
LIMIT = 16 * 1024 * 1024
FIELDS = {
    'daily': 'open high low close pre_close vol amount',
    'daily_basic': 'turnover_rate',
    'stk_limit': 'up_limit down_limit',
    'stk_auction': 'price vol amount',
    'limit_list_d': 'limit_type open_times fd_amount first_time last_time',
}


def _check(ok, message):
    if not ok:
        raise ValueError(message)


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _read(url, raw=False):
    """GET only. Never forward GITHUB_TOKEN to another repo, raw host or redirect."""
    _check(url.startswith((API + SIGNAL + '/', API + MARKET + '/', RAW + MARKET + '/')), 'source host')
    accept = 'application/vnd.github.raw+json' if raw else 'application/vnd.github+json'
    req = request.Request(url, headers={'User-Agent': 'DC20-exit-study', 'Accept': accept}, method='GET')
    if url.startswith(API + SIGNAL + '/') and os.environ.get('GITHUB_TOKEN'):
        req.add_unredirected_header('Authorization', 'Bearer ' + os.environ['GITHUB_TOKEN'])
    opener = request.build_opener(_NoRedirect())
    for attempt in range(3):
        try:
            with opener.open(req, timeout=35) as response:
                _check(response.status == 200 and response.geturl() == url, 'unexpected source response')
                body = response.read(LIMIT + 1)
                _check(0 < len(body) <= LIMIT, 'empty or oversized source')
                return body
        except error.HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == 2:
                raise
        except (error.URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)


def _head(repo, branch):
    ref = json.loads(_read(f'{API}{repo}/git/ref/heads/{branch}'))
    obj = ref['object']
    _check(ref['ref'] == 'refs/heads/' + branch and obj['type'] == 'commit'
           and re.fullmatch('[a-f0-9]{40}', obj['sha']), 'bad source ref')
    return obj['sha']


def _date(day):
    _check(isinstance(day, str) and re.fullmatch('[0-9]{8}', day), 'expected YYYYMMDD')
    datetime.strptime(day, '%Y%m%d')
    return day


def _signals(commit, t):
    env = json.loads(_read(f'{API}{SIGNAL}/contents/latest.json?ref={commit}', raw=True))
    _check(env['version'] == 1, 'full-pool envelope version')
    packed = base64.b64decode(env['payload'], validate=True)
    with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:
        raw = stream.read(4 * LIMIT + 1)
    _check(len(raw) <= 4 * LIMIT and hashlib.sha256(raw).hexdigest() == env['sha256'], 'full-pool digest')
    payload = json.loads(raw)
    _check(payload['side'] == 'full' and _date(payload['asof']) == env['asof'], 'full-pool identity')
    days = [r for r in payload['days'] if r['t'] == t]
    if env['asof'] < t:
        if any(r['d']==env['asof'] and r['t']>t for r in payload['days']):
            return None  # exchange holiday between D and T
        # The already sealed D list suffices. Always require dated T market data separately.
        _check(days and days[0]['d']==env['asof'], 'stale full-pool snapshot')
    rows = [r for r in payload['rows'] if r['t'] == t]
    _check(len(days) <= 1 and (days or not rows), 'missing or ambiguous signal day')
    if not days:
        return None
    d, u = _date(days[0]['d']), _date(days[0]['scheduled_exit'])
    _check(d < t < u, 'D/T/T+1 order')
    _check(not any(r['d'] == d and r['t'] != t for r in payload['rows']), 'mixed T dates')
    result = {}
    ranks = set()
    for r in rows:
        code, stage, rank = r['code'], r['stage'], r.get('rank')
        _check(r['d'] == d and r['scheduled_exit'] == u, 'inconsistent signal dates')
        _check(re.fullmatch(r'[0-9]{6}\.(SH|SZ|BJ)', code) and code not in result, 'invalid or duplicate stock')
        _check(type(stage) is int and stage in (2, 3), 'invalid stage')
        if rank is not None:
            _check(type(rank) is int and rank >= 1 and rank not in ranks, 'invalid or duplicate rank')
            ranks.add(rank)
        result[code] = dict(d=d, t=t, code=code, stage=stage, rank=rank or 0)
    return (d, u, result) if result else None


def _table(data, day, name, codes):
    reader = csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True)
    fields = reader.fieldnames or []
    needed = {'ts_code', 'trade_date', *FIELDS[name].split()}
    _check(len(fields) == len(set(fields)) and needed <= set(fields), f'invalid {name} header')
    out = {}
    seen = False
    for r in reader:
        seen = True
        _check(None not in r and None not in r.values() and r['trade_date'] == day, f'invalid {name} date or row')
        code = r['ts_code']
        if code in codes:
            _check(code not in out, f'duplicate market row in {name}')
            out[code] = r
    _check(seen or name == 'limit_list_d', f'empty market file {name}')
    return out


def _market(commit, day, codes):
    prefix = f'data/raw/{day[:4]}/{day}'
    items = json.loads(_read(f'{API}{MARKET}/contents/{prefix}?ref={commit}'))
    _check(isinstance(items, list), 'upstream market directory')
    files = {r['name']: r for r in items}
    _check(len(files) == len(items), 'duplicate market file')

    def download(name):
        file = files.get(name + '.csv')
        path = f'{prefix}/{name}.csv'
        _check(file and file['path'] == path and file['type'] == 'file', f'market file missing: {path}')
        data = _read(f'{RAW}{MARKET}/{commit}/{path}')
        sha = hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()
        _check(len(data) == file['size'] and sha == file['sha'], f'market blob mismatch: {path}')
        return name, _table(data, day, name, codes)

    with ThreadPoolExecutor(max_workers=5) as pool:
        return dict(pool.map(download, FIELDS))


def _number(row, key):
    s = row.get(key, '').strip()
    if s.lower() in ('', 'none', 'nan', 'null', 'na'):
        return None
    value = float(s)
    _check(math.isfinite(value) and value >= 0, f'invalid {key}')
    return value


def _fen(s):
    value = Decimal(s) * 100
    _check(value.is_finite() and value > 0 and value == int(value), 'invalid price')
    return int(value)


def _time(row, key):
    value = _number(row, key)
    if value is None or value == 0:
        return None
    _check(value.is_integer() and 90000 <= value < 160000 and int(value) // 100 % 100 < 60
           and value % 100 < 60, f'invalid {key}')
    return int(value)


def _features(row, first, current):
    code = row['code']
    for prefix, tables in [('d', first), ('t', current)]:
        daily = tables['daily'].get(code, {})
        limit = tables['limit_list_d'].get(code, {})
        if prefix == 't' and limit and limit['limit_type'] != 'U':
            limit = {}
        _check(not limit or limit['limit_type'] == 'U', 'invalid D limit list')
        row[prefix + '_vol'] = _number(daily, 'vol')
        row[prefix + '_amount'] = _number(daily, 'amount')
        vol, amount = row[prefix + '_vol'], row[prefix + '_amount']
        if vol is not None and amount is not None:
            _check(vol > 0 and _fen(daily['low']) - 2 <= amount * 1000 / vol <= _fen(daily['high']) + 2,
                   f'unexpected {prefix} amount or volume units for {code}')
        row[prefix + '_turn'] = _number(tables['daily_basic'].get(code, {}), 'turnover_rate')
        row[prefix + '_fd'] = _number(limit, 'fd_amount')
        row[prefix + '_opens'] = _number(limit, 'open_times')
    auction = current['stk_auction'].get(code, {})
    board = first['limit_list_d'].get(code, {})
    row.update(d_first=_time(board, 'first_time'), d_last=_time(board, 'last_time'))
    _check(code in first['daily'] and code in current['daily'] and code in current['stk_limit'],
           f'missing D/T price for {code}')
    q = current['daily'][code]
    prev, entry, high, low, close = (_fen(q[k]) for k in ('pre_close', 'open', 'high', 'low', 'close'))
    if _number(auction, 'price') != entry / 100:
        auction = {}
    row.update(t_auction=_number(auction, 'amount'), t_auction_vol=_number(auction, 'vol'))
    upper = _fen(current['stk_limit'][code]['up_limit'])
    lower = _fen(current['stk_limit'][code]['down_limit'])
    _check(prev == _fen(first['daily'][code]['close']) and lower <= low <= min(entry, close)
           <= max(entry, close) <= high <= upper, f'inconsistent D/T prices for {code}')
    _check(upper == (prev * 110 + 50) // 100 and lower == (prev * 90 + 50) // 100,
           f'non-standard limit for {code}')
    row.update(prev=prev, entry=entry, high=high, low=low, close=close, limit=upper)
    return row


def fetch(t: str) -> dict | None:
    """Read exactly one T day and its signal day. Never read a T+1 market file."""
    _date(t)
    signal = _head(SIGNAL, 'full-pool-data')
    selected = _signals(signal, t)
    if not selected:
        return None
    d, u, rows = selected
    market = _head(MARKET, 'main')
    first = _market(market, d, rows)
    current = _market(market, t, rows)
    available, unavailable = [], []
    for code, row in rows.items():
        _check(code in first['daily'], f'missing signal price for {code}')
        daily = current['daily'].get(code)
        if (not daily or code not in current['stk_limit'] or _number(daily, 'vol') == 0 or
                any(_number(daily, k) is None for k in ['pre_close', 'open', 'high', 'low', 'close'])):
            unavailable.append(dict(code=code, reason='T_MARKET_MISSING'))
            continue
        available.append(_features(row, first, current))
    return dict(d=d, t=t, u=u, signal=signal, market=market, rows=available, unavailable=unavailable)


_FLOW = ('ts_code', 'trade_date', 'net_mf_amount', 'buy_lg_amount', 'buy_elg_amount',
         'sell_lg_amount', 'sell_elg_amount')


def _money(day, codes):
    # This credential is never used by the GitHub transport, even on redirects.
    token = os.environ.get('TUSHARE_TOKEN', '').strip()
    _check(token, 'TUSHARE_TOKEN missing')
    body = json.dumps(dict(api_name='moneyflow', params={'trade_date': day},
                           fields=','.join(_FLOW), token=token)).encode()
    endpoint = 'https://api.tushare.pro'
    req = request.Request(endpoint, data=body, headers={'Content-Type': 'application/json'}, method='POST')
    opener = request.build_opener(_NoRedirect())
    try:
        with opener.open(req, timeout=35) as resp:
            _check(resp.status == 200 and resp.geturl() == endpoint, 'unexpected provider response')
            data = resp.read(LIMIT + 1)
        _check(0 < len(data) <= LIMIT and token.encode() not in data, 'invalid provider body')
        result = json.loads(data)
        _check(result['code'] == 0, 'moneyflow API error')
        fields = result['data']['fields']
        _check(sorted(fields) == sorted(_FLOW), 'moneyflow schema')
        found = {}
        items = result['data']['items']
        _check(items and not result['data'].get('has_more'), 'empty or incomplete flow day')
        seen = set()
        for values in items:
            record = dict(zip(fields, values, strict=True))
            _check(record['trade_date'] == day, 'wrong flow date')
            code = record['ts_code']
            _check(re.fullmatch(r'[0-9]{6}\.(SH|SZ|BJ)', code) and code not in seen, 'invalid or duplicate flow')
            seen.add(code)
            if code not in codes:
                continue
            net, buy_lg, buy_xl, sell_lg, sell_xl = nums = tuple(
                float(record[k]) if record[k] not in (None, '') else None for k in _FLOW[2:])
            _check(all(x is None or math.isfinite(x) for x in nums), 'invalid flow')
            large = None if None in nums[1:] else round(buy_lg + buy_xl - sell_lg - sell_xl, 2)
            found[code] = (net, large)
        return found
    except Exception:
        # Suppress response and transport details, including reflected credentials.
        raise ValueError(f'moneyflow unavailable or invalid for {day}') from None


def add_flow(batch: dict) -> dict:
    """Add both dates of net and large-order flows in 10,000 yuan, or leave batch untouched."""
    d, t = _date(batch['d']), _date(batch['t'])
    rows = batch['rows']
    codes = {r['code'] for r in rows}
    _check(d < t and len(rows) == len(codes) and all(r['d'] == d and r['t'] == t for r in rows),
           'invalid flow batch')
    if not codes:
        return batch
    flow = {k: _money(day, codes) for k, day in [('d', d), ('t', t)]}
    for r in rows:
        for k, table in flow.items():
            r[k + '_net_mf_amount'], r[k + '_large_net'] = table.get(r['code'], (None, None))
    return batch
