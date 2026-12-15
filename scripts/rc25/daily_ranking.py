"""Apply display preferences to the verified daily list, leaving frozen ranks intact."""
from .policy import require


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
    return html
