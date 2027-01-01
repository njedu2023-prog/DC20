"""Standalone wiring example with synthetic days and features. Never use these toy gates in research."""
from datetime import date, timedelta
from core import digest, predict, run_task


def day(i):
    # Deliberately artificial sequential sessions. Supply a real exchange calendar in the adapter.
    return (date(2000, 1, 1) + timedelta(days=i)).strftime('%Y%m%d')


def synthetic_rows(asof):
    for i in range(asof+1):
        x = [float(i % 2)]
        observed = i+2 <= asof
        yield dict(d=day(i), code='fixture-' + str(i % 5), t=day(i+1), u=day(i+2),
                   receipt=digest([day(i), x]), x=x, base=False,
                   y=i%2 if observed else None, known=day(i+2) if observed else None,
                   net_fen=(-2 if i%2 else 1) if observed else None)


def demo():
    system, task = 'SYNTHETIC', 'toy-loss'
    spec = dict(version='example', pin='fictional', features=['toy-feature'], maturity='u',
                objective='loss', minimum=dict(rows=12, days=10, positive=4, negative=4),
                tail=0.3, score_floor=0.55, precision_floor=0.6, gain_floor=0.01,
                check_days=15, check_alerts=5, stop_days=40, cooldown=30)
    registry, history, models = None, [], {}
    for i in range(10, 50):
        registry, report, forecasts = run_task(system, task, spec, list(synthetic_rows(i)),
                                               day(i), registry, history, models, True)
        history.append(dict(system=system, d=day(i), tasks={task: forecasts}))
    key = registry['active']
    if not key or not forecasts[0]['scores'].get(key):
        raise RuntimeError('expected a promoted toy model with a new prediction')
    try:
        predict(models[key], 'OTHER', task, spec, day(50), [0.0])
    except ValueError as exc:
        if str(exc) != 'foreign or future model':
            raise
    else:
        raise RuntimeError('accepted a model from another system')
    print('Synthetic only', [x['action'] for x in registry['events']], report['stage'],
          'next forecast recorded, cross-system model rejected')


if __name__ == '__main__':
    demo()
