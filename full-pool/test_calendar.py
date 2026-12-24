"""Verify the official SSE extension against the sealed legacy calendar, offline."""
import csv
import hashlib
import io
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

# combine/approved only need require; do not import forecasting dependencies.
shim = types.ModuleType('run')
def require(ok, message):
    if not ok:
        raise ValueError(message)
shim.require = require
sys.modules['run'] = shim
import calendar_extension

ROOT = Path(__file__).resolve().parent
BASE = Path(sys.argv.pop(1)).read_bytes()
EXTRA = (ROOT / 'calendars/sse-2027.csv').read_bytes()
SHA = '65eb9971c16489348b19bf14a0d071b2f068e4f2a8abcd9776a201bb84b424fa'
def records(raw):
    return list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))

class CalendarTest(unittest.TestCase):
    def setUp(self):
        self.rows = records(calendar_extension.combine(BASE, EXTRA))
        self.cal = [r['cal_date'] for r in self.rows if r['is_open'] == '1']

    def test_legacy_unchanged_and_full_year(self):
        prior = records(BASE)
        self.assertEqual(self.rows[:len(prior)], prior)
        self.assertEqual(hashlib.sha256(EXTRA).hexdigest(), SHA)
        self.assertEqual(len(records(EXTRA)), 365)
        self.assertEqual(sum(d.startswith('2027') for d in self.cal), 243)
        self.assertEqual(self.cal[-1], '20271231')

    def test_cross_year_weekend_and_holidays(self):
        cases = {
            '20261224': ['20261225', '20261228'],
            '20261230': ['20261231', '20270104'],
            '20261231': ['20270104', '20270105'],
            '20270204': ['20270215', '20270216'],
            '20270402': ['20270406', '20270407'],
            '20270430': ['20270506', '20270507'],
            '20270608': ['20270610', '20270611'],
            '20270914': ['20270916', '20270917'],
            '20270930': ['20271008', '20271011'],
        }
        for d, pair in cases.items():
            with self.subTest(d=d):
                i = self.cal.index(d)
                self.assertEqual(self.cal[i+1:i+3], pair)

    def test_makeup_weekends_are_closed(self):
        for d in ['20270131', '20270214', '20270508', '20270926', '20271009']:
            self.assertNotIn(d, self.cal)

    def test_bad_calendar_is_rejected(self):
        for raw in [EXTRA.replace(b'20261231', b'20261230', 1),
                    EXTRA.replace(b'20270101', b'20270102', 1),
                    EXTRA.replace(b'SSE,20270102,0', b'SSE,20270102,1')]:
            with self.assertRaises(ValueError):
                calendar_extension.combine(BASE, raw)

    def test_checksum_locked_local_fallback(self):
        sync = types.SimpleNamespace(REPO='example/market', _get=lambda _: b'not approved')
        env = {'FULL_POOL_CALENDAR_SHA256': SHA,
               'FULL_POOL_CALENDAR_FILE': str(ROOT / 'calendars/sse-2027.csv')}
        with patch.dict('os.environ', env):
            self.assertEqual(calendar_extension.approved(sync, '0'*40), EXTRA)
        with patch.dict('os.environ', dict(env, FULL_POOL_CALENDAR_SHA256='0'*64)):
            with self.assertRaises(ValueError):
                calendar_extension.approved(sync, '0'*40)

if __name__ == '__main__':
    unittest.main()
