"""Exercise the optional Ridge tenth-rank ledger in the published template."""
from pathlib import Path
import subprocess

from scripts.rc25 import pages


ROOT = Path(__file__).resolve().parents[1]


def test_rendered_tenth_rank_is_independent_and_uses_the_same_ledger_view():
    html = pages.render((ROOT / "decision.html").read_text(),
                        {"enabled": True, "lock_sha256": "a" * 64, "monitor": None})
    js = r"""
    const assert = require("node:assert/strict"), vm = require("node:vm");
    const html = require("node:fs").readFileSync(0, "utf8");
    const nodes = {};
    const node = id => nodes[id] ??= {setAttribute(k,v){this[k]=v}};
    const state = {compactLoadSequence:1}, sha = "a".repeat(64);
    const revision = {profit_paper_account_as_of_date:"20261023", profit_paper_account_last_valid_date:"20261022",
      profit_paper_account_producer_run_id:"52", run_id:"52", head_sha:"b".repeat(40),
      profit_paper_account_updated_at:"2026-10-23T13:01:02Z", candidate_profit_index_sha256:sha,
      candidate_profit_summary_sha256:sha, compact_statistics_window_sha256:sha};
    function account(rank, amount, date) {
      return {schema_version:`dc20_top${rank}_realized_paper_account_v1`, per_trade_budget:100000,
        as_of_date:"20261023", start_signal_date:"20260914", last_exit_date:date, cost_rate:.0045,
        closed_trades:1, metrics:{cumulative_pnl:amount, max_profit:amount, max_loss:null}, missing_signal_dates:[],
        publication:{mode:"main_pipeline", source_head_sha:revision.head_sha, run_id:"52",
          published_at_utc:revision.profit_paper_account_updated_at},
        data_bindings:{source_files:[], summary_sha256:sha, window_sha256:sha, index_sha256:sha, engine_sha256:sha},
        trades:[{rank, signal_date:"20261016", name:"股票"+rank, status:"CLOSED", exit_date:date, net_pnl:amount}]};
    }
    const payload = {...account(1,10,"20261022"), rank2_status:"READY", rank2:account(2,20,"20261021"),
      rank10_status:"READY", rank10:account(10,1234.56,"20261020"), research_budget:{dataset_sha256:sha}};
    delete payload.rank10.publication;
    delete payload.rank10.data_bindings.window_sha256;
    payload.rank10.data_bindings.research_sha256=sha;
    payload.rank10.trades.push({rank:10,signal_date:"20261019",status:"NO_RANK"},
      {rank:10,signal_date:"20261020",status:"PENDING_T1"});
    const summary={activation:{},summary:{as_of_date:"20261023",round_trip_cost_rate:.0045}};
    const window={compactLoadSequence:1,payload:{source_files:[]}}, active={status:"ready",revision,config:summary.activation};
    Object.assign(state,{candidateProfitSummary:summary,currentCompactStatisticsWindow:window,candidateProfitActivation:active,
      candidateProfitSummaryLoad:{status:"ready"},compactStatisticsWindowLoad:{status:"ready"}});
    const c=vm.createContext({state,setTimeout,clearTimeout,els:{mainContent:node("main")},
      showProfitPaperAccountPageError:e=>{throw e},
      document:{getElementById:id=>id==="paperCurveDay"||id==="paperTradeMonth"?null:node(id),
        querySelector:s=>s==="header"?{}:null},
      isSha256:v=>/^[a-f0-9]{64}$/.test(v), executableProfitExpect:(b,m)=>assert.ok(b,m),
      dateText:x=>x||"—", escapeHtml:String, valueTone:()=>"", pct:x=>(x*100).toFixed(2)+"%"});
    vm.runInContext(html.slice(html.indexOf("    function validatePublishedPaperRank("),
      html.indexOf("    async function refreshCompactStatisticsWindow(")) +
      html.slice(html.indexOf("    async function initializeProfitPaperAccount("),
      html.indexOf("    async function initializeProfitLedger(")),c);
    let loads=0;
    c.loadPublishedProfitPaperAccount=async()=>{loads++;return payload};
    c.refreshProfitPaperAccountPage=()=>c.refreshProfitPaperAccount(summary,window,active);
    const body=()=>node("profitPaperAccountContent").innerHTML;
    (async()=>{
      await c.initializeProfitPaperAccount();
      assert.match(node("main").innerHTML,/盈2<\/button><button[^>]*id="paperRank10"[^>]*>盈10<\/button>/);
      node("paperRank10").onclick();
      assert.equal(node("paperRank10")["aria-pressed"],"true");
      assert.equal(node("paperRank2")["aria-pressed"],"false");
      assert.match(c.document.title,/Ridge 对照 · 盈10 模拟账本/);
      assert.equal((body().match(/class="paper-card"/g)||[]).length,5);
      assert.match(body(),/盈10逐笔列表/);
      assert.match(body(),/1,234\.56 元/);
      assert.match(body(),/累计已实现盈亏曲线/);
      assert.match(body(),/当日无盈10/);
      assert.match(body(),/等待退出日/);
      node("paperRank2").onclick();
      assert.match(body(),/盈2逐笔列表/);
      assert.doesNotMatch(body(),/盈10|1,234\.56/);
      node("paperRank10").onclick();
      assert.equal(loads,1);
      payload.rank10.publication=payload.publication;
      await node("paperAccountRefresh").onclick();
      assert.match(body(),/盈10账本校验失败/);
      delete payload.rank10.publication;
      payload.rank10.data_bindings.window_sha256=sha;
      await node("paperAccountRefresh").onclick();
      assert.match(body(),/盈10账本校验失败/);
      delete payload.rank10.data_bindings.window_sha256;
      payload.rank10.data_bindings.research_sha256="d".repeat(64);
      await node("paperAccountRefresh").onclick();
      assert.match(body(),/盈10账本校验失败/);
      assert.doesNotMatch(body(),/paper-card|1,234\.56/);
      payload.rank10_status="UNAVAILABLE"; payload.rank10=null;
      await node("paperAccountRefresh").onclick();
      assert.match(body(),/暂无可核验的盈10账本/);
      node("paperRank1").onclick();
      assert.match(body(),/盈1逐笔列表/);
      node("paperRank2").onclick();
      assert.match(body(),/盈2逐笔列表/);
    })().catch(e=>{console.error(e);process.exitCode=1});
    """
    subprocess.run(["node", "-e", js], cwd=ROOT, input=html, text=True, check=True)
