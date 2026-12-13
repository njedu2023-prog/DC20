"""Exercise the deployed status script, independently of Ridge research filters."""
from pathlib import Path
import re
import subprocess


def test_lab_states():
    root = Path(__file__).resolve().parents[1]
    html = (root / "outputs/decision/profit_research/index.html").read_text()
    script = re.search(r'<script id="rc25-status">(.*?)</script>', html, re.S)[1]
    for name in re.findall(r"(?:set|el)\('([a-zA-Z]+)'", script):
        assert f'id="{name}"' in html
    js = r"""
const vm=require('node:vm'), fs=require('node:fs'), assert=require('node:assert/strict');
const {createHash,webcrypto}=require('node:crypto');
const sha=v=>createHash('sha256').update(v).digest('hex');
const source=fs.readFileSync(0,'utf8'), model_id='hunter1_rc25_v1';
const lock_sha256=sha(fs.readFileSync('scripts/rc25/decision_rc25_v1.lock.json'));
async function render({decision, enabled=true, stale, bad, partial}={}) {
  const fields={};
  const document={getElementById:k=>fields[k]??={dataset:{}}};
  const d=decision?'20261214':'20261211', n=decision?1:0;
  const days=decision?[{decision,signal_date:d,exec_date:'20261215',exit_date:'20261216',
    reason:'INVALID_D_SOURCE',rows:[{name:'甲'},{name:'乙'}]}]:[];
  const rel={model_id,enabled,effective_from_signal_date:'20261214',lock_sha256};
  const doc={...rel,primary_signal_date:d,days,rejected_days:[],actual_execution_claimed:false,
    open_sessions:['20261214','20261215','20261216','20261217','20261218','20261221'],
    monitor:partial?null:{model_id,signal_days:n,paired_days:n,complete_days:n,actual_execution_claimed:false,
      paired_delta_cny:n?101.19:null}};
  const body=new TextEncoder().encode(JSON.stringify(doc));
  const url='outputs/decision/candidate_profit_v1/rc25.json';
  const rev={repository:'njedu2023-prog/DC20',branch:'main',signal_date:d,head_sha:'a'.repeat(40),
    rc25_release:{...rel,url,sha256:bad?'0'.repeat(64):sha(body),signal_days:n},
    candidate_profit_delivery:partial?{status:'PARTIAL'}:undefined};
  const fetch=async path=>path==='../../../revision.json'?{ok:true,json:async()=>rev}:
    {ok:path==='../../../'+url+'?v='+rev.rc25_release.sha256,arrayBuffer:async()=>body.buffer};
  class Day extends Date {static now(){return Date.parse(stale?'2026-12-15T01:20:00Z':'2026-12-14T12:00:00Z')}}
  await vm.runInNewContext(source.replace('  load().catch','  return load().catch'),
    {document,crypto:webcrypto,TextDecoder,fetch,AbortSignal,Date:Day});
  return Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.textContent]));
}
(async()=>{
  const start=await render();
  assert.match(start.rcState,/已启用/);
  assert.equal(start.rcDays,'0 / 60 日');
  assert.equal(start.rcDecision,'等待首个信号');
  assert.equal(start.rcDelta,'—');
  const swapped=await render({decision:'CONFIRMED_THIRD'});
  assert.match(swapped.rcDecision,/换入原第三名/);
  assert.match(swapped.rcCheck,/盈2 乙/);
  assert.equal(swapped.rcDelta,'+101.19 元');
  assert.match((await render({decision:'FALLBACK_D'})).rcNote,/INVALID_D_SOURCE/);
  assert.match((await render({decision:'KEEP_SECOND',partial:true})).rcNote,/账本暂不可核验/);
  assert.match((await render({enabled:false})).rcState,/暂停/);
  assert.match((await render({stale:true})).rcDecision,/到期信号待核验/);
  assert.match((await render({bad:true})).rcState,/未通过核验/);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    subprocess.run(["node", "-e", js], input=script, text=True, cwd=root, check=True)
