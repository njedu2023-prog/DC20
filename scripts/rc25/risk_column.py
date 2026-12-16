"""Project a separate, optional observation into the daily stock table."""
from .risk_detail import _mark


HEADER = '''<th scope="col" class="risk-cell" title="猎锋防守 R5（核心版）观察模拟成交后扣费亏损至少 8% 的相对风险。五档尚未通过零倒挂验收。点击等级查看当日详情。">风险等级<small class="row-meta">猎锋防守 R5</small></th>'''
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
        const replay = d <= '20261216';
        const caption = body.closest('table')?.querySelector('th.risk-cell small');
        if (caption) caption.textContent = replay ? 'R5 回看' : 'R5 观察';
        const [bytes, checksum] = await Promise.all(['risk/levels.json','risk/levels.sha256']
          .map(path => fetchPagesOnlyPath(path, 'bytes')));
        const digest = new TextDecoder().decode(checksum).trim();
        if (!/^[a-f0-9]{64}$/.test(digest) || await sha256Hex(bytes) !== digest) return;
        const levels = JSON.parse(new TextDecoder().decode(bytes));
        const day = levels?.days?.[d];
        if (levels?.schema !== 'dc20_r5_levels_v1' || levels.variant !== 'roll_core' ||
            levels.model !== 'f6d10dc27c0e4c376bc926dc9d33f08b0e75ffd41c59857ce61d00ee8af81e05' ||
            levels.engine !== '9af9086adc8bd2af3e6bcd65025a72b40336c406d97c95945fdcdc23ff9a132f' ||
            typeof levels.asof !== 'string' || !/^\d{8}$/.test(levels.asof) || levels.asof < d ||
            day?.bundle !== contract.bundle_sha256 || !/^[a-f0-9]{64}$/.test(day.board_sha) ||
            day.kind !== (replay ? 'replay' : 'forward')) return;
        const names = ['', '低风险', '一般风险', '较高风险', '高风险', '极高风险'];
        for (const tr of rows) {
          const entry = day.rows?.[tr.dataset.code];
          if (!tr.isConnected || !Array.isArray(entry) || entry.length !== 5) continue;
          const [level, rank, noFill, intraday] = entry;
          if (!Number.isInteger(level) || level < 1 || level > 5 ||
              !Number.isInteger(rank) || rank < 1 || rank > 10 || String(rank) !== tr.dataset.promotionRank) continue;
          const link = document.createElement('a');
          link.className = 'risk-band';
          link.dataset.level = String(level);
          link.textContent = names[level];
          link.href = 'risk/?d=' + d;
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          const note = ['猎锋防守 R5（核心版）', replay ? '历史复算' : 'D 日冻结',
            '模拟成交后扣费亏损至少 8% 的相对风险，五档尚未通过零倒挂验收'];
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
    # Bind each late reconstruction to its original D board. The displayed
    # profit rank may differ and must never be used as a risk lookup key.
    for heading, value, d, code, prom, bundle in (
        ('<th>行业</th><th>晋级</th><th>晋级排序</th>', '<td>${escapeHtml(r.industry)}</td>',
         'data.signal_date', 'r.ts_code', 'r.promotion_rank',
         '57c1c17bf5b4ca0403d3d28389ff86f0f94c6ec3f5284d8e2fa942c6fd6d57af'),
        ('<th>行业</th><th>晋级</th><th>连板路径</th>', '<td class="left">${escapeHtml(metadata[r.code]?.[0] || "—")}</td>',
         "'20260923'", 'r.code', 'r.promotion',
         'c48b125c83447acab1be75c6c4a0316fff6cb4ddcef22688b0eaa30d09c181a3'),
    ):
        if html.count(heading) == html.count(value) == 1:
            mark = _mark(d, code, prom, repr(bundle))
            risk = '<td class="risk-cell" data-field="risk-level">' + mark + '</td>'
            html = html.replace(heading, HEADER.replace('猎锋防守 R5</small>', 'R5 回看</small>') + heading)
            html = html.replace(value, risk + value)
    return html
