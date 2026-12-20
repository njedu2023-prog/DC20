// Inline in the formal daily page only. Share exact-URL reads, never rendered
// rows or validation results. initialize() still runs all D/T/T+1 checks.
function warmDailyFiles(paths) {
  for (const path of paths) {
    const url = localUrl(path);
    if (!state.resourceReads?.has(url)) {
      // A failed speculative read is evicted by the normal reader.
      void readPageResourceBytes(url).catch(() => {});
    }
  }
}

// Keep a small moving window for repeated turns, not a full market archive.
const recentDailyFiles = new Map();
function warmDailyEntry(entry) {
  // Only a validated inventory entry may supply dates for these URLs.
  const d = entry.signal_date, t = entry.exec_date;
  const paths = [entry.receipt.path, entry.snapshot.path,
    `outputs/decision/three_rank_top10_${d}.csv`, "data/market/trade_cal_sse.csv",
    `outputs/decision/primary_d_runtime_features_${d}.csv`];
  const candidate = state.candidateProfitActivation?.index?.days?.find(row => row.signal_date === d);
  if (candidate?.path === `${CANDIDATE_PROFIT_ROOT}/day_${d}.json`) paths.push(candidate.path);
  if (threeRankTruthClock(entry).t_status === "MATURE") {
    const root = `data/market/raw/${t.slice(0, 4)}/${t}/`;
    paths.push(root + "daily.csv", root + "stk_limit.csv");
  }
  recentDailyFiles.delete(d);
  recentDailyFiles.set(d, paths);
  if (recentDailyFiles.size > 6) {
    const [old, files] = recentDailyFiles.entries().next().value;
    recentDailyFiles.delete(old);
    for (const path of files) {
      if (!paths.includes(path)) state.resourceReads?.delete(localUrl(path));
    }
  }
  warmDailyFiles(paths);
}

function dailyTurnEntry(date) {
  const params = new URLSearchParams(location.search);
  if (!window.history?.pushState || location.protocol === "file:" || params.has("view") ||
      state.compactFatalError || state.lateResearch || state.d23SupplementActive ||
      !state.publishedRevision?.head_sha || !state.publishedRevision.run_id ||
      date === LATE_RESEARCH_DAY || date === "20260923" ||
      els.mainContent.getAttribute("aria-busy") === "true" ||
      state.resourceReads?.size >= 100) return null;
  return state.dailyNavigation?.find(entry => entry.signal_date === date);
}

let turningDaily = false;
async function switchDailyPage(url, entry, push) {
  turningDaily = true;
  els.prevBtn.disabled = els.nextBtn.disabled = els.refreshBtn.disabled = true;
  els.mainContent.setAttribute("aria-busy", "true");
  els.statusBand.className = "status-band warn";
  els.statusTitle.textContent = `正在核验 D ${dateText(entry.signal_date)} 名单…`;
  document.getElementById("x3-title")?.closest("dialog")?.close();
  els.stagePanel.style.minHeight = els.stagePanel.offsetHeight + "px";
  els.stagePanel.style.visibility = "hidden";
  els.stageContent.replaceChildren();
  els.signalDate.textContent = els.execDate.textContent = els.exitDate.textContent = "—";
  els.brandDates.textContent = els.footer.textContent = "";
  const risk = document.getElementById("riskObserverLink");
  risk?.removeAttribute("href");
  try {
    // Recheck the complete release on every turn. Never reuse a different
    // deployment's directory, embedded exit plans, or risk data.
    const probe = localUrl("revision.json?navigation=1");
    warmDailyEntry(entry);
    const check = await readPageResourceBytes(probe).finally(() => state.resourceReads.delete(probe));
    const revision = strictJsonFromBytes(check, "翻页发布版本");
    if (JSON.stringify(revision) !== JSON.stringify(state.publishedRevision)) {
      if (push) location.assign(url.href);
      else location.reload();
      return;
    }
    if (push) history.pushState(null, "", url.href);
    if (risk) risk.href = "risk/?d=" + entry.signal_date;
    state.current = null;
    state.currentRankSort = null;
    await initialize(false);
    els.stagePanel.style.visibility = "";
    els.stagePanel.style.minHeight = "";
    turningDaily = false;
    setNavigation();
  } catch (error) {
    console.warn("翻页时重新读取指定日期", error);
    // A clean document retries the exact requested D. Never show a substitute.
    if (push && location.href !== url.href) location.assign(url.href);
    else location.reload();
  }
}

function installDailyNavigation() {
  const params = new URLSearchParams(location.search);
  if (params.has("view") || location.protocol === "file:") return;
  const paths = ["revision.json", "outputs/decision/three_rank_history/index.json"];
  if (!params.has("d")) paths.push(PRIMARY_D_RUNTIME_INDEX.path);
  warmDailyFiles(paths);
  for (const [button, side] of [[els.prevBtn, "previous"], [els.nextBtn, "next"]]) {
    const prepare = () => {
      if (turningDaily || button.disabled || navigator.connection?.saveData) return;
      const entry = dailyTurnEntry(dailyAdjacentDates()[side]);
      if (entry) warmDailyEntry(entry);
    };
    button.addEventListener("pointerenter", prepare);
    button.addEventListener("focus", prepare);
  }
  window.addEventListener("popstate", () => {
    const selected = new URLSearchParams(location.search).get("d");
    if (!turningDaily && selected === state.dailyRequestedDate) return; // Same-day anchor.
    const entry = !turningDaily && selected && dailyTurnEntry(selected);
    if (entry) void switchDailyPage(new URL(location.href), entry, false);
    else location.reload();
  });
}

// Only the current document's admitted files, after checking its live release.
// revision.json, exact-commit fallbacks and navigation probes never match.
async function dailyReleaseCopy(url) {
  if (location.protocol === "file:" || new URLSearchParams(location.search).has("view")) return null;
  const path = Object.keys(recoveryFiles).find(p => p.startsWith("outputs/decision/") && localUrl(p) === url);
  if (!path) return null;
  try {
    const revision = await publishedRevisionMetadata();
    if (!matchesRecovery(revision)) return null;
    const [digest, encoded] = recoveryFiles[path];
    if (path === revision.candidate_profit_index_url && digest !== revision.candidate_profit_index_sha256) return null;
    const bytes = Uint8Array.from(atob(encoded), c => c.charCodeAt(0));
    if (bytes.length && await sha256Hex(bytes) === digest) return bytes;
  } catch { /* Keep the regular network and recovery chain. */ }
  return null;
}

// Bound the cache to four public files. Each access must match the SHA from
// the current live manifest; callers still perform all their own validation.
async function dailyBoundBytes(path, digest, read) {
  if (!["outputs/decision/three_rank_history/statistics.json",
        "outputs/decision/primary_observation/rows.csv",
        "outputs/decision/compact_statistics_window.json",
        "outputs/decision/candidate_profit_v1/summary.json"].includes(path) ||
      !isSha256(digest) || location.protocol === "file:") return read();
  const url = localUrl(path);
  const store = Promise.resolve().then(() => caches.open("dc20-formal-v1")).catch(() => null);
  const hit = store.then(async cache => {
    const res = await cache?.match(url);
    if (res?.headers.get("X-DC20-Hash") !== digest) return null;
    const bytes = new Uint8Array(await res.arrayBuffer());
    return await sha256Hex(bytes) === digest ? bytes : null;
  }).catch(() => null);
  const verified = await Promise.race([hit, new Promise(resolve => setTimeout(resolve, 90, null))]);
  if (verified) return verified;
  const bytes = await read();
  if (await sha256Hex(bytes) === digest) {
    void store.then(cache => cache?.put(url, new Response(bytes, {headers:{"X-DC20-Hash":digest}}))).catch(() => {});
  }
  return bytes;
}
