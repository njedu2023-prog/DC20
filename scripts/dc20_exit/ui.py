"""Inject a read-only, offline D-day exit view into the final RC25/full-pool template."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("DC20_EXIT_TEMPLATE " + old[:50])
    return text.replace(old, new, 1)


def _formal(html, setup):
    anchor = "    function renderThreeRankWatchlist(plan, contract) {"
    if anchor not in html:
        return html
    html = _once(html, anchor, setup + "\n" + anchor)
    anchor = "      const poolSize = Number(contract.promotion_pool_size || fixedRows.length);"
    html = _once(html, anchor, '''      const exitView = typeof dc20Exit !== 'function' ? null :
        dc20Exit(contract.signal_date, contract.exec_date, contract.exit_date,
          fixedRows.map(r => [r.ts_code, r.name, r.mixed_profit_rank, r.actual_net_return, r.validation_status_label, Boolean(r.t_suspension_notice)]),
          Boolean(state.dailyRequestedDate) || state.index > 0);
''' + anchor)
    html = _once(html, '<th scope="col">T收盘</th>', '<th scope="col">T收盘</th>${exitView?.head || ""}')
    html = _once(html, '实际成交收益">T+1净收益<small class="row-meta">T+1验证状态</small>',
        '实际成交收益">T+1净收益<small class="row-meta">${exitView ? "组合模拟" : "T+1验证状态"}</small>')
    html = _once(html, '<td data-field="net-return">${netCell(row)}</td>',
        '''${exitView?.cell(row.ts_code) || ""}
          <td data-field="net-return">${exitView?.net(row.ts_code) || netCell(row)}</td>''')
    anchor = '${fixedRows.length ? `<div class="table-wrap table-scroll-region"'
    html = _once(html, anchor, '${exitView?.bar || ""}\n        ' + anchor)
    return html


def _full(html, setup):
    anchor = 'function stock(r) {'
    if anchor not in html:
        return html
    # This edition can rank the entire pool. Keep the original two-seat
    # comparison and surface the other tracked ranks as independent filters.
    if 'window.dc20FocusRanks = ' in html:
        setup = _once(setup, "n=>n!==1&&n!==2", "n=>!window.dc20FocusRanks.includes(n)")
        setup = _once(setup, "['1','盈1'],['2','盈2']",
                      "...window.dc20FocusRanks.map(n=>[String(n),'盈'+n])")
        setup = _once(setup, "['seat1','盈1'],['seat2','盈2']",
                      "...window.dc20FocusRanks.map(n=>['seat'+n,'盈'+n])")
        setup = _once(setup, "valid?'待积累':'待补齐'", "valid?'暂无样本':'待补齐'")
        setup = _once(setup, "全体已包含盈1、盈2。", "各席为全体的子集，未单列的数据标为待补齐。")
    html = _once(html, anchor, setup + '\nlet exitView;\n' + anchor)
    anchor = " const day=days[index],a=today(),n=a.filter(r=>r.rank!=null).length;"
    html = _once(html, anchor, anchor + '''
 exitView=dc20Exit(day.d, day.t, day.scheduled_exit,
   a.map(r=>[r.code, r.name, r.rank, r.net_return, outcome(r)]), index !== days.length-1,
   target => {
     const i=target ? days.findIndex(x=>x.d===target && x.t===day.d && x.scheduled_exit===day.t) : days.length-1;
     if(i<0)return false;
     move(i);
     return true;
   });''')
    # The existing research feed can arrive after a day change. Its updates
    # and historical cards must stay entirely outside the new plan.
    legacy = "'三档退出价<small class=\"row-meta\">价格模型 · 研究</small>'"
    compact = '<th scope="col">三档退出价</th>'
    if compact in html or legacy in html:
        if compact in html:
            html = _once(html, compact, """<th scope="col">${exitView?.heading || '三档退出价'}</th>""")
        else:
            html = _once(html, legacy, "exitView?.heading || " + legacy)
            label = """'T+1净收益<small class="row-meta">原10点模拟</small>'"""
            html = _once(html, label, """exitView ? 'T+1净收益<small class="row-meta">组合模拟</small>' : """ + label)
        html = _once(html, '<td data-field="exit-plan">${planCell(r)}</td>',
            '''${exitView ? exitView.cell(r.code) : '<td data-field="exit-plan">'+planCell(r)+'</td>'}''')
        html = _once(html, '<span id="ep-status" class="fp-meta">${esc(planStatus(day))}</span>',
            '''${exitView ? '' : '<span id="ep-status" class="fp-meta">'+esc(planStatus(day))+'</span>'}''')
        html = _once(html, 'if(row)cell.innerHTML=planCell(row);',
            'if(!exitView && row)cell.innerHTML=planCell(row);')
    else:
        html = _once(html, "'T收盘','T+1净收益", "'T收盘',...(exitView ? [exitView.heading] : []),'T+1净收益")
        anchor = '<td title="竞价买入模拟，封板可延持，按实际模拟退出日计算">'
        html = _once(html, anchor, '${exitView?.cell(r.code) || ""}\n ' + anchor)
    html = _once(html, '<td title="竞价买入模拟，封板可延持，按实际模拟退出日计算">${netCell(r, cls)}</td>',
        '''<td data-field="net-return" title="竞价买入模拟，封板可延持，按实际模拟退出日计算">${exitView?.net(r.code) || netCell(r, cls)}</td>''')
    anchor = '<button class="three-rank-btn" id="export">当日名单 CSV</button></div></div>'
    return _once(html, anchor, anchor + '\n ${exitView?.bar || ""}')


def attach(html: str, side: str, payload: dict) -> str:
    """Do not modify the original signed data, source CSV or account inputs."""
    if not payload or not payload.get('days'):
        return html
    if side not in ('formal', 'full') or payload.get('version') != 1:
        raise ValueError('DC20_EXIT_SCHEMA')
    data = json.dumps(payload, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    data = data.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')
    setup = _once((HERE / "panel.js").read_text(encoding="utf8"), "/*DC20_PAYLOAD*/", data)
    page = (_formal if side == 'formal' else _full)(html, setup)
    if html == page:
        return html
    css = (HERE / 'panel.css').read_text(encoding='utf8')
    return _once(page, '</head>', '<style id="dc20-exit-style">\n' + css + '\n</style></head>')
