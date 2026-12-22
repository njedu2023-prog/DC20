"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {webcrypto, createHash} = require("node:crypto");
const html = fs.readFileSync(path.join(__dirname,"..","decision.html"),"utf8");
const source = html.match(/<script>([\s\S]*?)<\/script>/)[1].replace("initialize(false).catch(showError);", "");
const sha = bytes => createHash("sha256").update(bytes).digest("hex");
const copy = v => JSON.parse(JSON.stringify(v));

function cohort(rank, profit=false) {
  return {rank,count:4,valid:2,up:1,pending:1,missing:1,upRate:.5,mean:.03,median:.03,
    ...(profit?{limitVerified:2,limitHits:1,limitRate:.5}:{})};
}

function fixture({mutate,fetcher,timers,script=source}={}) {
  const bindings={window_sha256:"1".repeat(64),candidate_index_sha256:"2".repeat(64),candidate_activation_sha256:"3".repeat(64),primary_rows_sha256:"4".repeat(64)};
  const payload={schema_version:"dc20_next_day_statistics_v1",report_signal_date:"20261106",as_of_date:"20261106",
    promotion_start_signal_date:"20260910",profit_start_signal_date:"20260914",engine_sha256:"5".repeat(64),bindings:{...bindings},
    promotion:{status:"READY",as_of_date:"20261106",cohorts:[1,2,3,"all"].map(r=>cohort(r))},
    profit:{status:"READY",as_of_date:"20261106",cohorts:[1,2].map(r=>cohort(r,true))}};
  mutate?.(payload);
  const bytes=Buffer.from(JSON.stringify(payload));
  const revision={head_sha:"a".repeat(40),primary_d_signal_date:"20261106",compact_statistics_window_sha256:bindings.window_sha256,
    candidate_profit_index_sha256:bindings.candidate_index_sha256,candidate_profit_activation_sha256:bindings.candidate_activation_sha256,
    next_day_statistics_url:"outputs/decision/next_day_statistics.json",next_day_statistics_sha256:sha(bytes)};
  const loaded={reportSignalDate:"20261106",payload:{report_signal_date:"20261106",source_files:[{path:"outputs/decision/primary_observation/rows.csv",sha256:bindings.primary_rows_sha256}]}};
  const active={status:"ready",indexSha256:bindings.candidate_index_sha256,revision};
  const calls=[],nodes=new Map();
  const element=()=>({innerHTML:"",textContent:"",hidden:false,open:false,disabled:false,title:"",setAttribute(){},removeAttribute(){},addEventListener(){},querySelector(){return element()},querySelectorAll(){return []},classList:{toggle(){},add(){},remove(){}}});
  const node=id=>{if(!nodes.has(id))nodes.set(id,element());return nodes.get(id)};
  const location={search:"",protocol:"https:",href:"https://njedu2023-prog.github.io/DC20/",origin:"https://njedu2023-prog.github.io"};
  const context={console,crypto:webcrypto,TextEncoder,TextDecoder,Uint8Array,URL,URLSearchParams,AbortController,
    setTimeout:timers?.setTimeout||setTimeout,clearTimeout:timers?.clearTimeout||clearTimeout,
    location,window:{location,addEventListener(){}},document:{getElementById:node,querySelectorAll:()=>[],addEventListener(){}},
    fetch:async(url,options)=>{calls.push({url,options});return fetcher?fetcher(url,options,bytes,calls.length):{ok:true,arrayBuffer:async()=>bytes}},
    fixtureLoaded:loaded,fixtureActive:active,fixtureRevision:revision};
  vm.createContext(context);vm.runInContext(script,context);
  vm.runInContext("state.currentCompactStatisticsWindow=fixtureLoaded;state.candidateProfitActivation=fixtureActive;state.publishedRevision=fixtureRevision;state.compactStatisticsWindowLoad={status:'ready'};renderCompactDashboard=()=>{globalThis.dashboardRenders=(globalThis.dashboardRenders||0)+1};renderProfitNextDayStatistics=()=>{globalThis.profitRenders=(globalThis.profitRenders||0)+1};",context);
  return {context,loaded,active,revision,payload,bytes,calls,node,run:code=>vm.runInContext(code,context)};
}

test("both panels share exactly one small SHA-bound request, without historical market reads",async()=>{
  const f=fixture();
  await f.run("Promise.all([refreshNextDayMarketStatistics(fixtureLoaded,()=>true),refreshProfitNextDayStatistics(fixtureLoaded,fixtureActive)])");
  assert.equal(f.calls.length,1);assert.match(f.calls[0].url,/next_day_statistics\.json\?sha=/);
  assert.equal(f.loaded.marketPerformance.status,"ready");assert.equal(f.loaded.profitNextDay.status,"ready");
  assert.equal(f.context.dashboardRenders,1);assert.equal(f.context.profitRenders,1);
  assert.equal(f.run("state.compactStatisticsWindowLoad.status"),"ready");
  assert.ok(!/fetchPagesOnlyPath|loadCandidateProfitDay|three_rank_top10|\/daily\.csv/.test(html.slice(html.indexOf("    async function loadProfitNextDayStatistics("),html.indexOf("    async function refreshProfitNextDayStatistics("))));
});

test("wrong bytes are rejected without relaxed checks or automatic integrity retry",async()=>{
  const f=fixture({fetcher:async()=>({ok:true,arrayBuffer:async()=>Buffer.from('{}')})});
  await f.run("refreshNextDayMarketStatistics(fixtureLoaded,()=>true)");
  assert.equal(f.calls.length,1);assert.equal(f.loaded.marketPerformance.status,"unavailable");assert.match(f.loaded.marketPerformance.reason,/SHA/);
  assert.equal(f.loaded.marketPerformance.cohorts,undefined);
});

test("manual retry revalidates a temporarily stale response instead of reusing bad cached bytes",async()=>{
  const f=fixture({fetcher:async(_url,_options,bytes,n)=>({ok:true,arrayBuffer:async()=>n===1?Buffer.from('{}'):bytes})});
  await f.run("refreshNextDayMarketStatistics(fixtureLoaded,()=>true)");
  assert.equal(f.loaded.marketPerformance.status,"unavailable");assert.equal(f.calls.length,1);
  f.run("retryNextDayStatistics()");
  for(let i=0;i<50 && f.loaded.profitNextDay?.status!=="ready";i++) await new Promise(r=>setTimeout(r,2));
  assert.equal(f.loaded.marketPerformance.status,"ready");assert.equal(f.loaded.profitNextDay.status,"ready");
  assert.equal(f.calls.length,2);assert.ok(f.calls.every(call=>call.options.cache==="no-cache"));
});

test("old D and mismatched source bindings cannot show a stale result as current",async()=>{
  for(const mutate of [p=>p.report_signal_date="20261105",p=>p.as_of_date="20261105",p=>p.bindings.window_sha256="9".repeat(64),p=>p.bindings.candidate_index_sha256="9".repeat(64),p=>p.bindings.candidate_activation_sha256="9".repeat(64),p=>p.bindings.primary_rows_sha256="9".repeat(64)]) {
    const f=fixture({mutate});await f.run("refreshNextDayMarketStatistics(fixtureLoaded,()=>true)");
    assert.equal(f.loaded.marketPerformance.status,"unavailable");assert.equal(f.loaded.marketPerformance.cohorts,undefined);
  }
});

test("a malformed section is isolated; valid other panel and main dashboard survive",async()=>{
  const f=fixture({mutate:p=>p.promotion.cohorts[0].up=3});
  await f.run("Promise.all([refreshNextDayMarketStatistics(fixtureLoaded,()=>true),refreshProfitNextDayStatistics(fixtureLoaded,fixtureActive)])");
  assert.equal(f.loaded.marketPerformance.status,"unavailable");assert.equal(f.loaded.profitNextDay.status,"ready");
  assert.equal(f.run("!!state.compactFatalError"),false);
  const reverse=fixture({mutate:p=>p.profit.cohorts[0].limitRate=Infinity});
  await reverse.run("Promise.all([refreshNextDayMarketStatistics(fixtureLoaded,()=>true),refreshProfitNextDayStatistics(fixtureLoaded,fixtureActive)])");
  assert.equal(reverse.loaded.marketPerformance.status,"ready");assert.equal(reverse.loaded.profitNextDay.status,"unavailable");
});

test("slow completion beyond the former global deadline still refreshes the current panel",async()=>{
  let resolve;
  const f=fixture({fetcher:async(_u,_o,bytes)=>{await new Promise(r=>resolve=r);return {ok:true,arrayBuffer:async()=>bytes}}});
  const pending=f.run("refreshNextDayMarketStatistics(fixtureLoaded,()=>true)");
  await new Promise(r=>setTimeout(r,20));assert.equal(f.loaded.marketPerformance.status,"loading");
  resolve();await pending;
  assert.equal(f.loaded.marketPerformance.status,"ready");assert.equal(f.context.dashboardRenders,1);
  // No Promise.race can permanently discard a successful in-flight result.
  const start=html.indexOf("    async function refreshNextDayMarketStatistics(");
  assert.ok(!html.slice(start,html.indexOf("    function nextDayRetryMarkup(",start)).includes("Promise.race"));
});

test("transport failure retries once; persistent failure offers an explicit retry",async()=>{
  const f=fixture({fetcher:async(_u,_o,bytes,n)=>{if(n===1)throw Error("offline");return {ok:true,arrayBuffer:async()=>bytes}},timers:{setTimeout:(fn,ms)=>setTimeout(fn,ms===800?0:ms)}});
  await f.run("refreshNextDayMarketStatistics(fixtureLoaded,()=>true)");
  assert.equal(f.calls.length,2);assert.equal(f.loaded.marketPerformance.status,"ready");
  const bad=fixture({fetcher:async()=>{throw Error("offline")},timers:{setTimeout:(fn,ms)=>setTimeout(fn,ms===800?0:ms)}});
  await bad.run("refreshNextDayMarketStatistics(fixtureLoaded,()=>true)");
  assert.equal(bad.calls.length,2);assert.equal(bad.loaded.marketPerformance.status,"unavailable");
  assert.match(bad.run("nextDayRetryMarkup(fixtureLoaded.marketPerformance,'retry-test')"),/重试/);
});

test("late responses from a superseded load cannot repaint or replace current state",async()=>{
  let resolve;
  const f=fixture({fetcher:async(_u,_o,bytes)=>{await new Promise(r=>resolve=r);return {ok:true,arrayBuffer:async()=>bytes}}});
  const pending=f.run("refreshProfitNextDayStatistics(fixtureLoaded,fixtureActive)");
  await new Promise(r=>setTimeout(r,0));
  f.run("state.currentCompactStatisticsWindow={};");resolve();await pending;
  assert.equal(f.loaded.profitNextDay.status,"loading");assert.equal(f.context.profitRenders,undefined);
});

test("incorrect current activation cannot consume another model's summary",async()=>{
  const f=fixture();f.active.indexSha256="9".repeat(64);
  await f.run("refreshProfitNextDayStatistics(fixtureLoaded,fixtureActive)");
  assert.equal(f.loaded.profitNextDay.status,"unavailable");assert.equal(f.calls.length,0);
});

test("a missing candidate binding is allowed only for an explicitly unavailable profit section",()=>{
  const f=fixture();
  f.payload.profit={status:"UNAVAILABLE",reason:"candidate index unavailable"};
  f.payload.bindings.candidate_index_sha256=null;f.payload.bindings.candidate_activation_sha256=null;
  delete f.revision.candidate_profit_index_sha256;delete f.revision.candidate_profit_activation_sha256;
  f.context.testPayload=f.payload;
  let result=f.run("validateNextDayStatistics(testPayload,fixtureRevision,fixtureLoaded)");
  assert.equal(result.promotion.status,"ready");assert.equal(result.profit.status,"unavailable");
  f.payload.profit={status:"READY",as_of_date:"20261106",cohorts:[1,2].map(r=>cohort(r,true))};
  assert.throws(()=>f.run("validateNextDayStatistics(testPayload,fixtureRevision,fixtureLoaded)"),/指纹/);
});

test("a missing promotion source cannot poison an independently verified profit section",()=>{
  const f=fixture();f.payload.promotion={status:"UNAVAILABLE",reason:"promotion unavailable"};
  f.payload.bindings.primary_rows_sha256=null;f.loaded.payload.source_files=[];f.context.testPayload=f.payload;
  const result=f.run("validateNextDayStatistics(testPayload,fixtureRevision,fixtureLoaded)");
  assert.equal(result.promotion.status,"unavailable");assert.equal(result.profit.status,"ready");
});

test("stalled transport is aborted within the per-attempt deadline and remains bounded",async()=>{
  const f=fixture({timers:{setTimeout:(fn,ms)=>setTimeout(fn,ms===30000?2:0)},
    fetcher:async(_url,options)=>new Promise((_resolve,reject)=>options.signal.addEventListener("abort",()=>{const e=new Error("aborted");e.name="AbortError";reject(e)}))});
  await f.run("refreshNextDayMarketStatistics(fixtureLoaded,()=>true)");
  assert.equal(f.calls.length,2);assert.ok(f.calls.every(call=>call.options.signal.aborted));
  assert.equal(f.loaded.marketPerformance.status,"unavailable");assert.match(f.loaded.marketPerformance.reason,/超时/);
});

// The published formal viewer is assembled *after* the immutable template check.
// Exercise that projection with a real frozen roster, never a synthetic zero bar.
const root=path.join(__dirname,"..");
const projected=require("node:child_process").execFileSync("python3",["-B","-c",[
  "from pathlib import Path",
  "from scripts.rc25.daily_ranking import daily_ranking",
  "from scripts.dc20_exit.ui import attach",
  "page=daily_ranking(Path('decision.html').read_text(encoding='utf8'))",
  "print(attach(page,'formal',{'side':'formal','version':1,'start':'20261217','days':{'20261217':{}}}))"
].join("\n")],{cwd:root,encoding:"utf8",maxBuffer:3000000});
const formalScript=projected.match(/<script>([\s\S]*?)<\/script>/)[1].replace("initialize(false).catch(showError);","");
function formalBoard(day="20261221") {
  const f=fixture({script:formalScript});
  const c=JSON.parse(fs.readFileSync(path.join(root,"outputs/decision","three_rank_top10_"+day+".json")));
  f.context.board={signal_date:c.signal_date,exec_date:c.exec_date,exit_date:c.exit_date,three_rank:c};
  f.context.readQuote=file=>{
    f.calls.push(file);
    return fs.readFileSync(path.join(root,file));
  };
  f.context.queueMicrotask=()=>{};
  f.run("Date.now=()=>Date.parse('2026-12-22T21:00:00+08:00'); fetchPublishedBytes=readQuote");
  return f;
}

test("formal D 12/21: a suspended member leaves seven T results intact and no fabricated exit",async()=>{
  const f=formalBoard();
  await f.run("refreshCurrentThreeRankTTruth(board)");
  const q=f.run("state.currentThreeRankTTruth");
  assert.equal(q.status,"PARTIAL");assert.equal(q.rows.length,8);
  assert.equal(q.rows.filter(r=>r.continuation_limit_up_hit===1).length,2);
  assert.equal(q.rows.filter(r=>r.continuation_limit_up_hit===0).length,5);
  const cells=f.run(`board.three_rank.rows.map(({ts_code})=>{
    const row=threeRankRowTruth(board.three_rank,ts_code,state.currentThreeRankTTruth,null);
    return dailyQuoteCells({ts_code,...row},board.three_rank);
  })`);
  assert.equal(cells.filter(c=>c.includes("%")).length,7);
  assert.match(cells[0],/晋级涨停[\s\S]*\+10\.04%/);
  assert.match(cells[7],/未晋级[\s\S]*\+2\.90%/);
  assert.match(cells[6],/1225737099\.PDF[^>]*>停牌<\/a>[\s\S]*>—<\/td>/);
  const view=f.run(`dc20Exit("20261221","20261222","20261223",
    [["603360.SH","百傲化学",1,null,"",true],["002724.SZ","海洋王",2,null,"",false]])`);
  assert.match(view.cell("603360.SH"),/不适用/);assert.match(view.net("603360.SH"),/停牌未买入/);
  assert.match(view.cell("002724.SZ"),/待晚间更新/);
});

test("formal: pre-close and wrong-date files cannot leak results into the list",async()=>{
  const f=formalBoard("20261222");
  assert.equal((await f.run("loadCurrentThreeRankTTruth(board)")).status,"PENDING_T");
  assert.equal(f.calls.length,0);
  f.run("Date.now=()=>Date.parse('2026-12-23T14:59:59+08:00')");
  assert.equal((await f.run("loadCurrentThreeRankTTruth(board)")).status,"PENDING_T_CLOSE");
  assert.equal(f.calls.length,0);
  f.run("Date.now=()=>Date.parse('2026-12-23T15:00:00+08:00'); fetchPublishedBytes=p=>readQuote(p.replace('20261223','20261222'))");
  await assert.rejects(f.run("loadCurrentThreeRankTTruth(board)"),/日期与冻结exec_date不一致/);
});

test("formal: absent, repeated, invalid and disputed quotes stay local to the affected cells",()=>{
  const f=formalBoard();
  const get=f.run("resolveDailyQuotes");
  const bars=["A","A","B","C","D","E","F"].map(ts_code=>({ts_code,close:"11",pre_close:"10"}));
  bars[2].close="0";bars[3].pre_close="";
  const limits=["A","B","C","D","D","F"].map(ts_code=>({ts_code,up_limit:"11"}));
  const rows=get(["A","B","C","D","E","F","603360.SH"],"20261223",bars,limits);
  assert.deepEqual(copy(rows.map(r=>r.continuation_limit_up_hit)),[null,null,1,null,null,1,null]);
  assert.deepEqual(copy(rows.map(r=>r.t_close_change!=null)),[false,false,false,true,true,true,false]);
  assert.equal(rows[6].suspension_notice,undefined);
  const quotes={status:"PARTIAL",rows};
  const observed={status:"READY",rows:[{ts_code:"C",continuation_limit_up_hit:0,actual_net_return:.1},
    {ts_code:"F",continuation_limit_up_hit:1,actual_net_return:.2}]};
  f.run("checkDailyQuoteAgreement")(quotes,observed);
  assert.equal(quotes.rows[2].validation_status,"INVALID_T_TRUTH");
  assert.equal(observed.rows[0].actual_net_return,null);
  assert.equal(observed.rows[1].actual_net_return,.2);
  assert.equal(quotes.rows[5].continuation_limit_up_hit,1);
});
