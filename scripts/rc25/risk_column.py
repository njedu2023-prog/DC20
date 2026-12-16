"""Project a separate, optional observation into the daily stock table."""
HEADER = '''<th scope="col" class="risk-cell" title="R3 观察成交后扣费亏损至少 8% 的相对风险。分档按固定历史分数划分，仍在验证中。点击等级查看当日详情。">风险等级<small class="row-meta">R3 观察</small></th>'''
UNKNOWN = '''<td class="risk-cell" data-field="risk-level"><span class="risk-band" title="缺少可核对的 D 日风险数据或正式名单">证据不足</span></td>'''
STYLE = """<style id="dc20-risk-column">
  #stagePanel .three-rank-table .risk-cell { text-align:center; white-space:nowrap; width:78px; }
  #stagePanel .risk-band { display:inline-block; box-sizing:border-box; min-width:5.15em; padding:2px 6px;
    text-align:center; border-radius:5px; border:1px solid #cdd5d8; font-size:12px; font-weight:650;
    line-height:1.25; white-space:nowrap; background:#edf0f2; color:#505c62; text-decoration:none; }
  #stagePanel .risk-band[data-level="1"] { background:#146449; border-color:#146449; color:white; }
  #stagePanel .risk-band[data-level="2"] { background:#dff4e4; border-color:#a4d6b2; color:#185d3a; }
  #stagePanel .risk-band[data-level="3"] { background:#fff0b5; border-color:#e6c448; color:#694d00; }
  #stagePanel .risk-band[data-level="4"] { background:#ffd8b3; border-color:#f09a50; color:#853800; }
  #stagePanel .risk-band[data-level="5"] { background:#b62726; border-color:#b62726; color:white; }
  #stagePanel a.risk-band:hover, #stagePanel a.risk-band:focus-visible { outline:2px solid #276a65; outline-offset:2px; }
</style>"""

# The main table renders first. Never block it or match by array position.
SCRIPT = r"""
    async function displayRiskBands(body, contract) {
      try {
        const d = contract.signal_date;
        if (!/^\d{8}$/.test(d) || d < '20260914' || !/^[a-f0-9]{64}$/.test(contract.bundle_sha256)) return;
        const rows = Array.from(body.querySelectorAll('tr[data-code]'));
        const replay = d <= '20261215';
        const caption = body.closest('table')?.querySelector('th.risk-cell small');
        if (caption) caption.textContent = replay ? 'R3 回看' : 'R3 观察';
        const levels = await fetchPagesOnlyPath("risk/levels.json");
        const day = levels?.days?.[d];
        if (levels?.schema !== 'dc20_r3_levels_v1' ||
            levels.model !== 'd5ad51e5fbd4aee1c8aae781129cb520849ad83fbb27352fe3ffef1b59513b7d' ||
            day?.bundle !== contract.bundle_sha256 || day.kind !== (replay ? 'replay' : 'forward')) return;
        const names = ['', '低风险', '一般风险', '较高风险', '高风险', '极高风险'];
        for (const tr of rows) {
          const entry = day.rows?.[tr.dataset.code];
          if (!tr.isConnected || !Array.isArray(entry) || entry.length !== 4) continue;
          const [level, rank, noFill, intraday] = entry;
          if (!Number.isInteger(level) || level < 1 || level > 5 ||
              !Number.isInteger(rank) || String(rank) !== tr.dataset.promotionRank) continue;
          const link = document.createElement('a');
          link.className = 'risk-band';
          link.dataset.level = String(level);
          link.textContent = names[level];
          link.href = 'risk/?d=' + d;
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          const note = [replay ? '历史复算' : 'D 日冻结', 'R3 模拟成交后扣费亏损至少 8% 的风险分档，仍在验证中'];
          if (noFill === true) note.push('R1 模拟未买入提示');
          if (intraday === true) note.push('R2 盘中急跌提示');
          note.push('分档不代表实际概率，点击查看当日风险观察');
          link.title = note.join(' · ');
          link.setAttribute('aria-label', tr.dataset.code + ' ' + link.textContent + '，' + link.title);
          tr.querySelector('[data-field="risk-level"]')?.replaceChildren(link);
        }
      } catch (_) { /* Missing optional evidence must leave the original rankings intact. */ }
    }
"""


def add_risk_column(html):
    # Keep frozen decision.html intact. On template drift omit the projection as a unit.
    render = '    function renderThreeRankWatchlist(plan, contract) {'
    industry = '<th scope="col" class="left">行业</th>'
    cell = '<td class="left" data-field="industry">'
    paint = 'if (table) table.innerHTML = body;'
    hooks = (
        ('</head>', STYLE + '\n</head>'),
        (render, SCRIPT + render),
        (industry, HEADER + industry),
        (cell, UNKNOWN + cell),
        (paint, 'if (table) { table.innerHTML = body; void displayRiskBands(table, contract); }'),
    )
    if any(html.count(key) != 1 for key, _ in hooks):
        print('::warning::Risk column skipped due to daily template changes')
        return html
    for key, value in hooks:
        html = html.replace(key, value, 1)
    # A supplementary research-only list cannot inherit a formal observation.
    for heading, value in (
        ('<th>行业</th><th>晋级</th><th>晋级排序</th>', '<td>${escapeHtml(r.industry)}</td>'),
        ('<th>行业</th><th>晋级</th><th>连板路径</th>', '<td class="left">${escapeHtml(metadata[r.code]?.[0] || "—")}</td>'),
    ):
        if html.count(heading) == html.count(value) == 1:
            html = html.replace(heading, HEADER + heading).replace(value, UNKNOWN + value)
    return html
