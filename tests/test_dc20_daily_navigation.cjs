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

test("daily embedded rankings need both the live deployment and valid bytes", async () => {
  const {ctx} = viewer();
  const path = "outputs/decision/candidate_profit_v1/index.json";
  const revision = {candidate_profit_index_url:path, candidate_profit_index_sha256:"c".repeat(64)};
  const sha256Hex = bytes => require("node:crypto").createHash("sha256").update(bytes).digest("hex");
  const value = Buffer.from("verified");
  const digest = sha256Hex(value);
  const recoveryFiles = {[path]:[digest, value.toString("base64")]};
  Object.assign(ctx, {recoveryFiles, atob, sha256Hex, matchesRecovery:r=>r.current, publishedRevisionMetadata:async()=>revision});
  assert.equal(await ctx.dailyReleaseCopy(path), null);
  revision.current = true;
  assert.equal(await ctx.dailyReleaseCopy(path), null);
  revision.candidate_profit_index_sha256 = digest;
  assert.deepEqual(Buffer.from(await ctx.dailyReleaseCopy(path)), value);
  recoveryFiles[path][1] = "bm8=";
  assert.equal(await ctx.dailyReleaseCopy(path), null);
  assert.equal(await ctx.dailyReleaseCopy("revision.json?navigation=1"), null);
});

test("only hash-matched statistics can avoid a transfer; unavailable storage falls back", async () => {
  const {ctx} = viewer();
  const path = "outputs/decision/three_rank_history/statistics.json";
  const sha256Hex = bytes => require("node:crypto").createHash("sha256").update(bytes).digest("hex");
  const digest = sha256Hex("data");
  let reads = 0, stored;
  const read = () => {reads++; return Buffer.from("data");};
  const cache = {match:async()=>stored?.clone(), put:async(url,res)=>{stored=res;}};
  Object.assign(ctx, {sha256Hex, isSha256:v=>/^[a-f0-9]{64}$/.test(v), setTimeout, Response,
                      caches:{open:async()=>cache}});
  await ctx.dailyBoundBytes(path,digest,read);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(Buffer.from(await ctx.dailyBoundBytes(path,digest,read)).toString(),"data");
  assert.equal(reads,1);
  stored = new Response("wrong",{headers:{"X-DC20-Hash":digest}});
  await ctx.dailyBoundBytes(path,digest,read);
  assert.equal(reads,2);
  ctx.caches.open = async()=>{throw Error("storage blocked");};
  await ctx.dailyBoundBytes(path,digest,read);
  assert.equal(reads,3);
  await ctx.dailyBoundBytes("revision.json",digest,read);
  assert.equal(reads,4);
});
