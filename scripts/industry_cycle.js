
  // D is always the date selected in the daily table. Only the full-pool
  // Pages build supplies this extension. No research data enters a rank.
  const requests = new Map();
  function loadPacket(prefix,digest) {
    if (!/^[a-f0-9]{64}$/.test(digest)) return Promise.reject(Error('Missing digest'));
    const path=`./${prefix}-${digest}.json`;
    if (requests.has(path)) return requests.get(path);
    const request = (async () => {
      const response = await fetch(path,{credentials:'omit',signal:AbortSignal.timeout(15000)});
      if (!response.ok) throw Error('Missing study');
      const bytes = await response.arrayBuffer();
      if (prefix==='cycles' && bytes.byteLength>5_000_000) throw Error('Oversized cycle packet');
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
      if (Array.from(hash,x=>x.toString(16).padStart(2,'0')).join('')!==digest)
        throw Error('Study version mismatch');
      const data = JSON.parse(new TextDecoder().decode(bytes));
      if (data.version!==1 || data.side!=='full') throw Error('Wrong study');
      return data;
    })().catch(err=>{requests.delete(path);throw err});
    requests.set(path,request);
    return request;
  }

  function show(d, items, chosen, code) {
    if (!items.length) return showBasic(d, items, chosen);
    try { openCycle(d,items,chosen,code); }
    catch(err) {
      if (active?.classList.contains('dc-cycle')) {
        active.close();
        active.remove();
      }
      showBasic(d,items,chosen);
    }
  }

  function openCycle(d, items, chosen, code) {
    active?.close();
    const dialog = el('dialog','dc-cycle');
    active = dialog;
    dialog.id='dc-heat';
    dialog.dataset.day=d;
    dialog.setAttribute('aria-labelledby','dh-title');
    const root = el('div');
    root.id='dc-heat-focus';
    const q = selector=>root.querySelector(selector);
    const esc = s=>String(s).replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const md = x=>x.slice(4,6)+'/'+x.slice(6);
    const signed = n=>n==null?'—':n<0?'−'+Math.abs(n):n>0?'+'+n:'0';
    const pct = (n,t)=>n==null||!t?'—':(100*n/t).toFixed(1)+'%';
    const title = ['涨停家数','涨停家数占比','行业成交额占比','主动净流入'];
    const index = history.sessions.indexOf(d);
    const dates = history.sessions.slice(Math.max(0,index-59),index+1);
    const end = dates.length-1;
    // A missing receipt is distinct from zero stocks in a verified market.
    function session(day){
      const tape = history.days[day];
      if (!tape?.length) return null;
      return {
        values:new Map(tape.map(([id,count,,,codes])=>[id,{count,codes:new Set(codes.split(' '))}])),
        all:new Set(tape.flatMap(row=>row[4].split(' '))),
        run:tape.reduce((n,r)=>n+r[2],0)
      };
    }
    const series=dates.map(session);
    // Keep one extra receipt for the first point of a full 60-day window.
    const priorDay=history.sessions[index-dates.length];
    const prior=priorDay?session(priorDay):null;
    const today=series[end], prev=series[end-1];
    const totalRun=items.reduce((n,a)=>n+a.run,0);
    const pending=items.reduce((n,a)=>n+a.pending,0);
    const fmtDelta=(n,b)=>b==null?'':`<em class="${n>b?'inc':n<b?'dec':''}">${signed(n-b)}</em>`;
    function measure(k,label,v,b,unit) {
      return `<div class="breadthX"><span class="hx" data-symbol="${k}">${label}</span><span><b>${v}</b>${unit} ${fmtDelta(v,b)}</span></div>`;
    }
    root.innerHTML=`<div class="frameX">
      <div class="hr topline"><div class="hx"><span class="titlex" id="dh-title">${panelName}</span>
        <span class="datestamp">${date(d)}</span><span class="mini hideX">收盘复盘</span></div>
        <div class="hx"><button class="iconRound" data-op="help" aria-expanded="false" aria-controls="dh-help" aria-label="统计口径"></button>
          <button class="iconRound" data-op="close" autofocus aria-label="关闭${panelName}"></button></div></div>
      <div class="helpX" hidden id="dh-help">涨停榜按当日涨停家数排序，增量和回落与上一交易日比较。仅看榜内只筛选行业。${rule}
        原规则按近 20 日涨停扩散判断行业阶段，个股独立看涨幅、回撤、成交额和封板变化。周期研究另列市场阶段，并在启动、加速、高潮、减速、退潮之外区分潜伏和分歧。潜伏不代表即将上涨，分歧表示强弱信号不一致，数据不足或无法判断时显示待确认。
        剔除本股后逐日重算行业及市场分母。同行续强指昨日也涨停，回流指此前 5 日涨停过而昨日未涨停，新进指此前 5 日均未涨停。活跃样本为近 20 日曾涨停的行业股票。单股成交占比按行业涨停股中成交额最大的一只计算。
        回流或首轮看本轮连板开始前 20 日有无涨停，量能对比前一交易日。个股图显示未复权收盘价、行情源日涨跌幅和成交额，停牌或缺失处不连线。
        行业和个股指标卡固定对比前一交易日与榜单日。5、20、60 日分别切换各自的曲线范围。点选曲线或用左右箭头逐日查看，读数与前一交易日比较，占比和日涨跌幅的变化以百分点表示。
        成交额占比采用申万二级指数成交额除以全 A 成交额，净额按有成交的指数成分股主动资金净额汇总。成分和涨停行业可能不同，成交合计或覆盖未通过校验时净额待核。上述信息不改变榜单与交易规则。</div>
      <div class="summaryx">${measure('market','市场涨停',today.all.size,prev?.all.size,'家')}${measure('link','已确认连板',totalRun,prev?.run,'家')}${measure('grid','覆盖行业',items.length,prev?.values.size,'个')}</div>
      <div class="cycleBarX">
        <div class="seg cycleModeX" role="group" aria-label="选择周期口径">
          <button data-cycle="study" disabled>周期研究</button><button data-cycle="original" disabled>原规则</button>
        </div>
        <div class="marketX" hidden></div>
        <div class="cycleHintX" role="status"></div>
      </div>
      <div class="hr tbar"><div class="hx"><div class="seg" role="group" aria-label="选择排行">
        <button data-mode="0">涨停榜</button><button data-mode="1">增量榜</button><button data-mode="2">回落榜</button></div>
        <label class="scope"><input type="checkbox">仅看榜内</label></div>
        <div class="hx paginator"><span class="totX"></span><button aria-label="上一组行业" data-op="prev"></button><span class="pageX"></span><button aria-label="下一组行业" data-op="next"></button></div>
      </div>
      <div class="rankings" role="group" aria-label="行业排名"></div>
      <div class="statusX" role="status"></div>
      <section class="auditX sectorX" aria-label="行业趋势和资金参考"></section>
      <section class="auditX detailX" aria-label="个股阶段与行情"></section>
      <section class="dualX" aria-label="榜单双周期对照">
        <div class="hr"><h3>榜内个股 · 双周期对照</h3><span class="mini"></span></div>
        <div class="duoGrid"><div class="pairX headerX"><span>名次 / 股票</span><span>行业</span><span>行业阶段</span><span>个股阶段</span><span>剔除本股</span></div>
        <div class="rowsX"></div><div class="noteX">剔除本股列显示剩余同行的阶段　＊个股阶段对阈值敏感</div></div>
      </section>
      <div class="hr hxNote"><span>收盘研究 · 阶段待前向验证</span><span>涨停家数占比按全市场涨停家数计算</span></div>
    </div>`;
    q('.topline .hx').prepend(icon());
    for(const k of ['prev','next','close','help']) q(`[data-op="${k}"]`).append(glyph(k==='help'?'info':k,17));
    for(const s of root.querySelectorAll('[data-symbol]'))s.prepend(glyph(s.dataset.symbol,16));
    const previousOnly=prev?Array.from(prev.values.keys()).filter(id=>!today.values.has(id))
      .map(id=>({id,name:history.names[id],stocks:[],up:0,score:0,run:0,pending:0})):[];
    const groups=items.concat(previousOnly).map(a=>{
      const n=series.map(x=>x?(x.values.get(a.id)?.count??0):null);
      return {item:a,key:a.name,id:a.id,n,delta:prev?a.up-n[end-1]:null};
    });
    const byKey=new Map(groups.map(a=>[a.key,a]));
    let mode=0, only=!!chosen, pick=chosen?.name??items[0].name, selected=code;
    let span=5, metric=1, page=0, per=12, study, stocks=[], pendingStudy=true;
    let fundIndex=[], stockSpan=5, stockMetric=0, quotes=null, chartState='loading';
    const chartDays={sector:end,stock:end};
    const charts=new Map();
    const stockTitles=['收盘价','日涨跌幅','成交额'];
    const periods=(days,isStock)=>`<div class="hx periodsX" role="group" aria-label="${isStock?'个股':'行业'}趋势周期">${[5,20,60].map(x=>`<button data-${isStock?'stockspan':'span'}="${x}" aria-pressed="${x===days}">${x} 日</button>`).join('')}</div>`;
    // Use the selected day's research labels as a unit. Missing labels in
    // this mode must never silently inherit a phase from the original rules.
    const phases=new Set(['潜伏','启动','加速','高潮','分歧','减速','退潮','待确认']);
    const marketPhases=new Set(['过热','冰点','主升','退潮','修复','震荡','分歧','待确认']);
    const record=v=>!!v&&typeof v==='object'&&!Array.isArray(v);
    const text=(v,empty='')=>typeof v==='string'&&v.trim()?esc(v.trim()):empty;
    const phaseOf=v=>phases.has(v)?v:'待确认';
    const reason=(v,fallback='数据不足或无法判断')=>text(v?.why,fallback);
    let research=null, useResearch=true;
    const activeDay=()=>useResearch?research:null;
    const phase=a=>activeDay()?phaseOf(research.sectors[a.key]?.phase):
      study?.sectors[d]?.[a.key]??(pendingStudy?'核验中':'待确认');
    const tag=(p,star=false)=>`<span class="pillx ${p==='待确认'?'mutedPhase':''}" data-type="${esc(p)}">${esc(p)}${star?'＊':''}</span>`;
    function renderMode(){
      const active=!!activeDay(), market=q('.marketX'), hint=q('.cycleHintX');
      const trial=q('[data-cycle="study"]'), original=q('[data-cycle="original"]');
      trial.disabled=!research;
      original.disabled=!study;
      trial.setAttribute('aria-pressed',String(active||pendingStudy));
      original.setAttribute('aria-pressed',String(!active&&!pendingStudy));
      q('.topline .mini').textContent=active?'收盘复盘 · 周期研究':'收盘复盘';
      market.hidden=!active;
      if(active){
        const m=research.market;
        const label=marketPhases.has(m.phase)?m.phase:'待确认';
        market.innerHTML=`<strong>市场 · ${label}</strong><span>${reason(m)}</span>`;
        hint.textContent='潜伏不代表即将上涨，分歧表示信号不一致，待确认表示数据不足或无法判断。';
      }else{
        market.replaceChildren();
        hint.textContent=pendingStudy?'正在核验周期数据…':!study?'周期数据暂不可用':!research?
          '当日周期研究数据不完整，已显示原规则。':'当前显示原规则的行业、个股及同行阶段。';
      }
    }
    const bindStocks=()=>{
      const verified=new Map(items.flatMap(a=>a.stocks.map(s=>[s.code,{...s,industry:a.name}])));
      stocks=Array.from(document.querySelectorAll('#ranks tr[data-code]'),row=>{
        const c=row.dataset.code, hit=verified.get(c);
        const industry=hit?.industry??row.querySelector('[data-industry]')?.dataset.industry??'—';
        const a=byKey.get(industry);
        // Only match the same date, code and industry in this edition.
        const base=hit?study?.stocks[d]?.[c]:null;
        const rowStudy=hit?activeDay()?.stocks[c]:null;
        const state=!activeDay()?base:record(rowStudy)?{
          ...rowStudy, phase:phaseOf(rowStudy.phase), peer:phaseOf(rowStudy.peer)
        }:null;
        const rank=Number(row.dataset.profitRank)||null;
        const name=hit?.name||row.querySelector('.company-line')?.firstChild?.textContent?.trim()||c;
        return {row,code:c,name,rank,industry,hit,base,state,sector:hit&&a?phase(a):'待核',
          prom:Number(row.dataset.promotionRank)||null,stage:row.querySelector('[data-field="stage-transition"]')?.textContent.split('→')[0]};
      }).sort((a,b)=>(a.rank||Infinity)-(b.rank||Infinity)||(a.prom||Infinity)-(b.prom||Infinity));
    };
    function pool(){
      const list=groups.filter(a=>(!only||a.item.stocks.length)&&(mode===0?a.n[end]>0:mode===1?a.delta>0:a.delta<0));
      if(mode)list.sort((a,b)=>(mode===1?1:-1)*(b.delta-a.delta)||b.n[end]-a.n[end]||a.key.localeCompare(b.key,'zh-CN'));
      return list;
    }
    function renderRanks(){
      const list=pool();
      if(!list.some(a=>a.key===pick)){pick=list[0]?.key;selected=null;}
      page=Math.max(0,Math.floor(list.findIndex(a=>a.key===pick)/per));
      const last=Math.max(1,Math.ceil(list.length/per));
      q('.scope input').checked=only;
      q('.pageX').textContent=`${page+1} / ${last}`;
      q('.totX').textContent=list.length+' 个行业';
      q('[data-op="prev"]').disabled=page===0;
      q('[data-op="next"]').disabled=page>=last-1;
      for(const btn of root.querySelectorAll('[data-mode]')){
        btn.setAttribute('aria-pressed',String(Number(btn.dataset.mode)===mode));
        btn.disabled=!prev && btn.dataset.mode!=='0';
      }
      const value=a=>mode?Math.abs(a.delta):a.n[end];
      const max=Math.max(1,...list.map(value));
      function line(a){
        const v=value(a), position=1+list.findIndex(b=>value(b)===v);
        const color=mode===2?'#37a082':v/max>.75?'var(--bar)':v/max>.4?'#fd7849':'#ffaa73';
        return `<button class="rowX" data-id="${a.id}" aria-pressed="${pick===a.key}" title="${esc(a.key)} · ${counts(a.item)} · 热度 ${a.item.score} 分">
          <span class="num">${String(position).padStart(2,'0')}</span><span class="indName">${esc(a.key)}</span>
          <span class="meter"><i style="width:${v/max*100}%;background:${color}"></i></span>
          <b>${a.n[end]}</b><span class="dif ${a.delta>0?'inc':a.delta<0?'dec':''}">${signed(a.delta)}</span>${tag(phase(a))}</button>`;
      }
      const slice=list.slice(page*per,(page+1)*per);
      const mid=per===6?slice.length:Math.ceil(slice.length/2);
      const col=arr=>arr.length?`<div class="columnX"><div class="rowX headX"><span>行业 · ${['涨停家数','增加家数','减少家数'][mode]}</span><span>涨停</span><span>较昨</span><span>阶段</span></div>${arr.map(line).join('')}</div>`:'';
      q('.rankings').innerHTML=list.length?col(slice.slice(0,mid))+col(slice.slice(mid)):'<div class="emptyX">当前范围内暂无匹配行业</div>';
    }
    function renderBoard(){
      const title=q('.dualX .mini');
      title.textContent=`全池 ${stocks.length} 只 · 按原盈利名次`;
      const box=q('.rowsX'),top=box.scrollTop;
      box.innerHTML=stocks.map((s,i)=>{
        const r=s.state, p=r?.phase??(pendingStudy?'核验中':'待确认');
        return `<button class="pairX" data-stock="${i}" aria-pressed="${s.code===selected}" ${s.hit?'':'disabled'} title="${esc(s.code+' · '+(s.hit?(r?.why??'周期待核'):'当日行业归属待核'))}">
          <span><small>${s.rank?'盈'+s.rank:'未评'}</small><b>${esc(s.name)}</b></span><span>${esc(s.industry)}</span>${tag(s.sector)}${tag(p,r?.stable===false&&p!=='待确认')}${tag(r?.peer??(pendingStudy?'核验中':'待确认'))}</button>`;
      }).join('')||'<div class="emptyX">当日暂无上榜股</div>';
      box.scrollTop=top;
    }
    function phaseTrail(r){
      const changes=new Map();
      if(Array.isArray(r?.trail))for(const entry of r.trail){
        if(!Array.isArray(entry))continue;
        const [day,p]=entry;
        if(day<=d&&dates.includes(day)&&phases.has(p))changes.set(day,p);
      }
      const days=dates.filter(day=>changes.has(day)).slice(-5);
      if(!days.length)return '';
      return `<div class="trailX" role="group" aria-label="最近个股阶段">
        <span class="trailLabel">个股轨迹</span>
        <div class="trailDays">${days.map(day=>`<span data-date="${day}"><small>${md(day)}</small>${tag(changes.get(day))}</span>`).join('')}</div>
      </div>`;
    }
    function renderFocus(a,s,matched){
      const box=q('.detailX');
      charts.delete('stock');
      if(!s){
        box.innerHTML=`<span class="btnlab">${esc(a.key)} · 当日该行业没有上榜股</span>`;
        return;
      }
      const {state:r,base}=s;
      const n=a.n[end];
      const peers=base||activeDay()?`<div class="peerX"><span>剔除本股后　<b>同行 ${esc(r?.peer??'待确认')} · ${n-1} 家</b></span>
          ${base?`<span>续强 <b>${base.keep}</b>　回流 <b>${base.returned}</b>　新进 <b>${base.fresh}</b></span>`:''}</div>`:'';
      const assessment=activeDay()?`
          <div class="peerWhy">${text(r?.peerWhy,'同行数据不足或无法判断')}</div>
          <div class="pairWhy"><b>双周期</b><span>${text(r?.pair,'行业与个股的关系待确认')}</span></div>
          ${phaseTrail(r)}`:'';
      const options=matched.length>1?`<select class="chooseX" aria-label="切换同一行业的上榜股">${matched.map(stock=>`<option value="${esc(stock.code)}" ${s===stock?'selected':''}>${esc(stock.name)} · 盈${stock.rank??'—'}</option>`).join('')}</select>`:`<strong>${esc(s.name)}</strong>`;
      const detail=`<div class="stockLine">${options}<span class="stageX">个股 · ${esc(r?.phase??(pendingStudy?'核验中':'待确认'))}</span>
          <span class="stocknum">盈${s.rank??'未评'} · 晋${s.prom??'—'}</span>
          <span class="btnlab">${s.stage?esc(s.stage)+' 板　':''}${base?esc(base.route+'·'+base.volume):''}</span>
          <button class="locate" data-op="locate" aria-label="查看名单，定位并高亮该行业上榜股">查看名单${a.item.stocks.length>1?' · '+a.item.stocks.length+' 只':''} →</button></div>
          <div class="peerX"><span class="stockWhy">${reason(r,pendingStudy?'正在核验收盘数据':'当日周期数据不完整，保留原榜名次')}</span>
          ${base?.r5!=null?`<span>近 5 日 <b>${signed(base.r5)}%</b></span>`:''}</div>${peers}${assessment}`;
      const bars=quotes?.[s.code];
      box.innerHTML=`<div class="stockX" aria-live="polite">${detail}</div>`;
      const selector=q('.chooseX');
      if(selector)selector.onchange=()=>{selected=selector.value;render();q('.chooseX')?.focus({preventScroll:true})};
      if(!bars){
        const unavailable=chartState==='failed'?'个股行情暂不可用 <button data-op="retry-stock">重试</button>':
          chartState==='loading'?'正在核验个股行情…':'当日个股行情未齐，暂不展示走势';
        box.insertAdjacentHTML('beforeend',`<div class="fundX">${unavailable}</div>`);
        return;
      }
      const fmt=(v,k)=>!Number.isFinite(v)?'—':k===0?v.toFixed(2)+' 元':k===1?(v>0?'+':'')+v.toFixed(2)+'%':v.toFixed(2)+' 亿';
      const first=Math.max(0,end-stockSpan+1);
      const buttons=stockTitles.map((key,k)=>`<button data-quote="${k}" aria-pressed="${stockMetric===k}"><small>${key}</small><b>${fmt(bars[end-1]?.[k],k)} <span>→ ${fmt(bars[end]?.[k],k)}</span></b></button>`).join('');
      const values=bars.slice(first).map(bar=>bar?.[stockMetric]??null);
      const marked=bars.slice(first).map(bar=>bar?.[3]===1);
      box.insertAdjacentHTML('beforeend',`<div class="hr stockHeading"><h3>${esc(s.name)} · 个股走势 <small>${esc(s.code)}</small></h3>${periods(stockSpan,true)}</div>
        <div class="figX quotesX" role="group" aria-label="个股行情，前一交易日到榜单日" title="${end?md(dates[end-1])+' → ':''}${md(d)} · 切换周期仅改变下方曲线">${buttons}</div>
        <div class="stockPlot"></div>
        <div class="fundX">${stockMetric===0?'<span class="plotKey">未复权收盘价（元）</span><span class="plotKey dotKey">收盘涨停日</span>':stockMetric===1?'<span class="plotKey dotKey upKey">上涨</span><span class="plotKey dotKey downKey">下跌</span>':'当日成交额（亿元）'}<span>缺失值留空</span></div>`);
      reportWindow(box,values,stockSpan);
      attachDailyChart({
        key:'stock',name:s.name+' '+stockTitles[stockMetric],first,values,
        format:v=>fmt(v,stockMetric),before:bars[first-1]?.[stockMetric],
        unit:[' 元',' 个百分点',' 亿'][stockMetric],decimals:2,
        bipolar:stockMetric===1,marked:stockMetric===0?marked:null
      });
    }

    function fund(a) {
      return study?.funds.by[a.key];
    }
    function number(a,i,k,s){
      if(k>1){
        const j=i===-1?study?.funds.dates.indexOf(priorDay):fundIndex[i];
        return fund(a)?.[k===2?'share':'net']?.[j]??null;
      }
      const tape=i===-1?prior:series[i];
      if(!tape)return null;
      const row=tape.values.get(a.id);
      const part=(row?.count??0)-Number(!!s&&row?.codes.has(s.code));
      const market=tape.all.size-Number(!!s&&tape.all.has(s.code));
      return k===0?part:market?part*100/market:null;
    }
    function label(v,k){
      if(!Number.isFinite(v))return '—';
      if(!k)return v+' 家';
      if(k<3)return v.toFixed(k===1?1:2)+'%';
      return (v>0?'+':'')+v.toFixed(2)+' 亿';
    }
    function industryReason(a){
      if(!activeDay())return '';
      const info=research.sectors[a.key];
      const parts=[];
      for(const [key,name] of [['breadth','近 20 日活跃样本中今日上涨'],['top','涨停股中成交额首位占比']]){
        const v=info?.[key];
        if(Number.isFinite(v)&&v>=0&&v<=1)parts.push(`<span>${name} <b>${(100*v).toFixed(1)}%</b></span>`);
      }
      return `<div class="sectorWhy">${reason(info)}</div>${parts.length?`<div class="researchFacts">${parts.join('')}</div>`:''}`;
    }
    function renderEvidence(a){
      const f=fund(a),i=fundIndex[end],first=Math.max(0,end-span+1);
      const available=k=>k<2||!!f&&dates.some((_,j)=>j>=first&&number(a,j,k)!=null);
      if(!available(metric))metric=0;
      const buttons=title.map((key,k)=>{
        const value=j=>label(number(a,j,k),k);
        return `<button data-fig="${k}" aria-pressed="${metric===k}" ${available(k)?'':'disabled'}><small>${k>=2?'申万 · ':''}${key}</small><b>${value(end-1)} <span>→ ${value(end)}</span></b></button>`;
      }).join('');
      const funds=study?.funds;
      const until=funds?.dates.at(-1);
      const match=f?.match[i];
      const scope=f&&i>=0?`<span>申万二级 · ${esc(f.name)}指数 ${f.members[i]} 只</span>
        <span>${md(d)} 成交 ${f.turn[i].toFixed(2)} 亿 / 全 A ${funds.market[i].toLocaleString('zh-CN',{minimumFractionDigits:2})} 亿</span>
        ${match&&match[1]===a.n[end]?`<span>涨停股在指数内 ${match[0]}/${match[1]}</span>`:''}
        ${f.net[i]==null?'<span>当日净额未通过核验</span>':''}`:
        `<span>${!funds?'申万资金参考待核':d>until?'资金参考截至 '+date(until)+'，当日暂无数据':'该行业当日暂无已核验的申万资金参考'}</span>`;
      const outside=match&&match[1]===a.n[end]&&f.outside?.[i];
      q('.sectorX').innerHTML=`<div class="hr"><div class="hx sectorName"><h3>${esc(a.key)} · 趋势与资金参考</h3>
        <span class="stageX">行业 · ${esc(phase(a))}</span></div>${periods(span,false)}</div>
        ${industryReason(a)}
        <div class="figX" role="group" aria-label="前一交易日到榜单日" title="${end?md(dates[end-1])+' → ':''}${md(d)} · 切换周期仅改变下方曲线">${buttons}</div>
        <div class="sectorPlot"></div>
        <div class="fundX">${scope}
          ${outside?.length?`<span class="outsideX">指数外　${outside.map(esc).join('、')}</span>`:''}
          ${metric<2&&selected?'<span class="plotKey">行业</span><span class="plotKey peerKey"></span>':`<span>${metric===3?'红点净流入 · 绿点净流出 · 单位为亿元':'行业成交额 / 全 A 成交额'}</span>`}<span>缺失值留空</span></div>`;
      const s=stocks.find(x=>x.code===selected);
      const values=dates.slice(first).map((_,j)=>number(a,first+j,metric));
      const peers=s&&metric<2?values.map((_,j)=>number(a,first+j,metric,s)):null;
      reportWindow(q('.sectorX'),values,span);
      attachDailyChart({
        key:'sector',name:a.key+' '+title[metric],first,values,
        format:v=>label(v,metric),before:number(a,first-1,metric),
        unit:[' 家',' 个百分点',' 个百分点',' 亿'][metric],decimals:[0,1,2,2][metric],
        bipolar:metric===3,peers,peerName:s?.name
      });
    }
    function reportWindow(box,values,requested){
      const count=values.filter(Number.isFinite).length;
      if(count===requested)return;
      box.querySelector('.fundX').append(el('span','windowX',`可用 ${count} / ${requested} 日`));
    }
    function dailyChange(value,before,decimals,unit){
      if(!Number.isFinite(value))return '<small>当日无数据</small>';
      if(!Number.isFinite(before))return '<small>暂无前日对照</small>';
      const diff=(value-before).toFixed(decimals);
      if(Number(diff)===0)return '<small>较前日持平</small>';
      return `<small data-change="${diff>0?'up':'down'}">较前日 ${diff>0?'+':''}${diff}${unit}</small>`;
    }
    function attachDailyChart({key,name,first,values,format,before,unit,decimals,bipolar,marked,peers,peerName}){
      const box=q('.'+key+'Plot'),last=values.length-1;
      const intervals=Math.min(4,last);
      const stops=Array.from({length:intervals+1},(_,i)=>Math.round(i*last/(intervals||1)));
      const fraction=j=>last?j/last:.5;
      const ticks=stops.map(j=>{
        const day=dates[first+j],value=format(values[j]);
        return `<button data-day="${day}" style="left:${100*fraction(j)}%" aria-label="${date(day)} · ${value}${marked?.[j]?' · 涨停':''}">
          <span>${md(day)}</span><b>${value.replace(/ [亿元]$/,'')}</b></button>`;
      }).join('');
      box.classList.add('chartX');
      box.innerHTML=`<div class="readingX">
        <button data-step="-1" aria-label="前一个交易日">‹</button>
        <output aria-live="off"></output>
        <button data-step="1" aria-label="后一个交易日">›</button></div>
        <svg role="img" aria-label="${esc(name)} · 近 ${values.length} 个交易日"></svg>
        <div class="daysX" role="group" aria-label="选择交易日">${ticks}</div>`;
      const svg=box.querySelector('svg'),output=box.querySelector('output');
      const ticksBox=box.querySelector('.daysX'), [prevDay,nextDay]=box.querySelectorAll('[data-step]');
      const peerKey=peers&&q('.sectorX .peerKey');
      chartDays[key]=Math.max(first,chartDays[key]);
      let hover=null;
      function plot(){
        // The date axis is also the hit-test and drawing area for every period.
        if(!svg.clientWidth)return;
        const i=hover??chartDays[key],j=i-first,day=md(dates[i]);
        const delta=dailyChange(values[j],j===0?before:values[j-1],decimals,unit);
        const limit=marked?.[j]&&Number.isFinite(values[j])?'<em>涨停</em>':'';
        output.innerHTML=`<span>${day}</span><b>${format(values[j])}</b>${limit}${delta}`;
        if(peerKey)peerKey.textContent=`剔除${peerName}后　${day} · ${format(peers[j])}`;
        prevDay.disabled=chartDays[key]===first;
        nextDay.disabled=chartDays[key]===end;
        for(const button of ticksBox.children)button.setAttribute('aria-pressed',button.dataset.day===dates[i]);
        drawChart(svg,j,values,{key,peers,bipolar,marked,stops,axis:ticksBox.getBoundingClientRect()});
      }
      function select(i){
        chartDays[key]=Math.min(end,Math.max(first,i));
        hover=null;
        output.setAttribute('aria-live','polite');
        plot();
      }
      box.onclick=e=>{
        const btn=e.target.closest('button');
        if(btn?.dataset.step)select(chartDays[key]+Number(btn.dataset.step));
        if(btn?.dataset.day)select(dates.indexOf(btn.dataset.day));
      };
      box.onkeydown=e=>{
        if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;
        e.preventDefault();
        select(chartDays[key]+(e.key==='ArrowLeft'?-1:1));
      };
      const hit=e=>{
        const axis=ticksBox.getBoundingClientRect();
        return first+Math.round(last*Math.min(1,Math.max(0,(e.clientX-axis.left)/axis.width)));
      };
      svg.onpointermove=e=>{
        const i=hit(e);
        if(hover!==i){hover=i;output.setAttribute('aria-live','off');plot()}
      };
      svg.onpointercancel=svg.onpointerleave=()=>{
        if(hover!=null){hover=null;plot()}
      };
      svg.onpointerup=e=>{if(e.button===0)select(hit(e))};
      charts.set(key,plot);
      plot();
    }
    function drawChart(svg,idx,values,{key,peers,bipolar,marked,axis,stops}){
      const {height:h,left}=svg.getBoundingClientRect();
      const start=axis.left-left,stop=start+axis.width;
      const step=axis.width/Math.max(1,values.length-1);
      const x=j=>values.length===1?(start+stop)/2:start+j*step;
      const data=values.concat(peers||[]).filter(Number.isFinite);
      const max=data.length?Math.max(...data):0,min=data.length?Math.min(...data):0;
      // Give prices a local range. Keep zero visible for amounts, breadth and signed metrics.
      const room=Math.max(.02,(max-min)*.07);
      let low=marked?Math.max(0,min-room):bipolar?Math.min(0,min):0;
      let high=Math.max(low+.01,marked?max+room:max);
      if(key==='sector'&&bipolar){
        high=Math.max(.001,-min,max);
        low=-high;
      }
      const y=v=>h-8-(v-low)/(high-low)*(h-17);
      let html=`<defs><linearGradient id="hc-${key}" x1="0" x2="0" y1="0" y2="1"><stop stop-color="var(--plot-area)" stop-opacity=".26"/><stop offset="1" stop-color="var(--plot-area)" stop-opacity=".01"/></linearGradient></defs>`;
      for(const v of new Set([low,bipolar?0:(low+high)/2,high])){
        html+=`<path d="M${start} ${y(v)}H${stop}" stroke="var(--plot-grid)" stroke-dasharray="${v===0?'none':'3 4'}"/>`;
      }
      for(const j of stops)html+=`<path d="M${x(j)} 6V${h-4}" stroke="var(--plot-grid)" stroke-dasharray="2 4"/>`;
      function line(arr,peer){
        let segment=[];
        function flush(){
          if(!segment.length)return;
          const ink=peer?'#9deaca':bipolar?'var(--plot-neutral)':'var(--plot-line)';
          const coords=segment.map(j=>x(j)+','+y(arr[j])).join(' ');
          if(segment.length===1){
            if(peer)html+=`<circle cx="${x(segment[0])}" cy="${y(arr[segment[0]])}" r="2" fill="${ink}"/>`;
          }else{
            if(!peer&&!bipolar)html+=`<polygon points="${x(segment[0])},${h-8} ${coords} ${x(segment.at(-1))},${h-8}" fill="url(#hc-${key})"/>`;
            const width=peer?1.5:values.length>20?1.6:2;
            html+=`<polyline points="${coords}" fill="none" stroke="${ink}" stroke-width="${width}" stroke-linejoin="round" stroke-dasharray="${peer?'4 3':'none'}"/>`;
          }
          segment=[];
        }
        arr.forEach((v,j)=>Number.isFinite(v)?segment.push(j):flush());
        flush();
      }
      line(values,false);
      if(peers)line(peers,true);
      const color=j=>{
        if(marked?.[j])return 'var(--plot-dot)';
        if(!bipolar)return 'var(--plot-line)';
        return values[j]>0?'var(--plot-up)':values[j]<0?'var(--plot-down)':'var(--plot-sub)';
      };
      html+=`<path d="M${x(idx)} 3V${h-5}" stroke="var(--plot-sub)" opacity=".55" stroke-dasharray="2 3"/>`;
      if(Number.isFinite(values[idx]))html+=`<path d="M${start} ${y(values[idx])}H${stop}" stroke="${color(idx)}" opacity=".46" stroke-dasharray="3 4"/>`;
      const tiny=Math.min(step*.34,values.length<=5?2.45:values.length<=20?1.9:1.45);
      function dot(j){
        const on=j===idx;
        const radius=on?(key==='stock'?3.95:3.55):marked?.[j]?Math.min(step*.43,tiny+.62):tiny;
        return `<circle class="day-point" cx="${x(j)}" cy="${y(values[j])}" r="${radius}" stroke="${on?'#fff8e9':'var(--plot-ring)'}" stroke-width="${on?1.35:values.length>20 ? .72 : 1}" fill="${color(j)}"/>`;
      }
      values.forEach((v,j)=>{if(j!==idx&&Number.isFinite(v))html+=dot(j)});
      if(Number.isFinite(values[idx]))html+=dot(idx);
      svg.innerHTML=html;
    }
    function render(){
      const lastFocus=dialog.contains(document.activeElement)?document.activeElement:null;
      const parent=lastFocus?.closest('[data-stock],[data-id],[data-fig],[data-span],[data-quote],[data-stockspan],[data-step],button[data-day]');
      const scope=parent?.closest('.stockPlot')?'.stockPlot ':parent?.closest('.sectorPlot')?'.sectorPlot ':'';
      const anchor=parent?.getAttributeNames().find(x=>x.startsWith('data-'));
      renderMode();
      renderRanks();
      const a=byKey.get(pick);
      const matched=stocks.filter(s=>a&&s.industry===pick&&s.hit);
      const s=matched.find(x=>x.code===selected)||matched[0];
      selected=s?.code;
      q('.detailX').hidden=q('.sectorX').hidden=!a;
      charts.clear();
      if(a){
        renderEvidence(a);
        renderFocus(a,s,matched);
      }else{
        q('.sectorX').replaceChildren();q('.detailX').replaceChildren();
      }
      renderBoard();
      if(anchor)q(`${scope}[${anchor}="${parent.getAttribute(anchor)}"]`)?.focus({preventScroll:true});
    }
    async function loadQuotes(){
      const digest=history.trends?.[d];
      if(!digest){chartState='missing';render();return}
      chartState='loading';
      try{
        const packet=await loadPacket('stock-trend',digest);
        if(!packet.bars || JSON.stringify(packet.dates)!==JSON.stringify(dates) ||
           Object.values(packet.bars).some(bars=>!Array.isArray(bars)||bars.length!==dates.length))
          throw Error('Wrong trading window');
        quotes=packet.bars;
        chartState='ready';
      }catch{chartState='failed'}
      if(dialog.open)render();
    }
    function load(){
      pendingStudy=true;
      q('.statusX').textContent='正在核验当日周期…';
      loadPacket('cycles',history.cycles).then(data=>{
        if(!data.sectors || !data.stocks || !data.funds)throw Error('Missing cycles');
        if(!dialog.open)return;
        study=data;
        const day=data.study?.version===1&&data.study.days?.[d];
        research=record(day?.market)&&record(day.sectors)&&record(day.stocks)?day:null;
        fundIndex=dates.map(day=>data.funds.dates.indexOf(day));
        pendingStudy=false;
        q('.statusX').textContent=[
          pending?`连板待核 ${pending} 家`:'',
          !prev?'前一交易日涨停数据缺失，暂停增减比较':'',
          !study.stocks[d]?'当日个股周期未齐，保留原榜':''
        ].filter(Boolean).join(' · ');
        bindStocks();render();
      }).catch(()=>{
        if(!dialog.open)return;
        pendingStudy=false;
        q('.statusX').innerHTML='周期数据暂不可用，仍可查看行业排行。<button data-op="retry">重试</button>';
        bindStocks();render();
      });
    }
    function locate(){
      const s=stocks.find(r=>r.code===selected);
      if(!s?.hit)return;
      dialog.close();
      requestAnimationFrame(()=>{
        s.hit.chip.focus({preventScroll:true});
        s.hit.chip.scrollIntoView({block:'center',inline:'center'});
        for(const {row} of byKey.get(pick).item.stocks){
          row.classList.add('dc-heat-match');
          setTimeout(()=>row.classList.remove('dc-heat-match'),3200);
        }
      });
    }
    root.onclick=e=>{
      const b=e.target.closest('button');if(!b||b.disabled)return;
      const data=b.dataset;
      if(data.op==='close'){dialog.close();return}
      if(data.op==='help'){
        const hint=q('.helpX');hint.hidden=!hint.hidden;
        b.setAttribute('aria-expanded',String(!hint.hidden));
        if(!hint.hidden)dialog.scrollTop=0;
        return;
      }
      if(data.op==='locate'){locate();return}
      if(data.op==='retry'){load();return}
      if(data.op==='retry-stock'){loadQuotes();return}
      if(data.cycle){
        useResearch=data.cycle==='study';
        bindStocks();render();
        return;
      }
      if(data.span!=null||data.fig!=null||data.stockspan!=null||data.quote!=null){
        const a=byKey.get(pick);
        if(data.span!=null||data.fig!=null){
          if(data.span!=null)span=Number(data.span);
          if(data.fig!=null)metric=Number(data.fig);
          renderEvidence(a);
        }else{
          if(data.stockspan!=null)stockSpan=Number(data.stockspan);
          if(data.quote!=null)stockMetric=Number(data.quote);
          const matched=stocks.filter(s=>s.industry===pick&&s.hit);
          renderFocus(a,matched.find(s=>s.code===selected),matched);
        }
        const key=Object.keys(data)[0];
        q('[data-'+key+'="'+data[key]+'"]')?.focus({preventScroll:true});
        return;
      }
      if(data.mode!=null){mode=Number(data.mode);pick=null;selected=null}
      else if(data.id!=null){pick=history.names[Number(data.id)];selected=null}
      else if(data.stock!=null){
        const stock=stocks[Number(data.stock)];
        pick=stock.industry;selected=stock.code;
        if(!pool().some(a=>a.key===pick)) mode=0;
      }else if(data.op==='next'||data.op==='prev'){
        pick=pool()[(page+(data.op==='next'?1:-1))*per].key;selected=null;
      }else return;
      render();
      const focus=q('.detailX');
      if(data.stock!=null&&!focus.hidden){
        const rect=focus.getBoundingClientRect(),host=dialog.getBoundingClientRect();
        if(rect.top<host.top+q('.topline').offsetHeight||rect.bottom>host.bottom)focus.scrollIntoView({block:'nearest'});
      }
    };
    q('.scope input').onchange=e=>{only=e.target.checked;render()};
    dialog.refreshRows=fresh=>{
      const map=new Map(fresh.map(a=>[a.id,a.stocks]));
      items.forEach(a=>{a.stocks=map.get(a.id)||[]});
      bindStocks();render();
    };
    const resize=()=>{
      const size=q('.frameX').clientWidth<=635?6:12;
      if(per!==size){per=size;render()}else charts.forEach(plot=>plot());
    };
    dialog.append(root);
    document.body.append(dialog);
    const observer=new ResizeObserver(resize);
    dialog.addEventListener('close',()=>{
      observer.disconnect();dialog.remove();if(active===dialog)active=null;
    },{once:true});
    dialog.onclick=e=>{if(e.target===dialog)dialog.close()};
    dialog.showModal();
    bindStocks();
    per=q('.frameX').clientWidth<=635?6:12;
    render();
    observer.observe(root);
    load();
    loadQuotes();
  }
