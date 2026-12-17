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

def build(html):
    payload=packet(html)
    start,end=html.split(MARKER,1)
    end=end.split('</script>',1)[1]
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
