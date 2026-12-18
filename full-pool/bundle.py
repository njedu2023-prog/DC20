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



def exit_display(script):
    """Mount the independent T-close research feed without touching the snapshot or ledger."""
    # Plans are data, never scripts. The original list is complete before the first request.
    helpers=r"""
const planBook = new Map();
const planTime = (s, hour) => Date.parse(fmt(s)+'T'+hour+':00+08:00');
function planCell(row) {
 const day=planBook.get(row.d), p=day?.byCode.get(row.code);
 if (!p) {
   const wait=Date.now()<planTime(row.t,'22:00');
   return '<span class="row-meta">'+(wait?'等待 T '+esc(fmt(row.t))+' 22:00':'待核验')+'</span>';
 }
 const line=(i,time,price)=>'<span class="ep-line"><span>'+i+' '+esc(time)+'</span><b>'+price.toFixed(2)+'</b></span>';
 const show=(q,label)=>{
  const last=q.c?line('③',q.c,q.p3):'<span class="ep-line"><span>③</span><span>不启用</span></span>';
  const title=label+' · 研究冻结 '+day.frozen.slice(0,16).replace('T',' ')+' · T 收盘 '+p.close.toFixed(2)+' 元 · '+
    (q.c?'第三档未成从 '+q.end+' 起尝试退出':'第三档不启用')+' · 前档成交即止';
  return '<span class="ep-plan" title="'+esc(title)+'">'+line('①',q.a,q.p1)+line('②',q.b,q.p2)+last+'</span>';
 };
 return show(p,'价格模型')+(p.fund?'<details class="ep-fund"><summary>资金模型对照</summary>'+show(p.fund,'资金模型研究对照')+'</details>':'');
}
function planStatus(day) {
 const entry=planBook.get(day.d);
 if(!entry)return Date.now()<planTime(day.t,'22:00')?'三档研究 · T 日 22:00 后更新':'三档研究 · 暂无可核验预案';
 const contrast=[...entry.byCode.values()].some(p=>p.fund)?'，资金模型仅作研究对照':'';
 return '三档研究 · 冻结于 '+entry.frozen.slice(0,16).replace('T',' ')+' · '+entry.byCode.size+' 只 · 默认价格模型'+contrast+' · 前档成交即止';
}
function acceptPlans(book) {
 if(!book || book.version!==1 || !Array.isArray(book.days))throw Error('invalid plan feed');
 const known=new Map(days.map(x=>[x.d,{day:x,codes:new Set()}]));
 for(const row of rows)known.get(row.d)?.codes.add(row.code);
 const seen=new Set(), result=new Map();
 const time=s=>typeof s==='string' && /^(?:09|10|11):[0-5][0-9]$/.test(s);
 const money=x=>Number.isFinite(x)&&x>0&&x<1000000&&Math.abs(100*x-Math.round(100*x))<0.000001;
 function cleanPlan(q,close) {
  if(!q||typeof q!=='object'||Array.isArray(q))return null;
  const {a,b,c,end,p1,p2,p3}=q;
  if(!time(a)||!time(b)||a<'09:30'||a>=b||b>='10:00')return null;
  const ref=Math.round(close*100);
  const valid=x=>money(x)&&Math.round(x*100)>=Math.round(ref*90/100)&&Math.round(x*100)<=Math.round(ref*110/100);
  if(!valid(p1)||!valid(p2))return null;
  const skip=c===null&&end===null&&p3===null;
  if(!skip&&!(time(c)&&time(end)&&c>='10:00'&&c<end&&end<='11:30'&&valid(p3)))return null;
  return {a,b,c,end,p1,p2,p3};
 }
 for(const rec of book.days) {
  const m=known.get(rec?.d);
  if(!m)continue;
  if(seen.has(rec.d)){result.delete(rec.d);continue;}
  seen.add(rec.d);
  if(rec.t!==m.day.t || rec.u!==m.day.scheduled_exit || !Array.isArray(rec.rows) ||
     typeof rec.frozen!=='string' || !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?\+08:00$/.test(rec.frozen))continue;
  const stamp=Date.parse(rec.frozen);
  if(!(stamp>=planTime(rec.t,'22:00') && stamp<planTime(rec.u,'09:30') && stamp<=Date.now()))continue;
  const byCode=new Map(), once=new Set();
  for(const p of rec.rows) {
   if(!m.codes.has(p?.code))continue;
   if(once.has(p.code)){byCode.delete(p.code);continue;}
   once.add(p.code);
   if(!money(p.close))continue;
   const base=cleanPlan(p,p.close);
   if(!base)continue;
   const fund=cleanPlan(p.fund,p.close);
   byCode.set(p.code,{...base,close:p.close,fund});
  }
  if(byCode.size)result.set(rec.d,{byCode,frozen:rec.frozen});
 }
 return result;
}
async function loadPlans() {
 if(!/^https?:$/.test(location.protocol))return;
 const read=async(url,accept)=>{
   const res=await fetch(url,{headers:{Accept:accept},cache:'no-store',credentials:'omit',redirect:'error',signal:AbortSignal.timeout(3900)});
   if(!res.ok)throw Error('plan unavailable');
   const text=await res.text();
   if(text.length>8000000)throw Error('oversized plan feed');
   return acceptPlans(JSON.parse(text));
 };
 const book=await read('https://raw.githubusercontent.com/njedu2023-prog/DC20/refs/heads/exit-plan-data/latest.json','application/json')
  .catch(()=>read('https://api.github.com/repos/njedu2023-prog/DC20/contents/latest.json?ref=exit-plan-data','application/vnd.github.raw+json'));
 for(const [d,entry] of book)planBook.set(d,entry);
 const current=days[index], byCode=new Map(today().map(r=>[r.code,r]));
 for(const cell of document.querySelectorAll('#ranks td[data-field="exit-plan"]')) {
   const row=byCode.get(cell.parentElement.dataset.code);
   if(row)cell.innerHTML=planCell(row);
 }
 if($('ep-status'))$('ep-status').textContent=planStatus(current);
}
"""
    changes=[
      ('function stock(r) {',helpers+'function stock(r) {'),
      ('<td title="竞价买入模拟，封板可延持，按实际模拟退出日计算">',
       '<td data-field="exit-plan">${planCell(r)}</td>\n <td title="竞价买入模拟，封板可延持，按实际模拟退出日计算">'),
      ("""'T收盘','T+1净收益<small class="row-meta">模拟退出状态</small>'""",
       """'T收盘','三档退出价<small class="row-meta">价格模型 · 研究</small>','T+1净收益<small class="row-meta">原10点模拟</small>'"""),
      ('<td colspan="14">当日无符合条件','<td colspan="15">当日无符合条件'),
      ('<span class="fp-meta">${esc(data.risk_model)}',
       '<span id="ep-status" class="fp-meta">${esc(planStatus(day))}</span>\n <span class="fp-meta">${esc(data.risk_model)}'),
      ("window.addEventListener('hashchange',route);",
       "window.addEventListener('hashchange',route);\nvoid loadPlans().catch(()=>{});"),
    ]
    for original,replacement in changes:
        if script.count(original)!=1:
            raise ValueError('unexpected full-pool plan mount')
        script=script.replace(original,replacement,1)
    return script


EXIT_STYLE="""<style>
#ranks .ep-plan{display:inline-grid;gap:1px;min-width:108px;font-size:11px;line-height:1.16;font-variant-numeric:tabular-nums}
#ranks .ep-line{display:flex;justify-content:space-between;gap:9px;color:var(--muted)}
#ranks .ep-line b{font-weight:650;color:var(--brand)}
#ranks .ep-fund{padding:0;margin:2px 0 0;border:0;background:none;font-size:11px;line-height:1.25}
#ranks .ep-fund summary{cursor:pointer;color:var(--blue);font-size:11px;line-height:1.25;padding:0;text-align:right}
#ranks .ep-fund .ep-plan{margin-top:3px;border-top:1px solid var(--line);padding-top:3px}
#ranks .ep-fund b{color:var(--blue)}
#ep-status{color:var(--brand)}
</style>"""

def build(html):
    payload=packet(html)
    start,end=html.split(MARKER,1)
    end=end.split('</script>',1)[1]
    end=exit_display(daily_display(end))
    start=start.replace("</head>",EXIT_STYLE+"\n</head>",1)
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
