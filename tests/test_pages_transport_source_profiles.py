"""Pages transport manifest successor and exact prior publication profile preservation.

No GitHub transport, model fitting, prediction, freeze, or remote write occurs.
"""
from copy import deepcopy
import json
import pytest
from work.profit_1000_upgrade import candidate_natural_p0_continuation as continuation
from work.profit_1000_upgrade import candidate_natural_evidence_publication as observer

publication = observer.publication
gh = observer.gh


def tree(profile):
    return {path: {'type': 'blob', 'mode': '100644', 'sha': value} for path, value in profile.items()}


def test_pages_successor_preserves_all_previous_profiles():
    old = continuation.LIST_DETAIL_UI_P0_CODE_PROFILE
    new = continuation.PAGES_TRANSPORT_P0_CODE_PROFILE
    assert {p for p in old if old[p] != new[p]} == {continuation.MANIFEST_PATH}
    assert set(old) == set(new)
    assert old[continuation.MANIFEST_PATH] == '9e4576a75ece8a4f74022641a7cdf7660088fe8d'
    assert new[continuation.MANIFEST_PATH] == '60867ebc3aad5b3512ab3b9d53f7035ba2b9c366'
    assert continuation.PAGES_READINESS_P0_CODE_PROFILE[continuation.MANIFEST_PATH] == '50ebe85f96e6a8673327bc3e0c24208e3064ed04'
    assert continuation.RANK_LEDGER_P0_CODE_PROFILE[continuation.MANIFEST_PATH] == 'a27cc12720debc53e69129d92f51fdd8ce13b543'
    assert continuation.CALENDAR_P0_CODE_PROFILE[continuation.MANIFEST_PATH] == gh.git_blob((publication.ROOT / continuation.MANIFEST_PATH).read_bytes())
    assert len(continuation.RELIABILITY_PROFILES) == 16
    for profile in continuation.RELIABILITY_PROFILES:
        entries = tree(profile)
        day = '20261228' if profile is continuation.CALENDAR_P0_CODE_PROFILE else '20261222' if profile is continuation.SCHEDULE_P0_CODE_PROFILE else '20261214' if profile is continuation.PAGES_QUEUE_P0_CODE_PROFILE else '20261125' if profile is continuation.RANK_LEDGER_P0_CODE_PROFILE else '20261124' if profile in (new, old, continuation.PAGES_READINESS_P0_CODE_PROFILE) else '20261123'
        matched, transition = continuation.validate_code_profiles(gh, None, entries, entries, entries,
            {'signal_date': day})
        assert matched == profile and transition is None
    entries = tree(new)
    with pytest.raises(ValueError, match='PAGES_TRANSPORT_PROFILE_ACTIVATION_DATE_REQUIRED'):
        continuation.validate_code_profiles(gh, None, entries, entries, entries, {'signal_date': '20261123'})
    bad = deepcopy(entries)
    bad['models/decision_three_engines/promotion.joblib']['sha'] = '0' * 40
    with pytest.raises(ValueError, match='CODE_PROFILE'):
        continuation.validate_code_profiles(gh, None, entries, entries, bad, {'signal_date': '20261124'})


def prior_tree():
    return tree({b['path']: b['git_blob_sha1'] for b in publication.PRE_PAGES_CODE_BINDINGS})


def test_pre_pages_publication_complete_profile_and_date_are_required():
    local, _ = publication.code_guard()
    old = prior_tree()
    assert len(old) == len(local) == 24
    assert publication.match_publication_code(old, old, local, day='20261123') == publication.PRE_PAGES_CODE_BINDINGS
    bad = deepcopy(old)
    bad[publication.IMPORTER_PATH]['sha'] = gh.git_blob(local[publication.IMPORTER_PATH])
    with pytest.raises(ValueError, match='PRE_PAGES_PUBLICATION_BYTES_CHANGED'):
        publication.match_publication_code(old, bad, local, day='20261123')
    with pytest.raises(ValueError, match='PRE_PAGES_PUBLICATION_DATE_OR_SET_CHANGED'):
        publication.match_publication_code(old, old, local, day='20261124')
    with pytest.raises(ValueError, match='PRE_PAGES_PUBLICATION_DATE_OR_SET_CHANGED'):
        publication.match_publication_code(old, old, {p:b for p,b in local.items() if p != publication.COORDINATOR_PATH}, day='20261123')


@pytest.mark.parametrize('day', ['20261123'])
def test_original_d23_observer_materials_remain_verifiable(day):
    root = publication.ROOT / 'work/profit_1000_upgrade/candidate_natural_evidence' / day
    manifest = json.loads((root / 'manifest.json').read_bytes())
    context = json.loads((root / 'context.json').read_bytes())
    observation = json.loads((root / manifest['native_observation']['path']).read_bytes())
    assert (manifest['capture_code_sha256'], manifest['publication_verifier_sha256']) == observer.capture.PRE_PAGES_CAPTURE_CONTRACT
    manifest_raw = (root / 'manifest.json').read_bytes()
    bodies = {item['path']: (root / item['path']).read_bytes() for item in manifest['files']}
    assert observer.capture.verify_materials(manifest_raw, bodies,
        expected_manifest_sha256=observer.sha(manifest_raw)) == manifest
    run = {'id': context['observer_run_id'], 'head_sha': context['code_head_sha']}
    observer._context(context, run, manifest, observation)
    local, _ = observer.code_guard()
    entries = tree(observer.PRE_PAGES_OBSERVER_PROFILE[1])
    observer.match_observer_code(entries, entries, local, manifest)
    mixed = deepcopy(entries)
    mixed[observer.CAPTURE_PATH]['sha'] = gh.git_blob(local[observer.CAPTURE_PATH])
    with pytest.raises(ValueError, match='REVIEWED_OBSERVER_CODE_VERSION_CHANGED'):
        observer.match_observer_code(entries, mixed, local, manifest)
    with pytest.raises(ValueError, match='PRE_PAGES_OBSERVER_DATE_CHANGED'):
        observer._observer_profile({**manifest, 'signal_date': '20261124'})
    wrong_writer = {**context, 'writer_sha256': observer.PRE_RELIABILITY_OBSERVER_WRITER_SHA}
    with pytest.raises(ValueError, match='EXACT_OBSERVER_CONTEXT_BINDING_REQUIRED'):
        observer._context(wrong_writer, run, manifest, observation)


def test_prior_pages_continuation_pair_remains_readable():
    proof = {'schema_version': continuation.SCHEMA, 'signal_date': '20261123',
        'original_generation_run': {'id': 1, 'conclusion': 'failure'},
        'successful_reuse_run': {'id': 2, 'conclusion': 'success'},
        'source_generation_and_republication_are_distinct': True}
    imported = {'schema_version': continuation.IMPORT_SCHEMA, 'continuation': proof,
        'signal_date': '20261123', 'run': proof['original_generation_run'],
        **deepcopy(continuation.PRE_PAGES_IMPORT_PROFILE),
        'continuation_dependency_sha256': deepcopy(continuation.PRE_PAGES_CONTINUATION_PINS)}
    assert continuation.validate_import_receipt(gh, imported) == proof
    mixed = {**imported, 'continuation_dependency_sha256': gh.CONTINUATION_PINS}
    with pytest.raises(ValueError, match='CONTINUATION_IMPORT_PROOF_OR_CURRENT_CODE_MISMATCH'):
        continuation.validate_import_receipt(gh, mixed)
    later = {**imported, 'signal_date': '20261124', 'continuation': {**proof, 'signal_date': '20261124'}}
    with pytest.raises(ValueError, match='PRE_PAGES_CONTINUATION_IMPORT_DATE_CHANGED'):
        continuation.validate_import_receipt(gh, later)


def test_readiness_predecessor_matches_only_exact_date_and_full_publication_bytes():
    previous = publication.PRE_READINESS_CODE_BINDINGS
    old = tree({item['path']: item['git_blob_sha1'] for item in previous})
    local, _ = publication.code_guard()
    assert publication.match_publication_code(old,old,local,day='20261124') == previous
    for day in ('20261123','20261125'):
        with pytest.raises(ValueError,match='PRE_READINESS_PUBLICATION_DATE_OR_SET_CHANGED'):
            publication.match_publication_code(old,old,local,day=day)
    mixed = deepcopy(old)
    mixed[publication.IMPORTER_PATH]['sha'] = gh.git_blob(local[publication.IMPORTER_PATH])
    with pytest.raises(ValueError,match='PRE_READINESS_PUBLICATION_BYTES_CHANGED'):
        publication.match_publication_code(old,mixed,local,day='20261124')
    codes = observer.capture.PRE_READINESS_CAPTURE_CONTRACT
    stamp={'capture_code_sha256':codes[0],'publication_verifier_sha256':codes[1]}
    assert observer._observer_profile({**stamp,'signal_date':'20261124'}) == observer.PRE_READINESS_OBSERVER_PROFILE
    with pytest.raises(ValueError, match='PRE_READINESS_OBSERVER_DATE_CHANGED'):
        observer._observer_profile({**stamp,'signal_date':'20261125'})


def test_rank_ledger_preserves_d24_and_requires_new_d_for_new_profile():
    profile = continuation.RANK_LEDGER_P0_CODE_PROFILE
    entries = tree(profile)
    for before in ('20261123', '20261124'):
        with pytest.raises(ValueError, match='RANK_LEDGER_PROFILE_ACTIVATION_DATE_REQUIRED'):
            continuation.validate_code_profiles(gh, None, entries, entries, entries, {'signal_date': before})
    assert continuation.validate_code_profiles(gh, None, entries, entries, entries, {'signal_date': '20261125'}) == (profile, None)

    previous = publication.PRE_RANK_LEDGER_CODE_BINDINGS
    prior = tree({item['path']: item['git_blob_sha1'] for item in previous})
    files, _ = publication.code_guard()
    assert publication.match_publication_code(prior, prior, files, day='20261124') == previous
    for day in ('20261123', '20261125'):
        with pytest.raises(ValueError, match='PRE_RANK_LEDGER_PUBLICATION_DATE_OR_SET_CHANGED'):
            publication.match_publication_code(prior, prior, files, day=day)
    changed = deepcopy(prior)
    changed[publication.IMPORTER_PATH]['sha'] = gh.git_blob(files[publication.IMPORTER_PATH])
    with pytest.raises(ValueError, match='PRE_RANK_LEDGER_PUBLICATION_BYTES_CHANGED'):
        publication.match_publication_code(prior, changed, files, day='20261124')
    capture_sha, verifier_sha = observer.capture.PRE_RANK_LEDGER_CAPTURE_CONTRACT
    manifest = {'capture_code_sha256': capture_sha, 'publication_verifier_sha256': verifier_sha, 'signal_date': '20261124'}
    assert observer._observer_profile(manifest) == observer.PRE_RANK_LEDGER_OBSERVER_PROFILE
    with pytest.raises(ValueError, match='PRE_RANK_LEDGER_OBSERVER_DATE_CHANGED'):
        observer._observer_profile({**manifest, 'signal_date':'20261125'})


def test_pages_queue_activation_does_not_reopen_rank_ledger_days():
    old, new = continuation.RANK_LEDGER_P0_CODE_PROFILE, continuation.PAGES_QUEUE_P0_CODE_PROFILE
    assert continuation.RELIABILITY_PROFILES[-4:-2] == (old, new)
    assert set(old) == set(new)
    assert {p for p in old if old[p] != new[p]} == {continuation.MANIFEST_PATH}
    for profile, valid, invalid, error in (
        (old, ('20261125', '20261211'), ('20261124', '20261212', '20261214'),
         'RANK_LEDGER_PROFILE_ACTIVATION_DATE_REQUIRED'),
        (new, ('20261214', '20261215', '20261221'), ('20261211', '20261213', '20261222'),
         'PAGES_QUEUE_PROFILE_ACTIVATION_DATE_REQUIRED'),
    ):
        entries = tree(profile)
        for day in valid:
            assert continuation.validate_code_profiles(
                gh, None, entries, entries, entries, {'signal_date': day}) == (profile, None)
        for day in invalid:
            with pytest.raises(ValueError, match=error):
                continuation.validate_code_profiles(gh, None, entries, entries, entries, {'signal_date': day})


def test_pre_queue_import_requires_the_dec11_version_and_date_together():
    proof = {'schema_version': continuation.SCHEMA, 'signal_date': '20261211',
        'original_generation_run': {'id': 1, 'conclusion': 'failure'},
        'successful_reuse_run': {'id': 2, 'conclusion': 'success'},
        'source_generation_and_republication_are_distinct': True}
    imported = {'schema_version': continuation.IMPORT_SCHEMA, 'continuation': proof,
        'signal_date': '20261211', 'run': proof['original_generation_run'],
        **deepcopy(continuation.PRE_PAGES_QUEUE_IMPORT_PROFILE),
        'continuation_dependency_sha256': deepcopy(continuation.PRE_PAGES_QUEUE_CONTINUATION_PINS)}
    assert continuation.validate_import_receipt(gh, imported) == proof
    with pytest.raises(ValueError, match='CONTINUATION_IMPORT_PROOF_OR_CURRENT_CODE_MISMATCH'):
        continuation.validate_import_receipt(gh, {**imported, 'continuation_dependency_sha256': gh.CONTINUATION_PINS})
    for day in ('20261210', '20261214'):
        with pytest.raises(ValueError, match='PRE_PAGES_QUEUE_CONTINUATION_IMPORT_DATE_CHANGED'):
            continuation.validate_import_receipt(gh, {**imported, 'signal_date': day,
                                                       'continuation': {**proof, 'signal_date': day}})


def test_pre_queue_publication_and_observer_do_not_admit_mixed_versions():
    bindings = publication.PRE_PAGES_QUEUE_CODE_BINDINGS
    prior = tree({b['path']: b['git_blob_sha1'] for b in bindings})
    files, _ = publication.code_guard()
    assert len(prior) == len(files) == 24
    assert publication.match_publication_code(prior, prior, files, day='20261211') == bindings
    capture_sha, verifier_sha = observer.capture.PRE_PAGES_QUEUE_CAPTURE_CONTRACT
    manifest = {'capture_code_sha256': capture_sha, 'publication_verifier_sha256': verifier_sha,
                'signal_date': '20261211'}
    assert observer._observer_profile(manifest) == observer.PRE_PAGES_QUEUE_OBSERVER_PROFILE
    for day in ('20261210', '20261214'):
        with pytest.raises(ValueError, match='PRE_PAGES_QUEUE_PUBLICATION_DATE_OR_SET_CHANGED'):
            publication.match_publication_code(prior, prior, files, day=day)
        with pytest.raises(ValueError, match='PRE_PAGES_QUEUE_OBSERVER_DATE_CHANGED'):
            observer._observer_profile({**manifest, 'signal_date': day})
    changed = deepcopy(prior)
    changed[publication.IMPORTER_PATH]['sha'] = gh.git_blob(files[publication.IMPORTER_PATH])
    with pytest.raises(ValueError, match='PRE_PAGES_QUEUE_PUBLICATION_BYTES_CHANGED'):
        publication.match_publication_code(prior, changed, files, day='20261211')
    local, _ = observer.code_guard()
    entries = tree(observer.PRE_PAGES_QUEUE_OBSERVER_PROFILE[1])
    observer.match_observer_code(entries, entries, local, manifest)
    mixed = deepcopy(entries)
    mixed[observer.CAPTURE_PATH]['sha'] = gh.git_blob(local[observer.CAPTURE_PATH])
    with pytest.raises(ValueError, match='REVIEWED_OBSERVER_CODE_VERSION_CHANGED'):
        observer.match_observer_code(entries, mixed, local, manifest)


def test_direct_schedule_version_requires_matching_day_and_workflow():
    new = continuation.SCHEDULE_P0_CODE_PROFILE
    entries = tree(new)
    with pytest.raises(ValueError, match='SCHEDULE_PROFILE_ACTIVATION_DATE_REQUIRED'):
        continuation.validate_code_profiles(gh, None, entries, entries, entries, {'signal_date': '20261221'})
    path = '.github/workflows/run_primary_d_daily.yml'
    old = deepcopy(entries)
    old[path]['sha'] = continuation.PAGES_QUEUE_P0_CODE_PROFILE[path]
    with pytest.raises(ValueError, match='CODE_PROFILE_REQUIRED'):
        continuation.validate_code_profiles(gh, None, entries, entries, old, {'signal_date': '20261222'})


def test_pre_schedule_import_requires_correct_version_and_date():
    proof = {'schema_version': continuation.SCHEMA, 'signal_date': '20261221',
        'original_generation_run': {'id': 1, 'conclusion': 'failure'},
        'successful_reuse_run': {'id': 2, 'conclusion': 'success'},
        'source_generation_and_republication_are_distinct': True}
    imported = {'schema_version': continuation.IMPORT_SCHEMA, 'continuation': proof,
        'signal_date': '20261221', 'run': proof['original_generation_run'],
        **deepcopy(continuation.PRE_SCHEDULE_IMPORT_PROFILE),
        'continuation_dependency_sha256': deepcopy(continuation.PRE_SCHEDULE_CONTINUATION_PINS)}
    assert continuation.validate_import_receipt(gh, imported) == proof
    with pytest.raises(ValueError, match='CONTINUATION_IMPORT_PROOF_OR_CURRENT_CODE_MISMATCH'):
        continuation.validate_import_receipt(gh, {**imported, 'continuation_dependency_sha256': gh.CONTINUATION_PINS})
    for day in ('20261211', '20261222'):
        with pytest.raises(ValueError, match='PRE_SCHEDULE_CONTINUATION_IMPORT_DATE_CHANGED'):
            continuation.validate_import_receipt(gh, {**imported, 'signal_date': day,
                                                       'continuation': {**proof, 'signal_date': day}})


def test_pre_schedule_publication_and_observer_do_not_admit_mixed_versions():
    bindings = publication.PRE_SCHEDULE_CODE_BINDINGS
    prior = tree({b['path']: b['git_blob_sha1'] for b in bindings})
    files, _ = publication.code_guard()
    assert len(prior) == len(files) == 24
    assert publication.match_publication_code(prior, prior, files, day='20261221') == bindings
    capture_sha, verifier_sha = observer.capture.PRE_SCHEDULE_CAPTURE_CONTRACT
    manifest = {'capture_code_sha256': capture_sha, 'publication_verifier_sha256': verifier_sha,
                'signal_date': '20261221'}
    assert observer._observer_profile(manifest) == observer.PRE_SCHEDULE_OBSERVER_PROFILE
    for day in ('20261211', '20261222'):
        with pytest.raises(ValueError, match='PRE_SCHEDULE_PUBLICATION_DATE_OR_SET_CHANGED'):
            publication.match_publication_code(prior, prior, files, day=day)
        with pytest.raises(ValueError, match='PRE_SCHEDULE_OBSERVER_DATE_CHANGED'):
            observer._observer_profile({**manifest, 'signal_date': day})
    changed = deepcopy(prior)
    changed[publication.IMPORTER_PATH]['sha'] = gh.git_blob(files[publication.IMPORTER_PATH])
    with pytest.raises(ValueError, match='PRE_SCHEDULE_PUBLICATION_BYTES_CHANGED'):
        publication.match_publication_code(prior, changed, files, day='20261221')
    local, _ = observer.code_guard()
    entries = tree(observer.PRE_SCHEDULE_OBSERVER_PROFILE[1])
    observer.match_observer_code(entries, entries, local, manifest)
    mixed = deepcopy(entries)
    mixed[observer.CAPTURE_PATH]['sha'] = gh.git_blob(local[observer.CAPTURE_PATH])
    with pytest.raises(ValueError, match='REVIEWED_OBSERVER_CODE_VERSION_CHANGED'):
        observer.match_observer_code(entries, mixed, local, manifest)
