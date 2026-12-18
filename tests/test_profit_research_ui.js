// Dependency-free DOM smoke/regression tests for the published research page.
// Run with: node tests/test_profit_research_ui.js
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const {createHash,webcrypto} = require('node:crypto');
const html = fs.readFileSync(path.join(__dirname, '../outputs/decision/profit_research/index.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1].replace(/\binit\(\);\s*$/, '');

function page(dataset) {
  const elements = new Map();
  const document = {getElementById(id) {
    if (!elements.has(id)) elements.set(id, {innerHTML: '', textContent: '', value: '', disabled: false,
      setAttribute() {}, querySelectorAll() {return [];}});
    return elements.get(id);
  }};
  const context = vm.createContext({document});
  vm.runInContext(script, context);
  context.fixture = dataset;
  vm.runInContext('data=fixture', context);
  return {elements, context, run: code => vm.runInContext(code, context), get: id => document.getElementById(id)};
}
function record(date, code, profitRank, promotionRank=1) {
  return {signal_date:date, ts_code:code, name:code, profit_rank:profitRank, promotion_rank:promotionRank,
    score:0.01, profit_eligible:true, feature_snapshot_present:true, training_pair_ready:true,
    provenance:'FORMAL_FROZEN_REFERENCE', features:{ret_2d:0.21},
    outcome:{status:'SETTLED_1000_LIMIT_HOLD_MINUTE_PROXY',proxy_fill:1,net_return:0.02},
    research_extensions:{values:{minute_realized_vol:null},missing_reasons:{minute_realized_vol:'NOT_COLLECTED'}}};
}
function fixture() {
  return {days:[{date:'20260929',records:[record('20260929','older',1)]},
    {date:'20260930',records:[record('20260930','profit-second',2,1),record('20260930','profit-first',1,2),record('20260930','unranked',null,3)]}],
    training_gate:{mature_days:9}, issues:[], research_data_quality:{complete_core_extension_days:11,
      mature_extended_training_days:9,fields:[{key:'minute_realized_vol',definition:'分钟波动',unit:'比例'}]}};
}

test('legacy datasets render with honest unknown admission, not assumed zero', () => {
  const p=page(fixture());p.run('render()');
  assert.match(p.get('quality').innerHTML,/训练准入尚未登记/);
  assert.match(p.get('comparisonContent').innerHTML,/尚未生成/);
  assert.match(p.get('extensionQuality').innerHTML,/尚未采集/);
});
test('default date is latest and each evidence page contains one D date', () => {
  const p=page(fixture());p.run('render()');
  assert.match(p.get('selected').textContent,/D 2026-09-30/);
  assert.doesNotMatch(p.get('rows').innerHTML,/older/);
  assert.equal(p.get('nextPage').disabled,true);
  p.run('moveDay(-1)');
  assert.match(p.get('rows').innerHTML,/older/);
  assert.doesNotMatch(p.get('rows').innerHTML,/profit-first/);
  assert.equal(p.get('prevPage').disabled,true);
});
test('profit ascending remains the default, with missing rank last', () => {
  const p=page(fixture());p.run('render()');const rows=p.get('rows').innerHTML;
  assert.ok(rows.indexOf('profit-first')<rows.indexOf('profit-second'));
  assert.ok(rows.indexOf('profit-second')<rows.indexOf('unranked'));
  assert.match(rows,/rank-badge promotion/);assert.match(rows,/rank-badge profit/);
});
test('global filters and evidence search keep their existing scopes', () => {
  const p=page(fixture());p.run('render()');const ranks=p.get('ranks').innerHTML;
  p.get('stockSearch').value='profit-first';p.run('renderRows(choose())');
  assert.match(p.get('selected').textContent,/匹配 1 \/ 3/);
  assert.equal(p.get('ranks').innerHTML,ranks);
  p.get('to').value='2026-09-29';p.run('render()');
  assert.match(p.get('selected').textContent,/D 2026-09-29/);
});
function rankCells(p) {
  return [...p.get('ranks').innerHTML.matchAll(/<tr>([\s\S]*?)<\/tr>/g)]
    .map(row=>[...row[1].matchAll(/<td>(.*?)<\/td>/g)].map(cell=>cell[1]));
}
function budgetFor(f,fen){
  f.start_date='20260914';f.as_of_date=f.days.at(-1).date;
  return {schema_version:'dc20_ridge_budget_v1',dataset_sha256:'a'.repeat(64),as_of_date:f.as_of_date,
    per_trade_budget:100000,cost_rate:0.0045,trades:f.days.flatMap(day=>day.records)
      .filter(r=>Object.hasOwn(fen,r.ts_code)).map(r=>({
        signal_date:r.signal_date,ts_code:r.ts_code,rank:r.profit_rank,net_fen:fen[r.ts_code],
        status:fen[r.ts_code]===null?'CORPORATE_ACTION_UNVERIFIED':'CLOSED'}))};
}
function budgetPage(f,fen){
  const p=page(f);p.context.budget=budgetFor(f,fen);
  p.run("rankBudget=bindRankBudget(data,'a'.repeat(64),budget);render()");
  return p;
}
test('Ridge ranks use verified net fen for totals and both extremes, keeping proxy rates', () => {
  assert.match(html,/<th>中位收益<\/th><th>10 万\/注累计收益（元）<\/th><th>最差单笔（元）<\/th><th>最强单笔（元）<\/th>/);
  const f=fixture();
  f.days[0].records[0].outcome.net_return=0.023456789;
  f.days[1].records[1].outcome.net_return=-0.01;
  f.days[1].records[0].outcome.net_return=-0.03456789;
  f.days[0].records.push(record('20260929','tenth',10));
  const p=budgetPage(f,{older:229513,'profit-first':-98765,'profit-second':-337924,tenth:194005});
  const rows=rankCells(p);
  assert.equal(rows.length,10);
  assert.ok(rows.every(cells=>cells.length===9));
  assert.deepEqual(rows[0].slice(6),['<span class="pos">+1,307.48</span>',
    '<span class="neg">-987.65</span>','<span class="pos">+2,295.13</span>']);
  assert.deepEqual(rows[1].slice(6),['<span class="neg">-3,379.24</span>',
    '<span class="neg">-3,379.24</span>','<span class="neg">-3,379.24</span>']);
  assert.equal(rows[9][6],'<span class="pos">+1,940.05</span>');
  p.get('from').value='2026-09-30';p.run('render()');
  assert.equal(rankCells(p)[0][6],'<span class="neg">-987.65</span>');
  assert.equal(rankCells(p)[0][8],'<span class="neg">-987.65</span>');
  assert.deepEqual(rankCells(p)[9].slice(6),['—','—','—']);
});
test('Cash extremes follow ledger amounts even when return order differs', () => {
  const f=fixture();
  f.days[0].records[0].outcome.net_return=0.021;
  f.days[1].records[1].outcome.net_return=0.020;
  const p=budgetPage(f,{older:195300,'profit-first':199200,'profit-second':100});
  assert.deepEqual(rankCells(p)[0].slice(6),['<span class="pos">+3,945.00</span>',
    '<span class="pos">+1,953.00</span>','<span class="pos">+1,992.00</span>']);
});
test('unfilled, pending and missing returns are excluded while a settled zero stays neutral', () => {
  const f=fixture();
  f.days[0].records[0].outcome={status:'NO_FILL_CAPACITY',proxy_fill:0,net_return:0};
  f.days[1].records[1].training_pair_ready=false;
  f.days[1].records[1].outcome.status='PENDING_T1';
  f.days[1].records[0].outcome.net_return=0;
  const missing=record('20260929','missing',3);
  missing.outcome.net_return=null;
  f.days[0].records.push(missing);
  const p=budgetPage(f,{'profit-second':0});
  const rows=rankCells(p);
  assert.deepEqual(rows[0].slice(1),['2','0','—','—','—','—','—','—']);
  assert.deepEqual(rows[1].slice(6),Array(3).fill('<span class="">0.00</span>'));
  assert.deepEqual(rows[2].slice(6),['—','—','—']);
});
test('partial settlement has no count subtitle and missing money is never treated as zero', () => {
  const f=fixture(), fen={'002929.SZ':null};
  f.days=Array.from({length:26},(_,i)=>{
    const date='202610'+String(i+1).padStart(2,'0'), code=i===19?'002929.SZ':'stock'+i;
    if(i!==19)fen[code]=-12345;
    return {date,records:[record(date,code,8)]};
  });
  const p=budgetPage(f,fen);
  assert.equal(rankCells(p)[7][2],'26');
  assert.deepEqual(rankCells(p)[7].slice(6),['<span class="neg">-3,086.25</span>',
    '<span class="neg">-123.45</span>','<span class="neg">-123.45</span>']);
  assert.doesNotMatch(p.get('ranks').innerHTML,/已计/);
  assert.equal(p.get('rankBudgetStatus').textContent,'');
  assert.equal(p.get('rankBudgetStatus').innerHTML,'');
  p.get('to').value='2026-10-19';p.run('render()');
  assert.equal(p.get('rankBudgetStatus').textContent,'');
  assert.doesNotMatch(rankCells(p)[7][6],/已计/);
  p.get('from').value=p.get('to').value='2026-10-20';p.run('render()');
  assert.deepEqual(rankCells(p)[7].slice(6),['—','—','—']);
  assert.match(rankCells(p)[7][4],/2\.00%/);
});
test('unverified amounts stay out of totals without showing per-stock notices',()=>{
  const f=fixture(),p=page(f);
  const b=budgetFor(f,{older:null,'profit-first':15000,'profit-second':5000});
  b.trades[0].status='PENDING_CHECK';
  p.context.budget=b;
  p.run("rankBudget=bindRankBudget(data,'a'.repeat(64),budget);render()");
  assert.deepEqual(rankCells(p)[0].slice(6),Array(3).fill('<span class="pos">+150.00</span>'));
  assert.equal(p.get('rankBudgetStatus').textContent,'');
  assert.equal(p.get('rankBudgetStatus').innerHTML,'');
});
test('budget must account for every settled observation once with matching identity and valid fen', () => {
  const f=fixture(),p=page(f);
  for(const change of [
    b=>b.trades.pop(),b=>b.trades.push(b.trades[0]),b=>b.trades[0].rank=3,
    b=>b.trades[0].ts_code='different',b=>b.trades[0].signal_date='20260915',
    b=>b.trades[0].net_fen=0.1,b=>b.trades[0].net_fen=null,b=>b.trades[0].status='CORPORATE_ACTION_UNVERIFIED',
    b=>b.per_trade_budget=90000,b=>b.cost_rate=0,b=>b.as_of_date='20260929',b=>b.schema_version='new'
  ]){
    const b=budgetFor(f,{older:125,'profit-first':-44,'profit-second':68});
    change(b);p.context.budget=b;
    assert.throws(()=>p.run("bindRankBudget(data,'a'.repeat(64),budget)"));
  }
});
test('only a SHA-bound current publication supplies amounts, even if date filtering changes while loading', async () => {
  const f=fixture(),p=page(f);
  const budget=budgetFor(f,{older:125,'profit-first':-44,'profit-second':68});
  const pointer={sha256:budget.dataset_sha256,as_of_date:f.as_of_date};
  const pub={mode:'main_pipeline',source_head_sha:'b'.repeat(40),run_id:42,published_at_utc:'2026-09-30T13:00:00Z'};
  const account={schema_version:'dc20_top1_realized_paper_account_v1',start_signal_date:f.start_date,
    as_of_date:f.as_of_date,per_trade_budget:100000,cost_rate:0.0045,publication:pub,research_budget:budget};
  const path='outputs/decision/profit_paper_account/account.json';
  const rev={repository:'njedu2023-prog/DC20',branch:'main',head_sha:pub.source_head_sha,run_id:42,
    profit_paper_account_producer_run_id:42,profit_paper_account_updated_at:pub.published_at_utc,
    profit_paper_account_url:path,profit_paper_account_as_of_date:f.as_of_date};
  let body;
  const publish=()=>{
    body=new TextEncoder().encode(JSON.stringify(account));
    rev.profit_paper_account_sha256=createHash('sha256').update(body).digest('hex');
  };
  publish();
  Object.assign(p.context,{pointer,crypto:webcrypto,TextDecoder,fetch:async url=>
    url.startsWith('../../../revision')?{ok:true,json:async()=>rev}:
    {ok:url.startsWith('../../../'+path+'?v='+rev.profit_paper_account_sha256),arrayBuffer:async()=>body.buffer}});
  p.run('render()');
  assert.deepEqual(rankCells(p)[0].slice(6),['—','—','—']);
  const loading=p.run('loadRankBudget(pointer)');
  p.get('to').value='2026-09-29';
  await loading;
  assert.equal(rankCells(p)[0][6],'<span class="pos">+1.25</span>');
  for(const tamper of [
    ()=>{rev.profit_paper_account_sha256='c'.repeat(64);},
    ()=>{rev.profit_paper_account_producer_run_id=43;},
    ()=>{budget.dataset_sha256='d'.repeat(64);publish();}
  ]){
    publish();rev.profit_paper_account_producer_run_id=42;tamper();
    await p.run('loadRankBudget(pointer)');
    assert.match(p.get('rankBudgetStatus').textContent,/累计和单笔金额暂不可用/);
    assert.deepEqual(rankCells(p)[0].slice(6),['—','—','—']);
    assert.match(rankCells(p)[0][4],/2\.00%/);
  }
});
test('all three milestones remain horizontal and have progress semantics', () => {
  const p=page(fixture());p.run('render()');const gate=p.get('gate').innerHTML;
  assert.equal((gate.match(/role="progressbar"/g)||[]).length,3);
  for(const n of [60,120,250]) assert.match(gate,new RegExp('aria-valuemax="'+n+'"'));
  assert.match(html,/#gate\{display:grid;grid-template-columns:repeat\(3,minmax\(0,1fr\)\)/);
});
test('readiness and enrichment show separate explicit scopes', () => {
  const f=fixture();f.research_data_quality.readiness={feature_complete_days:8,label_complete_days:7,training_admitted_days:0,reason:'时点核验未完成'};
  f.research_data_quality.enrichment={records_enriched:3,minute_complete_records:2,last_seal_recovered_records:1,historical_backfill_records:3,independently_verified_records:0};
  const p=page(f);p.run('render()');const q=p.get('quality').innerHTML;
  assert.match(q,/所选区间/);assert.match(q,/全历史/);assert.match(q,/训练准入<\/small><strong>0/);
  assert.match(q,/分钟完整 2/);assert.match(q,/历史补采不冒充盘前冻结/);
});
test('missing reasons are grouped and untrusted text is escaped', () => {
  const p=page(fixture());p.context.entries=[{value:null,reason:'INCOMPLETE_MINUTE_SESSION'},{value:null,reason:'INCOMPLETE_MINUTE_SESSION'},{value:null,reason:'<img src=x>'},{value:0,reason:null}];
  const h=p.run('reasonDetails(entries,0)');assert.match(h,/分钟交易时段不完整 · 2条/);
  assert.match(h,/&lt;img src=x&gt;/);assert.doesNotMatch(h,/<img/);
});
test('individual evidence distinguishes backfills and preserves provenance', () => {
  const f=fixture();f.days[1].records[0].research_enrichment={payload:{rule_version:'minutes-v1',field_sources:{minute_realized_vol:{collection_kind:'HISTORICAL_BACKFILL',observed_at_utc:'2026-10-04T00:00:00Z'}}}};
  const p=page(f);p.run('render()');const rows=p.get('rows').innerHTML;
  assert.match(rows,/包含历史补采/);assert.match(rows,/minutes-v1/);assert.match(rows,/2026-10-04T00:00:00Z/);
  assert.match(rows,/不改变原冻结输入/);
});
test('comparison is collapsed, all-history and explicitly exploratory', () => {
  const f=fixture();f.research_comparison={status:'EXPLORATORY_INSUFFICIENT_DAYS',counts:{eligible_days:9,excluded_days:3,eligible_candidates:75},strategies:[{label:'盈利前2',observed_days:9,mean_daily_slot_return:0.02,filled_trades:14,selected_slots:18,mean_filled_trade_net_return:0.03,trade_win_rate:0.6}],comparisons:[{label:'盈利前2 vs 晋级前2',paired_days:9,mean_daily_difference:0.01,positive_difference_days:6,bootstrap:{status:'INSUFFICIENT_DAYS',lower:null,upper:null}}]};
  const p=page(f);p.run('render()');const c=p.get('comparisonContent').innerHTML;
  assert.match(html,/<section id="comparison"><details class="fold">/);
  assert.match(c,/样本不足/);assert.match(c,/\+1\.00 个百分点/);
  assert.match(c,/不随上方筛选变化/);assert.match(c,/未成交不补位/);assert.match(c,/暂不展示/);
});
test('no-fill stays non-trade in evidence, never masquerades as zero return', () => {
  const f=fixture();f.days[1].records[0].outcome={status:'NO_FILL_CAPACITY',proxy_fill:0,net_return:null};
  const p=page(f);p.get('stockSearch').value='profit-second';p.run('render()');const rows=p.get('rows').innerHTML;
  assert.match(rows,/未买入，不计成交收益/);assert.doesNotMatch(rows,/0\.00%/);
});

function operationsFixture() {
  return {schema_version:'dc20_research_operation_v1',receipt_count:5,natural_receipt_count:1,
    controlled_receipt_count:2,replay_receipt_count:2,natural_new_d_evidence_days:['20261008'],
    status:'OVERDUE_COLLECTION_GAP',training_admitted_days:0,training_allowed:false,errors:[],
    private_storage:{status:'NOT_CONFIGURED',independently_verified:false,expected_hashes:null,covered_hashes:null},
    latest_receipt:{observed_at_utc:'2026-10-09T00:00:00+00:00',
      run_context:{event_name:'workflow_dispatch',trigger_class:'CONTROLLED_TRIGGER',run_id:'12345'},
      natural_evidence_status:'CONTROLLED_RUN_NOT_NATURAL_EVIDENCE',counts:{overdue_gap_days:1},
      latest_closed_d:{signal_date:'20261008',exec_date:'20261009'}}};
}
test('legacy operations summary stays unknown instead of claiming success or failure', () => {
  const p=page(fixture());p.run('render()');
  assert.equal(p.get('operationsSummary').textContent,'验收未登记 · 原文状态未知');
  assert.match(p.get('operationsContent').innerHTML,/未登记不等于运行失败/);
  assert.doesNotMatch(p.get('operationsContent').innerHTML,/strong>0/);
  assert.match(html,/<section id="operations"><details class="fold">/);
});
test('operations distinguish natural days, controlled runs, replay and overdue gaps', () => {
  const f=fixture();f.operations_summary=operationsFixture();const p=page(f);p.run('render()');
  const o=p.get('operationsContent').innerHTML;
  assert.match(p.get('operationsSummary').textContent,/自然新采集 1 日/);
  assert.match(o,/自然新采集<\/small><strong>1/);
  assert.match(o,/受控验证<\/small><strong>2/);
  assert.match(o,/自然旧数据重放<\/small><strong>2/);
  assert.match(o,/按时采集缺口<\/small><strong>1/);
  assert.match(o,/受控验证，不算自然新采集/);
  assert.match(o,/不含正常待结算/);assert.match(o,/训练准入仍为 0 日/);
  assert.match(o,/actions\/runs\/12345/);
});
test('private original storage NOT_CONFIGURED is visible even while panel is collapsed', () => {
  const f=fixture();f.operations_summary=operationsFixture();const p=page(f);p.run('render()');
  assert.match(p.get('operationsSummary').textContent,/原文未配置/);
  assert.match(p.get('operationsContent').innerHTML,/尚未建立私有云原文留存/);
  assert.match(p.get('operationsContent').innerHTML,/哈希和补采摘要不能代替原文/);
});
test('reported complete storage does not turn into independently verified retention', () => {
  const f=fixture();f.operations_summary=operationsFixture();
  f.operations_summary.private_storage={status:'CONFIGURED_UNVERIFIED',reported_status:'REPORTED_COMPLETE',expected_hashes:101,covered_hashes:101,independently_verified:false};
  const p=page(f);p.run('render()');const o=p.get('operationsContent').innerHTML;
  assert.match(p.get('operationsSummary').textContent,/原文留存待核验/);
  assert.match(o,/尚未独立核验，不能视作完成/);
  assert.match(o,/来源声明覆盖 101 \/ 101 个哈希/);
});
test('missing counts are unknown and operation evidence remains all-history', () => {
  const f=fixture();f.operations_summary=operationsFixture();
  delete f.operations_summary.controlled_receipt_count;delete f.operations_summary.replay_receipt_count;
  f.operations_summary.latest_receipt=null;
  const p=page(f);p.run('render()');const before=p.get('operationsContent').innerHTML;
  assert.match(before,/受控验证<\/small><strong>—/);
  assert.match(before,/按时采集缺口<\/small><strong>—/);
  p.get('to').value='2026-09-29';p.run('render()');assert.equal(p.get('operationsContent').innerHTML,before);
});
test('untrusted receipt values and unknown schemas cannot inject links or success', () => {
  const f=fixture();f.operations_summary=operationsFixture();
  f.operations_summary.errors=['<img src=x onerror=alert(1)>'];
  f.operations_summary.status='ACCEPTANCE_FAILED';
  f.operations_summary.latest_receipt.run_context.run_id='123"><script>bad</script>';
  const p=page(f);p.run('render()');const o=p.get('operationsContent').innerHTML;
  assert.match(p.get('operationsSummary').textContent,/验收未通过/);
  assert.match(o,/&lt;img/);assert.doesNotMatch(o,/<img|<script|actions\/runs/);
  p.run('data.operations_summary.schema_version="future_version";render()');
  assert.match(p.get('operationsSummary').textContent,/验收未登记/);
});
