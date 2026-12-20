const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const vm = require("node:vm");
const source = readFileSync(join(__dirname, "../scripts/dc20_daily_navigation.js"), "utf8");

function viewer(release = 9) {
  const log = [];
  const signal_date = "20261217";
  const entry = {signal_date, exec_date:"20261218", receipt:{path:"receipt"}, snapshot:{path:"snapshot"}};
  const url = new URL("https://example.test/DC20/?d=" + signal_date);
  const history = {pushState: (_, __, href) => log.push(["push", href])};
  const location = {protocol:"https:", search:"", assign: href => log.push(["assign", href]), reload: () => log.push("reload")};
  const risk = {removeAttribute() {delete this.href;}};
  const state = {dailyNavigation:[entry], resourceReads:new Map(), publishedRevision:{head_sha:"a".repeat(40), run_id:9}};
  const els = Object.fromEntries("prevBtn nextBtn refreshBtn statusBand statusTitle signalDate execDate exitDate brandDates footer".split(" ").map(k => [k, {}]));
  els.stagePanel = {style:{}};
  els.stageContent = {replaceChildren: () => log.push("cleared")};
  els.mainContent = {getAttribute: () => "false", setAttribute() {}};
  const ctx = {URLSearchParams, state, els, history, location, window:{history}, LATE_RESEARCH_DAY:"20261119",
    CANDIDATE_PROFIT_ROOT:"profit", threeRankTruthClock: () => ({t_status:"PENDING_T"}),
    dateText: d => d, document:{getElementById:k => k === "riskObserverLink" ? risk : null},
    localUrl: path => path, setNavigation() {}, strictJsonFromBytes: JSON.parse,
    readPageResourceBytes: async path => {
      log.push(path);
      return JSON.stringify({...state.publishedRevision, run_id:release});
    },
    initialize: async force => log.push(["validate", force])};
  vm.runInNewContext(source, ctx);
  return {ctx, entry, url, state, log, risk};
}

test("same release reruns validation and synchronizes date links without replacing the document", async () => {
  const {ctx, entry, url, log, risk} = viewer();
  assert.equal(ctx.dailyTurnEntry(entry.signal_date), entry);
  await ctx.switchDailyPage(url, entry, true);
  assert.equal(log[0], "cleared");
  assert.deepEqual(log.slice(-2), [["push", url.href], ["validate", false]]);
  assert.equal(risk.href, "risk/?d=20261217");
  assert.ok(!log.some(path => String(path).includes("daily.csv")));
});

test("a release change requires a clean document for exactly the selected day", async () => {
  const {ctx, entry, url, log} = viewer(10);
  await ctx.switchDailyPage(url, entry, true);
  assert.deepEqual(log.at(-1), ["assign", url.href]);
  assert.ok(!log.some(item => Array.isArray(item) && ["validate", "push"].includes(item[0])));
});

test("uncatalogued dates, other views and busy loads never enter the fast path", () => {
  const {ctx, entry} = viewer();
  assert.ok(!ctx.dailyTurnEntry("20261219"));
  ctx.location.search = "?view=research";
  assert.ok(!ctx.dailyTurnEntry(entry.signal_date));
  ctx.location.search = "";
  ctx.els.mainContent.getAttribute = () => "true";
  assert.ok(!ctx.dailyTurnEntry(entry.signal_date));
});
