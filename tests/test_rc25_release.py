"""Release-level tests. All future dates use an injected test clock only."""
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess

import pytest

from scripts.rc25 import policy as p, pages, rc25_features, rc25_model

ROOT = Path(__file__).resolve().parents[1]
CODES = ["000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ"]


def read(path):
    return (ROOT / path).read_bytes()


def base(n=4):
    dates = dict(signal_date="20261214", exec_date="20261215", exit_date="20261216")
    rows = [dict(ts_code=code, candidate_rank=i, promotion_rank=i, name=code,
                 candidate_score=x) for i, (code, x) in
            enumerate(zip(CODES[:n], [.1, .012, .011, .010]), 1)]
    raw = p.canonical(dict(**dates, prediction={"rows":rows}))
    return dict(**dates, rows=rows, snapshot_file_sha256=p.digest(raw),
                model_canonical_sha256=p.RIDGE,
                projection_generated_at_utc="2026-12-14T11:01:00+00:00",
                formal_publication_deadline_utc="2026-12-15T01:20:00+00:00"), raw


def predictions():
    return {code:dict(edge=.1 if i == 2 else 0., forest=0., pay=0., fill=.8,
                      win=.8 if i == 2 else .35, risk=.25, tail=-.09)
            for i,code in enumerate(CODES)}


@pytest.fixture
def frozen(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026,12,14,12,0,tzinfo=tz)
    monkeypatch.setattr(p, "datetime", Clock)
    monkeypatch.setattr(rc25_features, "build_inputs", lambda s, r: ([], {"D": "a"*64}))
    monkeypatch.setattr(rc25_model, "score_day", lambda x: predictions())
    return p.attach(*base(), read, p.release(read)[1])


def test_release_integrity_and_rollback():
    live, lock = p.release(read)
    assert type(live) is bool and p.digest(read(p.LOCK)) == lock
    assert p.release(lambda path: p.canonical({**p.ACTIVE,"enabled":False})
                     if path==p.CONFIG else read(path)) == (False, lock)
    with pytest.raises(ValueError, match="LOCK_FAILED"):
        p.release(lambda path: read(path) + (b' ' if path.endswith("npz.xz") else b''))
    with pytest.raises(ValueError, match="POLICY_DRIFT"):
        p.release(lambda path: p.canonical({**p.ACTIVE,"allow_retrain":True})
                  if path==p.CONFIG else read(path))


def test_second_requires_both_confirmations_and_only_third(frozen):
    rc = frozen["rc25"]
    assert rc["final_codes"] == [CODES[0],CODES[2],CODES[1],CODES[3]]
    assert rc["observation_T"] == [CODES[1],CODES[2]]
    assert [row["ts_code"] for row in frozen["rows"]] == CODES
    preds = predictions()
    preds[CODES[2]]["edge"] = 0.
    assert p.select(frozen["rows"], preds)["final_codes"] == CODES
    preds[CODES[2]], preds[CODES[3]] = preds[CODES[3]], predictions()[CODES[2]]
    choice = p.select(frozen["rows"], preds)
    assert choice["leader"] == CODES[3] and choice["final_codes"] == CODES


def test_stale_data_deadline_and_immutable_decision(frozen):
    lock = p.release(read)[1]
    with pytest.raises(ValueError, match="INVALID_BASE"):
        p.attach(frozen, base()[1], read, lock)
    with pytest.raises(ValueError, match="INVALID_BASE"):
        p.attach(base()[0], base()[1]+b" ", read, lock)
    old = {**base()[0],"signal_date":"20261211"}
    p.validate(old, lock)
    assert "rc25" not in old
    with pytest.raises(ValueError, match="INVALID_BASE"):
        p.attach(old, base()[1], read, lock)
    with pytest.raises(ValueError, match="WINDOW"):
        p.attach({**base()[0],"formal_publication_deadline_utc":"2026-12-14T12:00:00+00:00"},
                 base()[1], read, lock)
    frozen["rc25"]["final_codes"] = CODES
    with pytest.raises(ValueError, match="FINAL_RANK"):
        p.validate(frozen, lock)


def test_no_invention_on_small_pool_or_missing_paths(frozen, monkeypatch):
    def missing(s, r):
        raise rc25_features.FeatureError("INCOMPLETE_PATH")
    monkeypatch.setattr(rc25_features, "build_inputs", missing)
    lock = p.release(read)[1]
    for n in range(1,5):
        record = p.attach(*base(n), read, lock)["rc25"]
        assert record["decision"] == ("INSUFFICIENT_POOL" if n<3 else "FALLBACK_D")
        assert record["final_codes"] == CODES[:n] and not record["predictions"]


def test_deployed_javascript_and_account_isolation(frozen):
    source = read("decision.html").decode()
    assert p.digest(source.encode()) == pages.BASE_HTML
    lock = p.release(read)[1]
    doc = {"enabled":True,"lock_sha256":lock,"monitor":None}
    html = pages.render(source, doc)
    script = re.search(r"<script>(.*?)</script>", html, re.S)[1]
    assert "猎锋一号 RC25" in html and "Ridge 对照" in html
    js = """
    const fs=require('fs'), assert=require('assert/strict');
    const {extractFunction}=require('./scripts/build_profit_paper_account.cjs');
    const {script, html, p, lock} = JSON.parse(fs.readFileSync(0,'utf8'));
    const source=fs.readFileSync('decision.html','utf8');
    new Function(script);
    for(const name of ['executableProfitExpect','isSha256','canonicalJson','dateText',
        'parseStrictCsvBytes','ledgerCanonicalSource','loadProfitPaperAccountIdentities',
        'loadProfitPaperAccountInputs']) assert.equal(extractFunction(source,name),extractFunction(html,name));
    const config = {}, state={candidateProfitActivation:{config,revision:{rc25_release:{lock_sha256:lock}}},
      currentExecutableProfitResearch:{status:'ready',kind:'candidate_fixed_ridge',projection:p,activation:config}};
    const view=new Function('state','candidatePublicOriginalRows',
        extractFunction(script,'candidateUnifiedProfitView')+';return candidateUnifiedProfitView;')(state, day=>day.rows);
    const result=view(p);
    assert.equal(result.ready,true);
    assert.equal(result.rows.get(p.rows[2].ts_code).executable_profit_research_rank,2);
    assert.equal(result.rows.get(p.rows[1].ts_code).executable_profit_research_rank,3);
    p.rc25.final_codes.reverse();
    assert.equal(view(p).ready,false);
    delete p.rc25;
    assert.equal(view(p).rows.get(p.rows[1].ts_code).executable_profit_research_rank,2);
    """
    subprocess.run(["node","-e",js],cwd=ROOT,check=True,input=json.dumps(
        {"script":script,"html":html,"p":frozen,"lock":lock}),text=True)


def test_prior_publisher_bytes_are_exact_and_tamper_evident():
    from tests import top1_paper_source_delta as audit
    name = "scripts/publish_candidate_profit.py"
    raw = read(name)
    previous = audit.before_rc25(name, raw)
    assert p.digest(previous) == "99c6c2a2dc47f5add0a4e677c1f152636841434dfe2720ed0af67fbfdbd2ebe8"
    with pytest.raises(AssertionError):
        audit.before_rc25(name, raw + b" ")
