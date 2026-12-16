"""Frozen roll_core inference, receipt boundaries and pre-D outcome availability."""
from copy import deepcopy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from risk import levels, r5core
from risk.build import HERE, RATE_BASE_SHA, board, checked, sha
from risk.r5core import predict


ROOT = Path(__file__).resolve().parents[1]


def test_numerical_artifact_and_seed_are_bound(monkeypatch):
    assert (predict.MODEL_SHA, predict.CUTS) == (levels.ENGINE, levels.CUTS)
    assert r5core._seed()['through'] == 20261216
    assert predict.model()[1]['weights'].shape == (84,)
    monkeypatch.setattr(predict, 'PARTS', ('0' * 64, *predict.PARTS[1:]))
    with pytest.raises(ValueError, match='model part mismatch'):
        predict.model.__wrapped__()
    monkeypatch.setattr(r5core, 'SEED_SHA', '0' * 64)
    with pytest.raises(ValueError, match='seed digest'):
        r5core._seed.__wrapped__()


def test_last_replay_matches_raw_inputs_through_forecast_path(monkeypatch):
    """Exercise both fresh SHA receipts on the last trading day with a frozen reference."""
    d = '20261216'
    raw = (ROOT / 'outputs/decision' / f'three_rank_top10_{d}.json').read_bytes()
    doc = board(raw, d, '20261217', '20261218')
    snap = checked(HERE / 'rate_base.json', RATE_BASE_SHA)['days'][d]
    assert snap['board_sha'] == sha(raw) and snap['bundle'] == doc['bundle_sha256']
    rows = [dict(code=r['ts_code'], prom=r['promotion_rank'], stage=int(r['stage_transition'][0]))
            for r in reversed(doc['rows'])]
    day = dict(d=d, rows=rows, pool=doc['promotion_pool_size'])
    seed = r5core._seed()
    calendar = sorted(seed['daily'])
    with pytest.raises(ValueError, match='historical dates'):
        r5core.forecast(ROOT, day, [day], calendar)

    # Keep the audited seed. Treat D as the first new receipt in this test only.
    monkeypatch.setattr(r5core, '_seed', lambda: seed)
    monkeypatch.setattr(r5core, 'ANCHOR', 20261215)
    original = deepcopy(day)
    actual = r5core.forecast(ROOT, day, [day], calendar)
    assert day == original
    assert actual.keys() == snap['scores'].keys() and len(actual) == 5
    for code, (_, grade, value) in snap['scores'].items():
        assert actual[code][0] == grade
        assert actual[code][1] == pytest.approx(value, rel=0, abs=1e-12)

    rows.reverse()
    for r in rows:
        r.update(net=-.99, fill=True, exit='20261218', profit=1, notice='风险提示')
    assert r5core.forecast(ROOT, day, [day, dict(d='20261217')], calendar) == actual
    rows[0]['prom'] = rows[1]['prom']
    with pytest.raises(ValueError, match='roster keys'):
        r5core.forecast(ROOT, day, [day], calendar)


def test_lags_require_mature_receipts_before_d():
    dates = np.asarray([*sorted(r5core._seed()['daily'])[-61:], '20261217', '20261218'], dtype=int)
    a = pd.DataFrame([dict(d=20261218, stage=2)])

    def lag(*rows):
        history = [dict(d='20261215', t='20261216', u='20261217', rows=rows),
                   dict(d='20261217', rows=[])]
        return r5core._prior(a, history, dates)

    row = dict(code='000000.SZ', fill=True, exit='20261217', stage=2, net=-.10)
    empty = lag()
    pd.testing.assert_frame_equal(lag(dict(row, known='20261218')), empty)
    pd.testing.assert_frame_equal(lag(dict(row, known='20261221')), empty)
    pd.testing.assert_frame_equal(lag(dict(row, exit='20261218')), empty)
    admitted = lag(dict(row, known='20261217'))
    assert admitted.lag_ret_20[0] < empty.lag_ret_20[0]
    assert admitted.lag_tail_20[0] > empty.lag_tail_20[0]
    with pytest.raises(ValueError, match='missing label availability'):
        lag(row)
    with pytest.raises(ValueError, match='prior roster gap'):
        r5core._prior(a, [], dates)


@pytest.mark.parametrize('key', ['daily', 'limit_list_d'])
def test_mismatched_new_receipt_is_rejected(tmp_path, key):
    folder = tmp_path / 'data/market/raw/2026/20261217'
    folder.mkdir(parents=True)
    (folder / (key + '.csv')).write_bytes(b'changed')
    (folder / '_sync_meta.json').write_text(
        '{"trade_date":"20261217","files":[{"name":"' + key + '","success":true,'
        '"source_trade_date":"20261217","sha256":"' + sha(b'original') + '"}]}')
    with pytest.raises(ValueError, match='receipt'):
        r5core._raw(tmp_path, 20261217, key)
