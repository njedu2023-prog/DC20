"""Build the entry and data packet. Only allow-listed UI fields from ui.build are exposed."""
import base64, gzip, hashlib, json, sys
from pathlib import Path
HERE = Path(__file__).parent
MARKER = '<script type="application/json" id="snapshot">'

def packet(html):
    body = html.split(MARKER,1)[1].split('</script>',1)[0].encode()
    data = json.loads(body)
    if data['side'] != 'full':
        raise ValueError('foreign site')
    return json.dumps(dict(version=1, asof=data['asof'], sha256=hashlib.sha256(body).hexdigest(),
                    payload=base64.b64encode(gzip.compress(body, compresslevel=9, mtime=0)).decode()),separators=(',',':'))

def daily_display(script):
    """Change the list cell only. Keep exit dates in evidence, comparisons and CSV."""
    original = '''<strong>${value(r.net_return)}</strong><small class="row-meta"><span class="truth-badge ${cls}">${esc(outcome(r))}</span></small>'''
    anchor = 'function stock(r) {'
    helper = '''function netCell(r, cls) {
 if (r.state==='SETTLED' && Number.isFinite(r.net_return)) return `<strong>${value(r.net_return)}</strong>`;
 let label = r.state==='SETTLED' ? '收益待核验' : outcome(r);
 if (r.state==='PENDING' && (r.reason==='PENDING_T' || r.reason==='PENDING_T1')) {
  const due = r.reason==='PENDING_T' ? r.t : r.scheduled_exit;
  if (due<=asof || Date.now()>=Date.parse(fmt(due)+'T15:00:00+08:00')) label='到期数据待更新';
 }
 return `<span class="truth-badge ${cls}">${esc(label)}</span>`;
}
'''
    if script.count(original) != 1 or script.count(anchor) != 1:
        raise ValueError('unexpected full-pool daily table template')
    return script.replace(anchor, helper + anchor, 1).replace(original, '${netCell(r, cls)}', 1)


def build(html):
    payload=packet(html)
    start,end=html.split(MARKER,1)
    end=end.split('</script>',1)[1]
    end=daily_display(end)
    start=start.replace("connect-src 'none'", "connect-src https://raw.githubusercontent.com/njedu2023-prog/DC20/ https://api.github.com/repos/njedu2023-prog/DC20/")
    start=start.replace('<main id="mainContent"', '<div id="streamStatus" hidden role="alert" style="background:#fff4dc;color:#784407;padding:8px 16px"></div><main id="mainContent"')
    j=end.index("(() => {\n'use strict';\nconst $ = id")
    end=end[:j]+(HERE/'live.js').read_text()+end[j:].replace('(() => {','(async () => {',1).replace("const data=JSON.parse($('snapshot').textContent);","const data=await fullPoolData();",1)
    before,after=end.rsplit('})();',1)
    end=before+"""})().catch(() => {
      const msg=document.getElementById('streamStatus');
      msg.hidden=false;
      msg.textContent='全池数据核验失败或浏览器版本过旧，请刷新或使用新版浏览器。';
    });"""+after
    return (start + MARKER + '</script><script type="application/json" id="seed">' + payload + '</script>' + end).encode()

if __name__=='__main__':
    page=build(Path(sys.argv[1]).read_text())
    for name in ('index','rescue'):
        (HERE/(name+'.html')).write_bytes(page)
        (HERE/(name+'.sha256')).write_text(hashlib.sha256(page).hexdigest()+'\n')
    print(len(page),hashlib.sha256(page).hexdigest())
