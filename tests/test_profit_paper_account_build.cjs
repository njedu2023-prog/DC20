'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
const {materialize, verifyPublic, safeRelative, parseArgs, ACCOUNT_PATH, SUMMARY_PATH, WINDOW_PATH} = require('../scripts/build_profit_paper_account.cjs');
const SOURCE = path.resolve(__dirname,'../decision.html');
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const rawJson = value => Buffer.from(JSON.stringify(value,null,2)+'\n');
const dates = ['20260914','20260915','20260916','20260917','20260918','20260921','20260922','20260923','20260924','20260928','20260929','20260930','20261008','20261009','20261012','20261013','20261014','20261015','20261016','20261019','20261020','20261021','20261022','20261023','20261026'];
const canonical = value => {
  if (Array.isArray(value)) return '['+value.map(canonical).join(',')+']';
  if (value && typeof value === 'object') return '{'+Object.keys(value).sort().map(key=>canonical(key)+':'+canonical(value[key])).join(',')+'}';
  return JSON.stringify(value).replace(/[\u007f-\uffff]/g, c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'));
};
async function fixture(t, asOf = '20261021', includeTenth = false) {
  const root = await fs.realpath(await fs.mkdtemp(path.join(os.tmpdir(),'dc20-account-build-test-')));
  t.after(()=>fs.rm(root,{recursive:true,force:true}));
  const write = async (relative,bytes) => {const target=path.join(root,relative);await fs.mkdir(path.dirname(target),{recursive:true});await fs.writeFile(target,bytes);return hash(bytes);};
  const writeJson = (relative,value)=>write(relative,rawJson(value));
  const html = await fs.readFile(SOURCE);
  await write('index.html',html); await write('decision.html',html);
  const used = dates.filter(date=>date<=asOf), model='a'.repeat(64), activation='test-activation';
  const calendar = Buffer.from('cal_date,is_open\n'+dates.map(date=>date+',1').join('\n')+'\n');
  const calendarSha = await write('data/market/trade_cal_sse.csv',calendar);
  const summary = {as_of_date:asOf,activation_id:activation,model_canonical_sha256:model,
    calendar_sha256:calendarSha,signal_dates:used,published_signal_dates:used,missing_signal_dates:[],
    round_trip_cost_rate:0.0045,coverage_complete:true,groups:{candidate_top1:{daily_sequence:[]},candidate_top2:{daily_sequence:[]}}};
  const index={schema_version:'dc20_candidate_formal_profit_index_v1',activation_id:activation,model_canonical_sha256:model,days:[]};
  const sourceFiles=[{path:'data/market/trade_cal_sse.csv',sha256:calendarSha}];
  for (const date of used) {
    const position=dates.indexOf(date), entry=dates[position+1]||'20261027', exit=dates[position+2]||'20261028';
    const filled = (date === '20260914' || date === '20261019') && exit <= asOf;
    const slots=[1,2].map(rank=>({slot:rank,ts_code:`00000${rank}.SZ`,candidate_rank:rank,candidate_score:0.5,promotion_rank:rank}));
    const day={schema_version:'dc20_candidate_formal_profit_day_v1',signal_date:date,exec_date:entry,exit_date:exit,
      activation_id:activation,model_canonical_sha256:model,snapshot_file_sha256:'b'.repeat(64),candidate_slots:slots,
      rows:slots.map(slot=>({...slot,name:slot.slot===1?'平安银行':'万科A'}))};
    if (includeTenth && !position) day.rows.push({candidate_rank:10,ts_code:"000010.SZ",name:"第十名"});
    const relative=`outputs/decision/candidate_profit_v1/day_${date}.json`;
    const daySha=await writeJson(relative,day);
    index.days.push({signal_date:date,path:relative,sha256:daySha,snapshot_file_sha256:day.snapshot_file_sha256});
    for (const slot of slots) summary.groups[`candidate_top${slot.slot}`].daily_sequence.push({...slot,
      signal_date:date,exec_date:entry,exit_date:exit,snapshot_file_sha256:day.snapshot_file_sha256,
      formal_projection_sha256:hash(canonical(day)),status:filled?'SETTLED_1000_LIMIT_HOLD_MINUTE_PROXY':'NO_FILL_OPENING_LIMIT_UP_UNCONFIRMED',
      proxy_fill:filled?1:0,entry_price:filled?10:null,exit_price:filled?11:null,
      actual_exit_date:filled?exit:null,actual_exit_time:filled?`${exit.slice(0,4)}-${exit.slice(4,6)}-${exit.slice(6)}T10:00:00+08:00`:null,
      slot_net_return:filled?0.1-0.0045:0});
    const dailyPath=`data/market/raw/2026/${date}/daily.csv`;
    sourceFiles.push({path:dailyPath,sha256:await write(dailyPath,Buffer.from(`ts_code,trade_date,open,close,pre_close\n000001.SZ,${date},10,10,10\n000002.SZ,${date},10,10,10\n000010.SZ,${date},36.30,36.30,36.30\n`))});
  }
  const window={report_signal_date:asOf,source_files:sourceFiles};
  const revision={repository:'njedu2023-prog/DC20',branch:'main',head_sha:'c'.repeat(40),run_id:123,
    published_at_utc:'2026-10-21T12:00:00Z',primary_d_signal_date:asOf,
    candidate_profit_summary_url:SUMMARY_PATH,candidate_profit_summary_sha256:await writeJson(SUMMARY_PATH,summary),
    candidate_profit_index_url:'outputs/decision/candidate_profit_v1/index.json',
    candidate_profit_index_sha256:await writeJson('outputs/decision/candidate_profit_v1/index.json',index),
    compact_statistics_window_url:WINDOW_PATH,compact_statistics_window_sha256:await writeJson(WINDOW_PATH,window)};
  await writeJson('revision.json',revision);
  return {root,summary,index,window,revision,write,writeJson,
    build:()=>materialize({siteRoot:root,sourceHtml:SOURCE}),
    account:async()=>JSON.parse(await fs.readFile(path.join(root,ACCOUNT_PATH),'utf8')),
    updateWindow:async()=>{revision.compact_statistics_window_sha256=await writeJson(WINDOW_PATH,window);await writeJson('revision.json',revision);}};
}

test('build binds published account to same revision, engine, ledger, calendar and company names',async t=>{
  const f=await fixture(t), beforeSummary=await fs.readFile(path.join(f.root,SUMMARY_PATH));
  const out=await f.build(), account=await f.account();
  assert.equal(out.status,'built'); assert.equal(out.profit_paper_account_as_of_date,'20261021');
  assert.equal(account.publication.source_head_sha,f.revision.head_sha); assert.equal(account.publication.run_id,123);
  assert.equal(account.publication.published_at_utc,f.revision.published_at_utc);
  assert.equal(account.data_bindings.engine_sha256,hash(await fs.readFile(require.resolve('../scripts/top1_realized_paper_account.cjs'))));
  assert.equal(account.data_bindings.index_sha256,f.revision.candidate_profit_index_sha256);
  assert.equal(account.trades[0].name,'平安银行');
  assert.equal(account.trades[0].signal_date,'20260914');
  assert.equal(account.per_trade_budget,100000);assert.equal(account.start_signal_date,'20260914');
  assert.ok(account.trades.every(row=>row.rank===1));
  assert.deepEqual(account.metrics,{cumulative_pnl:18909,max_profit:9454.5,max_loss:null});
  assert.equal(account.closed_trades,2);
  const revision=JSON.parse(await fs.readFile(path.join(f.root,'revision.json'),'utf8'));
  assert.equal(revision.profit_paper_account_sha256,hash(await fs.readFile(path.join(f.root,ACCOUNT_PATH))));
  assert.equal(revision.profit_paper_account_last_valid_date,'20261021');
  assert.equal(revision.profit_paper_account_updated_at,f.revision.published_at_utc);
  assert.deepEqual(await fs.readFile(path.join(f.root,SUMMARY_PATH)),beforeSummary);
});
test('same-day rerun is byte-identical and does not append or double funds',async t=>{
  const f=await fixture(t);await f.build();
  const account=await fs.readFile(path.join(f.root,ACCOUNT_PATH)),revision=await fs.readFile(path.join(f.root,'revision.json'));
  await f.build();assert.deepEqual(await fs.readFile(path.join(f.root,ACCOUNT_PATH)),account);
  assert.deepEqual(await fs.readFile(path.join(f.root,'revision.json')),revision);
});
test('empty realized sample starts at the first D, with no defined winning or losing trade',async t=>{
  const f=await fixture(t,'20260914');
  await f.build();const account=await f.account();
  assert.equal(account.start_signal_date,'20260914');assert.equal(account.as_of_date,'20260914');
  assert.equal(account.last_exit_date,null);assert.equal(account.closed_trades,0);
  assert.deepEqual(account.metrics,{cumulative_pnl:0,max_profit:null,max_loss:null});
  assert.ok(account.data_bindings.source_files.every(row=>!row.path.includes('/raw/')));
});
test('top1 uses September historical freezes and ignores unrelated holding periods and top2 outcomes',async t=>{
  const f=await fixture(t);
  await f.write('data/market/raw/2026/20260917/daily.csv',Buffer.from('unrelated market bytes'));
  delete f.summary.groups.candidate_top2;
  f.revision.candidate_profit_summary_sha256=await f.writeJson(SUMMARY_PATH,f.summary);
  await f.writeJson('revision.json',f.revision);
  await f.build();const account=await f.account();
  assert.equal(account.closed_trades,2);assert.equal(account.metrics.cumulative_pnl,18909);
  assert.ok(account.data_bindings.source_files.some(row=>row.path.endsWith('20260915/daily.csv')));
  assert.ok(account.data_bindings.source_files.every(row=>!row.path.endsWith('20260917/daily.csv')));
  await f.write('outputs/decision/candidate_profit_v1/day_20260914.json',Buffer.from('tampered'));
  await assert.rejects(f.build(),/SHA/);
});
test('new as-of revision appends exactly one top1 signal and preserves realized amounts',async t=>{
  const first=await fixture(t,'20261021'),next=await fixture(t,'20261022');
  await first.build();await next.build();const a=await first.account(),b=await next.account();
  assert.equal(b.last_exit_date,'20261021');assert.equal(b.as_of_date,'20261022');
  assert.deepEqual(a.metrics,b.metrics);assert.equal(a.closed_trades,b.closed_trades);
  assert.equal(b.trades.length,a.trades.length+1);
});
test('bad summary SHA fails before any artifact or revision changes',async t=>{
  const f=await fixture(t),before=await fs.readFile(path.join(f.root,'revision.json'));
  await f.write(SUMMARY_PATH,Buffer.from('{}'));
  await assert.rejects(f.build(),/SHA256 mismatch/);
  await assert.rejects(fs.readFile(path.join(f.root,ACCOUNT_PATH)),{code:'ENOENT'});
  assert.deepEqual(await fs.readFile(path.join(f.root,'revision.json')),before);
});
test('bad daily SHA rejects rather than creating a truncated or zero-filled account',async t=>{
  const f=await fixture(t);await f.write('data/market/raw/2026/20261020/daily.csv',Buffer.from('invalid'));
  await assert.rejects(f.build(),/SHA/);
});
test('unbound September market evidence excludes only its trade and preserves later verified exits',async t=>{
  const f=await fixture(t);f.window.source_files=f.window.source_files.filter(row=>!row.path.includes('20260915/daily.csv'));
  await f.updateWindow();await f.build();const account=await f.account();
  assert.equal(account.closed_trades,1);assert.equal(account.last_exit_date,'20261021');
  assert.equal(account.trades[0].status,'MISSING_QUOTE');assert.equal(account.trades[0].net_pnl,null);
  assert.deepEqual(account.data_bindings.missing_market_dates,['20260915']);assert.equal(account.metrics.cumulative_pnl,9454.5);
});
test('date mismatch and duplicate source paths are rejected',async t=>{
  const f=await fixture(t);f.window.report_signal_date='20261020';await f.updateWindow();
  await assert.rejects(f.build(),/dates differ/);
  f.window.report_signal_date='20261021';f.window.source_files.push(f.window.source_files[0]);await f.updateWindow();
  await assert.rejects(f.build(),/duplicate source/);
});
test('P0 may advance ahead of the bound ledger; only the ledger cutoff is replayed',async t=>{
  const f=await fixture(t);f.revision.primary_d_signal_date='20261022';f.window.report_signal_date='20261022';
  // A future day's invalid bytes must not be read by the older ledger replay.
  const futurePath='data/market/raw/2026/20261022/daily.csv';
  f.window.source_files.push({path:futurePath,sha256:await f.write(futurePath,Buffer.from('invalid future market data'))});
  await f.updateWindow();await f.build();const account=await f.account();
  assert.equal(account.as_of_date,'20261021');assert.equal(account.last_exit_date,'20261021');
  assert.equal(account.publication.latest_signal_date,'20261022');assert.equal(account.publication.ledger_lagging,true);
  assert.equal(account.closed_trades,2);assert.equal(account.metrics.cumulative_pnl,18909);
  assert.equal(account.data_bindings.source_files.some(row=>row.path===futurePath),false);
});
test('a ledger beyond the main signal date and impossible date strings are refused',async t=>{
  const f=await fixture(t);f.revision.primary_d_signal_date='20261020';f.window.report_signal_date='20261020';
  await f.updateWindow();await assert.rejects(f.build(),/future ledger/);
  f.revision.primary_d_signal_date='20261032';f.window.report_signal_date='20261032';
  await f.updateWindow();await assert.rejects(f.build(),/dates differ/);
});
test('path traversal, encodings, URLs and duplicate CLI options are refused',()=>{
  for(const value of ['../secret','data/../../secret','/etc/passwd','data\\secret','data/%2e%2e/secret','https://example.com/x','data//x','data/./x','data/x?token=a','data/x\n'])assert.throws(()=>safeRelative(value),/unsafe/);
  assert.equal(safeRelative('data/market/raw/2026/20260914/daily.csv'),'data/market/raw/2026/20260914/daily.csv');
  assert.throws(()=>parseArgs(['--site-root','_site','--site-root','other']),/invalid/);
});
test('source and output symlinks are refused without modifying destination',async t=>{
  const f=await fixture(t);const daily=path.join(f.root,'data/market/raw/2026/20261020/daily.csv');
  const original=await fs.readFile(daily);
  await fs.unlink(daily);await fs.symlink(path.join(f.root,'revision.json'),daily);
  await assert.rejects(f.build(),/symlink/);
  await fs.unlink(daily);await fs.writeFile(daily,original);
  await fs.mkdir(path.dirname(path.join(f.root,ACCOUNT_PATH)),{recursive:true});
  await fs.symlink(path.join(f.root,'revision.json'),path.join(f.root,ACCOUNT_PATH));
  const revision=await fs.readFile(path.join(f.root,'revision.json'));await assert.rejects(f.build(),/symlink/);
  assert.deepEqual(await fs.readFile(path.join(f.root,'revision.json')),revision);
});
test('a deployed HTML differing from the shared loader source is a hard failure',async t=>{
  const f=await fixture(t);await f.write('index.html',Buffer.from('old page'));
  await assert.rejects(f.build(),/differs from decision.html/);
  const changed=Buffer.from((await fs.readFile(SOURCE,'utf8')).replace('const quotes = new Map(), used = [calendar[0]], missing = [];','const quotes = new Map(), used = [], missing = [];'));
  await f.write('index.html',changed);await f.write('decision.html',changed);
  await assert.rejects(f.build(),/implementation differs from --source-html/);
});
test('expected deployment banner injection is allowed when engine/loaders are unchanged',async t=>{
  const f=await fixture(t),withBanner=Buffer.from((await fs.readFile(SOURCE,'utf8')).replace('</body>','<aside>历史正文提示</aside></body>'));
  await f.write('index.html',withBanner);await f.write('decision.html',withBanner);
  await f.build();assert.equal((await f.account()).metrics.cumulative_pnl,18909);
});
test('public verification requires exact artifact/revision bytes and rejects stale publication',async t=>{
  const f=await fixture(t);await f.build();const seen=[];
  const fetchImpl=async url=>{seen.push(String(url));const relative=url.pathname.replace(/^\/DC20\//,'');const raw=await fs.readFile(path.join(f.root,relative));return {ok:true,status:200,arrayBuffer:async()=>raw};};
  const result=await verifyPublic({siteRoot:f.root,baseUrl:'https://example.test/DC20/',fetchImpl});
  assert.equal(result.status,'verified');assert.equal(seen.length,2);assert.ok(seen.every(url=>url.includes('paper_account_run_id=123')));
  await assert.rejects(verifyPublic({siteRoot:f.root,baseUrl:'https://example.test/DC20/',fetchImpl:async()=>({ok:true,status:200,arrayBuffer:async()=>Buffer.from('{}')})}),/not converged/);
  await assert.rejects(verifyPublic({siteRoot:f.root,baseUrl:'http://example.test/DC20/',fetchImpl}),/HTTPS/);
});


test('second rank uses its own frozen identities, closed returns and exit dates', async t => {
  const f = await fixture(t);
  const second = f.summary.groups.candidate_top2.daily_sequence;
  const firstExit = second.find(row => row.status === 'SETTLED_1000_LIMIT_HOLD_MINUTE_PROXY');
  firstExit.exit_price = 9;
  firstExit.slot_net_return = -0.1045;
  for (const row of second) {
    if (row !== firstExit) Object.assign(row, {
      status:'NO_FILL_OPENING_LIMIT_UP_UNCONFIRMED', proxy_fill:0, slot_net_return:null,
      entry_price:null, exit_price:null, actual_exit_time:null, actual_exit_date:null
    });
  }
  f.revision.candidate_profit_summary_sha256 = await f.writeJson(SUMMARY_PATH, f.summary);
  await f.writeJson('revision.json', f.revision);
  await f.build();
  const first = await f.account(), ledger = first.rank2;
  assert.equal(first.rank2_status, 'READY');
  assert.equal(first.metrics.cumulative_pnl, 18909);
  assert.equal(first.last_exit_date, '20261021');
  assert.equal(ledger.last_exit_date, firstExit.actual_exit_date);
  assert.notEqual(ledger.last_exit_date, first.last_exit_date);
  assert.equal(ledger.closed_trades, 1);
  assert.deepEqual(ledger.metrics, {cumulative_pnl:-10345.5, max_profit:null, max_loss:-10345.5});
  assert.ok(ledger.trades.every(trade => trade.rank === 2 && trade.id.endsWith(':R2')
    && trade.name === '万科A' && trade.ts_code === '000002.SZ'));
  assert.equal(ledger.data_bindings.summary_sha256, f.revision.candidate_profit_summary_sha256);
  assert.equal(ledger.publication.run_id, first.publication.run_id);
});

test('bad second frozen identity clears a previously ready second ledger and retains first', async t => {
  const f = await fixture(t);
  await f.build();
  assert.equal((await f.account()).rank2_status, 'READY');
  f.summary.groups.candidate_top2.daily_sequence[0].ts_code = '000001.SZ';
  f.revision.candidate_profit_summary_sha256 = await f.writeJson(SUMMARY_PATH, f.summary);
  await f.writeJson('revision.json', f.revision);
  await f.build();
  const account = await f.account();
  assert.equal(account.rank2_status, 'UNAVAILABLE');
  assert.equal(account.rank2, null);
  assert.equal(account.metrics.cumulative_pnl, 18909);
  assert.equal(account.closed_trades, 2);
});

async function withResearch(t) {
  const f = await fixture(t,dates[2],true), model = f.summary.model_canonical_sha256;
  const provenance = 'FORMAL_FROZEN_REFERENCE', prefix = 'outputs/decision/profit_research/';
  const source_binding = {path:prefix+'labels/20260914/000010.SZ.json',sha256:'a'.repeat(64)};
  const days = f.summary.signal_dates.map((date,i) => ({date,provenance,records:[1,2].map(rank=>{
    const r = f.summary.groups[`candidate_top${rank}`].daily_sequence[i];
    return {signal_date:date,ts_code:r.ts_code,profit_rank:rank,model_sha256:model,profit_eligible:true,
      provenance,exec_date:r.exec_date,scheduled_exit_date:r.exit_date,training_pair_ready:true,
      outcome:{status:r.status,basis:'FORMAL_SELECTED_PROXY',net_return:r.slot_net_return,
        proxy_fill:r.proxy_fill,actual_exit_date:r.actual_exit_date}};
  })}));
  const tenth = {...days[0].records[0],profit_rank:10,ts_code:'000010.SZ',
    entry_observation:{status:'CAPTURED',source_binding,values:{entry_price:36.30,
      entry_price_source:'TUSHARE_STK_AUCTION',daily_open_cent_match:true}},
    outcome:{...days[0].records[0].outcome,basis:'COUNTERFACTUAL_NATIVE_POLICY',source_binding,
      label_available_date:dates[2],net_return:44.33/36.30-1-.0045}};
  days[0].records.push(tenth);
  const doc={schema_version:'dc20_profit_research_v1',start_date:dates[0],as_of_date:dates[2],
    source_revision:'e'.repeat(40),model:{sha256:model,round_trip_cost_rate:.0045},days,
    source_bindings:[{path:SUMMARY_PATH,sha256:f.revision.candidate_profit_summary_sha256},
      {path:f.revision.candidate_profit_index_url,sha256:f.revision.candidate_profit_index_sha256}]};
  async function publish(){
    const raw=rawJson(doc),sha=hash(raw),version='versions/'+sha+'.json';
    await f.write(prefix+version,raw);
    await f.writeJson(prefix+'latest.json',{schema_version:'dc20_profit_research_pointer_v1',
      path:version,sha256:sha,source_revision:doc.source_revision,as_of_date:doc.as_of_date});
    await f.build();
    return f.account();
  }
  return {f,tenth,publish};
}

test('ten uses the frozen tenth stock, shares the fee engine and never fills an absent rank',async t=>{
  const {f,tenth,publish}=await withResearch(t);
  const a=await publish();
  assert.equal(a.rank10_status,'READY');
  assert.deepEqual(a.rank10.metrics,{cumulative_pnl:21239.95,max_profit:21239.95,max_loss:null});
  assert.equal(a.rank10.closed_trades,1);
  assert.equal(a.rank10.trades[0].shares,2700);
  assert.equal(a.rank10.trades[0].name,'第十名');
  assert.equal(a.rank10.trades[0].exit_price,44.33);
  assert.deepEqual(a.rank10.trades.map(r=>r.status),['CLOSED','NO_RANK','NO_RANK']);
  assert.deepEqual(a.research_budget.trades.map(r=>r.net_fen),[945450,945450,2123995]);
  const fetchImpl=async url=>({ok:true,arrayBuffer:()=>fs.readFile(path.join(f.root,url.pathname))});
  assert.equal((await verifyPublic({siteRoot:f.root,baseUrl:'https://example.test/',fetchImpl})).status,'verified');
  tenth.outcome.net_return+=0.00001;
  const b=await publish();
  assert.equal(b.rank10.closed_trades,0);
  assert.equal(b.research_budget.trades.at(-1).net_fen,null);
  assert.equal(b.rank10.trades[0].status,'UNVERIFIED_RESEARCH_LABEL');
  tenth.ts_code='000001.SZ';
  const c=await publish();
  assert.equal(c.rank10_status,'UNAVAILABLE');
  assert.equal(c.rank10,null);
  assert.equal(c.research_budget,undefined);
  assert.deepEqual(c.metrics,a.metrics);
  assert.deepEqual(c.rank2.metrics,a.rank2.metrics);
});

test('an unresolved entry or no-fill cannot become cash by using the daily open alone',async t=>{
  const {tenth,publish}=await withResearch(t);
  tenth.entry_observation.values.entry_price=36.31;
  const a=await publish();
  assert.equal(a.rank10.trades[0].status,'UNVERIFIED_AUCTION');
  assert.equal(a.rank10.closed_trades,0);
  Object.assign(tenth.outcome,{status:'NO_FILL_CAPACITY',proxy_fill:0,net_return:null,actual_exit_date:null});
  const b=await publish();
  assert.equal(b.rank10.trades[0].status,'NO_FILL');
  assert.equal(b.rank10.closed_trades,0);
  assert.equal(b.research_budget.trades.length,2);
});
