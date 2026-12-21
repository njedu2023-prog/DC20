"""Offline settlement/publication ordering tests. No writes outside a fixture."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from scripts import check_candidate_profit_freshness as check


class FreshnessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.day = '20261217'
        self.previous = '20261218'
        self.latest = '20261221'
        self.proof = dict(evidence_commit='a' * 40, observer_run_id=123,
                          snapshot_file_sha256='b' * 64, evidence_manifest_sha256='c' * 64)
        self.binding = dict(self.proof, signal_date=self.day, ledger_as_of_date=self.previous,
                            ledger_file_sha256='d' * 64)
        self.rows = [dict(signal_date=self.day, status='PENDING_T1', slot=n,
                          snapshot_file_sha256='b' * 64, ledger_as_of_date=self.previous)
                     for n in (1, 2)]
        self.journal(self.previous, 'd' * 64)

    def journal(self, asof, digest, **override):
        path = self.root / check.JOURNAL / self.day / asof / 'manifest.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = dict(schema_version='dc20_candidate_natural_day_journal_v1', test_only=False,
                   publication_binding=self.proof, signal_date=self.day, as_of_date=asof,
                   snapshot_file_sha256='b' * 64, endpoints={'final_outcomes': {'sha256': digest}})
        doc.update(override)
        path.write_text(json.dumps(doc))
        return path

    def summary(self):
        path = self.root / check.SUMMARY
        path.parent.mkdir(parents=True, exist_ok=True)
        data = dict(schema_version='dc20_candidate_formal_shadow_summary_v1', test_only=False,
                    as_of_date=self.latest, published_signal_dates=[self.day],
                    input_bindings=[self.binding], verified_native_inputs_sha256=check.canonical([self.binding]),
                    groups={name: {'daily_sequence': [row]} for name, row in zip(check.GROUPS, self.rows)})
        data['summary_sha256'] = check.canonical(data)
        path.write_text(json.dumps(data))
        return path

    def status(self):
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = check.main(self.root)
        return code, json.loads(stream.getvalue())

    def test_late_journal_detected_once_and_immutable_inputs_preserved(self):
        path = self.summary()
        original = path.read_bytes()
        self.assertEqual(self.status()[0], 0)
        self.journal(self.latest, 'e' * 64)
        code, result = self.status()
        self.assertEqual(code, 3)
        self.assertEqual(result['stale'], [dict(signal_date=self.day, slots=[1, 2],
                                                summary_ledger_date=self.previous, journal_date=self.latest)])
        self.assertEqual(path.read_bytes(), original)
        self.binding.update(ledger_as_of_date=self.latest, ledger_file_sha256='e' * 64)
        for row in self.rows:
            row['ledger_as_of_date'] = self.latest
        self.summary()
        self.assertEqual(self.status()[0], 0)

    def test_first_journal_and_single_pending_seat(self):
        self.journal(self.previous, 'd' * 64).unlink()
        self.binding.update(ledger_as_of_date=None, ledger_file_sha256=None)
        for row in self.rows:
            row['ledger_as_of_date'] = None
        self.rows[0]['status'] = 'MISSING_CANDIDATE'
        self.summary()
        self.assertEqual(self.status()[0], 0)
        self.journal(self.latest, 'e' * 64)
        self.assertEqual(self.status()[1]['stale'][0]['slots'], [2])

    def test_no_refresh_loop_for_terminal_cache(self):
        self.journal(self.latest, 'e' * 64)
        self.rows[0]['status'] = 'SETTLED_1000_LIMIT_HOLD_MINUTE_PROXY'
        self.rows[1]['status'] = 'NO_FILL_CAPACITY'
        self.summary()
        self.assertEqual(self.status()[0], 0)

    def test_bad_source_cannot_request_publisher(self):
        self.summary()
        for patch in [{'signal_date': self.previous}, {'test_only': True},
                      {'publication_binding': dict(self.proof, observer_run_id=99)}]:
            self.journal(self.latest, 'e' * 64, **patch)
            self.assertEqual(self.status()[0], 1)
        self.journal(self.latest, 'e' * 64)
        self.journal(self.previous, 'f' * 64)
        self.assertEqual(self.status()[0], 1)
        self.summary().write_text('{}')
        self.assertEqual(self.status()[0], 1)

    def test_reconciliation_dispatch_never_triggers_its_own_dispatch(self):
        workflow = Path('.github/workflows/profit_research.yml').read_text()
        self.assertLess(workflow.index('profit_research_delivery.py wait'),
                        workflow.index('python3 scripts/check_candidate_profit_freshness.py'))
        job = workflow.split('\n  sync_summary:', 1)[1].split('\n  deploy:', 1)[0]
        self.assertIn('needs: [accumulate, verify_public]', job)
        self.assertIn("needs.accumulate.outputs.journal_ahead == 'true'", job)
        self.assertIn("github.event_name == 'workflow_run' || github.event_name == 'schedule'", job)
        self.assertNotIn('workflow_dispatch', job)
        self.assertNotIn('contents: write', job)
        self.assertNotIn('checkout', job)
        self.assertEqual(job.count('actions/workflows/publish_candidate_profit.yml/dispatches'), 1)
        self.assertIn('{"ref":"main","inputs":{"dry_run":false}}', job)
