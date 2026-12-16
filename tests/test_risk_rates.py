"""Rates are computed from finalized outcomes. R3 levels and the book are read only."""
from copy import deepcopy
import json

import pytest

from risk.archive import unpack
from risk.build import checked, HERE, MODEL_SHA, RATE_BASE_SHA, SEED_SHA
from risk.rates import performance, empty, add

MODEL = checked(HERE/'model.json',MODEL_SHA)
BASE = checked(HERE/'rate_base.json',RATE_BASE_SHA)
SEED = checked(HERE/'replay.json',SEED_SHA)
BOOK = unpack(json.loads((HERE/'recovery.json').read_bytes()), MODEL_SHA)


def test_early_coverage_and_model_separation():
    assert BASE['first_d']=='20260105' and BASE['last_d']=='20260911'
    assert BASE['control']['models']['R3']['n']==1416
    assert BASE['control']['last_label']=='20251231'
    for basis in ['current','prior']:
        rows = BASE[basis]['groups']
        assert BASE[basis]['days']==169 and sum(x['rows'] for x in rows)==1379
        assert sum(x['closed'] for x in rows[1:])==1035 and rows[0]['closed']==31
    assert [BASE['current']['groups'][n]['wins'] for n in (1,4)]==[138,42]
    assert [BASE['prior']['groups'][n]['wins'] for n in (1,4)]==[142,34]


def test_zero_is_not_win_and_severe_boundary():
    window = empty()
    for n in (None,0.,-.08,.05):
        add(window,1,n)
    g = window['groups'][1]
    assert (g['rows'],g['closed'],g['wins'],g['severe'])==(4,3,1,1)
    add(window,None,.2)
    assert window['groups'][0]['wins']==1


def sample():
    r = dict(code='003021.SZ',prom=5,stage=2,profit=None,r3_level=1,r3=False,
             fill=True,status='已模拟退出',exit='20261218',net=.01,pnl=990.0)
    return [dict(d='20260914',u='20260916',kind='replay',rows=[]),
            dict(d='20261216',u='20261218',kind='forward',pool=5,rows=[r]),
            dict(d='20261218',u='20261222',kind='late',rows=[])]


def run(days):
    return performance(MODEL,BASE,days,SEED,BOOK,days[-1]['d'])


def test_no_rank_needed_no_double_count_no_mutation():
    days=sample()
    old=deepcopy((days,BOOK,BASE))
    a=run(days)
    assert run(days)==a and old==(days,BOOK,BASE)
    assert a['forward']['groups'][1]['wins']==a['current']['official']['groups'][1]['wins']==1
    assert a['current']['year']['groups'][1]['wins']==139
    assert sum(x['wins'] for x in a['prior']['official']['groups'])==1
    days[1]['rows']*=2
    with pytest.raises(ValueError):
        run(days)


@pytest.mark.parametrize('change',[dict(fill=False),dict(pnl=None),dict(exit='20261221'),
                                  dict(status='已成交 · 价格衔接待核'),dict(status='等待成交核验')])
def test_unsettled_missing_and_future_results_not_zeros(change):
    days=sample()
    days[1]['rows'][0].update(change)
    s=run(days)['current']['official']['groups'][1]
    assert s['rows']==1 and s['closed']==0


def test_ungraded_and_year_boundary():
    days=sample()
    days[-1].update(d='20270104',u='20270106',kind='partial',rows=[dict(days[1]['rows'][0],
                      code='000001.SZ',r3_level=None,exit='20270106')])
    days.append(dict(d='20270106',u='20270108',kind='late',rows=[]))
    a=run(days)
    assert a['current']['official']['groups'][0]['closed']==1
    assert a['current']['year']['groups'][0]==BASE['current']['groups'][0]
    assert a['forward']['days']==1

