"""Independent, descriptive stock-cycle rules for closed daily observations.

The caller supplies consecutive market sessions ending on D, including stocks
outside the ranking. No membership, sector data, next-day label or fitted
parameter enters the rules. Threshold stability is not a forecast probability.
"""
import math
import statistics


WINDOW = 21
FEATURE_NAMES = (
    'r1', 'r2', 'r3', 'r5', 'r10', 'r20', 'momentum_change', 'prior_impulse',
    'volatility_unit', 'high_gap', 'drawdown', 'ma5_gap', 'amount_log_ratio',
    'prior_limit', 'yesterday_limit', 'limit', 'streak', 'first_minute',
    'first_known', 'opens', 'opens_known', 'first_delay', 'delay_known',
    'extra_opens', 'extra_known',
)


def _number(x):
    return type(x) in (int, float) and math.isfinite(x)


def _measure(code, days):
    prices = [1.]
    amounts, changes, seals = [], [], []
    for day in days:
        amount, pct = day['daily'][code]
        if not (_number(amount) and amount > 0 and _number(pct) and pct > -100):
            raise ValueError
        amounts.append(amount)
        changes.append(pct)
        prices.append(prices[-1] * (1 + pct / 100))
        if not 0 < prices[-1] < math.inf:
            raise ValueError
        if code not in day['u']:
            seals.append(None)
            continue
        first, opens = day['u'][code]
        if (pct <= 0 or
                (first is not None and not (_number(first) and -5 <= first <= 240)) or
                (opens is not None and not (_number(opens) and opens >= 0 and int(opens) == opens))):
            raise ValueError
        seals.append((first, opens))

    def change(n, end=-1):
        return 100 * (prices[end] / prices[end - n] - 1)

    first, opens = seals[-1] or (None, None)
    y_first, y_opens = seals[-2] or (None, None)
    streak = 0
    for seal in reversed(seals):
        if seal is None:
            break
        streak += 1
    # All reference scales exclude D. Price levels are chained pct changes,
    # not raw quotes. A missing session is never replaced with zero return.
    f = dict(
        r1=changes[-1], r2=change(2), r3=change(3), r5=change(5),
        r10=change(10), r20=change(20), dr=change(3) - change(3, -2),
        prior=max(change(3, end) for end in range(-6, -1)),
        unit=min(6., max(2.5, 1.5 * statistics.median(map(abs, changes[:-1])))),
        gap=100 * (prices[-1] / max(prices[-10:-1]) - 1),
        dd=100 * (prices[-1] / max(prices[-10:]) - 1),
        ma=100 * (prices[-1] / statistics.mean(prices[-5:]) - 1),
        volume=amounts[-1] / statistics.median(amounts[-6:-1]),
        prior_limit=any(seals[-6:-1]), yesterday=seals[-2] is not None,
        streak=streak, first=first, opens=opens,
        delay=first - y_first if None not in (first, y_first) else None,
        extra=opens - y_opens if None not in (opens, y_opens) else None,
    )
    if any(x is not None and not math.isfinite(x) for x in f.values()):
        raise ValueError
    return f


def _vector(f):
    """Fixed units in [-1, 1]. Optional seal fields have availability masks."""
    u = f['unit']
    values = [math.tanh(f['r' + str(n)] / (u * math.sqrt(n)))
              for n in (1, 2, 3, 5, 10, 20)]
    values.extend([
        math.tanh(f['dr'] / (2 * u)), math.tanh(f['prior'] / (3 * u)), u / 6,
        math.tanh(f['gap'] / (2 * u)), math.tanh(f['dd'] / (3 * u)),
        math.tanh(f['ma'] / (2 * u)), math.tanh(math.log(f['volume'])),
        float(f['prior_limit']), float(f['yesterday']), float(f['streak'] > 0),
        math.tanh(f['streak'] / 3),
    ])
    for name, scale in (('first', 120), ('opens', 3), ('delay', 30), ('extra', 2)):
        value = f[name]
        values.extend([math.tanh(value / scale) if value is not None else 0.,
                       float(value is not None)])
    return values


def _choose(f, shift=1.):
    u = f['unit'] * shift
    high = f['gap'] > 0
    hot = f['prior_limit'] or f['prior'] >= 2.5 * u
    up = f['streak'] > 0
    r1, dr, volume = f['r1'], f['dr'], f['volume']
    delay, extra = f['delay'], f['extra']
    # Keep the former rule's two independent signs of deceleration. A single
    # warning against a higher close is disagreement, not a confirmed turn.
    if up:
        if delay is not None and delay >= 30 and extra is not None and extra > 0:
            return '减速', '首封推迟至少 30 分钟且炸板次数增加'
        if not high:
            return '分歧', '收盘涨停，仍未突破近 10 日前高'
        if extra is not None and extra > 0:
            return '分歧', f'创新高，但炸板比昨日多 {int(extra)} 次'
        if delay is not None and delay > 10:
            return '分歧', '创新高，但首封比昨日推迟超过 10 分钟'
        if f['opens'] is not None and f['opens'] >= 3:
            return '分歧', '创新高，但盘中反复炸板'
        if f['first'] is not None and f['first'] >= 210:
            return '分歧', '创新高，但尾盘半小时才首次封板'

    if hot and not up:
        if f['dd'] <= -2 * u and f['r2'] <= -u and f['ma'] < 0 and r1 <= 0:
            return '退潮', '强势后明显回撤，近 2 日走弱且低于 5 日均线'
        if f['yesterday'] and r1 < u:
            return '减速', '昨日涨停，今日断板且涨幅回落'
        if (r1 < 0 and dr < 0) or (r1 < u and dr <= -u):
            return '减速', '强势后涨幅回落，3 日动量走弱'

    if high and hot:
        if f['r5'] >= 6 * u and (volume >= 2 or f['streak'] >= 4):
            return '高潮', ('高位突破，成交额达前 5 日中位数两倍' if volume >= 2
                          else '高位突破且连续至少 4 板')
        if f['streak'] >= 2 and delay is not None and extra is not None:
            return '加速', '连板创新高，首封未明显推迟且炸板未增'
        if dr >= u and r1 >= 1.5 * u:
            return '加速', '创新高且 3 日动量抬升'
    if high and not hot and (up or r1 >= 1.5 * u) and volume >= 1:
        return '启动', '近期未明显走强，突破前高且成交额不低于前 5 日中位数'
    if hot:
        return '分歧', '近期强势，突破或动量延续证据不足'
    if volume >= 2 and abs(r1) < u:
        return '分歧', '成交额翻倍，涨幅未同步扩大'
    if abs(r1) >= 1.5 * u or abs(f['r3']) >= 2 * u:
        return '分歧', '价格明显波动，量能或突破条件尚未配合'
    return '潜伏', '近期未见明显上攻或放量突破'


def classify_stock(code, window):
    """Describe the latest closed day in a chronological _day window."""
    try:
        if len(window) < WINDOW:
            raise KeyError
        f = _measure(code, window[-WINDOW:])
        features = _vector(f)
    except KeyError:
        return dict(phase='待确认', why='连续 21 个交易日记录不足', stable=False, features=[])
    except (TypeError, ValueError, ArithmeticError):
        return dict(phase='待确认', why='量价或封板记录异常', stable=False, features=[])
    phase, why = _choose(f)
    stable = all(_choose(f, k)[0] == phase for k in (.85, 1.15))
    return dict(phase=phase, why=why, stable=stable, features=features)
