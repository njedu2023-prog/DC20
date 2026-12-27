"""Read-only regression for the 2026/27 SSE calendar version boundary."""
import csv
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
import json

import pytest

from scripts import check_dc20_delivery_clock as clock, candidate_delivery_watchdog as watch
from scripts import prepare_primary_history as history, publish_primary_three_rank as primary
from scripts.x3 import daily, engine
from top10decision.decision import executable_profit_shadow_settlement as settlement
from work.profit_1000_upgrade import candidate_natural_statistics as stats
from work.profit_1000_upgrade import candidate_natural_evidence_publication as issuer
from work.profit_1000_upgrade import candidate_natural_p0_continuation as continuation
from tests import top1_paper_source_delta as delta

ROOT = Path(__file__).resolve().parents[1]
CAL = ROOT / settlement.CALENDAR_PATH
RAW = CAL.read_bytes()
OLD = RAW[:settlement.LEGACY_CALENDAR_BYTES]


def test_original_training_bytes_and_authorized_source_changes():
    assert sha256(OLD).hexdigest() == settlement.LEGACY_CALENDAR_SHA256
    assert sha256(RAW).hexdigest() == settlement.CALENDAR_SHA256
    prior = {}
    for path, ref in delta._parse(delta._read(delta.CALENDAR), delta.CALENDAR).items():
        raw = (ROOT / path).read_bytes()
        prior[path] = delta.before_calendar(path, raw)
        assert sha256(prior[path]).hexdigest() == ref['base_sha256']
        with pytest.raises(AssertionError):
            delta.before_calendar(path, raw + b'x')
    assert prior[str(settlement.CALENDAR_PATH)] == OLD
    manifest = "models/decision_model_freeze.json"
    before = json.loads(prior[manifest])
    after = json.loads((ROOT / manifest).read_bytes())
    changed = {p for p, v in before["pinned_files"].items() if after["pinned_files"][p] != v}
    assert changed == set(prior).intersection(before["pinned_files"])
    for path in changed:
        assert before["pinned_files"][path] == sha256(prior[path]).hexdigest()
        before["pinned_files"][path] = sha256((ROOT / path).read_bytes()).hexdigest()
    assert before == after


def test_complete_sse_notice_and_previous_session_chain():
    # SSE announcement 2026-12-23, weekends are closed including make-up workdays.
    closed = [(101,103), (205,213), (403,405), (501,505), (609,609), (915,915), (1001,1007)]
    rows = list(csv.DictReader(RAW.decode('utf-8-sig').splitlines()))
    extension = [r for r in rows if r['cal_date'] > '20261231']
    assert len(extension) == 365
    prev = '20261231'
    for i, row in enumerate(extension):
        day = date(2027,1,1) + timedelta(days=i)
        opened = day.weekday() < 5 and not any(l <= day.month*100+day.day <= h for l,h in closed)
        assert row == dict(cal_date=day.strftime('%Y%m%d'), exchange='SSE',
                           pretrade_date=prev, is_open=str(int(opened)))
        if opened:
            prev = row['cal_date']
    assert sum(r['is_open']=='1' for r in extension) == 243


@pytest.mark.parametrize('d,t,u', [
    ('20261225','20261228','20261229'), ('20261228','20261229','20261230'),
    ('20261229','20261230','20261231'), ('20261230','20261231','20270104'),
    ('20261231','20270104','20270105'), ('20270104','20270105','20270106'),
    ('20270204','20270215','20270216'), ('20270930','20271008','20271011')])
def test_independent_consumers(d,t,u):
    now = datetime.strptime(d+'2125','%Y%m%d%H%M').replace(tzinfo=clock.BJ)
    assert primary.load_strict_sse_dates(ROOT,d)[:2] == (t,u)
    assert watch.window(RAW,now)[:3] == (d,t,u)
    assert clock.session(list(csv.DictReader(RAW.decode('utf-8-sig').splitlines())), now) == (d,t,u)
    sessions = settlement._strict_open_dates(ROOT)
    assert stats._calendar(RAW, settlement.CALENDAR_SHA256) == sessions
    assert sessions[sessions.index(d)+1:sessions.index(d)+3] == [t,u]
    assert history.dates(RAW,d) == sessions[sessions.index(d)-20:sessions.index(d)]
    days, active_day, active = daily.session(now)
    assert active_day == d and active
    assert days[days.index(d)+1:days.index(d)+3] == [t,u]
    assert engine.R.sessions(CAL,int(d),int(u)) == [int(t),int(u)]


def test_no_weekday_fallback_and_no_trust_in_modified_bytes():
    with pytest.raises(ValueError):
        watch.window(OLD,datetime(2026,12,30,21,tzinfo=clock.BJ))
    with pytest.raises(primary.PrimaryDGenerationError):
        primary.load_strict_sse_dates(ROOT,'20270101')
    assert not daily.session(datetime(2027,1,1,21,tzinfo=clock.BJ))[2]
    with pytest.raises(ValueError):
        stats._calendar(RAW.replace(b'20270101,0', b'20270101,1'), settlement.CALENDAR_SHA256)
    assert stats._calendar(OLD, settlement.LEGACY_CALENDAR_SHA256)[-1] == '20261231'


def test_old_and_new_proof_profiles_never_mix():
    pub = issuer.publication
    code, _ = pub.code_guard()
    old = pub.PRE_CALENDAR_CODE_BINDINGS
    tree = {b['path']:dict(mode='100644',type='blob',sha=b['git_blob_sha1']) for b in old}
    assert pub.match_publication_code(tree,tree,code,day='20261225') == old
    with pytest.raises(ValueError):
        pub.match_publication_code(tree,tree,code,day='20261228')
    for profile, valid, invalid in [(continuation.CALENDAR_P0_CODE_PROFILE,'20261228','20261225'),
                                    (continuation.SCHEDULE_P0_CODE_PROFILE,'20261225','20261228')]:
        tree = {k:dict(mode='100644',type='blob',sha=v) for k,v in profile.items()}
        continuation.validate_code_profiles(issuer.gh,None,tree,tree,tree,{'signal_date':valid})
        with pytest.raises(ValueError):
            continuation.validate_code_profiles(issuer.gh,None,tree,tree,tree,{'signal_date':invalid})


def test_browser_authenticates_full_release_before_taking_historical_prefix():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the real browser functions")
    html = (ROOT/"decision.html").read_text()
    start = html.index("    async function frozenSseBytes(")
    end = html.index("\n    }",html.index("    async function sha256Hex(",start))+6
    source = html[start:end]
    subprocess.run([node, "-"], check=True, cwd=ROOT, input=source+r"""
globalThis.crypto ??= require('node:crypto').webcrypto;
const assert=require('node:assert/strict');
(async()=>{
  const raw=new Uint8Array(require('node:fs').readFileSync('data/market/trade_cal_sse.csv'));
  const live=await sha256Hex(raw);
  const old='150a3e29ebd6e050d55caee1df218ef5dcfc3542053d8a7478d6be50d09fd748';
  const prefix=await frozenSseBytes(raw,old);
  assert.equal(await sha256Hex(prefix),old);
  assert.equal(await frozenSseBytes(raw,live),raw);
  assert.equal(await frozenSseBytes(prefix,old),prefix);
  await assert.rejects(frozenSseBytes(prefix,live));
  for (const pos of [12,raw.length-4]) {
    const broken=raw.slice();broken[pos]^=1;
    await assert.rejects(frozenSseBytes(broken,old));
    await assert.rejects(frozenSseBytes(broken,live));
  }
})().catch(e=>{console.error(e);process.exitCode=1});
""", text=True)
