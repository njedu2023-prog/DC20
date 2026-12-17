"""Apply display preferences to the verified daily list, leaving frozen ranks intact."""
from .policy import require


def _daily_display(html: str) -> str:
    """Only project the daily table. Keep the verified status and exit date for detail views."""
    original = '''<td><strong class="${valueTone(row.actual_net_return)}">${signedPct(row.actual_net_return)}</strong><small class="row-meta"><span class="truth-badge ${truthClass(row.validation_status)}">${escapeHtml(row.validation_status_label || "待验证")}</span></small></td>'''
    helper = '''      const netCell = row => {
        const net = finiteNumber(row.actual_net_return);
        const status = row.validation_status;
        const cls = truthClass(status);
        if (cls === "final" && net !== null) {
          return `<strong class="${valueTone(net)}">${net > 0 ? "+" : ""}${pct(net)}</strong>`;
        }
        let label = cls === "final" ? "收益待核验" : row.validation_status_label;
        if (["PENDING_T", "PENDING_T_CLOSE", "PENDING_T1", "PENDING_T1_CLOSE"].includes(status)) {
          const clock = threeRankTruthClock(contract);
          label = clock.t_status !== "MATURE" ? `等待 T ${dateText(contract.exec_date)}`
            : clock.t1_status !== "MATURE" ? `等待 T+1 ${dateText(contract.exit_date)}`
            : "到期数据待更新";
        }
        return `<span class="truth-badge ${cls}">${escapeHtml(label || "待验证")}</span>`;
      };
'''
    anchor = '      const profitView = unifiedProfitView(contract);'
    # A dated list still has the RC25 and promotion summaries and the account link.
    for old, new in (
        ('link.hidden = !currentPage;', 'link.hidden = !currentPage && !state.dailyRequestedDate;'),
        (anchor, helper + anchor),
        (original, '<td data-field="net-return">${netCell(row)}</td>'),
    ):
        require(html.count(old) == 1, "TEMPLATE_DAILY_DISPLAY_" + old[:32])
        html = html.replace(old, new, 1)
    return html


def daily_ranking(html: str) -> str:
    # The promotion list can render before the same-day profit file arrives.
    # Remember clicks, never that temporary fallback or another automatic sort.
    for original, updated in (
        ('const profitView = unifiedProfitView(contract);',
         '''const profitView = unifiedProfitView(contract);
      const profitFirst = contract.signal_date >= "20260914";
      const hasProfitRanks = profitView.ready && profitView.rows.size > 0;'''),
        ('const renderRows = sortField => {', 'const renderRows = (sortField, remember = true) => {'),
        ('state.currentRankSort = {', 'if (remember) state.currentRankSort = {'),
        ('sortField === "mixed_profit_rank" && !profitView.ready',
         'sortField === "mixed_profit_rank" && !hasProfitRanks'),
        ('profitView.ready ? "" : "disabled"', 'hasProfitRanks ? "" : "disabled"'),
        ('remembered.field !== "mixed_profit_rank" || profitView.ready',
         'remembered.field !== "mixed_profit_rank" || hasProfitRanks'),
        ('else renderRows("promotion_rank");',
         'else renderRows(profitFirst && hasProfitRanks ? "mixed_profit_rank" : "promotion_rank", false);'),
        ('[1, 2].includes(row.mixed_profit_rank)',
         '(profitFirst ? [1, 2, 10] : [1, 2]).includes(row.mixed_profit_rank)'),
        # Two historical research views have independent controls. Neither
        # supplies ten scored names. Preserve their notices and missing rows.
        ('render(state.lateResearchSort || "promotion");',
         'render(byCode.size ? state.lateResearchSort || "profit" : "promotion");'),
        ('()=>render(b.dataset.supplementSort)',
         '() => { state.supplementSort = b.dataset.supplementSort; render(state.supplementSort); }'),
        ('render("promotion");',
         'render(rows.some(r => r.profit != null) ? state.supplementSort || "profit" : "promotion");'),
    ):
        require(html.count(original) == 1, "TEMPLATE_DAILY_RANKING_" + original)
        html = html.replace(original, updated, 1)
    return _daily_display(html)
