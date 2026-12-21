"""Add an independent, read-only X3 indicator to the verified daily Pages entries."""
import re


HEADER = 'X 风除'
OFF = 'X3 仅观察最终盈1，本行不适用'
CELL = (f'<td class="dc20-x3-cell" data-field="x3"><button type="button" class="x3-icon" '
        f'data-state="outside" title="{OFF}" aria-label="{OFF}"></button></td>')

# Inline in both daily pages. Neither page adds a script dependency, waits for X3,
# nor sends any stock identifiers to the feed. The existing sort owns the rows.
VIEW = r"""<style id="dc20-x3-style">
#stagePanel .three-rank-table .dc20-x3-cell { text-align:center; min-width:54px; white-space:nowrap; padding-inline:5px }
#stagePanel .x3-icon { display:inline-grid; place-items:center; vertical-align:middle; cursor:help;
  width:28px; height:28px; padding:0; border:0; color:#65717d; background:transparent; border-radius:50% }
#stagePanel .x3-icon::before { content:""; grid-area:1/1; width:20px; height:20px;
  border-radius:50%; background:#e4e8ec; box-shadow:inset 0 0 0 1px #c8d0d8 }
#stagePanel .x3-icon::after { content:""; grid-area:1/1; width:13px; height:13px; transform:rotate(45deg);
  background:linear-gradient(currentColor,currentColor) center/100% 2.4px no-repeat,
             linear-gradient(currentColor,currentColor) center/2.4px 100% no-repeat }
#stagePanel .x3-icon[data-state="red"] { color:white }
#stagePanel .x3-icon[data-state="red"]::before { background:#cf2331; box-shadow:0 0 0 3px #ffe0e4 }
#stagePanel .x3-icon:focus-visible { outline:2px solid #276a65 }
#dc20-x3-note { position:fixed; z-index:1000; bottom:calc(18px + env(safe-area-inset-bottom)); left:50%;
  transform:translateX(-50%); max-width:calc(100vw - 48px); width:max-content; border-radius:8px;
  padding:9px 12px; font:14px/1.5 system-ui,sans-serif; background:#263640; color:white; pointer-events:none }
</style>
<script id="dc20-x3">
(() => {
  const side = "__SIDE__";
  const raw = 'https://raw.githubusercontent.com/njedu2023-prog/DC20/x3-data/latest.json';
  const api = 'https://api.github.com/repos/njedu2023-prog/DC20/contents/latest.json?ref=x3-data';
  let pending, cache, expires = 0, current, timer;
  async function read(url) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5500);
    try {
      const response = await fetch(url, {cache:'no-store', credentials:'omit', signal:controller.signal,
        headers:url === api ? {Accept:'application/vnd.github.raw+json'} : {}});
      if (!response.ok) return null;
      const data = await response.json();
      if (data?.version === 1 && data.model === 'X3' && Array.isArray(data.rows)) return data.rows;
    } catch (_) { /* A missing independent feed never invalidates the board. */ }
    finally { clearTimeout(timeout); }
    return null;
  }
  async function feed() {
    if (Date.now() < expires) return cache;
    if (!pending) pending = (async () => {
      cache = await read(raw + '?v=' + Math.floor(Date.now()/120000)) || await read(api);
      expires = Date.now() + (cache ? 120000 : 30000);
      pending = null;
      return cache;
    })();
    return pending;
  }
  function show(button, state, note) {
    button.dataset.state = state;
    button.title = 'X3 · ' + note;
    button.setAttribute('aria-label', button.title);
  }
  async function refresh(view) {
    const {button, d, code, stage, recorded} = view;
    const rows = await feed();
    if (current !== view || !button.isConnected) return;
    const matches = rows?.filter(r => r?.side === side && r.d === d);
    const r = matches?.[0];
    const missing = '待核验，灰色不代表安全';
    if (!rows) show(button, 'missing', '数据暂不可用，' + missing);
    else if (!r) show(button, 'missing', '当日暂无记录，' + missing);
    else if (matches.length !== 1 || r.code !== code || r.seat !== 1 || typeof r.recorded !== 'string' ||
             Date.parse(r.recorded) !== Date.parse(recorded) ||
             r.stage !== stage || ![2,3].includes(stage) || r.eligible !== true || typeof r.flag !== 'boolean' ||
             r.reason !== (r.flag ? 'triggered' : 'below_threshold'))
      show(button, 'missing', '证据不足或与当日盈1不符，' + missing);
    else if (r.flag) show(button, 'red', '盈1触发风险预警，四项压力同时达到门槛。尚未通过独立验证');
    else show(button, 'clear', '盈1未触发，仍可能亏损');
  }
  window.dc20X3 = (body, d, recorded) => {
    current = null;
    const first = body.querySelectorAll('tr[data-profit-rank="1"]');
    if (first.length !== 1) return;
    const tr = first[0], button = tr.querySelector('.x3-icon');
    if (!button) return;
    const code = tr.dataset.code;
    const transition = tr.querySelector('[data-field="stage-transition"]')?.textContent;
    const stage = transition === '2→3' ? 2 : transition === '3→4' ? 3 : null;
    if (!/^\d{8}$/.test(d) || !/^\d{6}\.(SH|SZ|BJ)$/.test(code) ||
        !stage || typeof recorded !== 'string' || !Number.isFinite(Date.parse(recorded))) {
      show(button, 'missing', '当日缺少可核对的冻结记录，灰色不代表安全');
      return;
    }
    show(button, 'loading', '正在核对当日盈1');
    current = {button, d, code, stage, recorded};
    void refresh(current);
  };
  function retry() {
    if (!document.hidden && current?.button.isConnected && Date.now() >= expires) void refresh(current);
  }
  document.addEventListener('visibilitychange', retry);
  window.addEventListener('pageshow', retry);
  setInterval(retry, 30000);
  // Native title for mouse users, a short accessible explanation on tap or keyboard activation.
  document.addEventListener('click', event => {
    document.getElementById('dc20-x3-note')?.remove();
    const button = event.target.closest?.('.x3-icon');
    if (!button) return;
    const note = document.createElement('div');
    note.id = 'dc20-x3-note';
    note.setAttribute('role','status');
    note.textContent = button.title;
    document.body.appendChild(note);
    clearTimeout(timer);
    timer = setTimeout(() => note.remove(), 4200);
  });
})();
</script>"""


def _once(html, key, replacement):
    if html.count(key) != 1:
        raise ValueError("missing or ambiguous X3 anchor")
    return html.replace(key, replacement, 1)


def _formal(html):
    # Two reconstructed historical boards also carry R5 cells. Keep those grey.
    heading = '<th scope="col" class="dc20-x3-cell" title="X3 仅观察最终盈1，红色表示触发风险预警">' + HEADER + '</th>'
    html, heads = re.subn(r'<th scope="col" class="risk-cell"[^>]*>.*?</th>', lambda m: m[0]+heading, html)
    html, cells = re.subn(r'<td class="risk-cell" data-field="risk-level">.*?</td>', lambda m: m[0]+CELL, html)
    if not heads or heads != cells:
        raise ValueError("R5 table changed")
    key = 'return {ready:true, candidate:true, rc25:true,'
    html = _once(html, key, key + ' x3Recorded:rc.frozen_at_utc,')
    key = 'void displayRiskBands(table, contract);'
    return _once(html, key, key + ' window.dc20X3?.(table, contract.signal_date, profitView.x3Recorded);')


def _full(html):
    # Apply only to the mounted, checksum-verified daily entry. Auxiliary views,
    # the compact loader and the frozen embedded packet are left byte for byte intact.
    key = "','行业','晋级','连板路径','路径变化','晋级排序'"
    html = _once(html, key, "','" + HEADER + key)
    key = '${risk(r,true)}</td>'
    html = _once(html, key, key + CELL)
    if 'headers[2].className=\'risk-cell\'' in html:
        html = _once(html, "[[7,'promotion_rank'],[9,'rank']]", "[[8,'promotion_rank'],[10,'rank']]")
        html = _once(html, "headers[3].className=headers[5].className='left';",
                     "headers[4].className=headers[6].className='left';")
    else:  # rescue template
        key = '<td>${r.stage}→${r.stage+1}</td>'
        html = _once(html, key, key.replace('<td>', '<td data-field="stage-transition">'))
    html = _once(html, 'th:nth-child(4){text-align:left}', 'th:nth-child(5){text-align:left}')
    key = """$('ranks').innerHTML=a.map(stock).join('')||'<tr><td colspan="15">当日无符合条件的二板、三板股票</td></tr>';"""
    return _once(html, key, key.replace('"15"', '"16"') + """
 const x3head=$('ranks').closest('table').tHead.rows[0].cells[3];
 x3head.className='dc20-x3-cell';
 x3head.title='X3 仅观察最终盈1，红色表示触发风险预警';
 window.dc20X3?.($('ranks'), days[index].d, days[index].forward ? days[index].recorded : null);""")


def add_x3_column(raw: bytes, side: str) -> bytes:
    if b'id="dc20-x3"' in raw or b'class="risk-cell"' not in raw:
        return raw
    try:
        html = {'formal': _formal, 'full': _full}[side](raw.decode('utf-8'))
        return _once(html, '</head>', VIEW.replace('__SIDE__', side) + '\n</head>').encode('utf-8')
    except ValueError:
        print('::warning::X3 display skipped due to a daily template change', side)
        return raw
