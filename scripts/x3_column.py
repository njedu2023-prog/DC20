"""Add an independent, read-only X3 indicator to the verified daily Pages entries."""
from pathlib import Path
import re


HEADER = 'X 风除'
FULL_HEADER = 'X3 极致预警'
OFF = 'X3 仅观察最终盈1，本行不适用'
# All rows share the same paint definitions. The paths in a row have no IDs.
PAINT = (
    '<svg aria-hidden="true" focusable="false" width="0" height="0" style="position:absolute;pointer-events:none">'
    '<defs><linearGradient id="dc20-x3-silver" x2="0" y2="1">'
    '<stop stop-color="#fafcfe"/><stop offset=".48" stop-color="#e8edf2"/>'
    '<stop offset="1" stop-color="#c6d0dc"/></linearGradient>'
    '<linearGradient id="dc20-x3-ruby" x1=".28" y1="0" x2=".62" y2="1">'
    '<stop stop-color="#ff5145"/><stop offset=".55" stop-color="#e01d2d"/>'
    '<stop offset="1" stop-color="#a80824"/></linearGradient></defs></svg>'
)
SHIELD = (
    '<svg class="x3-shield" width="24" height="27" viewBox="0 0 32 36" aria-hidden="true" focusable="false">'
    '<path class="x3-face" d="M14.6 1.9Q16 1.4 17.4 1.9L28.1 5.6Q29.5 6.1 29.5 7.7V16'
    'C29.5 24.5 24.3 30 17.1 33.8Q16 34.4 14.9 33.8C7.7 30 2.5 24.5 2.5 16V7.7'
    'Q2.5 6.1 3.9 5.6Z"/>'
    '<path class="x3-lip" fill="#fff" d="M3.85 16V8Q3.85 7 4.8 6.7L15.1 3.15Q16 2.85 16.9 3.15'
    'L27.2 6.7Q28.15 7 28.15 8V16L27 8.5Q27 8 26.4 7.8L16.8 4.5Q16 4.2 15.2 4.5'
    'L5.6 7.8Q5 8 5 8.5Z"/>'
    '<path class="x3-glint" fill="#fff" d="M3.85 16V8L16 3.7L28.15 8L4.25 19.5Q3.85 17.6 3.85 16Z"/>'
    '<path class="x3-letter" d="M7.75 9.5H13L16 13.6L19 9.5H24.25L18.65 16.4L24.35 23.5H19.05'
    'L16 19.25L12.95 23.5H7.65L13.35 16.4Z"/></svg>'
)
# Full-pool X4 artwork. Only the button state changes, never the X3 signal.
RING_PAINT = (
    '<svg aria-hidden="true" focusable="false" width="0" height="0" style="position:absolute;pointer-events:none">'
    '<defs><linearGradient id="dc20-x4g-ring" x1=".09" y1="0" x2=".75" y2=".9">'
    '<stop stop-color="#b2c5d2"/><stop offset=".5" stop-color="#657c97"/><stop offset="1" stop-color="#344f68"/>'
    '</linearGradient><linearGradient id="dc20-x4g-face" x2="1" y2="1">'
    '<stop stop-color="#f7fbff"/><stop offset="1" stop-color="#dee8f1"/></linearGradient>'
    '<linearGradient id="dc20-x4r-ring" x1=".09" y1="0" x2=".75" y2=".9">'
    '<stop stop-color="#ff8b42"/><stop offset=".5" stop-color="#fa233c"/><stop offset="1" stop-color="#c5012f"/>'
    '</linearGradient><linearGradient id="dc20-x4r-face" x2="1" y2="1">'
    '<stop stop-color="#ff573f"/><stop offset="1" stop-color="#dc092c"/></linearGradient></defs></svg>'
)
RING = (
    '<svg class="x3-ring" width="22" height="25" viewBox="0 0 32 36" aria-hidden="true" focusable="false">'
    '<circle cx="16" cy="18" r="12.18"/>'
    '<g fill="none" stroke-width="2.7" stroke-linejoin="round" stroke-linecap="round">'
    '<path class="ring-arc" d="M24.33 6.11A14.52 14.52 0 0 1 27.88 26.33M7.67 29.89A14.52 14.52 0 0 1 4.12 9.67"/>'
    '<path class="ring-edge" d="M6.03 7.45A14.52 14.52 0 0 1 21.25 4.46M25.97 28.55A14.52 14.52 0 0 1 10.75 31.54"/>'
    '</g><path class="x3-letter" transform="translate(16 18) scale(.84) translate(-16 -16.22)" '
    'd="M7.55 8.75H12.28Q13.05 8.75 13.47 9.38L16.06 13.15L18.77 9.36Q19.19 8.75 19.91 8.75H24.43'
    'L18.87 16.02L24.72 23.68H19.91Q19.13 23.68 18.7 23.04L15.87 19.01L12.96 23.07'
    'Q12.51 23.68 11.78 23.68H7.22L13.1 16.16Z"/></svg>'
)


def _cell(glyph):
    return (f'<td class="dc20-x3-cell" data-field="x3"><button type="button" class="x3-icon" '
            f'data-state="outside" title="{OFF}" aria-label="{OFF}">{glyph}</button></td>')


CELL = _cell(SHIELD)
RING_CELL = ('<td class="dc20-x3-cell" data-field="x3"><button type="button" class="x3-icon" '
             'data-state="outside" disabled title="不适用" aria-label="X3 不适用">' + RING +
             '<span class="x3-label">—</span></button></td>')

SHIELD_COLORS = """#stagePanel .x3-face { fill:url(#dc20-x3-silver) #e4e9ef; stroke:#9ba9b8; stroke-width:1.25 }
#stagePanel .x3-lip { opacity:.9 }
#stagePanel .x3-glint { opacity:.12 }
#stagePanel .x3-letter { fill:#637184 }
#stagePanel .x3-icon[data-state="red"] .x3-shield { filter:drop-shadow(0 1px 1.2px rgb(156 0 24 / .24)) }
#stagePanel .x3-icon[data-state="red"] .x3-face { fill:url(#dc20-x3-ruby) #d3162c; stroke:#b10c22 }
#stagePanel .x3-icon[data-state="red"] .x3-lip { opacity:.46 }
#stagePanel .x3-icon[data-state="red"] .x3-glint { opacity:.09 }
#stagePanel .x3-icon[data-state="red"] .x3-letter { fill:white }"""
RING_COLORS = """#stagePanel .x3-ring circle { fill:url(#dc20-x4g-face) #edf3fa }
#stagePanel .x3-ring .ring-arc { stroke:url(#dc20-x4g-ring) #657c97 }
#stagePanel .x3-ring .ring-edge { stroke:#718ba4 }
#stagePanel .x3-ring .x3-letter { fill:#455d77 }
#stagePanel .x3-icon[data-state="red"] .x3-ring circle { fill:url(#dc20-x4r-face) #dc092c }
#stagePanel .x3-icon[data-state="red"] .ring-arc { stroke:url(#dc20-x4r-ring) #fa233c }
#stagePanel .x3-icon[data-state="red"] .ring-edge { stroke:#f32d41 }
#stagePanel .x3-icon[data-state="red"] .x3-letter { fill:white }"""

# Inline in both daily pages. Neither page adds a script dependency, waits for X3,
# nor sends any stock identifiers to the feed. The existing sort owns the rows.
_TEMPLATE = r"""<style id="dc20-x3-style">
#stagePanel .three-rank-table .dc20-x3-cell { text-align:center; min-width:54px; white-space:nowrap; padding-inline:5px }
#stagePanel .x3-icon { display:inline-grid; place-items:center; vertical-align:middle; cursor:pointer;
  box-sizing:border-box; width:30px; height:30px; padding:0; border:0; border-radius:6px;
  background:transparent; color:#637184; box-shadow:none; touch-action:manipulation }
#stagePanel .x3-icon .__GLYPH__ { display:block; __GLYPH_SIZE__ pointer-events:none;
  filter:drop-shadow(0 1px 1px rgb(33 49 68 / .11)) }
__GLYPH_COLORS__
@media (hover:hover) { #stagePanel .x3-icon:hover .__GLYPH__ { transform:translateY(-1px) } }
#stagePanel .x3-icon:focus-visible { outline:2px solid #276a65; outline-offset:1px }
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


VIEW = (_TEMPLATE.replace('__GLYPH__', 'x3-shield').replace('__GLYPH_COLORS__', SHIELD_COLORS)
        .replace('__GLYPH_SIZE__', 'width:24px; height:27px;'))
def full_view():
    """Inline only on full-pool Pages. The formal board remains self-contained."""
    base = Path(__file__).resolve().parent
    css = (base / 'x3_full.css').read_text(encoding='utf-8')
    js = (base / 'x3_full.js').read_text(encoding='utf-8')
    return ('<style id="dc20-x3-style">' + RING_COLORS + '\n' + css + '</style>\n'
            '<script id="dc20-x3">' + js + '</script>')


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
    marker = '<!-- full-pool-x3-heading -->'
    if marker in html:
        heading = '<th scope="col" class="dc20-x3-cell" title="盈1正式预警，盈2和盈13仅试验。点击查看分项与验证">' + FULL_HEADER + '</th>'
        html = _once(html, marker, heading)
        risk = '${risk(r,true)}</td>'
        html = _once(html, risk, risk + RING_CELL)
        # Current templates read the actual header width, including optional columns.
        if 'colspan="15">当日无符合条件' in html:
            html = _once(html, 'colspan="15">当日无符合条件', 'colspan="16">当日无符合条件')
        hook = "for(const b of document.querySelectorAll('[data-three-rank-sort]')){"
        return _once(html, hook, """window.dc20X3?.($('ranks'), days[index].d, days[index].forward ? days[index].recorded : null, days[index]);
 """ + hook)
    # Older full-pool snapshots use positional headers.
    key = "','行业','晋级','连板路径','路径变化','晋级排序'"
    html = _once(html, key, "','" + FULL_HEADER + key)
    key = '${risk(r,true)}</td>'
    html = _once(html, key, key + RING_CELL)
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
 x3head.title='盈1正式预警，盈2和盈13仅试验。点击查看分项与验证';
 window.dc20X3?.($('ranks'), days[index].d, days[index].forward ? days[index].recorded : null, days[index]);""")


def add_x3_column(raw: bytes, side: str) -> bytes:
    if b'id="dc20-x3"' in raw or b'class="risk-cell"' not in raw:
        return raw
    try:
        html = {'formal': _formal, 'full': _full}[side](raw.decode('utf-8'))
        paint, view = (RING_PAINT, full_view()) if side == 'full' else (PAINT, VIEW)
        html = _once(html, '</body>', paint + '</body>')
        return _once(html, '</head>', view.replace('__SIDE__', side) + '\n</head>').encode('utf-8')
    except ValueError:
        print('::warning::X3 display skipped due to a daily template change', side)
        return raw
