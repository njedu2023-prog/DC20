"""Portable synthetic dual-run API fixture; never live forward evidence."""
from copy import deepcopy
from datetime import datetime, timezone
import base64
import hashlib
import io
import json
import zipfile
import zlib
import pytest
from tests.test_suspension_pin_source_review import source_before_suspension_pin
from tests.test_reliability_isolation_source_review import source_before_reliability_isolation
from work.profit_1000_upgrade import candidate_natural_p0_github as gh
from work.profit_1000_upgrade import candidate_natural_p0_continuation as m
from work.profit_1000_upgrade.test_candidate_natural_p0_github import fixture as source_fixture, git_tree, pages_zip

R0, R1 = '43212345678', '43212345679'
BASE, CAS, HEAD = 'c'*40, 'b'*40, 'd'*40
PRED, MARKET = 'e'*40, 'a'*40
NOW = datetime(2026,9,14,12,tzinfo=timezone.utc)


def literal(raw):
    compressed=zlib.compress(raw); lines=[f'literal {len(raw)}'.encode()]
    for pos in range(0,len(compressed),52):
        part=compressed[pos:pos+52]; n=len(part)
        lines.append(bytes([n+64 if n<=26 else n+70])+base64.b85encode(part+b'\0'*((-n)%4)))
    return b'\n'.join(lines)+b'\n\n'


class Client:
    def __init__(self,responses,archives): self.responses,self.archives,self.requests=responses,archives,[]
    def get_json(self,path): self.requests.append(path); return __import__("work.profit_1000_upgrade.test_candidate_natural_p0_github", fromlist=["tree_response"]).tree_response(self.responses,path)
    def get_artifact_zip(self,aid): self.requests.append(('archive',aid)); return self.archives[aid]


def fixture(tmp_path,monkeypatch,*,suspension=False,current_profile=False):
    c=source_fixture(tmp_path,monkeypatch,suspension=suspension)
    day=c['day']; dated=f'{day[:4]}-{day[4:6]}-{day[6:]}'
    receipt=c['receipt']; meta=c['meta']; sources=dict(c['sources'])
    meta.update(source_repo={'owner':'njedu2023-prog','repo':'a-share-top3-data','resolved_commit':MARKET},
        strict_dated_source=True,requested_trade_date=day,resolved_trade_date=day,
        upstream_meta={'requested_trade_date':day,'resolved_trade_date':day,'generated_at_bj':dated+' 18:00:00'})
    sources[receipt['inputs']['market']['meta_path']]=gh.json_bytes(meta)
    receipt['inputs']['market'].update(source_repository='njedu2023-prog/a-share-top3-data',
        meta_sha256=gh.sha256(gh.json_bytes(meta)))
    pred_path=f'data/pred/archive/pred_source_{day}.csv'
    pred=f'trade_date,verify_date,generated_at_utc\n{day},{c["contract"]["exec_date"]},{dated}T10:00:00Z\n'.encode()
    pred_meta={'resolved_commit':PRED,'source_repository':'njedu2023-prog/a-top10','resolved_trade_date':day,
        'source_ref':f'https://raw.githubusercontent.com/njedu2023-prog/a-top10/{PRED}/outputs/decisio/pred_decisio_{day}.csv',
        'sha256':gh.sha256(pred),'body_sha256':gh.sha256(pred)}
    receipt['inputs']['promotion_model']=dict(m.ORIGINAL_PROMOTION_MODEL)
    receipt['inputs']['committed_static_inputs']={'git_head':BASE,'runtime_code':deepcopy(m.CONTROLLED_RUNTIME_CODE_BINDINGS if current_profile else m.ORIGINAL_RUNTIME_CODE_BINDINGS)}
    receipt['inputs']['candidate']={'path':pred_path,'meta_path':'data/pred/_pred_source_meta.json',
        'source_repository':'njedu2023-prog/a-top10','resolved_commit':PRED,'row_count':1,
        'sha256':gh.sha256(pred),'meta_sha256':gh.sha256(gh.json_bytes(pred_meta))}
    sources[gh.adapter._p0_paths(day)['receipt']]=gh.json_bytes(receipt)
    # The dual-run fixture describes the reviewed historical code profile.
    # Keep its original freeze document even when the live freeze gains metadata.
    freeze_path = 'models/decision_model_freeze.json'
    historical_freeze = (gh.CODE_ROOT / 'tests/fixtures/candidate_continuation/decision_model_freeze.json').read_bytes()
    assert gh.git_blob(historical_freeze) == m.ORIGINAL_P0_CODE_PROFILE[freeze_path]
    profile_files = {p:source_before_reliability_isolation(p, (gh.CODE_ROOT/p).read_bytes()) for p in m.ORIGINAL_P0_CODE_PROFILE}
    profile_files[freeze_path] = historical_freeze
    # This is the unchanged, hash-checked historical producer, not today's code.
    producer_path = 'scripts/publish_primary_three_rank.py'
    historical_producer = (gh.CODE_ROOT / 'tests/fixtures/candidate_continuation/publish_primary_three_rank.py.txt').read_bytes()
    assert gh.git_blob(historical_producer) == m.ORIGINAL_P0_CODE_PROFILE[producer_path]
    profile_files[producer_path] = historical_producer
    if current_profile:
        profile = (m.DELIVERY_HARDENED_P0_CODE_PROFILE if current_profile == 'delivery_hardened'
            else m.NEXT_DAY_STATISTICS_P0_CODE_PROFILE)
        profile_files = {p:source_before_suspension_pin(p, (gh.CODE_ROOT/p).read_bytes()) for p in profile}
        if current_profile == 'delivery_hardened':
            from tests.test_next_day_statistics_source_review import source_before_next_day
            profile_files[freeze_path] = source_before_next_day(freeze_path)
        assert all(gh.git_blob(profile_files[p]) == expected for p, expected in profile.items())
    all_new={**sources,pred_path:pred,'data/pred/_pred_source_meta.json':gh.json_bytes(pred_meta),
        **profile_files}
    changed=set(gh.adapter._p0_paths(day).values())|{receipt['inputs']['market']['meta_path'],
        receipt['inputs']['market']['tables']['daily']['path'],pred_path,'data/pred/_pred_source_meta.json'}
    old={p:b for p,b in all_new.items() if p not in changed}
    patch=b''
    for path in sorted(changed):
        raw=all_new[path]
        patch+=f'diff --git a/{path} b/{path}\nnew file mode 100644\nindex {"0"*40}..{gh.git_blob(raw)}\n'.encode()
        patch+=b'GIT binary patch\n'+literal(raw)+literal(b'')
    members={'base_sha.txt':(BASE+'\n').encode(),'primary-d.patch':patch,
        'primary-d.patch.sha256':(gh.sha256(patch)+'\n').encode(),
        'primary-d-target-envelope.json':gh.json_bytes({'signal_date':day,'generation_mode':'NATURAL',
            'pred_commit':PRED,'market_commit':MARKET,'dispatch_created_at':dated+'T11:00:00Z'})}
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for p,b in members.items(): z.writestr(p,b)
    candidate_zip=buf.getvalue()
    r0=deepcopy(c['run']);r0.update(head_sha=BASE,conclusion='failure',event='workflow_dispatch',
        name=f'DC20 controlled daily NATURAL | D={day}',display_title=f'DC20 controlled daily NATURAL | D={day}')
    jobs0=deepcopy(c['jobs']);jobs0[2]['conclusion']='failure'
    steps=[{'number':i+1,'name':name,'status':'completed','conclusion':'success'}
        for i,name in enumerate(('Resolve exact D and reject a completed duplicate',*m.SKIPPED_STEPS))]
    jobs0[0]['steps']=deepcopy(steps)
    r1=deepcopy(c['run']);r1.update(id=int(R1),head_sha=HEAD,created_at=dated+'T11:20:00Z',
        run_started_at=dated+'T11:20:01Z',updated_at=dated+'T11:30:00Z')
    jobs1=deepcopy(c['jobs'])
    for i,j in enumerate(jobs1):
        j.update(id=201+i,run_id=int(R1),started_at=dated+f'T11:2{1+i*2}:00Z',completed_at=dated+f'T11:2{2+i*2}:00Z')
    jobs1[1]['conclusion']='skipped';jobs1[0]['steps']=deepcopy(steps)
    for step in jobs1[0]['steps'][1:]: step['conclusion']='skipped'
    revision=deepcopy(c['revision']);revision.update(head_sha=HEAD,run_id=int(R1))
    page_zip=pages_zip(revision)
    art0={'id':67890,'name':f'primary-d-candidate-{R0}-1','size_in_bytes':len(candidate_zip),
        'digest':'sha256:'+gh.sha256(candidate_zip),'expired':False,'created_at':dated+'T11:02:00Z',
        'updated_at':dated+'T11:02:00Z','workflow_run':{'id':int(R0),'head_branch':'main','head_sha':BASE}}
    art1=deepcopy(c['artifact']);art1.update(size_in_bytes=len(page_zip),digest='sha256:'+gh.sha256(page_zip),
        created_at=dated+'T11:25:00Z',updated_at=dated+'T11:25:01Z',workflow_run={'id':int(R1),'head_branch':'main','head_sha':HEAD})
    responses={};trees={BASE:git_tree(old),CAS:git_tree(all_new),HEAD:git_tree(all_new)}
    for rid,run,jobs,artifact in ((R0,r0,jobs0,art0),(R1,r1,jobs1,art1)):
        path=gh.API_PREFIX+'/actions/runs/'+rid
        responses.update({path:run,path+'/attempts/1/jobs?per_page=100':{'total_count':3,'jobs':jobs},
            path+'/artifacts?per_page=100':{'total_count':1,'artifacts':[artifact]}})
    for sha,tree in trees.items():
        responses[gh.API_PREFIX+'/git/commits/'+sha]={'sha':sha,'tree':{'sha':tree['sha']},
            'parents':[] if sha==BASE else [{'sha':BASE if sha==CAS else CAS}],
            'committer':{'date':dated+'T11:03:30Z'}}
        responses[gh.API_PREFIX+'/git/trees/'+tree['sha']+'?recursive=1']=tree
    for b in {**old,**all_new}.values():
        sha=gh.git_blob(b);responses[gh.API_PREFIX+'/git/blobs/'+sha]={'sha':sha,'size':len(b),
            'encoding':'base64','content':base64.b64encode(b).decode()}
    for repository,sha in (('a-top10',PRED),('a-share-top3-data',MARKET)):
        responses[f'/repos/njedu2023-prog/{repository}/git/commits/{sha}']={'sha':sha,'committer':{'date':dated+'T10:01:00Z'}}
    responses[gh.API_PREFIX+'/git/ref/heads/main']={'ref':'refs/heads/main','object':{'type':'commit','sha':HEAD}}
    c.update(sources=sources,all_new=all_new,old=old,r0=r0,r1=r1,jobs0=jobs0,jobs1=jobs1,art0=art0,art1=art1,
        revision=revision,trees=trees,client=Client(responses,{67890:candidate_zip,12345:page_zip}))
    return c


def call(c,**kwargs):
    return m.verify_pair(gh,c['client'],original_run_id=R0,original_cas_commit=CAS,reuse_run_id=R1,
        require_absent=True,now=NOW,**kwargs)


@pytest.mark.parametrize('suspension',[False,True])
def test_closed_28_or_typed_29_pair_retains_original_failure_and_real_freeze_clock(tmp_path,monkeypatch,suspension):
    c=fixture(tmp_path,monkeypatch,suspension=suspension)
    proof,sources,_=call(c)
    assert sources==c['sources'] and proof['original_file_count']==28+int(suspension)
    assert proof['original_generation_run']['conclusion']=='failure'
    assert proof['successful_reuse_run']['conclusion']=='success'
    assert proof['original_cas_commit']==CAS and proof['successful_publication_git_sha']==HEAD
    assert proof['source_authority_issued'] is proof['new_prediction_freeze_verified'] is False
    root=c['output'];out=gh.import_redeployed_p0_sources(root,expected_run_id=R1,
        original_generation_run_id=R0,original_cas_commit=CAS,github_client=c['client'],clock=lambda:NOW)
    assert m.validate_import_receipt(gh,out)==out['continuation']
    assert {p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file()}==sources


@pytest.mark.parametrize('mutation',['wrong_r0','wrong_head','old_attempt','r0_success','r1_dispatch','r1_failure',
    'cas_not_skipped','generation_not_skipped','other_job_failed','wrong_parent','wrong_tree','wrong_digest',
    'expired','same_run_pages_wrong_origin','upstream_future','wrong_revision','missing_source','partial_candidate'])
def test_dual_admission_rejects_mismatched_identity_and_sources(tmp_path,monkeypatch,mutation):
    c=fixture(tmp_path,monkeypatch);res=c['client'].responses
    if mutation=='wrong_r0': c['r0']['id']+=1
    elif mutation=='wrong_head': c['r0']['head_sha']='f'*40
    elif mutation=='old_attempt': c['r0']['run_attempt']=2
    elif mutation=='r0_success': c['r0']['conclusion']='success'
    elif mutation=='r1_dispatch': c['r1']['event']='workflow_dispatch'
    elif mutation=='r1_failure': c['r1']['conclusion']='failure'
    elif mutation=='cas_not_skipped': c['jobs1'][1]['conclusion']='success'
    elif mutation=='generation_not_skipped': c['jobs1'][0]['steps'][1]['conclusion']='success'
    elif mutation=='other_job_failed':
        path=gh.API_PREFIX+'/actions/runs/'+R0+'/attempts/1/jobs?per_page=100'
        res[path]['jobs'].append(dict(c['jobs0'][0],id=999,name='other',conclusion='failure'));res[path]['total_count']+=1
    elif mutation=='wrong_parent': res[gh.API_PREFIX+'/git/commits/'+CAS]['parents']=[{'sha':'f'*40}]
    elif mutation=='wrong_tree': res[gh.API_PREFIX+'/git/commits/'+CAS]['tree']['sha']='0'*40
    elif mutation=='wrong_digest': c['art0']['digest']='sha256:'+'0'*64
    elif mutation=='expired': c['art0']['expired']=True
    elif mutation=='same_run_pages_wrong_origin': c['art1']['workflow_run']['id']=int(R0)
    elif mutation=='upstream_future': res[f'/repos/njedu2023-prog/a-top10/git/commits/{PRED}']['committer']['date']='2099-01-01T00:00:00Z'
    elif mutation=='wrong_revision':
        r=deepcopy(c['revision']);r['head_sha']=CAS;b=pages_zip(r);c['client'].archives[12345]=b;c['art1'].update(size_in_bytes=len(b),digest='sha256:'+gh.sha256(b))
    elif mutation=='missing_source':
        key=next(p for p in res if '/git/blobs/' in p);res[key]['content']=base64.b64encode(b'changed').decode()
    elif mutation=='partial_candidate':
        t=git_tree({**c['all_new'],m.PREFIX+'day_'+c['day']+'.json':b'{}'})
        res[gh.API_PREFIX+'/git/commits/'+HEAD]['tree']['sha']=t['sha'];res[gh.API_PREFIX+'/git/trees/'+t['sha']+'?recursive=1']=t
    with pytest.raises((ValueError,KeyError)):call(c)


def test_deadline_and_explicit_replay_are_independent_of_old_generation_time(tmp_path,monkeypatch):
    c=fixture(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match='DEADLINE'):
        m.verify_pair(gh,c['client'],original_run_id=R0,original_cas_commit=CAS,reuse_run_id=R1,
            now=datetime(2026,9,15,1,15,tzinfo=timezone.utc))
    revision,sha=gh.revision_from_zip(c['client'].archives[12345])
    with pytest.raises(ValueError,match='EXPLICIT_REPLAY'):call(c,cached_reuse_revision=(revision,sha))
    c['client'].continuation_replay=True
    assert call(c,cached_reuse_revision=(revision,sha))[0]==call(c)[0]


def test_old_single_run_validators_still_reject_each_half(tmp_path,monkeypatch):
    c=fixture(tmp_path,monkeypatch)
    with pytest.raises(ValueError):gh.validate_run(c['r0'],R0)
    with pytest.raises(ValueError):gh.validate_jobs({'total_count':3,'jobs':c['jobs1']},c['r1'],R1)


@pytest.mark.parametrize('logical', sorted(m.ORIGINAL_P0_CODE_PROFILE))
def test_each_reviewed_p0_code_binding_is_required_across_all_three_valid_trees(tmp_path,monkeypatch,logical):
    c=fixture(tmp_path,monkeypatch);res=c['client'].responses
    for sha,files in ((BASE,c['old']),(CAS,c['all_new']),(HEAD,c['all_new'])):
        tree=git_tree({**files,logical:files[logical]+b'\nchanged\n'})
        res[gh.API_PREFIX+'/git/commits/'+sha]['tree']['sha']=tree['sha']
        res[gh.API_PREFIX+'/git/trees/'+tree['sha']+'?recursive=1']=tree
    with pytest.raises(ValueError,match='REVIEWED_CODE_PROFILE'):call(c)


def test_original_cas_cannot_cross_d2330_even_with_ordered_later_jobs(tmp_path,monkeypatch):
    c=fixture(tmp_path,monkeypatch)
    c['jobs0'][1].update(started_at='2026-09-14T15:29:59Z',completed_at='2026-09-14T15:30:00Z')
    c['jobs0'][2].update(started_at='2026-09-14T15:31:00Z',completed_at='2026-09-14T15:32:00Z')
    c['r0']['updated_at']='2026-09-14T15:33:00Z'
    with pytest.raises(ValueError,match='D2330'):call(c)


@pytest.mark.parametrize("current_profile", [False, True, 'delivery_hardened'])
def test_controlled_redeployment_keeps_both_real_run_identities(tmp_path, monkeypatch, current_profile):
    c = fixture(tmp_path, monkeypatch, current_profile=current_profile)
    day = c['revision']['primary_d_signal_date']
    c['r1'].update(event='workflow_dispatch', name=f'DC20 controlled daily NATURAL | D={day}',
        display_title=f'DC20 controlled daily NATURAL | D={day}')
    c['revision']['event_name'] = 'workflow_dispatch'
    archive = pages_zip(c['revision'])
    c['client'].archives[c['art1']['id']] = archive
    c['art1'].update(size_in_bytes=len(archive), digest='sha256:'+gh.sha256(archive))
    proof, _, _ = call(c)
    assert proof['original_generation_run']['conclusion'] == 'failure'
    assert proof['successful_reuse_run']['event'] == 'workflow_dispatch'
    assert proof['successful_reuse_run']['id'] != proof['original_generation_run']['id']
    assert proof['source_authority_issued'] is False


@pytest.mark.parametrize('logical', [
    'models/decision_model_freeze.json',
    'models/decision_source_surface_review_20261108_next_day_statistics.json',
    'scripts/publish_primary_three_rank.py',
])
@pytest.mark.parametrize('tree_sha', [BASE, CAS, HEAD])
def test_next_day_profile_rejects_unreviewed_bytes_in_each_bound_tree(tmp_path, monkeypatch, logical, tree_sha):
    c = fixture(tmp_path, monkeypatch, current_profile=True)
    files = c['old'] if tree_sha == BASE else c['all_new']
    tree = git_tree({**files, logical: files[logical] + b'\nunreviewed\n'})
    res = c['client'].responses
    res[gh.API_PREFIX+'/git/commits/'+tree_sha]['tree']['sha'] = tree['sha']
    res[gh.API_PREFIX+'/git/trees/'+tree['sha']+'?recursive=1'] = tree
    # A changed base/CAS code file first violates the immutable generation patch;
    # a changed deployed tree reaches the complete reviewed-profile check.
    with pytest.raises(ValueError, match='GENERATION_EXACT_ALLOWED_PATCH_SCOPE|REVIEWED_CODE_PROFILE'):
        call(c)


def test_next_day_profile_is_explicit_display_only_successor():
    before = m.DELIVERY_HARDENED_P0_CODE_PROFILE
    after = m.NEXT_DAY_STATISTICS_P0_CODE_PROFILE
    review_path = 'models/decision_source_surface_review_20261108_next_day_statistics.json'
    assert set(after) - set(before) == {review_path}
    assert {p for p in before if before[p] != after[p]} == {'models/decision_model_freeze.json'}
    assert after['models/decision_model_freeze.json'] == 'f3354cd51c58e2ad737b24e0362aedc97e3e2adb'
    raw = (gh.CODE_ROOT / review_path).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == '12755015da81238931d7a55b3fee87b407b36353e9c362af85559b8258228336'
    assert gh.git_blob(raw) == after[review_path]
    review = json.loads(raw)
    assert review['approved_base_commit'] == '7034de1b95c384f4307db018737a0a2635453488'
    assert all(value is False for value in review['boundaries'].values())
    manifest = next(item for item in review['source_changes'] if item['path'] == 'models/decision_model_freeze.json')
    assert manifest['current_sha256'] == hashlib.sha256(source_before_suspension_pin(manifest['path'], (gh.CODE_ROOT / manifest['path']).read_bytes())).hexdigest()


@pytest.mark.parametrize('mutation', ['none', 'wrong_pin', 'new_day', 'unreviewed_importer'])
def test_pre_next_day_import_receipt_is_exact_and_date_bounded(tmp_path, monkeypatch, mutation):
    c = fixture(tmp_path, monkeypatch)
    old = gh.import_redeployed_p0_sources(c['output'], expected_run_id=R1,
        original_generation_run_id=R0, original_cas_commit=CAS,
        github_client=c['client'], clock=lambda:NOW)
    old['importer_sha256'] = m.PRE_NEXT_DAY_IMPORTER_SHA
    old['continuation_dependency_sha256'] = deepcopy(m.PRE_NEXT_DAY_CONTINUATION_PINS)
    old['source_adapter_sha256'] = m.PRE_RELIABILITY_IMPORT_PROFILE['source_adapter_sha256']
    old['source_adapter_dependency_sha256'] = deepcopy(m.PRE_RELIABILITY_IMPORT_PROFILE['source_adapter_dependency_sha256'])
    if mutation == 'wrong_pin':
        old['continuation_dependency_sha256']['work/profit_1000_upgrade/candidate_natural_p0_continuation.py'] = 'f'*64
    if mutation == 'new_day':
        old['signal_date'] = old['continuation']['signal_date'] = '20261109'
    if mutation == 'unreviewed_importer':
        old['importer_sha256'] = 'f'*64
    if mutation == 'none':
        assert m.validate_import_receipt(gh, old) == old['continuation']
    else:
        with pytest.raises(ValueError):
            m.validate_import_receipt(gh, old)


@pytest.mark.parametrize('mutation', ['ordinary', 'wrong_day', 'recovery', 'late', 'before_close', 'attempt'])
def test_controlled_reuse_rejects_unqualified_identity(mutation):
    run = dict(event='workflow_dispatch', name='DC20 controlled daily NATURAL | D=20261106',
        display_title='DC20 controlled daily NATURAL | D=20261106', run_attempt=1,
        created_at='2026-11-06T11:35:00Z')
    if mutation == 'ordinary': run['name'] = run['display_title'] = 'DC2.0 · Publish Primary D List (P0)'
    if mutation == 'wrong_day': run['name'] = run['display_title'] = 'DC20 controlled daily NATURAL | D=20261105'
    if mutation == 'recovery': run['name'] = run['display_title'] = 'DC20 controlled daily RETROSPECTIVE_RECOVERY | D=20261106'
    if mutation == 'late': run['created_at'] = '2026-11-06T15:30:00Z'
    if mutation == 'before_close': run['created_at'] = '2026-11-06T06:59:59Z'
    if mutation == 'attempt': run['run_attempt'] = 2
    with pytest.raises(ValueError): m.validate_reuse_event(run, '20261106')


def test_schedule_origin_retains_full_original_identity_and_exact_evidence(tmp_path,monkeypatch):
    c=fixture(tmp_path,monkeypatch)
    c['r0'].update(event='schedule',name=gh.WORKFLOW_NAME,display_title=gh.WORKFLOW_NAME)
    with zipfile.ZipFile(io.BytesIO(c['client'].archives[67890])) as z:
        members={name:z.read(name) for name in z.namelist()}
    target=json.loads(members['primary-d-target-envelope.json'])
    target.update(pred_commit='',market_commit='',dispatch_created_at='')
    members['primary-d-target-envelope.json']=gh.json_bytes(target)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for path,body in members.items():z.writestr(path,body)
    archive=buf.getvalue();c['client'].archives[67890]=archive
    c['art0'].update(size_in_bytes=len(archive),digest='sha256:'+gh.sha256(archive))
    proof,sources,_=call(c)
    assert proof['original_generation_run']['event']=='schedule'
    assert proof['original_generation_run']['name']==gh.WORKFLOW_NAME
    assert sources==c['sources']

@pytest.mark.parametrize('field,value',[('name','wrong'),('display_title','wrong'),('event','push'),
    ('created_at','2026-09-13T12:00:00Z'),('created_at','2026-09-14T15:30:00Z')])
def test_schedule_origin_must_keep_registered_name_real_D_and_window(tmp_path,monkeypatch,field,value):
    c=fixture(tmp_path,monkeypatch)
    c['r0'].update(event='schedule',name=gh.WORKFLOW_NAME,display_title=gh.WORKFLOW_NAME)
    c['r0'][field]=value
    with pytest.raises(ValueError):call(c)


def suspension_profile_fixture():
    new_manifest = source_before_reliability_isolation(m.MANIFEST_PATH, (gh.CODE_ROOT / m.MANIFEST_PATH).read_bytes())
    old_manifest = source_before_suspension_pin(m.MANIFEST_PATH, new_manifest)
    evidence = (gh.CODE_ROOT / m.SUSPENSION_EVIDENCE_PATH).read_bytes()
    raw = {gh.git_blob(b): b for b in (new_manifest, old_manifest, evidence)}
    def tree(profile):
        return {p: {'type': 'blob', 'mode': '100644', 'sha': digest} for p, digest in profile.items()}
    original = tree(m.NEXT_DAY_STATISTICS_P0_CODE_PROFILE)
    original[m.SUSPENSION_EVIDENCE_PATH] = tree(m.SUSPENSION_P0_CODE_PROFILE)[m.SUSPENSION_EVIDENCE_PATH]
    class BlobReads:
        def blob(self, source_tree, path): return raw[source_tree[path]['sha']]
    return [deepcopy(original), deepcopy(original), tree(m.SUSPENSION_P0_CODE_PROFILE)], BlobReads(), raw


def test_exact_suspension_manifest_repair_preserves_original_profile_and_evidence():
    trees, reads, raw = suspension_profile_fixture()
    profile, transition = m.validate_code_profiles(gh, reads, *trees, dict(m.SUSPENSION_TRANSITION_IDENTITY))
    assert profile == m.NEXT_DAY_STATISTICS_P0_CODE_PROFILE
    assert transition == {**m.SUSPENSION_TRANSITION_IDENTITY,
        'original_manifest_sha256': '94e4a4b3c71e1e66b369c44e4b6126ff6b0fb51142733b506c7ff187115f3435',
        'deployed_manifest_sha256': '31ad138b076f8ebb2bb1bf508813670ebe4c84c61619501272129f369f32bea0',
        'evidence_sha256': '4f9a6341823d23283d25a02b62957671cabfa2e1aa77f6ea25b25d46cfa12158'}
    assert trees[0][m.MANIFEST_PATH] == trees[1][m.MANIFEST_PATH] != trees[2][m.MANIFEST_PATH]


@pytest.mark.parametrize('field', sorted(m.SUSPENSION_TRANSITION_IDENTITY))
def test_suspension_transition_rejects_other_date_run_or_commit(field):
    trees, reads, _ = suspension_profile_fixture()
    identity = dict(m.SUSPENSION_TRANSITION_IDENTITY); identity[field] = '0' * len(identity[field])
    with pytest.raises(ValueError, match='TRANSITION_EXACT_IDENTITY_REQUIRED'):
        m.validate_code_profiles(gh, reads, *trees, identity)


@pytest.mark.parametrize('tree_index', [0, 1, 2])
@pytest.mark.parametrize('field', ['mode', 'type', 'sha', 'missing'])
def test_suspension_transition_rejects_changed_original_evidence(tree_index, field):
    trees, reads, _ = suspension_profile_fixture()
    if field == 'missing': trees[tree_index].pop(m.SUSPENSION_EVIDENCE_PATH)
    else: trees[tree_index][m.SUSPENSION_EVIDENCE_PATH][field] = 'bad'
    with pytest.raises(ValueError, match='TRANSITION_ORIGINAL_EVIDENCE_REQUIRED'):
        m.validate_code_profiles(gh, reads, *trees, dict(m.SUSPENSION_TRANSITION_IDENTITY))


@pytest.mark.parametrize('tree_index', [0, 1, 2])
@pytest.mark.parametrize('path', sorted(set(m.NEXT_DAY_STATISTICS_P0_CODE_PROFILE) - {m.MANIFEST_PATH}))
def test_suspension_transition_does_not_admit_any_unreviewed_code(tree_index, path):
    trees, reads, _ = suspension_profile_fixture()
    trees[tree_index][path]['sha'] = '0' * 40
    with pytest.raises(ValueError, match='REVIEWED_CODE_PROFILE_REQUIRED'):
        m.validate_code_profiles(gh, reads, *trees, dict(m.SUSPENSION_TRANSITION_IDENTITY))


@pytest.mark.parametrize('path', [m.MANIFEST_PATH, m.SUSPENSION_EVIDENCE_PATH])
def test_suspension_transition_checks_raw_bytes_not_only_reported_git_blob(path):
    trees, reads, raw = suspension_profile_fixture()
    raw[trees[2][path]['sha']] += b'\n'
    with pytest.raises(ValueError, match='TRANSITION_ONLY_EXACT_REPLACEMENT_REQUIRED|TRANSITION_ORIGINAL_EVIDENCE_REQUIRED'):
        m.validate_code_profiles(gh, reads, *trees, dict(m.SUSPENSION_TRANSITION_IDENTITY))


def test_new_original_generation_uses_whole_suspension_profile_without_transition():
    trees, reads, _ = suspension_profile_fixture()
    profile, transition = m.validate_code_profiles(gh, reads, trees[2], trees[2], trees[2], {})
    assert profile == m.SUSPENSION_P0_CODE_PROFILE and transition is None


@pytest.mark.parametrize('mutation', ['none', 'date', 'pins', 'transition'])
def test_original_pre_suspension_import_receipt_is_preserved_with_closed_date(tmp_path, monkeypatch, mutation):
    c = fixture(tmp_path, monkeypatch)
    old = gh.import_redeployed_p0_sources(c['output'], expected_run_id=R1,
        original_generation_run_id=R0, original_cas_commit=CAS,
        github_client=c['client'], clock=lambda:NOW)
    old['importer_sha256'] = m.PRE_SUSPENSION_IMPORTER_SHA
    old['continuation_dependency_sha256'] = deepcopy(m.PRE_SUSPENSION_CONTINUATION_PINS)
    old['source_adapter_sha256'] = m.PRE_RELIABILITY_IMPORT_PROFILE['source_adapter_sha256']
    old['source_adapter_dependency_sha256'] = deepcopy(m.PRE_RELIABILITY_IMPORT_PROFILE['source_adapter_dependency_sha256'])
    if mutation == 'date': old['signal_date'] = '20261110'
    elif mutation == 'pins': old['continuation_dependency_sha256'] = {}
    elif mutation == 'transition': old['continuation']['reviewed_manifest_transition'] = {}
    if mutation == 'none': assert m.validate_import_receipt(gh, old) == old['continuation']
    else:
        with pytest.raises(ValueError, match='PRE_SUSPENSION_CONTINUATION_IMPORT_DATE_CHANGED|CONTINUATION_IMPORT_PROOF_OR_CURRENT_CODE_MISMATCH'):
            m.validate_import_receipt(gh, old)


def test_manifest_transition_is_wired_to_full_original_artifact_and_source_verification(tmp_path, monkeypatch):
    c = fixture(tmp_path, monkeypatch, current_profile=True)
    new_manifest = source_before_reliability_isolation(m.MANIFEST_PATH, (gh.CODE_ROOT / m.MANIFEST_PATH).read_bytes())
    evidence = (gh.CODE_ROOT / m.SUSPENSION_EVIDENCE_PATH).read_bytes()
    c['old'][m.SUSPENSION_EVIDENCE_PATH] = evidence
    c['all_new'][m.SUSPENSION_EVIDENCE_PATH] = evidence
    deployed = {**c['all_new'], m.MANIFEST_PATH: new_manifest}
    res = c['client'].responses
    for commit, files in ((BASE, c['old']), (CAS, c['all_new']), (HEAD, deployed)):
        tree = git_tree(files)
        res[gh.API_PREFIX + '/git/commits/' + commit]['tree']['sha'] = tree['sha']
        res[gh.API_PREFIX + '/git/trees/' + tree['sha'] + '?recursive=1'] = tree
    for raw in (new_manifest, evidence):
        sha = gh.git_blob(raw)
        res[gh.API_PREFIX + '/git/blobs/' + sha] = {'sha': sha, 'size': len(raw),
            'encoding': 'base64', 'content': base64.b64encode(raw).decode()}
    # The full dual-run fixture is synthetic. Exact production identities are
    # separately rejected one field at a time above; do not change those constants.
    identity = {'signal_date': c['day'], 'original_run_id': R0, 'original_head': BASE,
        'original_cas': CAS, 'reuse_run_id': R1, 'deployed_head': HEAD}
    monkeypatch.setattr(m, 'SUSPENSION_TRANSITION_IDENTITY', identity)
    proof, sources, _ = call(c)
    assert proof['reviewed_manifest_transition']['original_cas'] == CAS
    assert proof['original_p0_code_profile'] == m.NEXT_DAY_STATISTICS_P0_CODE_PROFILE
    assert sources == c['sources']


def test_historical_same_profile_has_no_new_transition_field(tmp_path, monkeypatch):
    c = fixture(tmp_path, monkeypatch, current_profile=True)
    proof, _, _ = call(c)
    assert 'reviewed_manifest_transition' not in proof


def standalone_evidence():
    repo = {"full_name": gh.REPOSITORY}
    date = "2026-11-24T15:"
    run = dict(id=int(R1), workflow_id=m.PAGES_WORKFLOW_ID, path=m.PAGES_WORKFLOW_PATH,
        name=m.PAGES_WORKFLOW_NAME, event="push", head_sha=HEAD, head_branch="main",
        run_attempt=1, repository=repo, head_repository=dict(repo), status="completed",
        conclusion="success", created_at=date+"20:00Z", run_started_at=date+"20:01Z", updated_at=date+"26:00Z")
    steps = [dict(number=number, name=name, status="completed", conclusion="success",
        started_at=date+start+"Z", completed_at=date+end+"Z") for number, name, start, end in (
        (20, "Deploy DC2.0 Pages", "23:00", "24:00"),
        (21, "Verify public DC2.0 Pages revision", "24:00", "25:00"))]
    job = dict(id=451, run_id=int(R1), run_attempt=1, name="deploy", head_sha=HEAD, status="completed",
        conclusion="success", started_at=date+"20:02Z", completed_at=date+"25:14Z", steps=steps)
    revision = dict(schema_version="decision_pages_revision_v4_primary_first", branch="main", repository=gh.REPOSITORY,
        run_id=int(R1), run_attempt=1, workflow=m.PAGES_WORKFLOW_NAME, event_name="push", head_sha=HEAD,
        signal_date="20261124", primary_d_signal_date="20261124", primary_d_exec_date="20261125",
        primary_d_exit_date="20261126", primary_d_status="READY", primary_d_generation_mode="NATURAL",
        primary_d_receipt_url=gh.adapter._p0_paths("20261124")["receipt"], primary_d_bundle_sha256="a"*64,
        primary_d_top10_count=1)
    return run, {"total_count": 1, "jobs": [job]}, revision


def test_independent_pages_keeps_actual_run_identity_and_checks_the_public_ack():
    run, jobs, revision = standalone_evidence()
    checked = m.validate_push_pages_run(gh, run, R1)
    assert checked["workflow_id"] == m.PAGES_WORKFLOW_ID != gh.WORKFLOW_ID and checked["event"] == "push"
    assert m.push_pages_jobs(gh, jobs, run, R1)[0]["verified_steps"] == jobs["jobs"][0]["steps"]
    assert gh.validate_revision(revision, run, R1, expected_workflow=m.PAGES_WORKFLOW_NAME) == (
        "20261124", "20261125", "20261126", HEAD)
    with pytest.raises(ValueError):
        gh.validate_run(run, R1)
    with pytest.raises(ValueError):
        gh.validate_revision(revision, run, R1)


@pytest.mark.parametrize(("field","bad"), [
    ("event","workflow_dispatch"), ("workflow_id",gh.WORKFLOW_ID), ("path",gh.WORKFLOW_PATH),
    ("name",gh.WORKFLOW_NAME), ("head_branch","dev"), ("run_attempt",2),
    ("head_repository",{"full_name":"other/repo"}), ("status","in_progress"), ("conclusion","failure")])
def test_independent_pages_rejects_substituted_run(field, bad):
    run, _, _ = standalone_evidence()
    run[field] = bad
    with pytest.raises(ValueError):
        m.validate_push_pages_run(gh, run, R1)


@pytest.mark.parametrize("mutation", ["incomplete","wrong_job_head","wrong_run","job_failed","verify_absent",
    "verify_skipped","verify_failed","duplicate_verify","verify_before_deploy","wrong_attempt"])
def test_independent_pages_requires_real_deployment_and_exact_public_verification(mutation):
    run, document, _ = standalone_evidence()
    job = document["jobs"][0]
    verify = job["steps"][1]
    if mutation == "incomplete": document["total_count"] = 2
    if mutation == "wrong_job_head": job["head_sha"] = CAS
    if mutation == "wrong_run": job["run_id"] = int(R0)
    if mutation == "job_failed": job["conclusion"] = "failure"
    if mutation == "verify_absent": job["steps"].pop()
    if mutation == "verify_skipped": verify["conclusion"] = "skipped"
    if mutation == "verify_failed": verify["conclusion"] = "failure"
    if mutation == "duplicate_verify": job["steps"].append(dict(verify))
    if mutation == "verify_before_deploy": verify["started_at"] = job["started_at"]
    if mutation == "wrong_attempt": job["run_attempt"] = 2
    with pytest.raises(ValueError):
        m.push_pages_jobs(gh, document, run, R1)



def test_independent_pages_ancestry_binds_each_parent_without_rescanning_unused_file_trees():
    commits = {gh.API_PREFIX + "/git/commits/" + HEAD: {"sha": HEAD, "tree": {"sha": "1"*40},
        "parents": [{"sha": BASE}]}}
    client = Client(commits, {})
    reads = m.Reads(gh, client)
    assert reads.ancestry(BASE, HEAD, commit_only=True) == [HEAD, BASE]
    assert client.requests == list(commits)
    for bad in ({"sha": CAS}, {"tree": {"sha": "invalid"}}, {"parents": []},
                {"parents": [{"sha": BASE}, {"sha": CAS}]}, {"parents": [{"sha": HEAD}]}):
        mutated = deepcopy(commits)
        mutated[next(iter(commits))].update(bad)
        with pytest.raises(ValueError):
            m.Reads(gh, Client(mutated, {})).ancestry(BASE, HEAD, commit_only=True)
