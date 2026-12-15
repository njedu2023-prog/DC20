from pathlib import Path
import importlib.util
import pytest

spec = importlib.util.spec_from_file_location('publisher_rebuild', Path(__file__).parents[1] / 'scripts/publish_candidate_profit.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_confirmed_stale_base_rebuilds_from_scratch_then_returns():
    calls = []
    def attempt(n):
        calls.append(n)
        if n == 1: raise ValueError('MAIN_MOVED_REBUILD_WITH_NEW_INPUTS')
        return {'status': 'PUBLISHED', 'commit_sha': 'b'*40}
    assert m.rebuild_before_write(attempt)['commit_sha'] == 'b'*40
    assert calls == [1, 2]


def test_stale_base_has_three_attempt_limit():
    calls = []
    def attempt(n):
        calls.append(n)
        raise ValueError('MAIN_MOVED_REBUILD_WITH_NEW_INPUTS')
    with pytest.raises(ValueError, match='MAIN_MOVED_REBUILD_WITH_NEW_INPUTS'):
        m.rebuild_before_write(attempt)
    assert calls == [1, 2, 3]


@pytest.mark.parametrize('reason', ['MAIN_MOVED_NO_RETRY', 'PUBLISHED_HEAD_CHANGED_RECHECK_BEFORE_DEPLOY',
    'UNCERTAIN_CAS_READ_ONLY_RECONCILIATION_REQUIRED', 'PUBLICATION_CODE_CHANGED', 'ACTION_EVENT_CHANGED',
    'REBUILD_FROZEN_DAYS_CHANGED', 'NEW_FORMAL_DAY_PUBLICATION_DEADLINE_PASSED',
    'PUBLISHED_CAS_ACKNOWLEDGED_BUT_POST_GUARD_FAILED_READ_ONLY_RECONCILIATION_REQUIRED'])
def test_other_failures_never_retry(reason):
    calls = []
    def attempt(n):
        calls.append(n)
        raise ValueError(reason)
    with pytest.raises(ValueError, match=reason): m.rebuild_before_write(attempt)
    assert calls == [1]


def test_network_error_never_retries():
    calls = []
    def attempt(n):
        calls.append(n)
        raise OSError('network unavailable')
    with pytest.raises(OSError): m.rebuild_before_write(attempt)
    assert calls == [1]


DAY = m.PUBLIC_ROOT + 'day_20261215.json'
BASE = {'source_main_sha': 'a'*40, 'projection_generated_at_utc': '2026-12-15T11:00:00Z',
        'snapshot_file_sha256':'c'*64, 'model_canonical_sha256':'d'*64, 'p0_file_sha256':'e'*64,
        'rows':[{'ts_code':'600000.SH','candidate_rank':1}], 'formal_publication_deadline_utc':'2026-12-16T01:20:00Z'}


def test_rebuild_allows_only_new_publication_provenance():
    original=[]
    m.preserve_frozen_days({DAY:m.encoded(BASE)}, original)
    refreshed = {**BASE, 'source_main_sha':'b'*40, 'projection_generated_at_utc':'2026-12-15T11:05:00Z'}
    m.preserve_frozen_days({DAY:m.encoded(refreshed)}, original)


@pytest.mark.parametrize('field', ['snapshot_file_sha256','model_canonical_sha256','p0_file_sha256','rows','formal_publication_deadline_utc'])
def test_rebuild_rejects_changed_original_freeze(field):
    original=[]
    m.preserve_frozen_days({DAY:m.encoded(BASE)}, original)
    with pytest.raises(ValueError, match='REBUILD_FROZEN_DAYS_CHANGED'):
        m.preserve_frozen_days({DAY:m.encoded({**BASE,field:'changed'})}, original)


def test_rebuild_rejects_disappearing_day_after_deadline():
    original=[]
    m.preserve_frozen_days({DAY:m.encoded(BASE)}, original)
    with pytest.raises(ValueError, match='REBUILD_FROZEN_DAYS_CHANGED'):
        m.preserve_frozen_days({}, original)


def test_empty_initial_day_set_still_cannot_gain_a_new_freeze():
    original=[]
    m.preserve_frozen_days({}, original)
    with pytest.raises(ValueError, match='REBUILD_FROZEN_DAYS_CHANGED'):
        m.preserve_frozen_days({DAY:m.encoded(BASE)}, original)


def test_main_keeps_successful_artifact_paths_and_original_context(tmp_path, monkeypatch):
    event = tmp_path / "event.json"
    event.write_text('{"original": true}')
    output = tmp_path / "artifact"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    monkeypatch.setattr(m.sys, "argv", ["publisher", "--output-root", str(output), "--publish"])
    calls = []
    def fake_attempt(args, **kwargs):
        calls.append(kwargs)
        assert kwargs["expected_code_head"] == "a" * 40
        assert kwargs["event_raw"] == event.read_bytes()
        root = Path(args.output_root)
        root.mkdir()
        (root / "outputs").mkdir()
        (root / "outputs" / "result.json").write_text("original frozen bytes")
        if len(calls) == 1:
            raise ValueError("MAIN_MOVED_REBUILD_WITH_NEW_INPUTS")
        (root / "publication.json").write_text('{"status":"PUBLISHED"}')
        return 0
    monkeypatch.setattr(m, "publication_attempt", fake_attempt)
    assert m.main() == 0
    assert (output / "publication.json").read_text() == '{"status":"PUBLISHED"}'
    assert (output / "outputs" / "result.json").read_text() == "original frozen bytes"
    assert (output / "attempt-1" / "outputs" / "result.json").is_file()
    assert calls[0]["original_days"] is calls[1]["original_days"]


def test_rebuild_regressions_are_in_workflow_validation():
    text = (Path(__file__).parents[1] / m.WORKFLOW_PATH).read_text()
    assert "tests/test_candidate_profit_rebuild.py" in text
