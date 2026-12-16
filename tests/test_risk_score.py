"""Offline invariants of the frozen DC20 independent-risk scoring contract."""
import json
import unittest
from pathlib import Path

from risk.score import FEATURES, score


ROOT = Path(__file__).resolve().parents[1] / 'risk'
MODEL = json.loads((ROOT / 'model.json').read_text(encoding='utf-8'))
ROW = dict(stage=2, promotion_rank=4, focus_pool_size=6, first_time='093014',
           last_time=102004, open_times=3, seal=.16, turnover_ratio=11.2, amount=7e8)
CLOSE = dict(stage=2, t_preclose=10.0, t_open=10.5, t_close=9.0, t_down_limit=9.0)


class RiskScoreTest(unittest.TestCase):
    def test_no_cross_window_features_or_announcement_weight(self):
        self.assertEqual(set(MODEL['models']), {'R1', 'R2', 'R4'})
        self.assertEqual(set(FEATURES), set(MODEL['models']))
        for target in ('R1','R2'):
            result = score(MODEL, ROW, target)
            self.assertEqual(result['status'], 'ok')
            extra = dict(**CLOSE, announcement='风险提示', slot_net_return=-.55, profit_rank=1)
            self.assertEqual(result, score(MODEL, ROW | extra, target))
            self.assertEqual(result['alert'],result['score'] >= result['threshold'])
        result = score(MODEL, CLOSE, 'R4')
        self.assertEqual(result['status'],'ok')
        self.assertEqual(result,score(MODEL,CLOSE | dict(exit_price=7), 'R4'))
        self.assertEqual(score(MODEL,ROW,'R4')['status'],'missing')

    def test_fail_closed(self):
        for changes in (dict(first_time='156000'),dict(amount=float('nan')),
                        dict(open_times=-1),dict(seal=None),dict(promotion_rank=7),
                        dict(focus_pool_size=0),dict(last_time=92500),dict(turnover_ratio=True)):
            self.assertEqual(score(MODEL, ROW | changes, 'R1')['status'],'missing')
        self.assertEqual(score(MODEL,CLOSE | dict(t_close=8.99),'R4')['status'],'missing')
        self.assertEqual(score(MODEL,ROW | dict(amount=None),'R2')['status'],'ok')

    def test_yearly_disjointness_and_event_denominators(self):
        report = json.loads((ROOT / 'validation.json').read_text(encoding='utf-8'))
        self.assertEqual(report['history_sha256'], MODEL['history_sha256'])
        self.assertCountEqual(((m['id'], m['year']) for m in report['annual']),
                              ((k, y) for k in FEATURES for y in range(2022, 2027)))
        self.assertCountEqual((m['id'] for m in report['official']), FEATURES.keys())
        for m in report['annual']:
            self.assertLess(m['train_last_label'], m['year']*10000+101)
            self.assertEqual(m['tp']+m['fn'],m['events'])
            self.assertEqual(m['fp']+m['tn'],m['n']-m['events'])
            self.assertEqual(m['tp']+m['fp'],m['alerts'])
