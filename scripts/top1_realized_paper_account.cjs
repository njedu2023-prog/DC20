'use strict';

const START = '20260914';
const BUDGET = 100000;
const LOT = 100;
const SETTLED = 'SETTLED_1000_LIMIT_HOLD_MINUTE_PROXY';
const cents = amount => Math.round((amount + Number.EPSILON) * 100);
const positive = value => Number.isFinite(value) && value > 0;
const day = value => typeof value === 'string' && /^\d{8}$/.test(value);

function requireEvidence(ok, message) {
  if (!ok) throw new Error(message);
}

// Closing a trade requires continuous unadjusted prices throughout that position.
// The exit day's pre-close is sufficient once the formal exit price is known.
function holdingPriceCheck(dates, code, quoteFor) {
  let lastClose;
  for (const date of dates) {
    const quote = quoteFor(date, code);
    if (!quote || !positive(Number(quote.pre_close))) return 'MISSING_QUOTE';
    if (lastClose !== undefined && cents(Number(quote.pre_close)) !== cents(lastClose)) {
      return 'CORPORATE_ACTION_UNVERIFIED';
    }
    if (date !== dates.at(-1)) {
      if (!positive(Number(quote.close))) return 'MISSING_QUOTE';
      lastClose = Number(quote.close);
    }
  }
  return null;
}

function quoteLookup(dailyQuotes) {
  const cache = new Map();
  return (date, code) => {
    if (!cache.has(date)) {
      const byCode = new Map();
      for (const quote of dailyQuotes.get(date)?.values() || []) {
        if (quote.trade_date !== date) continue;
        byCode.set(quote.ts_code, byCode.has(quote.ts_code) ? null : quote);
      }
      cache.set(date, byCode);
    }
    return cache.get(date).get(code);
  };
}

// All amounts are integer fen, the fee is in basis points. Round one fee
// half-up on the actual lot notional (e.g. 98,010 * 45 bp = 441.045).
function budgetTrade(entry, exit, fee) {
  const buy = cents(entry), sell = cents(exit), bp = Math.round(fee * 10000);
  requireEvidence(positive(entry) && positive(exit) && Math.abs(buy/100-entry) < 1e-8
    && Math.abs(sell/100-exit) < 1e-8 && buy > 0 && sell > 0
    && bp >= 0 && bp <= 1000 && Math.abs(bp/10000-fee) < 1e-12, 'Invalid budget prices or fee');
  const shares = Math.floor(BUDGET * 100 * 10000 / (buy * LOT * (10000 + bp))) * LOT;
  if (!shares) return {status:'BUDGET_BELOW_ONE_LOT'};
  const notional = buy * shares;
  const costs = Math.floor((notional * bp + 5000) / 10000);
  requireEvidence(notional + costs <= BUDGET * 100 && Number.isSafeInteger(sell * shares), 'Invalid lot amount');
  return {status:'CLOSED', entry_price:entry, exit_price:exit, shares, notional:notional/100,
    costs:costs/100, net_pnl:(sell * shares - notional - costs)/100};
}

function settlement(row, dates, index, quoteFor, fee, rank) {
  const i = index.get(row.signal_date);
  const exit = index.get(row.actual_exit_date);
  const iso = row.actual_exit_date?.replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3');
  const stamp = /^(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)(?:\.\d+)?\+08:00$/.exec(row.actual_exit_time || '');
  requireEvidence(row.candidate_rank === rank && row.proxy_fill === 1 && row.ts_code
    && positive(row.entry_price) && positive(row.exit_price) && Number.isFinite(row.slot_net_return),
  `Invalid settled top${rank} fill or price: ${row.signal_date}`);
  requireEvidence(exit >= i + 2 && row.exec_date === dates[i + 1] && row.exit_date === dates[i + 2]
    && stamp && stamp[1] === iso && stamp[2] >= '09:30:00' && stamp[2] <= '15:00:00',
  `Invalid settled top${rank} chronology: ${row.signal_date}`);
  requireEvidence(Math.abs(row.exit_price / row.entry_price - 1 - fee - row.slot_net_return) <= 1e-8,
    `Settled top${rank} prices and net return disagree: ${row.signal_date}`);

  const priceIssue = holdingPriceCheck(dates.slice(i + 1, exit + 1), row.ts_code, quoteFor);
  if (priceIssue) return {status:priceIssue};
  const trade = budgetTrade(row.entry_price, row.exit_price, fee);
  return trade.status !== 'CLOSED' ? trade : {...trade, entry_date:row.exec_date,
    exit_date:row.actual_exit_date, actual_exit_time:row.actual_exit_time};
}

// Inputs are the revision-bound formal summary, strict trading calendar/quotes
// and same-D frozen identities from the existing publication loader.
function buildRankRealizedAccount(rank, summary, dailyQuotes, identities = new Map()) {
  requireEvidence(rank === 1 || rank === 2, 'Unsupported paper account rank');
  const asOf = summary?.as_of_date;
  const fee = summary?.round_trip_cost_rate;
  requireEvidence(day(asOf) && Number.isFinite(fee) && fee >= 0 && fee <= 0.1,
    `Invalid top${rank} ledger date or round-trip fee`);
  const sequence = summary.groups?.[`candidate_top${rank}`]?.daily_sequence;
  requireEvidence(Array.isArray(sequence) && Array.isArray(summary.signal_dates), `Missing formal top${rank} ledger`);
  const dates = summary.signal_dates.filter(date => date >= START && date <= asOf);
  requireEvidence(dates.every((date, i) => day(date) && (!i || dates[i-1] < date))
    && (asOf < START || dates.at(-1) === asOf), `Invalid top${rank} trading calendar`);
  const index = new Map(dates.map((date, i) => [date, i]));
  const rows = new Map();
  for (const row of sequence) {
    requireEvidence(day(row.signal_date), `Invalid top${rank} signal date`);
    if (row.signal_date < START || row.signal_date > asOf) continue;
    requireEvidence(row.slot === rank && index.has(row.signal_date) && !rows.has(row.signal_date),
      `Repeated or mismatched top${rank} frozen slot`);
    rows.set(row.signal_date, row);
  }
  const quoteFor = quoteLookup(dailyQuotes);
  const trades = [];
  const missing = [];
  const declaredMissing = new Set(summary.missing_signal_dates || []);
  for (const date of dates) {
    const row = rows.get(date);
    if (rank === 2 && !row) requireEvidence(declaredMissing.has(date), `Missing top2 frozen slot: ${date}`);
    const sourceStatus = row?.status || 'MISSING_D_PUBLICATION';
    const identity = identities.get(`${date}:R${rank}`);
    if (identity) requireEvidence(identity.signal_date === date && identity.rank === rank && identity.ts_code === row?.ts_code,
      `Top${rank} identity differs from frozen slot: ${date}`);
    const trade = {id:`${date}:R${rank}`, signal_date:date, rank, ts_code:row?.ts_code || null,
      name:identity?.name || null, source_status:sourceStatus, status:sourceStatus, net_pnl:null};
    if (sourceStatus === 'MISSING_D_PUBLICATION') missing.push(date);
    else requireEvidence(!declaredMissing.has(date), `Conflicting top${rank} publication coverage: ${date}`);
    if (sourceStatus === SETTLED) {
      Object.assign(trade, settlement(row, dates, index, quoteFor, fee, rank));
    } else if (sourceStatus.startsWith('NO_FILL_')) {
      requireEvidence(row.proxy_fill === 0 && [null,0].includes(row.slot_net_return), `Conflicting top${rank} no-fill evidence`);
      trade.status = 'NO_FILL';
    } else {
      requireEvidence(!sourceStatus.startsWith('SETTLED_'), `Unsupported top${rank} exit policy`);
    }
    trades.push(trade);
  }
  return realizedAccount(rank, asOf, fee, trades, missing);
}

function realizedAccount(rank, asOf, fee, trades, missing) {
  let total = 0, best = null, worst = null, lastExit = null, count = 0;
  for (const trade of trades) {
    if (trade.status !== 'CLOSED') continue;
    const net = cents(trade.net_pnl);
    total += net;
    if (net > 0 && (best === null || net > best)) best = net;
    if (net < 0 && (worst === null || net < worst)) worst = net;
    if (!lastExit || trade.exit_date > lastExit) lastExit = trade.exit_date;
    count++;
  }
  return {schema_version:`dc20_top${rank}_realized_paper_account_v1`, start_signal_date:START, as_of_date:asOf,
    per_trade_budget:BUDGET, cost_rate:fee, last_exit_date:lastExit, closed_trades:count,
    metrics:{cumulative_pnl:total / 100, max_profit:best === null ? null : best / 100,
      max_loss:worst === null ? null : worst / 100}, missing_signal_dates:missing, trades};
}

function buildTop1RealizedAccount(summary, dailyQuotes, identities) {
  return buildRankRealizedAccount(1, summary, dailyQuotes, identities);
}

module.exports = {buildTop1RealizedAccount, buildRankRealizedAccount, budgetTrade, realizedAccount,
  holdingPriceCheck, quoteLookup, SETTLED};
