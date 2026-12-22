"""Single-edition nightly runs, including pre-open retries and outages."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from scripts.dc20_exit import core, edition, inference, learn, ledger, store


D, T, U, NEXT, LAST = core.START, '20261218', '20261221', '20261222', '20261223'
A, B = '000001.SZ', '600000.SH'


class Client:
    missing = False
    price = 1000
    quote = True

    def calendar(self, start, end):
        if end >= '20270101':
            raise ValueError('INCOMPLETE_CALENDAR')
        return [x for x in (D, T, U, NEXT, LAST) if start <= x <= end]

    def prepare(self, d, t, u, rows):
        rec, market, intraday, errors = [], [], [], {}
        for row in rows:
            c = row['code']
            if self.missing and c == B:
                errors[c] = 'WAITING'
                continue
            fields = dict(d=d, t=t, code=c)
            rec.append(dict(**fields, u=u, rank=row['rank'], stage=row['stage'], capacity='VERIFIED',
                            entry=1000, shares=9900, prev=1000, high=1050, low=990,
                            close=self.price, limit=1100, state='BOUGHT'))
            market.append(dict.fromkeys(inference.MARKET_FIELDS, 0.) | fields)
            intraday.append(dict.fromkeys(inference.MINUTE_FIELDS, 0.) | fields)
        return rec, market, intraday, errors

    def session(self, date, code):
        if not self.quote:
            raise OSError('provider details')
        return dict(date=date, code=code, pre_close=1000, up=1100, down=900, close=1000,
                    bars=[[1000, 1000, 1000, 1000, 1000000] for _ in range(240)])


def source(d):
    t, u = {D: (T, U), T: (U, NEXT), U: (NEXT, LAST)}[d]
    return core.roster(d, t, u, [dict(code=A, rank=1, stage=2, name='一'),
                                 dict(code=B, rank=2, stage=3, name='二')])


def seed(folder, client, side):
    spec = dict(side=side, features=store.FEATURES, policy=store.POLICY, version=inference.MODEL_VERSION,
                train_end=str(inference.TRAINING_END), sha256=inference.MODEL_SHA256)
    store.write(folder / 'production.json', spec)
    (folder / 'production.npz').write_bytes(inference.MODEL_PATH.read_bytes())
    src = source(D)
    prepared = client.prepare(D, T, U, src['stocks'])
    stamp = core.at(T, 23)
    day = core.freeze(side, src, prepared, stamp, production=store.production(folder, side))
    detail = store.evidence(day, src, prepared)
    book = store.seal(dict(side=side, version=1, start=D, policy=store.POLICY,
        ledger={D: ledger.update(day, None, None, stamp)}, days={D: day},
        names={D: {r['code']: r['name'] for r in src['stocks']}},
        features={D: core.digest(core.encode(detail))}))
    store.write(folder / 'features' / f'{D}.json', detail)
    store.write(folder / 'book.json', book)


class EditionTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / 'features' / f'{T}.json'
        self.client = Client()
        seed(self.folder, self.client, 'full')

    def nightly(self, day=U, hour=23, get=source, rev='r1'):
        return edition.run('full', self.folder, self.client, get,
                           clock=lambda: core.at(day, hour), revision=rev)

    def book(self):
        return store.read_book(self.folder, 'full')

    def test_calendar_boundary_idempotence_and_settlement(self):
        issues, changed = self.nightly()
        self.assertEqual(issues, [])
        self.assertEqual(changed, [self.path, self.folder / 'book.json'])
        book = self.book()
        self.assertEqual(book['ledger'][D][A]['state'], 'SETTLED')
        self.assertEqual(book['ledger'][T][A]['state'], 'PENDING')
        store.check_evidence(book, T, store.read(self.path))
        self.assertEqual(self.nightly(get=lambda d: self.fail('already frozen')), ([], []))
        self.assertEqual(self.nightly(NEXT, 9), ([], []))
        with self.assertRaises(ValueError):
            edition.run('formal', self.folder, self.client, source)
        with patch.object(self.client, 'calendar', side_effect=ValueError('bad')):
            issues, files = self.nightly(NEXT, 23)
        self.assertTrue(any(x.startswith('calendar') for x in issues))
        self.assertEqual(files, [self.folder / 'book.json'])
        self.assertEqual(self.book()['ledger'][T][A]['state'], 'REVIEW')
        self.assertNotIn(U, self.book()['days'])

    def test_recovery_only_missing(self):
        self.client.missing = True
        issues, _ = self.nightly()
        self.assertEqual(issues, ['missing ' + T + ' 1'])
        old, features = self.book()['days'][T], store.read(self.path)
        self.assertEqual(old['rows'][B]['state'], 'MISSING')
        self.assertIsNone(features['rows'][B]['x'])
        self.client.missing, self.client.price = False, 1030

        def revised(d):
            src = source(d)
            src['stocks'][0]['name'] = '改'
            return src

        issues, files = self.nightly(NEXT, 8, get=revised)
        self.assertTrue(issues)
        self.assertFalse(files)
        self.assertEqual(self.nightly(NEXT, 8, rev='r2')[0], [])
        book = self.book()
        fresh = book['days'][T]
        self.assertEqual(fresh['rows'][A], old['rows'][A])
        self.assertEqual(fresh['rows'][B]['close_fen'], 1030)
        self.assertEqual(fresh['frozen_at'], old['frozen_at'])
        data = store.read(self.path)
        store.check_evidence(book, T, data)
        self.assertEqual(data['rows'][A], features['rows'][A])
        self.assertEqual(data['rows'][B]['revision'], 'r2')
        self.assertEqual(data['rows'][B]['recovered_at'], core.at(NEXT, 8).isoformat())
        self.assertEqual(book['ledger'][T][B]['state'], 'PENDING')

    def test_outages_do_not_erase_or_backdate(self):
        def unavailable(d):
            raise OSError('provider details')
        self.client.quote = False
        issues, changed = self.nightly(get=unavailable)
        self.assertEqual(issues, ['review ' + D + ' 2', 'freeze ' + T + ' OSError'])
        self.assertEqual(changed, [self.folder / 'book.json'])
        self.assertEqual(self.book()['ledger'][D][A]['state'], 'REVIEW')
        self.client.quote = True
        issues, changed = self.nightly(NEXT, 9)
        self.assertFalse(issues)
        self.assertNotIn(T, self.book()['days'])
        self.assertEqual(self.book()['ledger'][D][A]['known_date'], NEXT)

    def test_bad_or_unreadable_candidate_does_not_block_production(self):
        report = dict(side='full', shadow_only=True, model_sha256='f'*64, known=T)
        report['receipt_sha256'] = learn._digest(report)
        store.write(self.folder / 'training.json', report)
        issues, changed = self.nightly()
        self.assertTrue(changed)
        self.assertEqual(issues, ['shadow FileNotFoundError'])
        self.assertIsNone(store.read(self.path)['rows'][A]['shadow'])
        self.assertEqual(self.book()['days'][T]['model_sha256'], inference.MODEL_SHA256)

    def test_challenger_only_when_known_before_t(self):
        model = dict(side='full', shadow_only=True, version=learn.VERSION, recipe=learn.RECIPE,
                     sample_sha256='a'*64,
                     norm=learn._payload(np.ones((2, learn.P))), days=30, known=T,
                     weights=learn._payload(np.zeros((learn.P+2, learn.K))), hit_days=[0]*learn.K)

        def install():
            model.pop('sha256', None)
            sha = model['sha256'] = learn._digest(model)
            store.write(self.folder / 'models' / (sha + '.json'), model)
            report = dict(side='full', shadow_only=True, known=model['known'],
                          model_sha256=sha, sample_sha256=model['sample_sha256'])
            report['receipt_sha256'] = learn._digest(report)
            store.write(self.folder / 'training.json', report)
        install()
        self.assertEqual(self.nightly()[0], [])
        saved = store.read(self.path)['rows'][A]['shadow']
        self.assertEqual(saved['model_sha256'], model['sha256'])
        model['known'] = NEXT
        install()
        self.assertEqual(self.nightly(NEXT, 23)[0], [])
        fresh = store.read(self.folder / 'features' / f'{U}.json')
        self.assertIsNone(fresh['rows'][A]['shadow'])
        self.assertEqual(store.read(self.path)['rows'][A]['shadow'], saved)


class FormalHaltTests(TestCase):
    """An issuer notice alone cannot turn a feed failure into a no-fill."""

    def test_halt_is_scoped_to_each_verified_session(self):
        for side in ('formal', 'full'):
            with self.subTest(side=side):
                self._check_verified_halt(side)

    def _check_verified_halt(self, side):
        from scripts.dc20_exit import halts, retrain
        code = '603360.SH'
        roster = core.roster(U, NEXT, LAST, [
            dict(code=A, name='正常', rank=2, stage=2),
            dict(code=code, name='百傲化学', rank=1, stage=2)])
        client = Client()
        client._tables = {(U, 'daily'): {code: {}, A: {}}, (NEXT, 'daily'): {A: {}},
                          (NEXT, 'limit_list_d'): {}, (NEXT, 'stk_auction'): {A: {}}}
        errors = {code: 'FEATURE_INPUT_INVALID'}
        self.assertEqual(halts.confirmed(side, roster, client, errors), {code})
        self.assertFalse(halts.confirmed('invalid', roster, client, errors))
        self.assertFalse(halts.confirmed(side, dict(roster, t=LAST), client, errors))
        self.assertFalse(halts.confirmed(side, roster, client, {B: 'WAITING'}))
        self.assertFalse(halts.confirmed(side, roster, Client(), errors))
        for table in ('daily', 'limit_list_d', 'stk_auction'):
            key = (NEXT, table)
            original = client._tables.pop(key)
            self.assertFalse(halts.confirmed(side, roster, client, errors))
            client._tables[key] = {code: {}, **original}
            self.assertFalse(halts.confirmed(side, roster, client, errors))
            client._tables[key] = original
        client._tables[NEXT, 'stk_auction'][code] = dict(vol=100, amount=1200)
        self.assertFalse(halts.confirmed(side, roster, client, errors))
        del client._tables[NEXT, 'stk_auction'][code]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / side
            seed(folder, client, side)
            records, market, intraday, _ = client.prepare(U, NEXT, LAST, [roster['stocks'][0]])
            prepared = (records, market, intraday, errors)
            before = core.freeze(side, roster, prepared, core.at(NEXT, 22))
            self.assertEqual(before['rows'][code]['state'], 'MISSING')
            with patch.object(client, 'prepare', return_value=prepared):
                issues, files = edition.run(side, folder, client, lambda d: roster,
                                            clock=lambda: core.at(NEXT, 22))
            self.assertEqual(issues, [])
            self.assertEqual(len(files), 2)
            book = store.read_book(folder, side)
            day = book['days'][U]
            self.assertEqual(before['rows'][A], day['rows'][A])
            blocked = day['rows'][code]
            self.assertEqual(blocked['state'], 'NO_FILL')
            self.assertNotIn('prices_fen', blocked)
            self.assertEqual(blocked['shares'], 0)
            self.assertEqual(book['ledger'][U][code]['state'], 'NO_FILL')
            self.assertIsNone(book['ledger'][U][code]['combo'])
            proof = store.read(files[0])
            store.check_evidence(book, U, proof)
            self.assertIsNone(proof['rows'][code]['x'])
            self.assertFalse(any(k == U+'/'+code for _, k, _ in retrain._forward(folder, side)))
            self.assertEqual(edition.run(side, folder, client, lambda d: self.fail('refreeze'),
                                         clock=lambda: core.at(NEXT, 23)), ([], []))
            proof['rows'][code]['halt']['pdf_sha256'] = '0'*64
            book['features'][U] = core.digest(core.encode(proof))
            with self.assertRaisesRegex(ValueError, 'HALT_EVIDENCE'):
                store.check_evidence(book, U, proof)

    def test_auction_placeholder_is_not_a_trade(self):
        from scripts.dc20_exit import halts
        c = '603360.SH'
        client = Client()
        auction = {}
        client._tables = {(U, 'daily'): {c: {}}, (NEXT, 'daily'): {},
                          (NEXT, 'limit_list_d'): {}, (NEXT, 'stk_auction'): auction}
        check = lambda: halts.confirmed('formal', dict(d=U,t=NEXT), client, {c: 'INVALID'})
        auction[c] = dict(vol='0', amount='0.0', price=None)
        self.assertEqual(check(), {c})
        for value in (None, '', 'nan', '1', -1, False):
            for name in ('vol', 'amount'):
                auction[c] = dict(vol=0, amount=0)
                auction[c][name] = value
                self.assertFalse(check())
        auction[c] = dict(vol=0, amount=0)
        client._tables[NEXT, 'daily'][c] = {}
        self.assertFalse(check())

    def test_archived_notice_retry_preserves_frozen_peers_and_rejects_bad_proof(self):
        from scripts.dc20_exit import halts
        c = '603360.SH'
        roster = core.roster(U, NEXT, LAST, [dict(code=A, name='正常', rank=2, stage=2),
                                             dict(code=c, name='停牌', rank=1, stage=2)])
        archive = {}
        def build(day, names, trade=False):
            files = []
            prefix = f'data/market/raw/{day[:4]}/{day}/'
            for name in names:
                path = prefix + name + '.csv'
                codes = [f'{i:06d}.SZ' for i in range(1, 2501)] if name != 'limit_list_d' else []
                if day == U or (trade and name == 'stk_auction'):
                    codes.append(c)
                raw = ('ts_code,trade_date,vol,amount\n' +
                       ''.join(f'{x},{day},2,30\n' for x in codes)).encode()
                archive[path] = raw
                files.append(dict(name=name, dated_path=path, source_trade_date=day,
                                  success=True, date_scoped=True, sha256=core.digest(raw), bytes=len(raw)))
            archive[prefix + '_sync_meta.json'] = core.encode(dict(trade_date=day, resolved_trade_date=day,
                strict_dated_source=True, required_failures=[], write_failures=[], files=files))
        build(U, ['daily'])
        names = ['daily', 'limit_list_d', 'stk_auction']
        build(NEXT, names, trade=True)
        with self.assertRaisesRegex(ValueError, 'HALT_ARCHIVE_CONFLICT'):
            halts.archive_proof(U, NEXT, [c], archive.__getitem__)
        build(NEXT, names)
        client = Client()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'formal'
            seed(folder, client, 'formal')
            prepared = client.prepare(U, NEXT, LAST, [roster['stocks'][0]])
            prepared[3][c] = 'FEATURE_INPUT_INVALID'
            with patch.object(client, 'prepare', return_value=prepared):
                issues, files = edition.run('formal',folder,client,lambda d:roster,clock=lambda:core.at(NEXT,22))
            self.assertEqual(issues, ['missing '+U+' 1'])
            before, old = store.read_book(folder,'formal'), store.read(files[0])
            def retry():
                return edition.run('formal', folder, client, lambda d:roster, clock=lambda:core.at(NEXT,23),
                                   revision=dict(main='a'*40), archive=archive.__getitem__)
            path = f'data/market/raw/2026/{NEXT}/daily.csv'
            with patch.object(client, 'prepare', side_effect=AssertionError('refitting peer')):
                with patch.dict(archive, {path:archive[path][:-1]}):
                    self.assertEqual(retry(), (['freeze '+U+' ValueError'], []))
                    self.assertEqual(store.read_book(folder,'formal'),before)
                issues, files = retry()
                self.assertEqual(issues, [])
                self.assertEqual(retry(), ([], []))
            book, proof = store.read_book(folder,'formal'), store.read(files[0])
            store.check_evidence(book,U,proof)
            self.assertEqual(book['days'][U]['rows'][c]['state'],'NO_FILL')
            self.assertEqual(book['ledger'][U][c]['state'],'NO_FILL')
            self.assertIsNone(book['ledger'][U][c]['combo'])
            self.assertEqual(book['days'][U]['rows'][A],before['days'][U]['rows'][A])
            self.assertEqual(book['ledger'][U][A],before['ledger'][U][A])
            self.assertEqual(proof['rows'][A],old['rows'][A])
            proof['rows'][c]['revision']['halt_archive'][path]='0'*64
            book['features'][U]=core.digest(core.encode(proof))
            with self.assertRaisesRegex(ValueError,'HALT_ARCHIVE_BINDING'):
                store.check_evidence(book,U,proof)
