#!/usr/bin/env node
'use strict';

// The main Pages job computes the realized ledger once from byte-bound inputs.
// The browser reads the resulting publication.
const fs = require('node:fs/promises');
const path = require('node:path');
const vm = require('node:vm');
const crypto = require('node:crypto');
const {TextEncoder, TextDecoder} = require('node:util');
const enginePath = require.resolve('./top1_realized_paper_account.cjs');
const {buildRankRealizedAccount, budgetTrade, realizedAccount, holdingPriceCheck, quoteLookup, SETTLED} = require(enginePath);

const ACCOUNT_PATH = 'outputs/decision/profit_paper_account/account.json';
const SUMMARY_PATH = 'outputs/decision/candidate_profit_v1/summary.json';
const WINDOW_PATH = 'outputs/decision/compact_statistics_window.json';
const MAX_FILE_BYTES = 32 * 1024 * 1024;
const MAX_TOTAL_BYTES = 512 * 1024 * 1024;
const sha256 = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const check = (condition, message) => { if (!condition) throw new Error(message); };
const jsonBytes = value => Buffer.from(JSON.stringify(value, null, 2) + '\n', 'utf8');
function validDate(value) {
  if (typeof value !== 'string' || !/^\d{8}$/.test(value)) return false;
  const iso = `${value.slice(0,4)}-${value.slice(4,6)}-${value.slice(6,8)}`;
  const stamp = Date.parse(iso + 'T00:00:00Z');
  return Number.isFinite(stamp) && new Date(stamp).toISOString().slice(0,10) === iso;
}
function strictJson(bytes, label) {
  let value;
  try { value = JSON.parse(new TextDecoder('utf-8', {fatal:true}).decode(bytes)); }
  catch (_) { throw new Error(`${label}: invalid UTF-8 JSON`); }
  check(value && typeof value === 'object' && !Array.isArray(value), `${label}: object required`);
  return value;
}
function safeRelative(relative) {
  check(typeof relative === 'string' && relative.length > 0 && relative.length <= 512
    && !/[\\%?#:\x00-\x20\x7f]/.test(relative) && !path.isAbsolute(relative)
    && relative.split('/').every(part => part && part !== '.' && part !== '..'),
  `unsafe relative path: ${String(relative)}`);
  return relative;
}
async function regularRoot(root) {
  const absolute = path.resolve(root);
  let current = path.parse(absolute).root;
  for (const part of absolute.slice(current.length).split(path.sep).filter(Boolean)) {
    current = path.join(current, part);
    const stat = await fs.lstat(current);
    check(!stat.isSymbolicLink() && stat.isDirectory(), `regular directory required: ${current}`);
  }
  return absolute;
}
async function safeTarget(root, relative, createParents = false) {
  const parts = safeRelative(relative).split('/');
  let current = root;
  for (let index = 0; index < parts.length; index++) {
    current = path.join(current, parts[index]);
    let stat;
    try { stat = await fs.lstat(current); }
    catch (error) {
      if (error.code !== 'ENOENT') throw error;
      if (index === parts.length - 1) return current;
      check(createParents, `missing source directory: ${current}`);
      await fs.mkdir(current);
      stat = await fs.lstat(current);
    }
    check(!stat.isSymbolicLink(), `symlink refused: ${current}`);
    check(index === parts.length - 1 ? stat.isFile() : stat.isDirectory(), `regular path required: ${current}`);
  }
  return current;
}
function reader(root) {
  let total = 0;
  const cache = new Map();
  return async relative => {
    safeRelative(relative);
    if (!cache.has(relative)) cache.set(relative, (async () => {
      const filename = await safeTarget(root, relative);
      const stat = await fs.lstat(filename);
      check(stat.isFile() && !stat.isSymbolicLink() && stat.size > 0 && stat.size <= MAX_FILE_BYTES,
        `source size/type invalid: ${relative}`);
      total += stat.size;
      check(total <= MAX_TOTAL_BYTES, 'paper account source byte budget exceeded');
      const handle = await fs.open(filename, require('node:fs').constants.O_RDONLY | require('node:fs').constants.O_NOFOLLOW);
      try {
        const opened = await handle.stat();
        check(opened.ino === stat.ino && opened.dev === stat.dev && opened.size === stat.size, `source changed while opening: ${relative}`);
        const bytes = await handle.readFile();
        check(bytes.length === stat.size, `source changed while reading: ${relative}`);
        return bytes;
      } finally { await handle.close(); }
    })());
    return cache.get(relative);
  };
}
function extractFunction(html, name) {
  check(/^[A-Za-z][A-Za-z0-9]*$/.test(name), 'invalid function name');
  const match = new RegExp('^    (?:async )?function ' + name + '\\(', 'm').exec(html);
  check(match, `required shared HTML function missing: ${name}`);
  const end = html.indexOf('\n    }', match.index);
  check(end !== -1, `shared HTML function not terminated: ${name}`);
  return html.slice(match.index, end + '\n    }'.length);
}
function contextFromHtml(html, read) {
  const context = vm.createContext({TextEncoder, TextDecoder,
    sha256Hex: async bytes => sha256(bytes),
    fetchPagesOnlyPath: async (relative, kind) => {
      check(kind === 'bytes', 'shared account loader requested a non-byte source');
      return read(relative);
    }
  }, {name:'DC20 published paper-account builder', codeGeneration:{strings:false, wasm:false}});
  vm.runInContext(sharedSources(html), context, {timeout:10000, filename:'decision.html:shared-paper-account'});
  return context;
}
function sharedSources(html) {
  return ['executableProfitExpect', 'isSha256', 'canonicalJson', 'dateText', 'parseStrictCsvBytes',
    'ledgerCanonicalSource', 'loadProfitPaperAccountIdentities', 'loadProfitPaperAccountInputs']
    .map(name => extractFunction(html, name)).join('\n');
}
function validateAccount(account, asOf, rank = 1) {
  check(account.schema_version === `dc20_top${rank}_realized_paper_account_v1`
    && account.start_signal_date === '20260914' && account.per_trade_budget === 100000
    && account.as_of_date === asOf, `unexpected published top${rank} ledger configuration`);
  const closed = account.trades.filter(trade => trade.status === 'CLOSED');
  check(account.trades.every(t => t.rank === rank && t.id === `${t.signal_date}:R${rank}` && validDate(t.signal_date)
    && t.signal_date >= account.start_signal_date && t.signal_date <= asOf)
    && new Set(account.trades.map(t => t.signal_date)).size === account.trades.length
    && account.closed_trades === closed.length, `invalid top${rank} trade coverage`);
  const amounts = closed.map(t => Math.round(t.net_pnl * 100));
  check(closed.every(t => Number.isFinite(t.net_pnl) && validDate(t.exit_date)
    && t.exit_date > t.signal_date && t.exit_date <= asOf)
    && account.last_exit_date === (closed.map(t => t.exit_date).sort().at(-1) || null),
    `invalid top${rank} realized date or amount`);
  const gains = amounts.filter(n => n > 0), losses = amounts.filter(n => n < 0);
  check(account.metrics.cumulative_pnl === amounts.reduce((total,n) => total+n,0)/100
    && account.metrics.max_profit === (gains.length ? Math.max(...gains)/100 : null)
    && account.metrics.max_loss === (losses.length ? Math.min(...losses)/100 : null),
    `top${rank} realized metrics disagree with closed trades`);
}
async function checkedBound(read, relative, expected, label) {
  safeRelative(relative);
  check(typeof expected === 'string' && /^[0-9a-f]{64}$/.test(expected), `${label}: invalid SHA256 binding`);
  const bytes = await read(relative);
  check(sha256(bytes) === expected, `${label}: SHA256 mismatch`);
  return {bytes, value:strictJson(bytes, label)};
}
const RESEARCH = 'outputs/decision/profit_research/';

// Early settled labels omitted the entry price. Read only the exact T auction
// from the original checkout, never publish the provider's raw auction file.
async function archivedAuction(date, readSource, context) {
  const folder = `data/market/raw/${date.slice(0,4)}/${date}/`;
  const meta = strictJson(await readSource(folder + '_sync_meta.json'), 'T auction receipt');
  const items = meta.files.filter(f => f.name === 'stk_auction');
  const file = items[0];
  check(meta.trade_date === date && items.length === 1 && file.success === true
    && file.source_trade_date === date, 'Unverified T auction receipt');
  const bytes = await readSource(folder + 'stk_auction.csv');
  check(sha256(bytes) === file.sha256, 'T auction SHA256 mismatch');
  const rows = context.parseStrictCsvBytes(bytes, ['ts_code','trade_date','price','vol'], 'T auction');
  check(rows.every(r => r.trade_date === date) && rows.length === new Set(rows.map(r => r.ts_code)).size,
    'Ambiguous T auction');
  return {prices:new Map(rows.filter(r => Number(r.vol)>0).map(r => [r.ts_code, Number(r.price)])),
    sha256:file.sha256};
}

function researchSettlement(record, dates, quoteFor, auction, fee) {
  const {signal_date:d, ts_code:code, exec_date:t, outcome:o, entry_observation:obs} = record;
  const i = dates.indexOf(d), exit = dates.indexOf(o.actual_exit_date);
  const invalid = {status:'UNVERIFIED_RESEARCH_LABEL'};
  if (i < 0 || t !== dates[i+1] || record.scheduled_exit_date !== dates[i+2] || exit < i+2
    || o.label_available_date < o.actual_exit_date || o.label_available_date > dates.at(-1)
    || !validDate(o.label_available_date) || o.basis !== 'COUNTERFACTUAL_NATIVE_POLICY'
    || o.source_binding?.path !== `${RESEARCH}labels/${d}/${code}.json`
    || !/^[0-9a-f]{64}$/.test(o.source_binding.sha256)
    || obs?.source_binding?.sha256 !== o.source_binding.sha256
    || obs.source_binding.path !== o.source_binding.path) return invalid;
  const issue = holdingPriceCheck(dates.slice(i+1,exit+1), code, quoteFor);
  if (issue) return {status:issue};
  let entry;
  if (obs.status === 'CAPTURED' && obs.values?.daily_open_cent_match === true
      && obs.values.entry_price_source === 'TUSHARE_STK_AUCTION') entry = obs.values.entry_price;
  else if (obs.status === 'NOT_CAPTURED_IN_EXISTING_LABEL') entry = auction?.prices.get(code);
  if (!Number.isFinite(entry) || entry <= 0 || entry !== Number(quoteFor(t,code)?.open)
    || Math.abs(entry * 100 - Math.round(entry * 100)) > 1e-6) return {status:'UNVERIFIED_AUCTION'};
  // A continuous unadjusted holding permits exactly one cent-denominated
  // execution price. Undo the rate once, then charge rounded costs on lots.
  const raw = entry * (1 + o.net_return + fee);
  const price = Math.round(raw * 100) / 100;
  if (!(price > 0) || Math.abs(price - raw) > 1e-7) return invalid;
  const trade = budgetTrade(entry, price, fee);
  return {...trade, entry_date:t, exit_date:o.actual_exit_date,
    entry_basis:obs.status === 'CAPTURED' ? 'AUCTION_OBSERVATION' : 'ARCHIVED_AUCTION',
    exit_basis:'SETTLED_NET_RETURN', label_sha256:o.source_binding.sha256,
    ...(obs.status === 'CAPTURED' ? {} : {auction_sha256:auction.sha256})};
}

async function buildResearchLedgers({read, readSource, context, account, summary, windowPayload, quotes}) {
  const ptr = strictJson(await read(RESEARCH + 'latest.json'), 'research pointer');
  check(ptr.schema_version === 'dc20_profit_research_pointer_v1'
    && ptr.path === `versions/${ptr.sha256}.json`, 'Invalid research pointer');
  const {value:doc} = await checkedBound(read, RESEARCH + ptr.path, ptr.sha256, 'research dataset');
  const dates = summary.signal_dates, fee = summary.round_trip_cost_rate;
  const bindings = account.data_bindings;
  check(doc.schema_version === 'dc20_profit_research_v1' && doc.start_date === account.start_signal_date
    && doc.as_of_date === ptr.as_of_date && doc.as_of_date === summary.as_of_date
    && doc.source_revision === ptr.source_revision && /^[0-9a-f]{40}$/.test(ptr.source_revision)
    && doc.model?.sha256 === summary.model_canonical_sha256 && doc.model.round_trip_cost_rate === fee
    && doc.source_bindings.some(b => b.path === SUMMARY_PATH && b.sha256 === bindings.summary_sha256)
    && doc.source_bindings.some(b => b.path === 'outputs/decision/candidate_profit_v1/index.json' && b.sha256 === bindings.index_sha256)
    && doc.days.length === dates.length && doc.days.every((d,i) => d.date === dates[i]),
  'Research data do not match the frozen ledger');
  const files = new Map(windowPayload.source_files.map(f => [f.path, f]));
  const used = new Map(bindings.source_files.filter(f => !f.path.includes('/raw/')).map(f => [f.path, f]));
  const missingMarket = new Set(), auctions = new Map(), needed = new Set();
  const settled = r => r.training_pair_ready === true && r.outcome?.proxy_fill === 1
    && r.outcome.status === SETTLED && Number.isFinite(r.outcome.net_return);
  for (const day of doc.days) {
    for (const r of day.records) {
      if (!(r.profit_rank > 2) || !settled(r)) continue;
      for (const date of dates) if (date >= r.exec_date && date <= r.outcome.actual_exit_date) needed.add(date);
      if (r.entry_observation?.status === 'NOT_CAPTURED_IN_EXISTING_LABEL' && dates.includes(r.exec_date)
        && !auctions.has(r.exec_date)) {
        try { auctions.set(r.exec_date, await archivedAuction(r.exec_date, readSource, context)); }
        catch (e) {
          process.stderr.write(`Unavailable archived T auction ${r.exec_date}: ${e.message}\n`);
          auctions.set(r.exec_date, null);
        }
      }
    }
  }
  for (const date of [...needed].sort()) {
    const file = files.get(`data/market/raw/${date.slice(0,4)}/${date}/daily.csv`);
    if (!file) { missingMarket.add(date); continue; }
    if (!quotes.has(date)) {
      const raw = await read(file.path);
      check(sha256(raw) === file.sha256, 'Research daily quote SHA256 mismatch');
      const rows = context.parseStrictCsvBytes(raw, ['ts_code','trade_date','open','close','pre_close'], 'daily');
      check(rows.every(r => r.trade_date === date) && rows.length === new Set(rows.map(r => r.ts_code)).size,
        'Ambiguous research quote');
      quotes.set(date,rows);
    }
    used.set(file.path,file);
  }
  const quoteFor = quoteLookup(quotes);
  const official = new Map([...account.trades,...(account.rank2?.trades || [])].map(t => [t.id,t]));
  const trades = [], tenth = [], missing = new Set(summary.missing_signal_dates);
  for (const day of doc.days) {
    const date = day.date;
    const slot = {id:date+':R10',signal_date:date,rank:10,ts_code:null,name:null,net_pnl:null};
    if (missing.has(date)) {
      tenth.push({...slot, status:'MISSING_D_PUBLICATION',source_status:'MISSING_D_PUBLICATION'});
      continue;
    }
    const frozen = used.get(`outputs/decision/candidate_profit_v1/day_${date}.json`);
    check(frozen && day.provenance === 'FORMAL_FROZEN_REFERENCE', 'Missing frozen Ridge day');
    const {value:source} = await checkedBound(read, frozen.path, frozen.sha256, 'frozen Ridge day');
    const byRank = new Map();
    for (const r of day.records) {
      const rank = r.profit_rank;
      if (rank == null) continue;
      const matches = source.rows.filter(row => row.candidate_rank === rank);
      check(Number.isInteger(rank) && rank >= 1 && rank <= 10 && !byRank.has(rank)
        && r.signal_date === date && r.provenance === day.provenance && r.profit_eligible === true
        && r.model_sha256 === doc.model.sha256 && matches.length === 1 && matches[0].ts_code === r.ts_code
        && source.exec_date === r.exec_date && source.exit_date === r.scheduled_exit_date,
      `Research identity differs from the frozen Ridge rank: ${date} R${rank}`);
      byRank.set(rank,r);
      const o = r.outcome;
      let trade = {status:o?.status || 'MISSING_COUNTERFACTUAL_LABEL'};
      if (settled(r)) {
        if (rank <= 2) {
          const original = official.get(date+':R'+rank);
          trade = original && original.ts_code === r.ts_code && original.status === 'CLOSED'
            && original.entry_date === r.exec_date && original.exit_date === o.actual_exit_date
            && o.basis === 'FORMAL_SELECTED_PROXY'
            && Math.abs(original.exit_price/original.entry_price-1-fee-o.net_return) <= 1e-8
            ? original : {status:'UNVERIFIED_FORMAL_FILL'};
        } else trade = researchSettlement(r, dates, quoteFor, auctions.get(r.exec_date), fee);
        trades.push({signal_date:date, ts_code:r.ts_code, rank, status:trade.status,
          net_fen:trade.status === 'CLOSED' ? Math.round(trade.net_pnl * 100) : null});
      } else if (o?.status?.startsWith('NO_FILL_') && o.proxy_fill === 0 && [0,null].includes(o.net_return)) {
        trade = {status:'NO_FILL'};
      } else if (!['PENDING_T','PENDING_T1','MISSING_COUNTERFACTUAL_LABEL'].includes(trade.status)) {
        trade = {status:'UNVERIFIED_RESEARCH_LABEL'};
      }
      if (rank === 10) tenth.push({...slot, name:matches[0].name, ts_code:r.ts_code, source_status:o?.status, ...trade});
    }
    check(source.rows.every(row => row.candidate_rank == null || byRank.has(row.candidate_rank)),
      'Missing research rank for a frozen candidate');
    if (!byRank.has(10)) tenth.push({...slot, status:'NO_RANK',source_status:'NO_RANK'});
  }
  const rank10 = realizedAccount(10, doc.as_of_date, fee, tenth, [...missing]);
  // This nested research ledger inherits the single outer publication and window.
  rank10.data_bindings = {summary_sha256:bindings.summary_sha256, index_sha256:bindings.index_sha256,
    engine_sha256:bindings.engine_sha256, research_sha256:ptr.sha256,
    source_files:[...used.values()], missing_market_dates:[...missingMarket]};
  validateAccount(rank10, doc.as_of_date, 10);
  return {rank10, rank10_status:'READY', research_budget:{schema_version:'dc20_ridge_budget_v1',
    dataset_sha256:ptr.sha256, as_of_date:doc.as_of_date, per_trade_budget:account.per_trade_budget,
    cost_rate:fee, trades}};
}

async function atomicWrite(root, relative, bytes) {
  const target = await safeTarget(root, relative, true);
  const temporary = target + '.' + process.pid + '.' + crypto.randomBytes(8).toString('hex') + '.tmp';
  let handle;
  try {
    handle = await fs.open(temporary, 'wx', 0o644);
    await handle.writeFile(bytes);
    await handle.sync();
    await handle.close(); handle = null;
    // Recheck the target immediately before replacement; never follow a symlink.
    await safeTarget(root, relative);
    await fs.rename(temporary, target);
  } finally {
    if (handle) await handle.close();
    await fs.unlink(temporary).catch(error => { if (error.code !== 'ENOENT') throw error; });
  }
}
async function materialize({siteRoot, sourceHtml}) {
  const root = await regularRoot(siteRoot);
  const read = reader(root);
  const revisionRaw = await read('revision.json');
  const revision = strictJson(revisionRaw, 'Pages revision');
  check(revision.repository === 'njedu2023-prog/DC20' && revision.branch === 'main'
    && /^[0-9a-f]{40}$/.test(revision.head_sha || '') && /^\d+$/.test(String(revision.run_id || '')),
  'invalid Pages repository/head/run identity');
  check(typeof revision.published_at_utc === 'string' && Number.isFinite(Date.parse(revision.published_at_utc)), 'invalid Pages publication time');
  check(revision.candidate_profit_summary_url === SUMMARY_PATH && revision.compact_statistics_window_url === WINDOW_PATH,
    'unexpected Pages paper-account input paths');
  const summary = await checkedBound(read, SUMMARY_PATH, revision.candidate_profit_summary_sha256, 'frozen summary');
  const windowPayload = await checkedBound(read, WINDOW_PATH, revision.compact_statistics_window_sha256, 'statistics window');
  check(validDate(revision.primary_d_signal_date) && validDate(summary.value.as_of_date)
    && summary.value.as_of_date >= '20260914' && summary.value.as_of_date <= revision.primary_d_signal_date
    && windowPayload.value.report_signal_date === revision.primary_d_signal_date,
  'paper account summary/window/revision dates differ or contain a future ledger');
  check(Array.isArray(windowPayload.value.source_files) && windowPayload.value.source_files.length <= 10000, 'invalid source manifest');
  for (const entry of windowPayload.value.source_files) {
    safeRelative(entry.path);
    check(/^[0-9a-f]{64}$/.test(entry.sha256 || ''), 'invalid source manifest SHA256');
  }
  check(new Set(windowPayload.value.source_files.map(entry => entry.path)).size === windowPayload.value.source_files.length,
    'duplicate source manifest paths');
  const htmlPath = path.resolve(sourceHtml);
  const htmlRoot = await regularRoot(path.dirname(htmlPath));
  const htmlBytes = await reader(htmlRoot)(path.basename(htmlPath));
  // Pages adds a dated truthfulness banner to HTML. Require the same published
  // pages and exact input loaders, without treating that expected banner as code drift.
  const deployedIndex = await read('index.html'), deployedDecision = await read('decision.html');
  check(deployedIndex.equals(deployedDecision), 'published index.html differs from decision.html');
  const sourceText = new TextDecoder('utf-8', {fatal:true}).decode(htmlBytes);
  const deployedText = new TextDecoder('utf-8', {fatal:true}).decode(deployedIndex);
  check(sharedSources(deployedText) === sharedSources(sourceText), 'published account implementation differs from --source-html');
  const context = contextFromHtml(sourceText, read);
  // Parse in the isolated loader context. The engine consumes its verified maps.
  context.inputJson = JSON.stringify({summary:summary.value, windowPayload:windowPayload.value, revision});
  vm.runInContext('var input = JSON.parse(inputJson);', context, {timeout:1000});
  const engineSha = sha256(await fs.readFile(enginePath));
  const publication = {mode:'main_pipeline', source_head_sha:revision.head_sha, run_id:revision.run_id,
    published_at_utc:revision.published_at_utc, source_html_sha256:sha256(htmlBytes),
    latest_signal_date:revision.primary_d_signal_date,
    ledger_lagging:summary.value.as_of_date < revision.primary_d_signal_date};
  const quotes = new Map();
  async function buildRank(rank) {
    context.rank = rank;
    const inputs = await vm.runInContext('loadProfitPaperAccountInputs(input.summary, input.windowPayload, input.revision, rank)', context, {timeout:10000});
    for (const [date, rows] of inputs.quotes) quotes.set(date, rows);
    const result = buildRankRealizedAccount(rank, summary.value, inputs.quotes, inputs.identities);
    validateAccount(result, summary.value.as_of_date, rank);
    result.data_bindings = {summary_sha256:revision.candidate_profit_summary_sha256,
      index_sha256:revision.candidate_profit_index_sha256, window_sha256:revision.compact_statistics_window_sha256,
      engine_sha256:engineSha, source_files:inputs.source_files, missing_market_dates:inputs.missing_market_dates};
    result.publication = publication;
    return result;
  }
  const result = await buildRank(1);
  try {
    result.rank2 = await buildRank(2);
    result.rank2_status = 'READY';
  } catch (error) {
    // Never carry a stale second ledger into a newer publication.
    process.stderr.write(`Rank 2 paper ledger unavailable: ${error.message}\n`);
    result.rank2 = null;
    result.rank2_status = 'UNAVAILABLE';
  }
  try {
    Object.assign(result, await buildResearchLedgers({read, readSource:reader(htmlRoot), context,
      account:result, summary:summary.value, windowPayload:windowPayload.value, quotes}));
  } catch (error) {
    // A pending or stale research projection cannot replace either formal slot.
    process.stderr.write(`Research ledgers unavailable: ${error.message}\n`);
    result.rank10_status = 'UNAVAILABLE';
    result.rank10 = null;
  }
  const artifactRaw = jsonBytes(result);
  const binding = {profit_paper_account_url:ACCOUNT_PATH, profit_paper_account_sha256:sha256(artifactRaw),
    profit_paper_account_as_of_date:result.as_of_date, profit_paper_account_last_valid_date:result.last_exit_date,
    profit_paper_account_updated_at:revision.published_at_utc, profit_paper_account_producer_run_id:revision.run_id};
  const nextRevision = jsonBytes({...revision, ...binding});
  // Inputs never change. Both replacements are atomic; revision is the final
  // publication marker. The Pages artifact itself is uploaded only afterward.
  let oldArtifact = null;
  try { oldArtifact = await reader(root)(ACCOUNT_PATH); }
  catch (error) { if (error.code !== 'ENOENT' && !String(error.message).startsWith('missing source directory:')) throw error; }
  await atomicWrite(root, ACCOUNT_PATH, artifactRaw);
  try { await atomicWrite(root, 'revision.json', nextRevision); }
  catch (error) {
    if (oldArtifact) await atomicWrite(root, ACCOUNT_PATH, oldArtifact);
    else await fs.unlink(await safeTarget(root, ACCOUNT_PATH));
    throw error;
  }
  return {status:'built', ...binding, closed_trades:result.closed_trades, metrics:result.metrics};
}
async function verifyPublic({siteRoot, baseUrl, fetchImpl = globalThis.fetch}) {
  const root = await regularRoot(siteRoot), read = reader(root);
  const revisionRaw = await read('revision.json'), revision = strictJson(revisionRaw, 'local Pages revision');
  check(revision.profit_paper_account_url === ACCOUNT_PATH, 'account publication missing from revision');
  const account = await checkedBound(read, ACCOUNT_PATH, revision.profit_paper_account_sha256, 'published account');
  validateAccount(account.value, revision.profit_paper_account_as_of_date);
  check(account.value.publication?.mode === 'main_pipeline'
    && account.value.last_exit_date === revision.profit_paper_account_last_valid_date
    && account.value.data_bindings?.index_sha256 === revision.candidate_profit_index_sha256
    && account.value.publication.source_head_sha === revision.head_sha
    && account.value.publication.run_id === revision.run_id
    && account.value.data_bindings?.summary_sha256 === revision.candidate_profit_summary_sha256
    && account.value.data_bindings?.window_sha256 === revision.compact_statistics_window_sha256,
  'local account/revision identity mismatch');
  if (account.value.rank2_status === 'READY') {
    const second = account.value.rank2;
    validateAccount(second, revision.profit_paper_account_as_of_date, 2);
    check(second.publication?.run_id === revision.run_id
      && second.publication.source_head_sha === revision.head_sha
      && second.data_bindings?.index_sha256 === revision.candidate_profit_index_sha256
      && second.data_bindings?.summary_sha256 === revision.candidate_profit_summary_sha256
      && second.data_bindings?.window_sha256 === revision.compact_statistics_window_sha256
      && second.data_bindings?.engine_sha256 === account.value.data_bindings.engine_sha256,
    'rank 2 account/revision identity mismatch');
  } else if (Object.hasOwn(account.value, 'rank2_status') || Object.hasOwn(account.value, 'rank2')) {
    check(account.value.rank2_status === 'UNAVAILABLE' && account.value.rank2 === null, 'invalid rank 2 availability');
  }
  if (account.value.rank10_status === 'READY') {
    const {rank10, research_budget:budget} = account.value;
    validateAccount(rank10, revision.profit_paper_account_as_of_date, 10);
    check(!Object.hasOwn(rank10,'publication') && !Object.hasOwn(rank10.data_bindings,'window_sha256')
      && rank10.data_bindings.summary_sha256 === revision.candidate_profit_summary_sha256
      && rank10.data_bindings.index_sha256 === revision.candidate_profit_index_sha256
      && rank10.data_bindings.engine_sha256 === account.value.data_bindings.engine_sha256
      && rank10.data_bindings.research_sha256 === budget?.dataset_sha256
      && budget.as_of_date === rank10.as_of_date && budget.per_trade_budget === rank10.per_trade_budget
      && budget.cost_rate === rank10.cost_rate, 'rank 10 account/research mismatch');
    const closed = budget.trades.filter(t => t.rank === 10 && t.status === 'CLOSED');
    check(closed.length === rank10.closed_trades && closed.every(t => rank10.trades.some(r =>
      r.status === 'CLOSED' && r.signal_date === t.signal_date && r.ts_code === t.ts_code && t.net_fen/100 === r.net_pnl)),
    'rank 10 research amounts do not match its ledger');
  } else if (Object.hasOwn(account.value,'rank10_status')) {
    check(account.value.rank10_status === 'UNAVAILABLE' && account.value.rank10 === null
      && !account.value.research_budget, 'invalid rank 10 availability');
  }
  const base = new URL(baseUrl);
  check(base.protocol === 'https:' && !base.username && !base.password && !base.search && !base.hash, 'public verification requires plain HTTPS base URL');
  if (!base.pathname.endsWith('/')) base.pathname += '/';
  for (const [relative, expected] of [['revision.json', revisionRaw], [ACCOUNT_PATH, account.bytes]]) {
    const target = new URL(relative, base);
    target.searchParams.set('paper_account_run_id', String(revision.run_id));
    const response = await fetchImpl(target, {redirect:'error', signal:AbortSignal.timeout(30000), cache:'no-store'});
    check(response.ok, `public account GET failed (${response.status}): ${relative}`);
    const observed = Buffer.from(await response.arrayBuffer());
    check(observed.length <= MAX_FILE_BYTES && observed.equals(expected), `public account bytes have not converged: ${relative}`);
  }
  return {status:'verified', head_sha:revision.head_sha, run_id:revision.run_id,
    sha256:revision.profit_paper_account_sha256, verified_files:2};
}
function parseArgs(args) {
  const options = {};
  const keys = new Map([['--site-root','siteRoot'],['--source-html','sourceHtml'],['--verify-public','baseUrl']]);
  for (let index = 0; index < args.length; index += 2) {
    const key = keys.get(args[index]);
    check(key && !Object.hasOwn(options,key) && args[index + 1] && !args[index + 1].startsWith('--'), 'invalid or duplicate command arguments');
    options[key] = args[index + 1];
  }
  check(options.siteRoot && (options.baseUrl || options.sourceHtml),
    'usage: node scripts/build_profit_paper_account.cjs --site-root _site --source-html decision.html [or --verify-public https://.../]');
  return options;
}
if (require.main === module) {
  Promise.resolve().then(() => parseArgs(process.argv.slice(2)))
    .then(options => options.baseUrl ? verifyPublic(options) : materialize(options))
    .then(result => process.stdout.write(JSON.stringify(result) + '\n'))
    .catch(error => { process.stderr.write(`paper-account build failed: ${error.message}\n`); process.exitCode = 1; });
}
module.exports = {materialize, verifyPublic, safeRelative, extractFunction, parseArgs, ACCOUNT_PATH, SUMMARY_PATH, WINDOW_PATH};
