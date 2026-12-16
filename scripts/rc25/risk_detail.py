"""Project R5 into stock-name cells only. The original rankings and CSVs remain immutable."""
# The daily table has a dedicated column. Other views use compact inline labels.
# No requests per stock. All tables reuse the page's read-once resource cache.
STYLE = """<style id="dc20-detail-risk-style">
.dc20-risk-detail{display:inline-flex;vertical-align:middle;margin-inline-start:5px;
 white-space:nowrap;font-size:12px;font-weight:600;line-height:1.55;border-radius:5px;
 padding:0 5px;color:#505c62;background:#edf0f2;border:1px solid #cdd5d8}
.dc20-risk-detail[data-level="1"]{background:#146449;color:white;border-color:#146449}
.dc20-risk-detail[data-level="2"]{background:#dff4e4;color:#185d3a;border-color:#a4d6b2}
.dc20-risk-detail[data-level="3"]{background:#fff0b5;color:#694d00;border-color:#e6c448}
.dc20-risk-detail[data-level="4"]{background:#ffd8b3;color:#853800;border-color:#f09a50}
.dc20-risk-detail[data-level="5"]{background:#b62726;color:white;border-color:#b62726}
.dc20-risk-detail a[href]{color:inherit;font:inherit;text-decoration:none}
.dc20-risk-detail a:is(:hover,:focus-visible){text-decoration:underline}
</style>"""

SCRIPT = r"""<script id="dc20-detail-risk">
(() => {
  const names = ['证据不足','低风险','一般风险','较高风险','高风险','极高风险'];
  const selector = 'span.dc20-risk-detail[data-d][data-code]';
  const digest = /^[a-f0-9]{64}$/;
  let pending;
  async function read() {
    const [raw, checksum] = await Promise.all(['risk/levels.json','risk/levels.sha256']
      .map(path => fetchPagesOnlyPath(path,'bytes')));
    const expected = new TextDecoder().decode(checksum).trim();
    if (!digest.test(expected) || await sha256Hex(raw) !== expected) return null;
    const packet = JSON.parse(new TextDecoder().decode(raw));
    if (packet?.schema !== 'dc20_r5_levels_v1' || packet.variant !== 'roll_core' ||
        packet.model !== 'f6d10dc27c0e4c376bc926dc9d33f08b0e75ffd41c59857ce61d00ee8af81e05' ||
        packet.engine !== '9af9086adc8bd2af3e6bcd65025a72b40336c406d97c95945fdcdc23ff9a132f' ||
        !/^20\d{6}$/.test(packet.asof)) return null;
    return packet;
  }
  async function label(el) {
    const {d,code,prom,bundle} = el.dataset;
    if (!/^20\d{6}$/.test(d) || d<'20260914' || !/^\d{6}\.(SH|SZ|BJ)$/.test(code)) return;
    const packet = await (pending ??= read().catch(()=>null));
    const day = packet?.days?.[d];
    if (!el.isConnected || el.dataset.d!==d || el.dataset.code!==code || !day ||
        d>packet.asof || !digest.test(day.board_sha) || !digest.test(day.bundle) ||
        (bundle && bundle!==day.bundle) || day.kind!==(d<'20261217'?'replay':'forward')) return;
    const entry = day.rows?.[code];
    if (!Array.isArray(entry) || entry.length!==5) return;
    const [level,rank] = entry;
    if (!Number.isInteger(level) || level<1 || level>5 || !Number.isInteger(rank) ||
        rank<1 || rank>10 || (prom && prom!==String(rank))) return;
    const link = document.createElement('a');
    link.textContent = names[level];
    link.href = 'risk/?d='+d;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.title = '猎锋防守 R5（核心版） · D '+d+(day.kind==='replay'?' · 历史复算':' · 前向冻结')+' · 查看全榜风险观察';
    link.setAttribute('aria-label', code+' '+names[level]+' '+link.title);
    el.dataset.level = level;
    el.replaceChildren(link);
  }
  function scan(root) {
    if (root.nodeType!==1) return;
    if (root.matches(selector)) void label(root);
    root.querySelectorAll(selector).forEach(label);
  }
  // Also handle monthly pagination, switching accounts, searches and late ledger rendering.
  new MutationObserver(records=>{
    for (const record of records) record.addedNodes.forEach(scan);
  }).observe(document.body,{childList:true,subtree:true});
  scan(document.body);
})();
</script>"""


def _mark(d, code, promotion=None, bundle=None):
    attrs = [('d', d), ('code', code), ('prom', promotion), ('bundle', bundle)]
    fields = ' '.join('data-'+key+'="${escapeHtml(String('+value+' ?? ""))}"'
                      for key,value in attrs if value)
    return ('${'+code+' ? `<span class="dc20-risk-detail" '+fields+
            '>证据不足</span>` : ""}')


def add_detail_risk(html):
    """Use the owning row's D, never the active tab date or the simulated exit date."""
    marks = [
        ("${escapeHtml(t.name || '')}</td>", "t.signal_date", "t.ts_code", None, None),
        ('<strong>${escapeHtml(r.name || "—")}</strong></td>', 'r.signal_date', 'r.ts_code', 'r.promotion_rank', None),
        ('<strong>${escapeHtml(row.name)}</strong></td>', 'entry.signal_date', 'row.ts_code', 'row.promotion_rank', None),
        ('${escapeHtml(row.name)}</td><td>${escapeHtml(dateText(shadow.signal_date))}', 'shadow.signal_date', 'row.ts_code', 'row.promotion_rank', None),
        ('${escapeHtml(nameByCode.get(row.ts_code) || "-")}</td>', 'projection.signal_date', 'row.ts_code', 'row.promotion_rank', None),
        ('${escapeHtml(row.name)}</td><td>${integerText(row.promotion_rank)}', 'projection.signal_date', 'row.ts_code', 'row.promotion_rank', 'contract?.bundle_sha256'),
        ('<td class="left name">${escapeHtml(row.name || "-")}</td>', 'plan?.signal_date', 'row.ts_code', 'row.promotion_rank', None),
    ]
    for anchor, d, code, prom, bundle in marks:
        if html.count(anchor)!=1:
            print('::warning::R5 detail template changed',d,code)
            continue
        html = html.replace(anchor, anchor.replace('</td>', _mark(d,code,prom,bundle)+'</td>',1),1)
    return html.replace('</head>',STYLE+'\n</head>',1).replace('</body>',SCRIPT+'\n</body>',1)


def annotate_supplements(site, read, write):
    """Only edit published copies of read-only supplemental reports, never evidence files."""
    import hashlib
    from html import escape
    import json
    import re

    folder = site / 'outputs/decision/late_candidate_research'
    if not folder.is_dir() or folder.is_symlink():
        return
    packet = {}
    try:
        raw = read(site, 'risk/levels.json')
        if hashlib.sha256(raw).hexdigest() == read(site,'risk/levels.sha256').decode().strip():
            candidate = json.loads(raw)
            if (candidate['schema']=='dc20_r5_levels_v1' and candidate['variant']=='roll_core'
                    and candidate['model']=='f6d10dc27c0e4c376bc926dc9d33f08b0e75ffd41c59857ce61d00ee8af81e05'
                    and candidate['engine']=='9af9086adc8bd2af3e6bcd65025a72b40336c406d97c95945fdcdc23ff9a132f'):
                packet = candidate['days']
    except (OSError, KeyError, TypeError, ValueError):
        print('::warning::R5 supplementary data not available')
    labels = ['证据不足','低风险','一般风险','较高风险','高风险','极高风险']
    for path in sorted(folder.glob('day_????????.html')):
        d = path.stem[4:]
        if not re.fullmatch('20[0-9]{6}',d) or d<'20260914':
            continue
        try:
            rel = path.relative_to(site).as_posix()
            text = read(site,rel).decode()
            if 'dc20-detail-risk-style' in text:
                continue
            board = read(site,f'outputs/decision/three_rank_top10_{d}.json')
            doc = json.loads(board)
            day = packet.get(d,{})
            if (doc['signal_date']!=d or day.get('board_sha')!=hashlib.sha256(board).hexdigest()
                    or day.get('bundle')!=doc['bundle_sha256']
                    or day.get('kind')!=('replay' if d<'20261217' else 'forward')):
                day = {}
            roster = {r['ts_code']:r for r in doc['rows']}
            def badge(code):
                entry = day.get('rows',{}).get(code)
                level = 0
                if (isinstance(entry,list) and len(entry)==5 and entry[1]==roster[code]['promotion_rank']
                        and type(entry[0]) is int and 1<=entry[0]<=5):
                    level = entry[0]
                desc = '历史复算' if d<'20261217' else '前向冻结'
                return (f'<span class="dc20-risk-detail" data-level="{level}">'
                        f'<a href="../../../risk/?d={d}" title="猎锋防守 R5（核心版） · D {d} · {desc}">'
                        f'{labels[level]}</a></span>')
            def table_row(match):
                tr = match.group(0)
                codes = re.findall(r'<td>([0-9]{6}\.(?:SH|SZ|BJ))</td>',tr)
                if len(codes)!=1 or codes[0] not in roster:
                    return tr
                code = codes[0]
                name = escape(roster[code]['name'])
                return tr.replace(f'<td>{name}</td>',f'<td>{name}{badge(code)}</td>',1)
            text = re.sub(r'<tr>.*?</tr>',table_row,text,flags=re.S)
            for code,r in roster.items():
                name = escape(r['name'])
                for token in (' '+code, '（'+code+'）'):
                    if name+token in text:
                        text = text.replace(name+token,name+badge(code)+token)
            text = text.replace('</style>', '</style>'+STYLE,1)
            write(site,rel,text.encode())
        except (KeyError, ValueError, TypeError, AttributeError, OSError) as exc:
            print('::warning::Supplemental risk labels unavailable',d,type(exc).__name__)

