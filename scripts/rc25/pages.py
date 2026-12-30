"""Render the authorized RC25 component on the validated DC20 Pages template.

The original Ridge loader, first-publication proof, attribution, summary and
account input functions stay intact. This component consumes frozen codes only.
"""
import csv
from html import escape
from io import StringIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from . import policy, pages_recovery
from .daily_ranking import daily_ranking
from .risk_column import add_risk_column
from .risk_detail import add_detail_risk, annotate_supplements
from .rc25_ledger import build_ledger, SETTLED, NO_FILL

PATH = "outputs/decision/candidate_profit_v1/rc25.json"
BASE_HTML = "8a541b56836548e505848d17996bc0152eab27a8e454ffd6cdb72d3af32675e0"
LABELS = {"KEEP_SECOND": "保留原第二名", "CONFIRMED_THIRD": "原第三名通过双重确认，升至盈2",
          "FALLBACK_D": "输入未通过校验，沿用 Ridge", "INSUFFICIENT_POOL": "不足三只，保留原排序"}


def _pct(x):
    return "—" if x is None else f"{x:.2%}"


def _money(x):
    return "—" if x is None else f"{x:+,.2f}"


def _slot(s, signal_date):
    result = ("未买入" if s["status"] in NO_FILL else
              _pct(s["net_return"]) if s["status"] == SETTLED else
              "缺席" if s["ts_code"] is None else "待核验")
    name = escape(s["name"] or s["ts_code"] or "—")
    grade = (f'<span class="dc20-risk-detail" data-d="{escape(signal_date)}" '
             f'data-code="{escape(s["ts_code"])}">证据不足</span>') if s["ts_code"] else ""
    return f'{name}{grade}　{result}'


def _table(headings, rows):
    header = "".join(f'<th scope="col">{c}</th>' for c in headings)
    body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows)
    return ('<div class="table-wrap table-scroll-region" tabindex="0">'
            f'<table class="three-rank-table"><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>')


def panel(doc):
    ledger = doc["monitor"]
    title = "正式排序" if doc["enabled"] else "暂停新增，保留已冻结记录"
    if not ledger:
        note = "账本待核验，暂不统计收益"
    elif not ledger["signal_days"]:
        note = "等待首个正式信号 · 0 / 60 日 · 既往业绩归入 Ridge 对照"
    else:
        note = (f'截至 {ledger["as_of_date"]} · 新信号 {ledger["signal_days"]} / 60 日 · '
                f'两席结果齐全 {ledger["complete_days"]} 日 · 盈2换股 {ledger["switch_days"]} 日 · '
                f'数据回退 {ledger["fallback_days"]} 日 · 标签异常 {ledger["invalid_labels"]} 条')
    if doc.get("rejected_days"):
        note += " · 有未通过核验的记录，已隔离，请查看研究台"
    sections = [f'<section id="rc25Monitor" class="panel" aria-labelledby="rc25Title">'
                f'<div class="panel-head"><h2 id="rc25Title">猎锋一号 RC25 · {title}</h2>'
                '<span class="count">D 2026-12-14 起 · 每席模拟 10 万元</span></div>',
                f'<p class="stats-note" style="margin:10px 12px">{note}</p>']
    if ledger and ledger["signal_days"]:
        groups = ledger["groups"]
        sections.append(_table(["名次", "已成交退出", "未买入", "待核验", "缺席", "胜率", "平均扣费收益", "模拟盈亏（元）"],
            [[f"盈{i}", g["settled"], g["no_fill"], g["pending"], g["missing"], _pct(g["win_rate"]),
              _pct(g["mean_net_return"]), _money(g["net_pnl_cny"])]
             for i, g in enumerate([groups["candidate_top1"], groups["candidate_top2"]], 1)]))
        sections.append('<details style="margin:10px 12px"><summary style="cursor:pointer">逐日对照 · '
                        f'两组均可结算 {ledger["paired_days"]} 日 · 相对 Ridge 盈亏差额 '
                        f'{_money(ledger["paired_delta_cny"])} 元</summary>')
        sections.append(_table(["信号日", "盈1", "盈2", "Ridge 第二名", "策略差额（元）", "盈2处理"],
            [[r["signal_date"], _slot(r["slots"][0], r["signal_date"]), _slot(r["slots"][1], r["signal_date"]),
              _slot(r["ridge_second"], r["signal_date"]),
              _money(r["paired_delta_cny"]), LABELS[r["decision"]]] for r in reversed(ledger["rows"])]))
        sections.append('<p class="stats-note">按单席预算乘扣费收益估算。未买入不计胜率，待核验不计盈亏。'
                        '换入股票按同股竞价与退出研究标签核验。仅供人工复核。</p></details>')
    sections.append('</section>')
    return "".join(sections)


def replace_once(text, source, target):
    policy.require(text.count(source) == 1, "TEMPLATE_ANCHOR_" + source[:28])
    return text.replace(source, target, 1)


def _paper_rank10(text):
    """Extend the published Ridge viewer without changing its frozen input loaders."""
    second = '<button type="button" id="paperRank2" aria-pressed="false" aria-controls="profitPaperAccountContent">盈2</button>'
    for old, new in [
        (second, second + second.replace("paperRank2", "paperRank10").replace("盈2", "盈10")),
        ('for (const rank of [1, 2]) {\n        document.getElementById(`paperRank${rank}`)',
         'for (const rank of [1, 2, 10]) {\n        document.getElementById(`paperRank${rank}`)'),
        ('for (const choice of [1, 2]) {', 'for (const choice of [1, 2, 10]) {'),
        ('const schema = rank === 2 ? "dc20_top2_realized_paper_account_v1" : "dc20_top1_realized_paper_account_v1";',
         'const schema = `dc20_top${rank}_realized_paper_account_v1`;'),
        ('(rank === 2 || result.last_exit_date ===', '(rank !== 1 || result.last_exit_date ==='),
        ('''        if (result.rank2_status === "READY" && result.rank2) {
          try {
            view.rank2 = validatePublishedPaperRank(result.rank2, 2, loadedSummary, loadedWindow, active.revision);
          } catch (error) {
            view.rank2Error = String(error?.message || error);
          }
        }''', '''        for (const rank of [2, 10]) {
          const key = `rank${rank}`;
          if (result[key + "_status"] !== "READY" || !result[key]) continue;
          try {
            let account = result[key];
            if (rank === 10) {
              const binding = account.data_bindings;
              executableProfitExpect(!Object.hasOwn(account, "publication") && !Object.hasOwn(binding, "window_sha256")
                && isSha256(binding.research_sha256)
                && binding.research_sha256 === result.research_budget?.dataset_sha256
                && binding.engine_sha256 === result.data_bindings.engine_sha256,
                "盈10研究数据或结算版本不一致");
              // Only the enclosing verified artifact owns the publication and market window.
              account = {...account, publication:result.publication, data_bindings:{
                ...binding, window_sha256:result.data_bindings.window_sha256}};
            }
            view[key] = validatePublishedPaperRank(account, rank, loadedSummary, loadedWindow, active.revision);
          } catch (error) {
            view[key + "Error"] = String(error?.message || error);
          }
        }'''),
        ('''      const result = rank === 1 ? view.result : view.rank2;
      if (!result) {
        node.innerHTML = `<div class="empty">${view.rank2Error
          ? `盈2账本校验失败。${escapeHtml(view.rank2Error)}` : "本次发布暂无可核验的盈2账本。"}</div>`;''',
         '''      const result = rank === 1 ? view.result : view[`rank${rank}`];
      if (!result) {
        const error = view[`rank${rank}Error`];
        node.innerHTML = `<div class="empty">${error
          ? `盈${rank}账本校验失败。${escapeHtml(error)}` : `本次发布暂无可核验的盈${rank}账本。`}</div>`;'''),
        ("MISSING_CANDIDATE:`无盈${rank}候选`,", "NO_RANK:'当日无盈10', PENDING_T:'等待买入日', PENDING_T1:'等待退出日',\n"
         "        MISSING_CANDIDATE:`无盈${rank}候选`,"),
        (' · ${exit}</p>\n        <dl class="paper-cards">',
         ' · ${exit}</p>\n        ${rank === 10 ? \'<p class="paper-intro">盈10按 Ridge 每日冻结的第十名做研究模拟。'
         '当日不足十名则空缺，未买入和待核验记录不计盈亏。</p>\' : ""}\n        <dl class="paper-cards">'),
    ]:
        text = replace_once(text, old, new)
    return text


def render(text, doc):
    # The gated projection is applied only after the base day SHA, contract,
    # full eligible set, original scores, dates and top slots have passed.
    js = """
      const rc = p.rc25;
      if (rc) {
        const base = p.rows.map(r=>r.ts_code);
        const codes = base.slice();
        const labels = __LABELS__;
        if (rc.decision === 'CONFIRMED_THIRD' && codes.length >= 3)
          [codes[1],codes[2]] = [codes[2],codes[1]];
        const release = state.candidateProfitActivation.revision?.rc25_release;
        if (rc.model_id !== "hunter1_rc25_v1" || rc.signal_date !== p.signal_date ||
            rc.signal_date < "20261214" || rc.ridge_snapshot_sha256 !== p.snapshot_file_sha256 ||
            !release || release.rejected_days?.includes(p.signal_date) || release.lock_sha256 !== rc.lock_sha256 || rc.lock_sha256 !== "__LOCK__" ||
            !Object.hasOwn(labels,rc.decision) ||
            (codes.length < 3) !== (rc.decision === 'INSUFFICIENT_POOL') ||
            !Array.isArray(rc.final_codes) || rc.final_codes.length !== codes.length ||
            !codes.every((c,i)=>c===rc.final_codes[i]))
          return unavailable("RC25 冻结未通过核验，保留晋级榜");
        return {ready:true, candidate:true, rc25:true,
          badge:"猎锋一号 RC25 · " + labels[rc.decision],
          unscorable:new Set(contract.rows.filter(r=>!byCode.has(r.ts_code)).map(r=>r.ts_code)),
          rows:new Map(rc.final_codes.map((code,i)=>[code,{
            executable_profit_research_rank:i+1, research_joint_proxy_score:byCode.get(code).candidate_score,
            rank_tied:false
          }]))};
      }
"""
    js = js.replace("__LABELS__", json.dumps(LABELS, ensure_ascii=False)).replace("__LOCK__", doc["lock_sha256"])
    anchor = '      return {ready: true, candidate: true, unscorable:new Set(contract.rows.filter(r=>!byCode.has(r.ts_code))'
    text = replace_once(text, anchor, js + anchor)
    text = replace_once(text, anchor,
        '      return {ready: true, candidate: true, badge: p.signal_date >= "20261214" ? "Ridge · 无 RC25 冻结" : "Ridge · 冻结名单", unscorable:new Set(contract.rows.filter(r=>!byCode.has(r.ts_code))')
    badge = """'<span class="count" title="新盈利模型已启用，自然样本仍在积累，不代表实盘表现">新模型 · 验证中</span>'"""
    text = replace_once(text, badge, '''`<span class="count" title="盈1保留 Ridge，盈2仅在原第三名通过双重确认时换股">${escapeHtml(profitView.badge || (profitView.ready ? "Ridge · 冻结名单" : "等待同日冻结"))}</span>`''')
    for original, rendered in [
        ('<section id="compactLedger" class="panel"', panel(doc) + '\n    <section id="compactLedger" class="panel"'),
        ('["rankingWorkspace", "compactLedger", "compactStatistics",', '["rankingWorkspace", "rc25Monitor", "compactLedger", "compactStatistics",'),
        ('href="#compactLedger" data-current-only>盈利前二累计统计', 'href="#rc25Monitor" data-current-only>RC25 前向表现'),
        ('<th scope="col">盈利分<small class="row-meta">非概率', '<th scope="col">${profitView.rc25 ? "Ridge 原分" : "盈利分"}<small class="row-meta">非概率'),
        ('>盈利 Top1 / Top2 · 累计统计</h2>', '>Ridge 对照 · 盈1 / 盈2 累计统计</h2>'),
        ('>盈利次日表现</h2>', '>Ridge 对照 · 盈利次日表现</h2>'),
        ('>盈1模拟账本 ↗', '>Ridge 模拟账本 ↗'),
        ('id="profitPaperAccountTitle">盈1 · 模拟账本', 'id="profitPaperAccountTitle">Ridge 对照 · 模拟账本'),
        ('<p>从 2026-09-14 的信号起，下一交易日竞价模拟买入。', '<p>Ridge 对照账本 · 从 2026-09-14 的信号起，下一交易日竞价模拟买入。'),
        ('const title = `盈${rank} · 模拟账本`;', 'const title = `Ridge 对照 · 盈${rank} 模拟账本`;'),
        ('</span>盈利 Top1 / Top2 · 影子账本</h1>', '</span>Ridge 对照 · 盈利 Top1 / Top2 影子账本</h1>'),
        ('仅新模型；未买与缺失分开。', 'Ridge 对照。未买与缺失分开。'),
        ('`新模型 · ${active.config.enabled', '`Ridge · ${active.config.enabled'),
        ('`新模型 D ${date(summary.effective_from_signal_date)}', '`Ridge 对照 D ${date(summary.effective_from_signal_date)}'),
        ('当前盈1、盈2使用固定 Ridge。', '本栏保留 Ridge 对照。RC25 自 2026-12-14 起单列。'),
        ('${profitView.researchOnly ? "晋级名单 CSV" : "下载 CSV"}', '${profitView.researchOnly || profitView.rc25 ? "晋级名单 CSV" : "下载 CSV"}'),
    ]:
        text = replace_once(text, original, rendered)
    return daily_ranking(_paper_rank10(text))


def _risk_link(html, signal_date):
    # Keep the selected D on historical pages, including the daily.html mirror.
    query = f"?d={signal_date}" if re.fullmatch("[0-9]{8}", str(signal_date)) else ""
    link = (f'<a id="riskObserverLink" href="risk/{query}" target="_blank" '
            'rel="noopener noreferrer">全榜风险观察 ↗</a>')
    anchor = "名单与两项排序</a>"
    script = """<script id="risk-observer-date">
    (() => {
      const d = new URLSearchParams(location.search).get("d");
      const link = document.getElementById("riskObserverLink");
      if (link && /^[0-9]{8}$/.test(d)) link.href = "risk/?d=" + d;
    })();
  </script>"""
    return html.replace(anchor, anchor + link, 1).replace("</body>", script + "\n</body>", 1)


def _risk_live(root, site):
    # Never inherit live history in a test, local preview or other CI job.
    env = os.environ
    return (env.get("GITHUB_ACTIONS") == "true"
            and env.get("GITHUB_REPOSITORY", "").lower() == "njedu2023-prog/dc20"
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_JOB", "").split("/")[-1].strip() == "deploy"
            and env.get("GITHUB_WORKSPACE") == str(root)
            and site == root / "_site" and "PYTEST_CURRENT_TEST" not in env)


def _stage_risk(root, site, write):
    """Publish the observer only after the primary site and both mirrors are complete."""
    try:
        with tempfile.TemporaryDirectory(dir=site, prefix=".risk-") as temp:
            out = Path(temp)
            cmd = [sys.executable, "risk/build.py", "--site", str(out)]
            if _risk_live(root, site):
                cmd.append("--live")
            subprocess.run(cmd, cwd=root, check=True, timeout=90)
            if any(p.is_symlink() for p in out.rglob("*")) or not (out / "index.html").read_bytes().strip():
                raise ValueError("invalid risk site")
            out.rename(site / "risk")
    except Exception as exc:
        print("::warning::Independent risk projection unavailable:", type(exc).__name__)
        try:
            write(site, "risk/index.html", (
                '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                '<title>DC20 · 全榜风险观察</title><h1>本次风险观察未生成</h1>'
                '<p>晋级与盈利排序不受影响。暂无风险数据，请勿解读为低风险。</p>'
                '<a href="../">← 返回每日名单</a></html>').encode())
        except Exception as failure:
            print("::warning::Risk fallback unavailable:", type(failure).__name__)


def _daily_navigation(html, script):
    """Optimize the generated viewer only, before release digests and mirrors."""
    text = html.decode("utf-8")
    anchor = "    function navigateDaily(direction) {"
    text = replace_once(text, anchor, script + "\n" + anchor)
    fallback = "      window.location.assign(url.toString()); // A fresh state prevents cross-D async races."
    text = replace_once(text, fallback, """      if (turningDaily) return;
      const entry = dailyTurnEntry(date);
      if (entry) return switchDailyPage(url, entry, true);
      window.location.assign(url.toString());""")
    read = "      const loaded = await loadPublishedDailyEntry(entry);"
    text = replace_once(text, read, "      warmDailyEntry(entry);\n" + read)
    paint = 'renderPrimaryCoreOnly(new Error("历史D日独立验证加载中"));'
    text = replace_once(text, paint, paint + """
        if (turningDaily) {
          els.stagePanel.style.visibility = "";
          els.prevBtn.disabled = els.nextBtn.disabled = true;
        }""")
    # The public panels consume the verified compact window. The independent
    # historical audit scans two artifacts per day and belongs to research only.
    scan = "void refreshPromotionSlotStatistics().then(() => {"
    text = replace_once(text, scan, "if (research) " + scan)
    start = "initialize(false).catch(showError);"
    text = replace_once(text, start, "installDailyNavigation(); " + start)
    return text.encode("utf-8")


def _prioritize_daily_reads(html, signal_date):
    """Overlap critical reads with HTML transfer. No data is trusted here."""
    if not isinstance(signal_date, str) or not re.fullmatch(r"20[0-9]{6}", signal_date):
        return html
    text = html.decode("utf-8")
    head = """<script id="dc20-start-reads">
    // Responses stay local to this document. Failed speculative reads are retried
    // by the original loader. Never prefetch a date supplied by a query string.
    const dc20EarlyReads = new Map();
    (() => {
      const params = new URLSearchParams(location.search);
      if (params.has("view") || !/^https?:$/.test(location.protocol)) return;
      const paths = ["revision.json", "risk/levels.json", "risk/levels.sha256"];
      if (params.has("d")) paths.push("outputs/decision/three_rank_history/index.json");
      else paths.push("outputs/decision/primary_d_runtime_index.json",
        "outputs/decision/primary_d_receipt_DAILY_DATE.json",
        "outputs/decision/primary_d_runtime_features_DAILY_DATE.csv");
      for (const path of paths) {
        const url = new URL(path, location.href).href;
        dc20EarlyReads.set(url, fetch(url + "?v=" + Date.now(), {cache:"no-store",priority:"high"})
          .then(response => response.ok ? response.arrayBuffer() : null)
          .then(buffer => buffer?.byteLength ? new Uint8Array(buffer) : null)
          .catch(() => null));
      }
    })();
  </script>""".replace("DAILY_DATE", signal_date)
    text = replace_once(text, "</title>", "</title>\n  " + head)
    anchor = "      let pending = reads.get(url);"
    text = replace_once(text, anchor, """      if (!reads.has(url) && typeof dc20EarlyReads !== "undefined" && dc20EarlyReads.has(url)) {
        const early = await dc20EarlyReads.get(url);
        dc20EarlyReads.delete(url);
        if (early && !reads.has(url)) reads.set(url, Promise.resolve(early));
      }
""" + anchor)
    anchor = '          const response = await fetch(`${url}${url.includes("?") ? "&" : "?"}v=${Date.now()}`, { cache: "no-store" });'
    text = replace_once(text, anchor, """          const local = await dailyReleaseCopy(url);
          if (local) return local;
""" + anchor)
    # Only wrap callers that already validate these exact bytes against a fresh
    # binding. Never cache the manifest, live directory, or unbound sources.
    for request, path, digest in (
        ('fetchPublishedBytes(index.statistics_url)', 'index.statistics_url', 'index.statistics_sha256'),
        ('fetchPagesOnlyPath(summary.rows_path, "bytes")', 'summary.rows_path', 'section.rows_sha256'),
    ):
        text = replace_once(text, 'await ' + request + ';',
                            f'await dailyBoundBytes({path}, {digest}, () => {request});')
    text = replace_once(text, 'const raw = await fetchPublishedBytes(summary.rows_path);',
        'const raw = await dailyBoundBytes(summary.rows_path, summary.rows_sha256, () => fetchPublishedBytes(summary.rows_path));')
    text = replace_once(text, '        bytes = await fetchPagesOnlyPath(path, "bytes");',
        '        bytes = await dailyBoundBytes(path, expectedSha256, () => fetchPagesOnlyPath(path, "bytes"));')
    return text.encode("utf-8")


def stage(root, site, read, write, encode, *, daily_navigation=None):
    enabled, lock = policy.release(lambda name: read(root, name))
    revision = json.loads(read(site, "revision.json"))
    days, signals, rejected = [], [], []
    sessions = []
    calendar_sha = None
    try:
        from top10decision.decision.executable_profit_shadow_settlement import CALENDAR_SHA256
        raw_calendar = read(root, "data/market/trade_cal_sse.csv")
        if policy.digest(raw_calendar) == CALENDAR_SHA256:
            calendar_sha = CALENDAR_SHA256
            sessions = [r["cal_date"] for r in csv.DictReader(StringIO(raw_calendar.decode("utf-8-sig")))
                        if r["exchange"] == "SSE" and r["is_open"] == "1" and r["cal_date"] >= policy.START]
    except (KeyError, ValueError, OSError, csv.Error):
        print("::warning::RC25 calendar coverage cannot be verified")

    if "candidate_profit_index_url" in revision:
        index = json.loads(read(site, revision["candidate_profit_index_url"]))
        for entry in index["days"]:
            if entry["signal_date"] < policy.START:
                continue
            raw = read(site, entry["path"])
            policy.require(policy.digest(raw) == entry["sha256"], "INDEX_SHA")
            day = json.loads(raw)
            try:
                policy.validate(day, lock)
            except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
                # Do not let a corrupt optional record hide a verified P0 or a
                # later good signal. The public viewer quarantines the same D.
                rejected.append(entry["signal_date"])
                print("::warning::Rejected RC25 record " + entry["signal_date"])
                continue
            if "rc25" in day:
                days.append(day)
                codes = day["rc25"]["final_codes"]
                m = {row["ts_code"]:row for row in day["rows"]}
                signals.append({**entry, "exec_date":day["exec_date"], "exit_date":day["exit_date"],
                    "decision":day["rc25"]["decision"], "reason":day["rc25"]["reason"],
                    "rows":[{"ts_code":c, "name":m[c]["name"], "rank":i+1, "ridge_rank":m[c]["candidate_rank"]}
                            for i,c in enumerate(codes)]})
    monitor = None
    if "candidate_profit_summary_url" in revision:
        summary = json.loads(read(site, revision["candidate_profit_summary_url"]))
        try:
            monitor = build_ledger(root, days, summary)
        except (KeyError, ValueError, TypeError, ArithmeticError, OSError, AttributeError):
            print("::warning::RC25 monitor unavailable. No substitute performance.")
    doc = {"model_id":policy.MODEL, "enabled":enabled, "effective_from_signal_date":policy.START,
           "lock_sha256":lock, "days":signals, "monitor":monitor,
           "rejected_days":rejected, "primary_signal_date":revision["signal_date"],
           "calendar_sha256":calendar_sha, "open_sessions":sessions, "weights_sha256":policy.WEIGHTS,
           "actual_execution_claimed":False, "profitability_improvement_proven":False}
    raw = encode(doc)
    template = read(site, "index.html")
    policy.require(template == read(site, "decision.html"), "ENTRY_MISMATCH")
    source = read(root, "decision.html")
    stripped = re.sub(rb'<aside id="dc20-truthfulness-banner" [^>]+>[^<]*</aside>', b'', template, count=1)
    policy.require(stripped == source and policy.digest(source) == BASE_HTML, "HTML_VERSION")
    files = pages_recovery.ranking_bytes(site, revision, rejected, read)
    html = pages_recovery.harden(render(template.decode(), doc), replace_once, revision, files)
    html = add_detail_risk(add_risk_column(_risk_link(html, revision["signal_date"]))).encode()
    from scripts.dc20_exit.core import overlay
    html = overlay(root, html, 'formal')
    if daily_navigation is not None:
        html = _daily_navigation(html, daily_navigation)
        html = _prioritize_daily_reads(html, revision["signal_date"])
    from scripts.daily_brand import daily_brand
    html = daily_brand(html, "formal")
    from scripts.x3_column import add_x3_column
    html = add_x3_column(html, "formal")
    from scripts.industry_heat import add_industry_heat
    html = add_industry_heat(root, html, "formal")
    revision["rc25_release"] = {k:doc[k] for k in ("model_id","enabled","effective_from_signal_date","lock_sha256")}
    revision["rc25_release"].update(url=PATH, sha256=policy.digest(raw), html_sha256=policy.digest(html),
            template_sha256=BASE_HTML, signal_days=len(days), rejected_days=rejected)
    write(site, PATH, raw)
    for filename in ("index.html","decision.html"):
        write(site, filename, html)
    core = encode(revision)
    write(site, "revision.json", core)
    pages_recovery.mirrors(site, read, write, core, html, raw)
    _stage_risk(root, site, write)
    annotate_supplements(site, read, write)
    return revision["rc25_release"]


def verify(site, revision, read, fetch):
    release = revision.get("rc25_release")
    if release is None:
        return
    policy.require(release["model_id"] == policy.MODEL and release["url"] == PATH, "PUBLIC_MODEL")
    body = read(site, PATH)
    policy.require(policy.digest(body) == release["sha256"] and fetch(PATH) == body
                   and policy.digest(read(site, "index.html")) == release["html_sha256"], "PUBLIC_BYTES")
