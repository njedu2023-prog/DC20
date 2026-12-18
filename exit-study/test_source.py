"""Offline source contract tests. No real credentials or network."""
import base64
import gzip
import hashlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import source

D, T, U, CODE = '20261216', '20261217', '20261218', '003021.SZ'


def packed(book):
    raw = json.dumps(book).encode()
    return json.dumps(dict(version=1, asof=book['asof'], sha256=hashlib.sha256(raw).hexdigest(),
                           payload=base64.b64encode(gzip.compress(raw)).decode())).encode()


class Reply(io.BytesIO):
    status = 200

    def __init__(self, url, data):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


class TestSource(unittest.TestCase):
    def setUp(self):
        day = dict(d=D, t=T, scheduled_exit=U)
        self.book = dict(asof=T, side='full', days=[day], rows=[
            dict(**day, code=CODE, stage=2, rank=None, net_fen=1234),
            dict(d=T, t=U, scheduled_exit='20261221', code='600877.SH', stage=3, rank=1)])
        self.hits = []
        self.files = {}
        for d in [D, T]:
            rows = {
                'daily': '111,114.16,108,109,109.87,212584,2369520.99884' if d == T else
                         '108.01,109.87,103.29,109.87,99.88,186803.78,2012110.50861',
                'daily_basic': '10.21' if d == T else '8.9718',
                'stk_limit': '120.86,98.88' if d == T else '109.87,89.89',
                'stk_auction': '111,452000,50172000',
                'limit_list_d': None if d == T else 'U,1,199271219,93139,111609',
            }
            for name, row in rows.items():
                header = 'ts_code,trade_date,' + source.FIELDS[name].replace(' ', ',') + '\n'
                self.files[f'data/raw/2026/{d}/{name}.csv'] = (header + (f'{CODE},{d},{row}\n' if row else '')).encode()
        credentials = patch.dict(os.environ, {'GITHUB_TOKEN': 'mock-gh', 'TUSHARE_TOKEN': 'mock-ts'}, clear=True)
        credentials.start()
        self.addCleanup(credentials.stop)
        opener = patch.object(source.request, 'build_opener', return_value=self)
        opener.start()
        self.addCleanup(opener.stop)

    def open(self, req, **kwargs):
        self.assertEqual(req.get_method(), 'GET')
        url = req.full_url
        self.hits.append(url)
        private = url.startswith(source.API + source.SIGNAL + '/')
        self.assertEqual(req.get_header('Authorization'), 'Bearer mock-gh' if private else None)
        self.assertNotIn('mock-ts', str(req.header_items()))
        if '/git/ref/heads/' in url:
            branch = 'full-pool-data' if private else 'main'
            self.assertTrue(url.endswith('/' + branch))
            value = dict(ref='refs/heads/' + branch, object=dict(type='commit', sha=('a' if private else 'b') * 40))
        elif private:
            self.assertTrue(url.endswith('/contents/latest.json?ref=' + 'a' * 40))
            return Reply(url, packed(self.book))
        elif url.startswith(source.RAW):
            prefix = source.RAW + source.MARKET + '/' + 'b' * 40 + '/'
            self.assertTrue(url.startswith(prefix))
            return Reply(url, self.files[url[len(prefix):]])
        else:
            self.assertTrue(url.endswith('?ref=' + 'b' * 40))
            folder = url.split('/contents/')[1].split('?')[0]
            value = [dict(name=f.split('/')[-1], path=f, type='file', size=len(data),
                          sha=hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest())
                     for f, data in self.files.items() if f.startswith(folder + '/')]
        return Reply(url, json.dumps(value).encode())

    def test_pinned_inputs(self):
        batch = source.fetch(T)
        self.assertEqual((batch['d'], batch['u'], batch['market'], batch['signal']), (D, U, 'b'*40, 'a'*40))
        row, = batch['rows']
        self.assertEqual([row[k] for k in 'code rank prev entry close d_first t_auction t_vol t_fd'.split()],
                         [CODE, 0, 10987, 11100, 10900, 93139, 50172000., 212584., None])
        self.assertNotIn('net_fen', row)
        self.assertFalse(any(U in u for u in self.hits))
        self.assertEqual(sum(u.startswith(source.RAW) for u in self.hits), 10)

    def test_missing_t_row_and_optional_fields(self):
        other = '600877.SH'
        self.book['rows'].append(dict(self.book['rows'][0], code=other, rank=2))
        self.files[f'data/raw/2026/{D}/daily.csv'] += f'{other},{D},12.3,12.45,11.5,12.45,11.32,690408.77,829300.743\n'.encode()
        self.files[f'data/raw/2026/{T}/limit_list_d.csv'] += f'{CODE},{T},D,4,1123,93139,141609\n'.encode()
        auc = f'data/raw/2026/{T}/stk_auction.csv'
        self.files[auc] = self.files[auc].replace(b'111,452000', b'112,452000')
        batch = source.fetch(T)
        self.assertEqual(batch['unavailable'], [dict(code=other, reason='T_MARKET_MISSING')])
        r, = batch['rows']
        for key in ('t_auction', 't_auction_vol', 't_fd', 't_opens'):
            self.assertIsNone(r[key])
        q = f'data/raw/2026/{T}/daily.csv'
        self.files[q] = self.files[q].replace(b'212584', b'21258400')
        with self.assertRaisesRegex(ValueError, 'volume units'):
            source.fetch(T)

    def test_stale_duplicate_or_ambiguous(self):
        with self.assertRaisesRegex(ValueError, 'stale'):
            source.fetch(U)
        self.book['rows'].append(self.book['rows'][0])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            source.fetch(T)
        self.book['rows'].pop()
        self.book['rows'][0]['scheduled_exit'] = T
        with self.assertRaisesRegex(ValueError, 'dates'):
            source.fetch(T)
        self.book['rows'] = []
        self.assertIsNone(source.fetch(T))
        self.assertFalse(any(source.MARKET in u for u in self.hits))

    def test_invalid_snapshot_and_trade_date(self):
        env = json.loads(packed(self.book))
        env['sha256'] = '0' * 64
        with patch.object(source, '_read', return_value=json.dumps(env).encode()):
            with self.assertRaisesRegex(ValueError, 'digest'):
                source._signals('a'*40, T)
        path = f'data/raw/2026/{T}/daily.csv'
        self.files[path] = self.files[path].replace(T.encode(), U.encode())
        with self.assertRaisesRegex(ValueError, 'date'):
            source.fetch(T)

    def test_optional_moneyflow_and_no_partial_write(self):
        batch = source.fetch(T)
        seen = []

        def reply(req, **kwargs):
            body = json.loads(req.data)
            day = body['params']['trade_date']
            seen.append((req.full_url, req.get_method(), body['api_name'], body['token'], req.get_header('Authorization'), day))
            data = dict(fields=list(source._FLOW), items=[[CODE, day, -13.05, 33, 21, 55, 1]])
            return Reply(req.full_url, json.dumps(dict(code=0, data=data)).encode())

        with patch.object(self, 'open', side_effect=reply):
            self.assertIs(source.add_flow(batch), batch)
        self.assertEqual(seen, [('https://api.tushare.pro', 'POST', 'moneyflow', 'mock-ts', None, d) for d in [D, T]])
        self.assertEqual(batch['rows'][0]['d_net_mf_amount'], -13.05)
        self.assertEqual(batch['rows'][0]['t_large_net'], -2.)
        fresh = source.fetch(T)
        with patch.object(self, 'open', side_effect=lambda req, **kw:
                          Reply(req.full_url, reply(req).getvalue().replace(T.encode(), U.encode()))):
            with self.assertRaisesRegex(ValueError, T):
                source.add_flow(fresh)
        self.assertNotIn('d_large_net', fresh['rows'][0])
        fresh['rows'].append(dict(fresh['rows'][0], code='600877.SH'))
        with patch.object(self, 'open', side_effect=reply):
            source.add_flow(fresh)
        self.assertEqual(fresh['rows'][0]['t_large_net'], -2.)
        self.assertIsNone(fresh['rows'][1]['t_large_net'])
        self.assertIsNone(fresh['rows'][1]['d_net_mf_amount'])
        empty = dict(code=0, data=dict(fields=list(source._FLOW), items=[]))
        with patch.object(self, 'open', return_value=Reply('https://api.tushare.pro', json.dumps(empty).encode())):
            with self.assertRaisesRegex(ValueError, D):
                source.add_flow(fresh)
        with patch.object(self, 'open', return_value=Reply('https://api.tushare.pro', b'mock-ts')):
            with self.assertRaises(ValueError) as failure:
                source.add_flow(fresh)
        self.assertNotIn('mock-ts', str(failure.exception))


if __name__ == '__main__':
    unittest.main()
