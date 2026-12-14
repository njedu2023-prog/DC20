"""Pages may respond HTTP 200 with zero bytes. Retain all original gates."""
from base64 import b64decode
import json
from pathlib import Path
import re
import subprocess

import pytest

from scripts.rc25 import pages, pages_recovery as recovery
from scripts.rc25.policy import digest

ROOT = Path(__file__).resolve().parents[1]
D = "20261211"
INDEX = recovery.PROFIT + "index.json"
DAY = recovery.PROFIT + "day_" + D + ".json"


def fixture():
    day = {"signal_date": D, "p0_file_sha256": "1"*64,
           "snapshot_file_sha256": "2"*64, "rows": [{"name": "样本</script>"}]}
    raw = (json.dumps(day, ensure_ascii=False) + "\n").encode()
    index = json.dumps({"days":[{k:day[k] for k in day if k != "rows"} |
                                 {"path":DAY, "sha256":digest(raw)}]}).encode()
    rev = {"head_sha":"a"*40, "run_id":12, "signal_date":D,
           "primary_d_bundle_sha256":"b"*64, "candidate_profit_index_url":INDEX,
           "candidate_profit_index_sha256":digest(index)}
    return rev, {INDEX:index, DAY:raw}


def read(site, name):
    return site[name]


@pytest.mark.parametrize("problem", ["unavailable","partial","bad_index","wrong_day","bad_day","rejected"])
def test_never_recover_excluded_missing_or_invalid_days(problem):
    rev, site = fixture()
    if problem == "unavailable":
        rev["candidate_profit_delivery"] = {"status":"UNAVAILABLE"}
    elif problem == "partial":
        rev["candidate_profit_delivery"] = {"status":"PARTIAL","excluded_days":[{"signal_date":D}]}
    elif problem == "bad_index":
        site[INDEX] += b" "
    elif problem == "wrong_day":
        rev["signal_date"] = "20261214"
    elif problem == "bad_day":
        site[DAY] += b" "
    files = recovery.ranking_bytes(site, rev, [D] if problem == "rejected" else [], read)
    assert DAY not in files
    assert (INDEX in files) == (problem not in {"unavailable", "bad_index"})


def test_deployed_reader_preserves_bytes_and_refuses_mismatched_binding():
    rev, site = fixture()
    files = recovery.ranking_bytes(site, rev, [], read)
    assert b64decode(files[DAY][1]) == site[DAY]
    text = pages.render((ROOT / "decision.html").read_text(), {"enabled":True,"lock_sha256":"c"*64,"monitor":None})
    script = re.search(r"<script>(.*?)</script>", recovery.harden(text, pages.replace_once, rev, files), re.S)[1]
    setup = script[script.index("    const [recoveryRelease,"):script.index("    async function readPageResourceBytes")]
    reader = script[script.index("    async function fetchPagesOnlyShaBoundJson"):script.index("    async function validatePrimaryMixedDailyTop2Index")]
    js = """
    const assert=require("node:assert/strict"), fs=require("node:fs");
    const {setup,reader,script,rev,day,sha}=JSON.parse(fs.readFileSync(0,"utf8"));
    new Function(script);
    const location={protocol:"https:"}, publishedRevisionMetadata=async()=>rev;
    const isSha256=s=>s.length===64, executableProfitExpect=(b,m)=>assert.ok(b,m);
    const sha256Hex=b=>require("node:crypto").createHash("sha256").update(b).digest("hex");
    const strictJsonFromBytes=b=>JSON.parse(new TextDecoder().decode(b));
    const fetchPagesOnlyPath=async()=>new Uint8Array(0);
    const load=eval(setup+reader+";fetchPagesOnlyShaBoundJson");
    (async()=>{
      const result=await load(day,sha,"day");
      assert.equal(sha256Hex(result.bytes),sha);
      assert.equal(result.payload.rows[0].name,"样本</script>");
      await assert.rejects(load(day,'f'.repeat(64),"day"));
      await assert.rejects(load(day+"x",sha,"day"));
      rev.run_id++;
      await assert.rejects(load(day,sha,"day"));
    })().catch(e=>{console.error(e);process.exitCode=1});
    """
    subprocess.run(["node","-e",js], check=True, text=True, input=json.dumps(
        dict(setup=setup, reader=reader, script=script, rev=rev, day=DAY, sha=digest(site[DAY]))))


def test_research_mirror_only_copies_the_pointer_target():
    lab = recovery.LAB
    data = b'{"days":[]}'
    path = "versions/" + digest(data) + ".json"
    raw = json.dumps({"path":path,"sha256":digest(data)}).encode()
    site = {lab+"index.html":b"lab",lab+"latest.json":raw,lab+path:data}
    recovery.mirrors(site,read,dict.__setitem__,b"rev",b"page",b"rc")
    assert site[lab+"lab.html"] == b"lab" and site["daily.html"] == b"page"
    assert site[lab+"recovery/latest.json"] == raw and site[lab+"recovery/"+path] == data
    assert site["revision-backup.json"] == b"rev" and site["recovery/rc25.json"] == b"rc"
    bad = {lab+"index.html":b"lab",lab+"latest.json":raw,lab+path:data+b" "}
    recovery.mirrors(bad,read,dict.__setitem__,b"rev",b"page",b"rc")
    assert lab+"recovery/latest.json" not in bad and bad["daily.html"] == b"page"
