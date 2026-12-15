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


def test_rebuild_delta_restores_exact_prior_publisher_and_original_rc25():
    from tests import top1_paper_source_delta as audit
    path = 'scripts/publish_candidate_profit.py'
    raw = (Path(__file__).parents[1] / path).read_bytes()
    restored = audit.before_publisher_rebuild(path, raw)
    assert m.digest(restored) == '1bc0732d7e721424e062ef6960d1a5bea2d2b64afe738eb5e9120be62bb81c1e'
    assert m.digest(audit.before_rc25(path, raw)) == '99c6c2a2dc47f5add0a4e677c1f152636841434dfe2720ed0af67fbfdbd2ebe8'
    with pytest.raises(AssertionError):
        audit.before_publisher_rebuild(path, raw + b' ')


def test_rebuild_delta_manifest_is_exact_and_tamper_evident():
    from tests import top1_paper_source_delta as audit
    raw = audit._read(audit.PUBLISHER_REBUILD)
    with pytest.raises(AssertionError):
        audit._parse(raw + b' ', audit.PUBLISHER_REBUILD)


def test_real_rc25_build_retries_keep_first_day_bytes_and_index(monkeypatch):
    from datetime import datetime, timezone, timedelta
    from types import SimpleNamespace as NS
    from scripts.rc25 import policy, rc25_features, rc25_model
    from tests.test_rc25_release import base, predictions, read
    from top10decision.decision import candidate_profit_publication as projection
    from top10decision.decision import candidate_formal_shadow_summary as ledger
    from work.profit_1000_upgrade import candidate_natural_settlement_workflow as natural
    class Clock(datetime):
        minute = 0
        @classmethod
        def now(cls, tz=None): return cls(2026,12,14,12,cls.minute,tzinfo=tz)
    monkeypatch.setattr(policy,'datetime',Clock)
    monkeypatch.setattr(m,'datetime',Clock)
    checked_inputs=[]
    def inputs(snapshot, reader):
        checked_inputs.append(snapshot)
        return [], {'D':'a'*64}
    monkeypatch.setattr(rc25_features,'build_inputs',inputs)
    monkeypatch.setattr(rc25_model,'score_day',lambda _:predictions())
    activation={'enabled':True,'effective_from_signal_date':'20261214'}
    class Checkout:
        def __init__(self,*a): pass
        def read(self,path,**kw):
            if path==m.CONFIG_PATH:return m.encoded(activation)
            if path=='calendar':return b'calendar'
            if path.startswith('outputs/decision/three_rank'):return b'p0'
            return read(path)
        def guard(self):pass
    stats=NS(labels=NS(settlement=NS(CALENDAR_PATH='calendar',CALENDAR_SHA256='a'*64),
        _at=lambda day,time:day+' '+time,
        _timestamp=lambda value:datetime.strptime(value,'%Y%m%d %H:%M:%S').replace(tzinfo=projection.SHANGHAI)),
        _calendar=lambda *a:['20261214','20261215'])
    monkeypatch.setattr(natural,'dependencies',lambda:{'evidence_publication':NS(gh=None),'statistics':stats})
    monkeypatch.setattr(natural,'CheckoutReads',Checkout)
    monkeypatch.setattr(natural,'discover',lambda *a,**kw:([{'signal_date':'20261214'}],None))
    day,snapshot=base()
    row={'signal_date':'20261214','context':{},'snapshot_raw':snapshot,'frozen':{'exec_date':'20261215'}}
    monkeypatch.setattr(natural,'metadata',lambda *a,**kw:row)
    monkeypatch.setattr(natural,'publication_proof',lambda *a:NS(assert_unchanged=lambda:None))
    monkeypatch.setattr(natural,'load_journal',lambda *a:({},{}))
    monkeypatch.setattr(natural,'stat_input',lambda *a:{})
    monkeypatch.setattr(projection,'validate_activation',lambda a:a)
    def projected(**kw):
        return {**base()[0],'source_main_sha':kw['source_main_sha'],
                'projection_generated_at_utc':(Clock.now(timezone.utc)-timedelta(seconds=1)).isoformat()}
    monkeypatch.setattr(projection,'project_verified_day',projected)
    monkeypatch.setattr(ledger,'build_summary',lambda **kw:{'day_sha256':m.digest(m.encoded(kw['projections'][0]))})
    monkeypatch.setattr(projection,'build_public_index',lambda days,**kw:{'day_sha256':m.digest(m.encoded(days[0]))})
    original=[]
    first,_,guard1=m.build_package(repo_root=m.ROOT,tree={},source_head='a'*40,read_factory=None,
                                    now=Clock.now(timezone.utc),original_days=original)
    guard1()
    Clock.minute=1
    second,_,guard2=m.build_package(repo_root=m.ROOT,tree={},source_head='b'*40,read_factory=None,
                                     now=Clock.now(timezone.utc),original_days=original)
    guard2()
    path=m.PUBLIC_ROOT+'day_20261214.json'
    assert first[path]==second[path]
    assert len(checked_inputs)==2
    frozen=m.json.loads(second[path])
    policy.validate(frozen,policy.release(read)[1])
    assert frozen['rc25']['frozen_at_utc']=='2026-12-14T12:00:00+00:00'
    assert frozen['projection_generated_at_utc']=='2026-12-14T11:59:59+00:00'
    for name in ['index','summary']:
        assert m.json.loads(second[m.PUBLIC_ROOT+name+'.json'])['day_sha256']==m.digest(first[path])
    monkeypatch.setattr(rc25_features,'build_inputs',lambda *a:([],{'D':'b'*64}))
    with pytest.raises(ValueError,match='REBUILD_FROZEN_DAYS_CHANGED'):
        m.build_package(repo_root=m.ROOT,tree={},source_head='c'*40,read_factory=None,
                        now=Clock.now(timezone.utc),original_days=original)
