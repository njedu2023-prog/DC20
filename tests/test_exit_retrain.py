"""Offline reconstruction of weekly model receipts and later daily settlements."""
from datetime import date, timedelta
import gzip
from pathlib import Path
import tempfile
import unittest

from scripts.dc20_exit import core, learn, ledger, retrain, store

D, T, U = core.START, '20261218', '20261221'
CODES = ('600000.SH', '600001.SH')


def facts(n):
    days = [(date(2026, 9, 14) + timedelta(days=i)).strftime('%Y%m%d') for i in range(70)
            if i % 7 < 5]
    return [dict(side='full', source='replay', d=days[i], t=days[i+1], u=days[i+2],
                 known=days[i+2], code=f'60000{j}.SH', rank=j+1, stage=2, category='普通',
                 x=[float(j)] * 100, close_fen=1000, entry_fen=1000, shares=9900,
                 active=False, prices_fen=[1002,1001,1000], capacity='VERIFIED',
                 stress={k:[1000,0,0] for k in ledger.STRESS},
                 thresholds=[1099,999,999], base_fen=-44550, combo_fen=-44550, fixed_fen=-44550)
            for i in range(n) for j in range(6)]


class Market:
    def calendar(self, *_):
        return [D, T, U]

    def session(self, day, code):
        return dict(date=day, code=code, pre_close=1000, up=1100, down=900, close=1000,
                    bars=[[1000,1100,1000,1000,2_000_000] for _ in range(240)])


class TestRetrain(unittest.TestCase):
    def test_stress_is_evaluation_only(self):
        rows=facts(1)
        rows[0].update(active=True,combo_fen=-44550+2*9900)
        report=retrain.stress_results(rows)
        self.assertEqual(report['all']['normal']['vs_base_fen'],19800)
        self.assertEqual(report['seat1']['both']['vs_base_fen'],0)
        self.assertEqual(report['seat2']['normal']['hits'],0)
        self.assertEqual(learn._features(rows[0]),learn._features(dict(rows[0],stress={})))
        rows[0]['stress']['both'][0]=1100
        self.archive(rows)
        with self.assertRaisesRegex(ValueError,'STRESS_BOUNDS'):
            retrain.run('full',self.folder)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.report = self.folder / 'training.json'
        self.evidence = self.folder / 'features' / (D + '.json')
        self.archive(facts(21))
        self.day()

    def archive(self, rows):
        blob = gzip.compress(core.encode(rows), mtime=0)
        (self.folder / 'history.json.gz').write_bytes(blob)
        store.write(self.folder / 'history.json', dict(side='full', schema=store.FEATURES,
                    rows=len(rows), sha256=core.digest(blob)))

    def day(self, model=None, count=0, tamper=False):
        src = core.roster(D, T, U, [dict(name=c, rank=i+1, code=c, stage=2)
                                   for i,c in enumerate(CODES)])
        rows = {c:dict(rank=i+1, code=c, shares=9900, close_fen=1000, entry_fen=1000,
                       capacity='VERIFIED', category='普通', state='BASE', active=False,
                       prices_fen=[1002,1001,1000], result=None, check='BASE')
                for i,c in enumerate(CODES)}
        day = dict(side='full', d=D, t=T, u=U, frozen_at=core.at(T,22).isoformat(),
                   rows=rows, model_sha256='1'*64, inputs_sha256='2'*64,
                   roster_sha256=core.digest(core.encode(src)))
        day['plan_sha256'] = core.lock_hash(day)
        entries = ledger.update(day, None, None, core.at(T,23))
        settled = ledger.update(day, entries, Market(), core.at(U,19))
        for code in CODES[:count]:
            entries[code] = settled[code]
        vectors = {}
        for i,code in enumerate(CODES):
            x = [float(i)] * 100
            shadow = learn.predict(model, store.example(day, code, 2, x)) if model else None
            if tamper and i == 0:
                shadow['action'] = -1
            vectors[code] = dict(x=x, stage=2, rank=i+1, shadow=shadow)
        evidence = dict(side='full', schema=store.FEATURES, d=D, t=T, u=U,
                        model_sha256=day['model_sha256'], inputs_sha256=day['inputs_sha256'],
                        roster=src, rows=vectors)
        store.write(self.evidence, evidence)
        store.write(self.folder / 'book.json', store.seal(dict(version=1, policy=store.POLICY,
                    start=D, side='full', days={D:day}, ledger={D:entries},
                    names={D:{c:c for c in CODES}}, features={D:core.digest(core.encode(evidence))})))

    def rebuild(self, check=False):
        return retrain.run('full', self.folder, check)

    def test_full_pool_seat13_is_a_report_slice_only(self):
        rows = facts(34)
        for row in rows:
            if row['rank'] == 6:
                row['rank'] = 13
        self.archive(rows)
        artifact, path = self.rebuild()
        current = store.read(path)
        legacy_model, legacy = learn.train('full', rows, legacy_report=True)
        self.assertEqual(store.read(artifact), legacy_model)
        self.assertEqual(current['folds'], legacy['folds'])
        self.assertEqual(current['replay']['seat13']['n'], 34)
        self.assertEqual(current['walk_forward']['seat13']['n'], 4)
        self.assertEqual(current['by_source']['replay']['walk_forward']['seat13'],
                         current['walk_forward']['seat13'])
        self.assertEqual(current['frozen_forward']['seat13']['n'], 0)
        self.assertEqual(current['stress']['replay']['seat13']['normal']['n'], 34)
        self.assertEqual(current['stress']['forward']['seat13']['both']['n'], 0)
        self.assertEqual(self.rebuild(check=True), [])
        self.assertEqual(store.training_summary(self.folder, 'full')['walk']['seat13'],
                         current['walk_forward']['seat13'])
        live = dict(rows[-1], d=D, t=T, u=U, known=U, source='forward')
        live['shadow'] = learn.predict(legacy_model, live)
        _, forward = learn.train('full', [live])
        self.assertEqual(forward['frozen_forward']['seat13'], forward['frozen_forward']['all'])
        self.assertEqual(forward['frozen_forward']['seat13']['n'], 1)
        self.assertEqual(forward['walk_forward']['seat13']['n'], 0)

        formal = [dict(r, side='formal') for r in rows]
        self.assertEqual(learn.train('formal', formal),
                         learn.train('formal', formal, legacy_report=True))
        self.assertNotIn('seat13', retrain.stress_results(formal))
        self.assertNotIn('seat13', learn.train('formal', formal)[1]['replay'])

        def seal(report):
            report.pop('receipt_sha256')
            report['receipt_sha256'] = learn._digest(report)
            store.write(path, report)

        # A rehashed, partially stripped receipt must not trigger a weaker check.
        del current['replay']['seat13']
        seal(current)
        with self.assertRaisesRegex(ValueError, 'TRAIN_REPLAY_MISMATCH'):
            self.rebuild(check=True)
        legacy['inputs'] = current['inputs']
        legacy['stress'] = {key:{k:v for k,v in group.items() if k != 'seat13'}
                            for key,group in current['stress'].items()}
        seal(legacy)
        original = path.read_bytes()
        self.assertEqual(self.rebuild(check=True), [])
        self.assertEqual(path.read_bytes(), original)
        legacy['walk_forward']['seat2']['n'] += 1
        seal(legacy)
        with self.assertRaisesRegex(ValueError, 'TRAIN_REPLAY_MISMATCH'):
            self.rebuild(check=True)

    def test_freeze_forward_and_recheck_same_second_addition(self):
        artifact, report = self.rebuild()
        self.assertEqual(report, self.report)
        self.assertEqual(store.read(report)['rows'], 126)
        self.assertEqual(self.rebuild(), [])
        original = artifact.read_bytes()
        model = store.read(artifact)
        self.day(model, count=1)
        self.assertEqual(self.rebuild(check=True), [])
        self.assertEqual(len(self.rebuild()), 2)
        previous = report.read_bytes()
        r = store.read(report)
        self.assertEqual(r['rows'], 127)
        self.assertEqual(r['frozen_forward']['seat1']['hits'], 1)
        self.assertEqual(r['frozen_forward']['model_counts'], {model['sha256']:1})
        self.day(model, count=2)
        self.assertEqual(self.rebuild(check=True), [])
        self.assertEqual(previous, report.read_bytes())
        self.assertEqual(len(self.rebuild()), 2)
        self.assertEqual(store.read(report)['rows'], 128)
        self.assertEqual(artifact.read_bytes(), original)
        self.assertEqual(self.rebuild(check=True), [])

    def test_missing_or_tampered_model_fails_and_never_overwrites(self):
        artifact, _ = self.rebuild()
        artifact.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'IMMUTABLE_MODEL'):
            self.rebuild()
        self.assertEqual(artifact.read_text(), '{}')
        artifact.unlink()
        with self.assertRaises(FileNotFoundError):
            self.rebuild(check=True)
        self.assertFalse(artifact.exists())

    def test_receipts_scope_and_archive(self):
        with self.assertRaises(ValueError):
            retrain.run('formal', self.folder)
        self.archive([dict(facts(1)[0], source='forward')])
        with self.assertRaisesRegex(ValueError, 'REPLAY_ORIGIN'):
            self.rebuild()
        self.archive([dict(facts(1)[0], combo_fen=0)])
        with self.assertRaisesRegex(ValueError, 'REPLAY_AMOUNT'):
            self.rebuild()
        (self.folder / 'history.json.gz').write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError, 'HISTORY_RECEIPT'):
            self.rebuild()
        self.assertFalse(self.report.exists())

    def test_bind_all_features_and_frozen_shadow_including_pending(self):
        artifact, _ = self.rebuild()
        self.day(store.read(artifact), tamper=True)
        with self.assertRaisesRegex(ValueError, 'SHADOW_DECISION'):
            self.rebuild(check=True)
        store.write(self.evidence, {})
        with self.assertRaisesRegex(ValueError, 'FEATURE_RECEIPT'):
            self.rebuild()

    def test_insufficient_and_reject_edited_report(self):
        self.archive([])
        self.assertEqual(self.rebuild(), [self.report])
        self.assertEqual(self.rebuild(check=True), [])
        report = store.read(self.report)
        self.assertIsNone(report['model_sha256'])
        report['rows'] += 1
        store.write(self.report, report)
        with self.assertRaisesRegex(ValueError, 'TRAIN_RECEIPT'):
            self.rebuild(check=True)

    def test_cross_platform_check_allows_roundoff_only(self):
        artifact, _ = self.rebuild()
        saved = store.read(artifact)
        for change in (1e-10, 1.0):
            weights = learn.validate(saved, 'full')[1]
            weights[0,0] += change
            m = dict(saved, weights=learn._payload(weights))
            m.pop('sha256')
            m['sha256'] = learn._digest(m)
            store.write(artifact.parent / (m['sha256'] + '.json'), m)
            report = dict(store.read(self.report), numpy='other', model_sha256=m['sha256'])
            report.pop('receipt_sha256')
            report['receipt_sha256'] = learn._digest(report)
            store.write(self.report, report)
            if change < 1:
                self.assertEqual(self.rebuild(check=True), [])
            else:
                with self.assertRaisesRegex(ValueError, 'MODEL_WEIGHTS_MISMATCH'):
                    self.rebuild(check=True)


if __name__ == '__main__':
    unittest.main()
