"""Synthetic, outcome-free checks for the research stock-stage rules."""
import copy
import math
import unittest

from scripts.stock_cycle_research import FEATURE_NAMES, classify_stock


CODE = '000001.SZ'


def window(changes=(), amount=100., seals=()):
    tail = [0.] * (21 - len(changes)) + list(changes)
    days = [dict(daily={CODE: (100., pct)}, u={}) for pct in tail]
    days[-1]['daily'][CODE] = (amount, tail[-1])
    for day, seal in zip(reversed(days), reversed(seals)):
        if seal is not None:
            day['u'][CODE] = seal
    return days


class StockCycleResearchTests(unittest.TestCase):

    def check_phase(self, days, phase):
        result = classify_stock(CODE, days)
        self.assertEqual(result['phase'], phase, result['why'])
        self.assertTrue(result['why'])
        self.assertIsInstance(result['stable'], bool)
        features = result['features']
        if phase == '待确认':
            self.assertFalse(result['stable'])
            self.assertEqual(features, [])
        else:
            self.assertEqual(len(features), len(FEATURE_NAMES))
            self.assertTrue(all(type(v) is float and math.isfinite(v) and abs(v) <= 1
                                for v in features))
        return result

    def test_all_stages_without_limit_hits_or_ranking(self):
        for phase, returns, amount in (
                ('潜伏', [], 80), ('启动', [6], 140), ('加速', [2, 3, 4, 5], 150),
                ('高潮', [3, 4, 5, 6, 7], 220), ('分歧', [0], 200),
                ('减速', [5, 5, 5, 1, -1], 150), ('退潮', [5, 5, 5, -3, -4], 100)):
            with self.subTest(phase=phase):
                self.check_phase(window(returns, amount), phase)

    def test_signal_quality_precedes_surge_and_can_confirm_slowdown(self):
        def two_boards(first, opens):
            return window([10, 10], 240, [(0, 0), (first, opens)])

        self.check_phase(two_boards(10, 0), '高潮')
        self.check_phase(two_boards(10.01, 0), '分歧')
        self.check_phase(two_boards(29.99, 1), '分歧')
        self.check_phase(two_boards(30, 1), '减速')
        self.check_phase(window([10, 10], 115, [(4, 1), (3, 0)]), '加速')
        self.check_phase(window([-20, 10, 10], 115, [(4, 1), (3, 0)]), '分歧')
        self.check_phase(window([10, 0], 100, [(1, 0), None]), '减速')

    def test_three_boards_new_high_extra_opening(self):
        days = window([10, 10, 10], 104, [(9.55, 3), (.15, 0), (2.30, 1)])
        result = self.check_phase(days, '分歧')
        self.assertIn('创新高', result['why'])
        self.assertIn('炸板比昨日多 1 次', result['why'])
        self.assertTrue(result['stable'])

    def test_missing_seal_detail_is_not_a_clean_first_seal(self):
        for seal, known in [((None, None), 0.), ((0, 0), 1.)]:
            result = self.check_phase(window([10], 115, [seal]), '启动')
            x = dict(zip(FEATURE_NAMES, result['features']))
            self.assertEqual(x['limit'], 1.)
            self.assertEqual(x['opens_known'], known)
            self.assertEqual(x['first_known'], known)
            self.assertEqual(x['delay_known'], 0.)
            self.assertEqual(x['extra_known'], 0.)

    def test_partial_history_or_invalid_inputs_do_not_produce_features(self):
        self.check_phase([], '待确认')
        self.check_phase(window()[1:], '待确认')
        for day in ({}, dict(daily={}, u={}), dict(daily={CODE: (100, 1)}),
                    dict(daily={CODE: (100, -1)}, u={CODE: (2, 1)})):
            days = window()
            days[4] = day
            self.check_phase(days, '待确认')
        for amount, pct in ((0, 0), (-1, 0), (None, 2), (math.inf, 0), (10, math.nan),
                            (40, -100), (100, True), ('0', 1)):
            self.check_phase(window([pct], amount), '待确认')
        for seal in ((-6, 0), (0, -1), (241, 0), (1, 1.2), (0, math.nan), None):
            days = window([10])
            days[-1]['u'][CODE] = seal
            self.check_phase(days, '待确认')

    def test_stability_perturbs_unit_not_dates(self):
        self.assertFalse(self.check_phase(window([4], 120), '启动')['stable'])
        self.assertTrue(self.check_phase(window([6], 120), '启动')['stable'])

    def test_inputs_are_causal_code_local_and_not_mutated(self):
        days = window([1, 2, 3, 5, 6], 135)
        original = copy.deepcopy(days)
        result = classify_stock(CODE, days)
        self.assertEqual(original, days)
        for day in days:
            day['daily']['OTHER'] = (1e9, 10)
            day['u']['OTHER'] = (30, 5)
            day['future_outcome'] = 0
        self.assertEqual(result, classify_stock(CODE, [{}] + days))
        later = days + [dict(daily={CODE: (100, -10)}, u={})]
        self.assertEqual(result, classify_stock(CODE, later[:-1]))
        self.assertNotEqual(result, classify_stock(CODE, later))


if __name__ == '__main__':
    unittest.main()
