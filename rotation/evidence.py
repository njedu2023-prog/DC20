"""Read-only, allowlisted public replay of the verified DC20-FULL archive."""
from adapter import POINTS
from engine import PROJECT, TRACKS, VERSION, check, dump, rt_eligible


MAX_DAYS = 180
MAX_BYTES = 2_000_000


def _stock(row):
    # The original phase field describes the route and volume, not a five-stage label.
    ledger = row.get('ledger') or {}
    status = ledger.get('status')
    return [
        row['id'], row.get('name'), row.get('industry'), row.get('rank'),
        row.get('phase'), row.get('peer'), row.get('base'), row.get('score'),
        row.get('y'), status, ledger.get('net_fen') if status == 'SETTLED' else None,
        row.get('confirmed'),
    ]


def _sector(row):
    return [
        row['id'], row.get('n'), row.get('share'), row.get('phase'), row.get('route'),
        row.get('base'), row.get('score'), row.get('y'),
        (row.get('three') or {}).get('sustained'), row.get('confirmed'),
    ]


def _day(event):
    models = event.get('models') or {}
    ticks = event.get('ticks') or {}
    return dict(
        d=event['d'], t=event['t'], forward=event.get('forward') is True,
        created=event.get('created'),
        stocks=[_stock(row) for row in event.get('stock', ())],
        sectors=[_sector(row) for row in event.get('sector', ())],
        ticks=[point for point in POINTS if point in ticks],
        review=(event.get('review') or {}).get('complete'),
        nightly=(event.get('nightly') or {}).get('matched'),
        eligible=rt_eligible(event),
        models={k: models[k]['id'] for k in TRACKS if (models.get(k) or {}).get('id')},
    )


def history(state):
    """Newest complete signal days in chronological order, bounded by the wire size.

    Only engine.verify attaches results. Keep y, three-day outcomes and simulated
    settlement independent. Never rescore old rows or infer forward status from
    the presence of a label, a model or a timestamp.
    """
    check(state['project'] == PROJECT and state['version'] == VERSION,
          '轮动复盘项目或版本不符')
    days = state['days']
    result = []
    size = 2  # JSON array brackets
    for d in sorted(days, reverse=True)[:MAX_DAYS]:
        event = days[d]
        check(d == event['d'] and d < event['t'], '轮动复盘日期不符')
        item = _day(event)
        size += len(dump(item)) + int(bool(result))
        if size > MAX_BYTES:
            break
        result.append(item)
    result.reverse()
    return result
