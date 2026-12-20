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
function ceilingCell(row,q,s,close) {
 if(!q||!s)return '';
 const price=x=>x===null?'<span class="ep-missing">无达标</span>':x.toFixed(2);
 const line=(name,points,extra='')=>'<div role="row" class="ep-targets">'+
  '<span role="rowheader">'+name+extra+'</span>'+
  points.map(x=>'<span role="cell">'+price(x)+'</span>').join('')+'</div>';
 const windows=s.legs.map(({start,end},i)=>line(['①','②','③'][i]+' '+esc(start)+'–'+esc(end),q.legs[i],
  i===2&&!s.use3?'<small>未启用 · 仅观察</small>':'')).join('');
 return '<details class="ep-ceiling"><summary>'+
  '<span class="ep-estimate" title="目标命中率 70% 的最高可成交限价估计，不保证成交">'+
  '<span>10点前估价 · 目标70%</span><b>'+price(q.early[1])+'</b></span>'+
  '<span class="ep-expand">最高可成交价</span></summary>'+
  '<div class="ep-ceiling-body">'+
  '<div class="ep-pair"><strong>'+esc(row.name)+' · T+1</strong><span>T收盘 '+close.toFixed(2)+' 元</span></div>'+
  '<div role="table" aria-label="按目标命中率估计的最高可成交限价（元）">'+
  '<div role="row" class="ep-targets"><span role="columnheader">目标命中率</span>'+
  '<span role="columnheader">50%</span><span role="columnheader">70%</span><span role="columnheader">80%</span></div>'+
  line('10点前',q.early)+line('全天',q.day,'<small>仅供参考</small>')+windows+'</div>'+
  '<div class="ep-rule">'+(q.source==='flow'?'量价与资金流':'仅量价')+' · 每笔 10 万元。至少一分钟的最高价须严格高于挂价，且整仓股数不超过该分钟成交量的 1%。</div>'+
  '<div class="ep-rule">各时段单独估计，不含集合竞价。目标概率不保证成交。无达标表示没有候选价达到目标。原三档挂价与 10 点退出规则不变。</div>'+
  '</div></details>';
}
function supportCell(row,s) {
 if(!s)return '';
 const leg=({start,end,price,level,minutes,prob,levelMinutes,levelProb},i)=>{
  const status=i===2?(s.use3?'第三档启用':'第三档仅观察'):'';
  const quotes=(name,x,m,p)=>'<span>'+name+'</span>'+(x===null?
   '<span class="ep-none">'+(start==='09:36'&&end==='09:38'?'时段不足 3 分钟':'未达标')+'</span>':
   '<b>'+x.toFixed(2)+'</b><b>'+m.toFixed(1)+' 分钟</b><b>'+p.toFixed(1)+'%</b>');
  return '<div class="ep-window"><div class="ep-pair"><strong>'+['①','②','③'][i]+' '+esc(start)+'–'+esc(end)+'</strong>'+
   '<span>'+status+'</span></div>'+
   '<div class="ep-quotes"><span></span><span>价格</span><span>预计持续</span><span>≥3 分钟概率</span>'+
   quotes('承接参考',level,levelMinutes,levelProb)+
   quotes(i===2&&!s.use3?'观察价':'原挂价',price,minutes,prob)+'</div></div>';
 };
 return '<details class="ep-support"><summary>承接价与时长</summary><div class="ep-body">'+
  '<div class="ep-pair"><strong>'+esc(row.name)+'</strong><span>'+(s.source==='flow'?'量价与资金流':'仅量价')+' · 10 万元</span></div>'+
  s.legs.map(leg).join('')+
  '<div class="ep-note">各档独立估计。承接参考价不替代原挂价，也不保证成交。</div>'+
  '<details class="ep-help"><summary>承接参考与时长怎么算</summary>'+
  '<p>用 1 分钟行情估算。每分钟最低价须高于所测价格，且整仓股数不超过该分钟成交量的 1%。</p>'+
  '<p>承接参考是连续承接至少 3 分钟的概率达到 50% 的最高候选价。无符合价格时显示未达标。</p>'+
  '<p>预计持续为档内最长连续承接时长的均值，未达成计 0，最长计 10 分钟。各档均不含结束时刻。</p>'+
  '</details></div></details>';
}
// Keep an expanded card in view without moving the surrounding page.
document.addEventListener('toggle',event=>{
 const d=event.target;
 if(!d.open||!d.matches?.('#ranks :is(.ep-support,.ep-ceiling)'))return;
 const box=d.closest('.table-wrap');
 if(!box)return;
 const view=box.getBoundingClientRect(),r=d.getBoundingClientRect();
 if(r.right>view.right)box.scrollLeft+=Math.ceil(r.right-view.right)+7;
 else if(r.left<view.left)box.scrollLeft-=Math.ceil(view.left-r.left)+7;
},true);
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
 return show(p,'价格模型')+ceilingCell(row,p.ceiling,p.support,p.close)+supportCell(row,p.support)+
  (p.fund?'<details class="ep-fund"><summary>资金模型对照</summary>'+show(p.fund,'资金模型研究对照')+'</details>':'');
}
function planStatus(day) {
 const entry=planBook.get(day.d);
 if(!entry)return Date.now()<planTime(day.t,'22:00')?'三档研究 · T 日 22:00 后更新':'三档研究 · 暂无可核验预案';
 const contrast=[...entry.byCode.values()].some(p=>p.fund)?'，资金模型仅作研究对照':'';
 const n=[...entry.byCode.values()].filter(p=>p.support).length;
 return '三档研究 · 冻结于 '+entry.frozen.slice(0,16).replace('T',' ')+' · '+entry.byCode.size+' 只 · 默认价格模型'+contrast+
  (n?' · '+n+' 只可展开承接预测':'')+' · 前档成交即止';
}
function acceptPlans(book) {
 if(!book || book.version!==1 || !Array.isArray(book.days))throw Error('invalid plan feed');
 const known=new Map(days.map(x=>[x.d,{day:x,codes:new Set()}]));
 for(const row of rows)known.get(row.d)?.codes.add(row.code);
 const seen=new Set(), result=new Map();
 const time=s=>typeof s==='string' && /^(?:09|10|11):[0-5][0-9]$/.test(s);
 const money=x=>Number.isFinite(x)&&x>0&&x<1000000&&Math.abs(100*x-Math.round(100*x))<0.000001;
 const inBand=(x,ref)=>money(x)&&Math.round(x*100)>=Math.round(ref*90/100)&&Math.round(x*100)<=Math.round(ref*110/100);
 function cleanCeiling(q,close,support) {
  if(!support||!q||!['flow','volume'].includes(q.source)||!Array.isArray(q.legs)||q.legs.length!==3)return null;
  const ref=Math.round(close*100),low=Math.round(ref*90/100),high=Math.round(ref*110/100);
  // At a higher probability threshold, the highest qualifying price cannot rise.
  for(const points of [q.early,q.day,...q.legs]){
   if(!Array.isArray(points)||points.length!==3)return null;
   let previous=high-1;
   for(const x of points){
    if(x===null){previous=low;continue;}
    if(!money(x))return null;
    const cents=Math.round(x*100);
    if(cents<=low||cents>previous)return null;
    previous=cents;
   }
  }
  return {source:q.source,early:q.early,day:q.day,legs:q.legs};
 }
 function cleanSupport(q,close,base) {
  if(!q||!['flow','volume'].includes(q.source)||typeof q.use3!=='boolean'||!Array.isArray(q.legs)||q.legs.length!==3)return null;
  const ref=Math.round(close*100),legs=[];
  const minute=s=>60*Number(s.slice(0,2))+Number(s.slice(3));
  for(const part of q.legs) {
   if(!part||typeof part!=='object'||Array.isArray(part))return null;
   const {start,end,price,level,minutes,prob,levelMinutes,levelProb}=part;
   if(!time(start)||!time(end)||!inBand(price,ref))return null;
   const span=minute(end)-minute(start);
   const valid=(m,p)=>Number.isFinite(m)&&m>=0&&m<=Math.min(10,span)&&Number.isFinite(p)&&p>=0&&p<=100;
   if(span<(legs.length?3:2)||!valid(minutes,prob)||(span===2&&(level!==null||prob!==0)))return null;
   if(level===null?(levelMinutes!==null||levelProb!==null):
       (!inBand(level,ref)||!valid(levelMinutes,levelProb)||levelProb<50))return null;
   legs.push({start,end,price,level,minutes,prob,levelMinutes,levelProb});
  }
  const [a,b,c]=legs;
  if(a.start<'09:30'||a.start>'09:36'||a.end!==b.start||b.start<'09:38'||b.start>'09:50'||
     b.end!=='10:00'||c.start<'10:00'||c.end>'11:29')return null;
  if(a.start!==base.a||b.start!==base.b||a.price!==base.p1||b.price!==base.p2||q.use3!==Boolean(base.c)||
     (q.use3&&(c.start!==base.c||c.end!==base.end||c.price!==base.p3)))return null;
  return {source:q.source,use3:q.use3,legs};
 }
 function cleanPlan(q,close) {
  if(!q||typeof q!=='object'||Array.isArray(q))return null;
  const {a,b,c,end,p1,p2,p3}=q;
  if(!time(a)||!time(b)||a<'09:30'||a>=b||b>='10:00')return null;
  const ref=Math.round(close*100);
  const valid=x=>inBand(x,ref);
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
   const support=cleanSupport(p.support,p.close,base);
   byCode.set(p.code,{...base,close:p.close,fund,support,ceiling:cleanCeiling(p.ceiling,p.close,support)});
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
#ranks td[data-field="exit-plan"]{max-width:none}
#ranks .ep-ceiling{margin:3px 0 0;padding:0;border:0;font-size:11px;line-height:1.4;font-variant-numeric:tabular-nums}
#ranks .ep-ceiling summary{display:block;cursor:pointer;text-align:right;font-size:11px;padding:0;color:var(--brand)}
#ranks .ep-ceiling summary::-webkit-details-marker{display:none}
#ranks .ep-estimate{display:inline-flex;white-space:nowrap;align-items:baseline;justify-content:space-between;gap:6px;font-weight:600;padding:2px 5px;background:var(--brand-soft);border-radius:4px}
#ranks .ep-estimate b{font-size:12px}
#ranks .ep-missing{color:var(--muted);font-size:11px;font-weight:400}
#ranks .ep-expand{display:block;padding-top:2px}
#ranks .ep-expand:before{content:"▸ ";font-size:12px}
#ranks .ep-ceiling[open] .ep-expand:before{content:"▾ "}
#ranks .ep-ceiling-body{width:266px;max-width:calc(100vw - 48px);padding:6px 8px;margin:5px 0 6px auto;white-space:normal;text-align:left;color:#43544e;background:#f5faf8;border:1px solid #c5dfd7;border-radius:6px}
#ranks .ep-ceiling-body [role=table]{margin:4px 0}
#ranks .ep-targets{display:grid;grid-template-columns:minmax(94px,1.7fr) repeat(3,minmax(0,1fr));align-items:stretch;text-align:right;border-top:1px solid #dcebe6}
#ranks .ep-targets>span{padding:3px 2px;align-content:center;overflow-wrap:anywhere}
#ranks .ep-targets>span:first-child{text-align:left}
#ranks .ep-targets>span:nth-child(3){background:#e2f2ec;color:var(--brand);font-weight:700}
#ranks .ep-targets [role=cell]{color:var(--ink);font-weight:600}
#ranks .ep-targets small{display:block;color:var(--muted);font-size:10px}
#ranks .ep-rule{padding-top:4px;line-height:1.55}
#ranks .ep-support{margin:2px 0 0;padding:0;border:0;font-size:11px;line-height:1.35}
#ranks .ep-support summary{cursor:pointer;color:var(--brand);font-size:11px;line-height:1.35;padding:0;text-align:right}
#ranks .ep-body{width:236px;margin:4px 0 5px auto;padding:6px 8px;border-radius:6px;text-align:left;white-space:normal;background:var(--brand-soft);font-variant-numeric:tabular-nums;color:#43544e}
#ranks .ep-pair{display:flex;align-items:baseline;justify-content:space-between;gap:6px;line-height:1.55}
#ranks .ep-pair strong{color:var(--brand)}
#ranks .ep-quotes{display:grid;grid-template-columns:auto 1fr 1.35fr auto;column-gap:6px;text-align:right;line-height:1.6;align-items:baseline}
#ranks .ep-quotes span:nth-child(4n+1){text-align:left}
#ranks .ep-quotes b{color:var(--ink);font-size:12px;font-weight:650}
#ranks .ep-quotes .ep-none{grid-column:2/-1}
#ranks .ep-window{margin-top:4px;padding:4px 0 0;border-top:1px solid #c5dfd7}
#ranks .ep-note{margin:5px 0;line-height:1.45}
#ranks .ep-help summary{text-align:left}
#ranks .ep-help p{margin:4px 0;line-height:1.45}
@media(min-width:1200px){
 #ranks tr:has(:is(.ep-support,.ep-ceiling)[open]) td{vertical-align:top;padding-top:10px}
 #ranks .ep-ceiling[open]{width:max-content;margin-left:auto}
 #ranks .ep-ceiling-body{width:460px;margin-left:-350px;font-size:12px;padding:8px 12px}
 #ranks .ep-targets>span{padding:3px 8px}
 #ranks .ep-targets small{display:inline;margin-left:5px;font-size:11px}
 #ranks .ep-support[open]{width:108px;margin-left:auto}
 #ranks .ep-body{display:grid;grid-template-columns:repeat(3,1fr);gap:3px 12px;width:736px;margin:6px 0 4px -628px}
 #ranks .ep-body>.ep-pair{grid-column:1/-1;justify-content:start;gap:10px}
 #ranks .ep-window{margin:0}
 #ranks .ep-note{grid-column:1/3;margin:1px 0}
 #ranks .ep-help{grid-column:3;grid-row:3;padding-top:1px}
 #ranks .ep-help summary{text-align:right}
 #ranks .ep-help[open]{grid-column:1/-1;grid-row:4}
 #ranks .ep-help[open] summary{text-align:left}
}
@media(max-width:600px){#ranks :is(.ep-support,.ep-fund,.ep-ceiling) summary{padding:4px 0;font-size:12px}}
#ep-status{color:var(--brand)}
</style>"""

def build(html):
    payload=packet(html)
    # The unpacked model runtime retains the legacy UI. A snapshot refresh must
    # preserve the published interface and update only its offline data packet.
    entry = HERE / 'index.html'
    if entry.is_file():
        source = entry.read_bytes()
        if b'// FULL-POOL LOADER START' in source:
            if hashlib.sha256(source).hexdigest() != (HERE / 'index.sha256').read_text().strip():
                raise ValueError('unverified full-pool entry')
            marker = b'<script type="application/json" id="seed">'
            if source.count(marker) != 1:
                raise ValueError('ambiguous full-pool seed')
            start, end = source.split(marker)
            prior, rest = end.split(b'</script>', 1)
            if json.loads(prior)['asof'] > json.loads(payload)['asof']:
                raise ValueError('full-pool seed would move backwards')
            return start + marker + payload.encode() + b'</script>' + rest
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
    for name in ('index',) if (HERE/'rescue.html').is_file() else ('index','rescue'):
        (HERE/(name+'.html')).write_bytes(page)
        (HERE/(name+'.sha256')).write_text(hashlib.sha256(page).hexdigest()+'\n')
    print(len(page),hashlib.sha256(page).hexdigest())
