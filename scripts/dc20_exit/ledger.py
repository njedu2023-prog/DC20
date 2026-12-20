"""Forward-only exits. The three policies share one verified entry and fee.

Session fingerprints and pending decisions are carried across runs. A session
with no evidence cannot be skipped. No vendor minute series is redistributed.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import re

from .core import CN, WINDOWS, at, check_day, digest, encode, fill, require

PATHS = ('combo', 'base', 'fixed')
STRESS = ('volume_0_5pct', 'delay_1m', 'both')
FINAL = ('SETTLED', 'NO_FILL', 'UNKNOWN')
DATA_ERRORS = (ValueError, TypeError, OSError, ArithmeticError, KeyError, IndexError)


def _initial(day, r):
    kind = r['state']
    require(kind in ('ACTIVE', 'BASE', 'HOLD', 'MISSING', 'NO_FILL', 'UNKNOWN'), 'PLAN_STATE')
    state = ('UNKNOWN' if kind in ('MISSING', 'UNKNOWN') else
             'NO_FILL' if kind == 'NO_FILL' else 'PENDING')
    decision = {k: v for k, v in r.items()
                if k not in ('check', 'result', 'checked_at', 'session_sha256')}
    key = digest(encode([day['side'], day['d'], day['t'], day['u'], day['model_sha256'], decision]))
    if state == 'PENDING':
        buy, qty = r['entry_fen'], r['shares']
        require(r['capacity'] == 'VERIFIED' and all(type(x) is int and x > 0
                for x in (buy, qty, r['close_fen'])) and
                qty == 10_000_000 * 10_000 // (buy * 100 * 10_045) * 100, 'ENTRY_MISMATCH')
    return dict(binding=key, rank=r['rank'], plan_state=kind, state=state,
                combo=None, base=None, fixed=None, thresholds=None, sessions={},
                known_date=day['t'] if state == 'NO_FILL' else None)


def _minute(index):
    m = (570 if index < 120 else 660) + index
    return f'{m // 60:02d}:{m % 60:02d}'


def _trade(r, date, minute, sell, reason):
    buy, qty = r['entry_fen'], r['shares']
    fee = (buy * qty * 45 + 5000) // 10000
    return dict(date=date, minute=minute, sell_fen=sell, reason=reason,
                fee_fen=fee, net_fen=(sell - buy) * qty - fee,
                net_return=round(sell / buy - 1 - .0045, 12))


def _session(client, date, code, prev):
    try:
        s = client.session(date, code)
    except ValueError as exc:
        # Zero volume with an explicit flat daily quote is different from
        # a missing stock, which must wait for a verified suspension bridge.
        if str(exc) != 'NO_DAILY_VOLUME' or not hasattr(client, '_table'):
            raise
        from .features import fen, integer
        quote = client._table(date, 'daily')[code]
        limits = client._table(date, 'stk_limit')[code]
        require(integer(quote['vol'], 100) == 0 and
                all(fen(quote[k]) == prev for k in ('pre_close', 'open', 'high', 'low', 'close')),
                'SUSPENDED_BASIS')
        s = dict(date=date, code=code, pre_close=prev, close=prev, bars=[],
                 up=fen(limits['up_limit']), down=fen(limits['down_limit']), suspended=True)
    require((s['date'], s['code']) == (date, code), 'SESSION_IDENTITY')
    require((s['pre_close'], s['up'], s['down']) ==
            (prev, (prev * 110 + 50) // 100, (prev * 90 + 50) // 100), 'PRICE_BASIS_CHANGED')
    if s.get('suspended'):
        require(not s['bars'] and s['close'] == prev, 'SUSPENDED_BASIS')
        return s
    require(len(s['bars']) == 240, 'INCOMPLETE_SESSION')
    for o, h, low, c, v in s['bars']:
        require(all(type(x) is int for x in (o, h, low, c, v)) and v >= 0 and
                s['down'] <= low <= min(c, o) <= max(c, o) <= h <= s['up'], 'SESSION_BAR')
    require(s['bars'][-1][3] == s['close'] and any(b[4] for b in s['bars']), 'SESSION_CLOSE')
    return s


def _limits(r, entry, session, sha, stamp):
    # Same order as core.fill: orders may hit in the break bar, never later.
    bounds = [0, 0, 0]
    stress = {key: [0, 0, 0] for key in STRESS}
    sealed = False
    for j, (_, high, low, close, volume) in enumerate(session['bars'][:WINDOWS[-1]]):
        k = int(j >= WINDOWS[1]) + int(j >= WINDOWS[2])
        if volume >= r['shares'] * 100 and high > session['down']:
            bounds[k] = max(bounds[k], high - 1)
            # Counterfactual order availability only. Even a skipped first
            # minute must still update the seal/break state below.
            enough = volume >= r['shares'] * 200
            delayed = j > WINDOWS[k]
            for key, allowed in zip(STRESS, (enough, delayed, enough and delayed)):
                if allowed:
                    stress[key][k] = max(stress[key][k], high - 1)
        if volume and sealed and low < session['up']:
            break
        sealed |= bool(volume and close == session['up'])
    if not r['active']:
        entry['thresholds'] = bounds
        return stress
    hit = fill(r, session) if session['bars'] else None
    check = 'HIT' if hit else 'MISS'
    if r['check'] in ('HIT', 'MISS'):
        require((r['check'], r['result'], r['session_sha256']) == (check, hit, sha),
                'PREVIOUS_CHECK_CHANGED')
    else:
        r.update(check=check, result=hit, checked_at=stamp, session_sha256=sha)
    entry['thresholds'] = bounds
    if hit:
        entry['combo'] = _trade(r, hit['date'], hit['minute'], hit['sell_fen'],
                                'LIMIT_' + str(hit['leg']))
    return stress


def _advance(r, entry, session):
    """Mirror shadow_exit_1000: a stop can only execute in a later bar."""
    sealed = False
    up = session['up']
    for i, (op, _, low, close, vol) in enumerate(session['bars']):
        if vol and op > session['down']:
            for arm in ('base', 'fixed'):
                trigger = entry.pop(arm + '_signal', None)
                if trigger:
                    entry[arm] = _trade(r, session['date'], _minute(i), op, trigger)
            if entry['base'] and not entry['combo']:
                entry['combo'] = entry['base'].copy()
            if entry['base'] and entry['fixed']:
                return
        if i == 29 and not entry['fixed']:
            entry['fixed_signal'] = 'TIME_1000'
        if not entry['base'] and 'base_signal' not in entry:
            if sealed and vol and low < up:
                entry['base_signal'] = 'LIMIT_UP_BREAK'
            elif i == 29 and close < up:
                entry['base_signal'] = 'TIME_1000'
        sealed |= bool(vol and close == up)


def _replay(day, r, entry, dates, client, stamp):
    sessions = entry['sessions']
    require(dates[:len(sessions)] == sorted(sessions), 'CALENDAR_REVISION')
    for date in dates[len(sessions):]:
        prev = sessions[max(sessions)]['close_fen'] if sessions else r['close_fen']
        session = _session(client, date, r['code'], prev)
        sha = digest(encode(session))
        proof = dict(sha256=sha, close_fen=session['close'], checked_at=stamp,
                     suspended=bool(session.get('suspended')))
        if date == day['u']:
            proof['stress'] = _limits(r, entry, session, sha, stamp)
        _advance(r, entry, session)
        sessions[date] = proof
        entry.pop('review', None)
        entry['state'] = 'PENDING'
        if all(entry[k] for k in PATHS):
            entry.update(state='SETTLED', known_date=stamp[:10].replace('-', ''))
            break


def validate_stress(stress, thresholds, down):
    require(isinstance(stress, dict) and stress.keys() == set(STRESS) and
            all(isinstance(values, list) and len(values) == 3 and
                all(type(q) is int and (q == 0 or down <= q <= limit)
                    for q, limit in zip(values, thresholds))
                for values in stress.values()), 'STRESS_BOUNDS')
    require(all(both <= min(volume, delay) for volume, delay, both in
                zip(*(stress[key] for key in STRESS))), 'STRESS_OVERLAP')


def validate(day, entries):
    """Check a persisted day's roster linkage, trigger and realized amounts."""
    check_day(day)
    require(day['rows'].keys() == entries.keys(), 'ACCOUNT_COVERAGE')
    for code, entry in entries.items():
        row = day['rows'][code]
        root = _initial(day, row)
        require(all(entry[k] == root[k] for k in ('binding', 'rank', 'plan_state')), 'ACCOUNT_KEY')
        if root['state'] in FINAL:
            require(entry == root, 'INELIGIBLE_TRADE')
            continue
        sessions = entry['sessions']
        if sessions:
            require(min(sessions) == day['u'], 'SESSION_GAP')
            for date, proof in sessions.items():
                require(datetime.fromisoformat(proof['checked_at']) >= at(date, 15) and
                        re.fullmatch('[0-9a-f]{64}', proof['sha256']) and
                        type(proof['close_fen']) is int and proof['close_fen'] > 0, 'SESSION_PROOF')
                require(('stress' in proof) == (date == day['u']), 'STRESS_DATE')
            thresholds = entry['thresholds']
            down, up = (row['close_fen'] * 90 + 50) // 100, (row['close_fen'] * 110 + 50) // 100
            require(len(thresholds) == 3 and all(type(q) is int and (q == 0 or down <= q < up)
                    for q in thresholds), 'ORDER_BOUNDS')
            stress = sessions[day['u']]['stress']
            validate_stress(stress, thresholds, down)
            if row['active']:
                require(row['check'] in ('HIT', 'MISS') and
                        row['session_sha256'] == sessions[day['u']]['sha256'], 'ORDER_PROOF')
                leg = next((i for i, (px, hi) in enumerate(zip(row['prices_fen'], thresholds), 1)
                            if px <= hi), None)
                require(leg == (row['result'] or {}).get('leg'), 'ORDER_CROSS')
        else:
            require(entry['thresholds'] is None, 'EARLY_ORDER_BOUNDS')
        for k in PATHS:
            t = entry[k]
            if t is not None:
                require(t['date'] in sessions and not sessions[t['date']]['suspended']
                        and type(t['sell_fen']) is int and t['sell_fen'] > 0 and
                        t == _trade(row, t['date'], t['minute'], t['sell_fen'], t['reason']),
                        'REALIZED_AMOUNT')
        if row['result'] and sessions:
            h = row['result']
            require(entry['combo'] == _trade(row, h['date'], h['minute'], h['sell_fen'],
                    'LIMIT_' + str(h['leg'])), 'LIMIT_MISMATCH')
        else:
            require(entry['combo'] == entry['base'], 'FALLBACK_MISMATCH')
        if all(entry[k] for k in PATHS):
            require(entry['state'] == 'SETTLED' and entry['known_date'] ==
                    sessions[max(sessions)]['checked_at'][:10].replace('-', ''), 'MATURITY')
        else:
            require(entry['state'] in ('PENDING', 'REVIEW') and entry['known_date'] is None,
                    'PREMATURE_LABEL')


def transition(previous, entries):
    for code, old in (previous or {}).items():
        new = entries[code]
        if old['plan_state'] == 'MISSING':
            continue  # core plan transition separately restricts pre-open recovery
        require(new['binding'] == old['binding'], 'ACCOUNT_REBOUND')
        if old['state'] in FINAL:
            require(old == new, 'CLOSED_RESTATED')
        for k in (*PATHS, 'thresholds'):
            require(old[k] is None or new[k] == old[k], 'REPLAY_RESTATED')
        for date, proof in old['sessions'].items():
            require(new['sessions'].get(date) == proof, 'EVIDENCE_RESTATED')


def update(day, previous, client, clock):
    """Settle one side, preserving finished results even on provider outages."""
    require(clock.utcoffset() is not None, 'TIMEZONE_REQUIRED')
    clock = clock.astimezone(CN)
    check_day(day)
    stamp = clock.isoformat(timespec='seconds')
    cutoff = (clock - timedelta(hours=15)).strftime('%Y%m%d')
    dates = None
    out = {}
    for code, row in day['rows'].items():
        entry = deepcopy((previous or {}).get(code))
        if entry is None or entry['plan_state'] == 'MISSING':
            entry = _initial(day, row)
        out[code] = entry
        if entry['state'] in FINAL or cutoff < day['u']:
            continue
        try:
            if dates is None:
                calendar = client.calendar(day['d'], cutoff)
                dates = calendar[2:] if (calendar[:3] == [day['d'], day['t'], day['u']] and
                        calendar == sorted(set(calendar)) and calendar[-1] <= cutoff) else []
            require(dates, 'CALENDAR_GAP')
            _replay(day, row, entry, dates, client, stamp)
        except DATA_ERRORS as exc:
            # Never expose provider response bodies.
            reason = str(exc) if isinstance(exc, ValueError) else ''
            entry.update(state='REVIEW', review=reason if re.fullmatch('[A-Z0-9_]{1,64}', reason)
                         else 'UNVERIFIED_SESSION')
            if row['active'] and row['check'] == 'PENDING':
                row['check'] = 'REVIEW'
    validate(day, out)
    transition(previous, out)
    return out
