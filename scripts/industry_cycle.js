
  // D is always the date selected in the daily table. Only the full-pool
  // Pages build supplies this extension. No research data enters a rank.
  let cycleRequest;
  function loadCycles() {
    if (cycleRequest) return cycleRequest;
    const digest = history.cycles;
    cycleRequest = (async () => {
      if (!/^[a-f0-9]{64}$/.test(digest)) throw Error('Invalid cycles digest');
      const response = await fetch(`./cycles-${digest}.json`, {
        credentials:'omit', signal:AbortSignal.timeout(15000)
      });
      if (!response.ok) throw Error('Missing study');
      const bytes = await response.arrayBuffer();
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
      if (Array.from(hash,x=>x.toString(16).padStart(2,'0')).join('')!==digest)
        throw Error('Study version mismatch');
      const data = JSON.parse(new TextDecoder().decode(bytes));
      if (data.version!==1 || data.side!=='full' || !data.sectors || !data.stocks || !data.funds)
        throw Error('Wrong study');
      return data;
    })().catch(err=>{cycleRequest=null;throw err});
    return cycleRequest;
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
    const series = dates.map(day=>{
      const tape = history.days[day];
      if (!tape?.length) return null;
      return {
        values:new Map(tape.map(([id,count,,,codes])=>[id,{count,codes:new Set(codes.split(' '))}])),
        all:new Set(tape.flatMap(row=>row[4].split(' '))),
        run:tape.reduce((n,r)=>n+r[2],0)
      };
    });
    const today=series[end], prev=series[end-1];
    const totals=series.map(x=>x?.all.size);
    const totalRun=items.reduce((n,a)=>n+a.run,0);
    const pending=items.reduce((n,a)=>n+a.pending,0);
    const fmtDelta=(n,b)=>b==null?'':`<em class="${n>b?'inc':n<b?'dec':''}">${signed(n-b)}</em>`;
    function measure(k,label,v,b,unit) {
      return `<div class="metric"><span class="hx" data-symbol="${k}">${label}</span><span><b>${v}</b>${unit} ${fmtDelta(v,b)}</span></div>`;
    }
    root.innerHTML=`<div class="frameX">
      <div class="hr topline"><div class="hx"><span class="titlex" id="dh-title">行业热力图</span>
        <span class="datestamp">${date(d)}</span><span class="mini hideX">收盘复盘</span></div>
        <div class="hx"><button class="iconRound" data-op="help" aria-expanded="false" aria-controls="dh-help" aria-label="统计口径"></button>
          <button class="iconRound" data-op="close" autofocus aria-label="关闭行业热力图"></button></div></div>
      <div class="helpX" hidden id="dh-help">涨停榜按当日涨停家数排序，增量和回落与上一交易日比较。仅看榜内只筛选行业。${rule}
        行业看近 20 日的涨停扩散，剔除本股后逐日重算行业及市场分母。同行续强指昨日也涨停，回流指此前 5 日涨停过而昨日未涨停，新进指此前 5 日均未涨停。
        个股独立看本股涨幅、回撤、成交额和封板变化。启动、加速、高潮、减速、退潮为研究判断，证据不足显示待确认。回流或首轮看本轮连板开始前 20 日有无涨停，量能对比前一交易日。
        成交额占比采用申万二级指数成交额除以全 A 成交额，净额按有成交的指数成分股主动资金净额汇总。成分和涨停行业可能不同，成交合计或覆盖未通过校验时净额待核。上述信息不改变榜单与交易规则。</div>
      <div class="summaryx">${measure('market','市场涨停',today.all.size,prev?.all.size,'家')}${measure('link','已确认连板',totalRun,prev?.run,'家')}${measure('grid','覆盖行业',items.length,prev?.values.size,'个')}</div>
      <div class="hr tbar"><div class="hx"><div class="seg" role="group" aria-label="选择排行">
        <button data-mode="0">涨停榜</button><button data-mode="1">增量榜</button><button data-mode="2">回落榜</button></div>
        <label class="scope"><input type="checkbox">仅看榜内</label></div>
        <div class="hx paginator"><span class="totX"></span><button aria-label="上一组行业" data-op="prev"></button><span class="pageX"></span><button aria-label="下一组行业" data-op="next"></button></div>
      </div>
      <div class="rankings" role="group" aria-label="行业排名"></div>
      <div class="statusX" role="status"></div>
      <div class="detailX" aria-live="polite"></div>
      <section class="dualX" aria-label="榜单双周期对照">
        <div class="hr"><h3>榜内个股 · 双周期对照</h3><span class="mini"></span></div>
        <div class="duoGrid"><div class="pairX headerX"><span>名次 / 股票</span><span>行业</span><span>行业阶段</span><span>个股阶段</span><span>剔除本股</span></div>
        <div class="rowsX"></div><div class="noteX">剔除本股列显示剩余同行的阶段　＊个股阶段对阈值敏感</div></div>
      </section>
      <section class="auditX" aria-label="行业趋势和资金参考"></section>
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
    let span=20, metric=0, cur=end, page=0, per=12, study, stocks=[], pendingStudy=true;
    let fundIndex=[];
    const phase=a=>study?.sectors[d]?.[a.key]??(pendingStudy?'核验中':'待确认');
    const tag=(p,star=false)=>`<span class="pillx ${p==='待确认'?'mutedPhase':''}" data-type="${esc(p)}">${esc(p)}${star?'＊':''}</span>`;
    const bindStocks=()=>{
      const verified=new Map(items.flatMap(a=>a.stocks.map(s=>[s.code,{...s,industry:a.name}])));
      stocks=Array.from(document.querySelectorAll('#ranks tr[data-code]'),row=>{
        const c=row.dataset.code, hit=verified.get(c);
        const industry=hit?.industry??row.querySelector('[data-industry]')?.dataset.industry??'—';
        const a=byKey.get(industry);
        // Only match the same date, code and industry in this edition.
        const state=hit?study?.stocks[d]?.[c]:null;
        const rank=Number(row.dataset.profitRank)||null;
        const name=hit?.name||row.querySelector('.company-line')?.firstChild?.textContent?.trim()||c;
        return {row,code:c,name,rank,industry,hit,state,sector:hit&&a?phase(a):'待核',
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
          <span><small>${s.rank?'盈'+s.rank:'未评'}</small><b>${esc(s.name)}</b></span><span>${esc(s.industry)}</span>${tag(s.sector)}${tag(p,r&&p!=='待确认'&&!r.stable)}${tag(r?.peer??(pendingStudy?'核验中':'待确认'))}</button>`;
      }).join('')||'<div class="emptyX">当日暂无上榜股</div>';
      box.scrollTop=top;
    }
    function renderFocus(a,s){
      const r=s?.state;
      const n=a.n[end], before=a.n[end-1];
      let detail='<span class="btnlab">当日该行业没有上榜股</span>';
      if(s){
        const peers=r?`<div class="peerX"><span>剔除本股后　<b>同行 ${esc(r.peer)} · ${n-1} 家</b></span>
          <span>续强 <b>${r.keep}</b>　回流 <b>${r.returned}</b>　新进 <b>${r.fresh}</b></span></div>`:'';
        detail=`<div class="stockLine"><strong>${esc(s.name)}</strong><span class="stageX">个股 · ${esc(r?.phase??(pendingStudy?'核验中':'待确认'))}</span>
          <span class="stocknum">盈${s.rank??'未评'} · 晋${s.prom??'—'}</span>
          <span class="btnlab">${s.stage?esc(s.stage)+' 板　':''}${r?esc(r.route+'·'+r.volume):''}</span>
          <button class="locate" data-op="locate" aria-label="查看名单，定位并高亮该行业上榜股">查看名单${a.item.stocks.length>1?' · '+a.item.stocks.length+' 只':''} →</button></div>
          <div class="peerX"><span>${esc(r?.why??(pendingStudy?'正在核验收盘数据':'当日周期数据不完整，保留原榜名次'))}</span>
          ${r?.r5!=null?`<span>近 5 日 <b>${signed(r.r5)}%</b></span>`:''}</div>${peers}`;
      }
      q('.detailX').innerHTML=`<div class="hr"><div class="hx"><span class="industryx">${esc(a.key)}</span><span class="stageX">行业 · ${esc(phase(a))}</span></div>
        <span class="miniX">涨停 ${before??'—'} → ${n} 家　涨停家数占比 ${pct(before,totals[end-1])} → ${pct(n,totals[end])}</span></div><div class="stockX">${detail}</div>`;
    }

    function fund(a) {
      return study?.funds.by[a.key];
    }
    function number(a,i,k,s){
      if(i<0 || i>end)return null;
      if(k>1)return fund(a)?.[k===2?'share':'net']?.[fundIndex[i]]??null;
      if(a.n[i]==null)return null;
      const part=a.n[i]-Number(!!s&&series[i].values.get(a.id)?.codes.has(s.code));
      const market=totals[i]-Number(!!s&&series[i].all.has(s.code));
      return k===0?part:market?part*100/market:null;
    }
    function label(v,k){
      if(!Number.isFinite(v))return '—';
      if(!k)return v+' 家';
      if(k<3)return v.toFixed(k===1?1:2)+'%';
      return (v>0?'+':'')+v.toFixed(2)+' 亿';
    }
    function renderEvidence(a){
      const f=fund(a),i=fundIndex[end],first=Math.max(0,end-span+1);
      const available=k=>k<2||!!f&&dates.some((_,j)=>j>=first&&number(a,j,k)!=null);
      if(!available(metric))metric=0;
      const buttons=title.map((key,k)=>{
        const value=j=>label(number(a,j,k),k);
        return `<button data-fig="${k}" aria-pressed="${metric===k}" ${available(k)?'':'disabled'}><small>${k>=2?'申万 · ':''}${key}</small><b>${value(end-1)} → ${value(end)}</b></button>`;
      }).join('');
      const funds=study?.funds;
      const until=funds?.dates.at(-1);
      const match=f?.match[i];
      const scope=f&&i>=0?`<span>申万二级 · ${esc(f.name)}指数 ${f.members[i]} 只</span>
        <span>当日成交 ${f.turn[i].toFixed(2)} 亿 / 全 A ${funds.market[i].toLocaleString('zh-CN',{minimumFractionDigits:2})} 亿</span>
        ${match&&match[1]===a.n[end]?`<span>涨停股在指数内 ${match[0]}/${match[1]}</span>`:''}
        ${f.net[i]==null?'<span>当日净额未通过核验</span>':''}`:
        `<span>${!funds?'申万资金参考待核':d>until?'资金参考截至 '+date(until)+'，当日暂无数据':'该行业当日暂无已核验的申万资金参考'}</span>`;
      q('.auditX').innerHTML=`<div class="hr"><h3>${esc(a.key)} · 趋势与资金参考</h3>
        <div class="hx periodsX" role="group" aria-label="趋势周期">${[5,20,60].map(x=>`<button data-span="${x}" aria-pressed="${x===span}">${x} 日</button>`).join('')}</div></div>
        <div class="figX" role="group" aria-label="昨日到今日">${buttons}</div>
        <div class="chartX"><svg role="img" aria-label="${esc(a.key)} 近 ${end-first+1} 个交易日${title[metric]}"></svg>
          <input class="rangeX" type="range" min="${first}" max="${end}" value="${end}" aria-label="逐日查看${title[metric]}">
          <div class="underX"><span>${md(dates[first])}</span><output></output><span>${md(d)}</span></div></div>
        <div class="fundX">${scope}<span>${metric===3?'红色为净流入，绿色为净流出':metric<2&&selected?'橙线为行业，虚线为剔除本股后':'收盘数据'} · 缺失值留空</span></div>`;
      const svg=q('.chartX svg');
      q('.rangeX').oninput=e=>{cur=Number(e.target.value);plot()};
      svg.onpointermove=svg.onpointerdown=e=>{
        const rect=svg.getBoundingClientRect(), pad=Math.max(7,rect.width/(2*(end-first+1)));
        const rel=(e.clientX-rect.left-pad)/Math.max(1,rect.width-2*pad);
        const j=Math.min(end,Math.max(first,Math.round(rel*(end-first))+first));
        if(j!==cur){cur=j;plot()}
      };
      svg.onpointerleave=e=>{if(e.pointerType==='mouse'){cur=end;plot()}};
      plot();
    }
    function plot(){
      const a=byKey.get(pick),svg=q('.chartX svg');
      if(!a||!svg||!svg.clientWidth)return;
      const s=stocks.find(x=>x.code===selected), first=Math.max(0,end-span+1);
      const values=dates.slice(first).map((_,j)=>number(a,first+j,metric));
      const peers=s&&metric<2?values.map((_,j)=>number(a,first+j,metric,s)):null;
      const idx=cur-first,w=svg.clientWidth,h=svg.clientHeight;
      const heading=`${md(dates[cur])} · ${label(values[idx],metric)}${peers?' / 剔除后 '+label(peers[idx],metric):''}`;
      q('.chartX output').textContent=heading;
      q('.rangeX').value=cur;
      q('.rangeX').setAttribute('aria-valuetext',heading);
      const pad=Math.max(7,w/(2*values.length)),step=(w-2*pad)/Math.max(1,values.length-1);
      const mag=Math.max(.001,...values.concat(peers||[]).map(v=>Math.abs(v??0)));
      const x=j=>pad+j*step,y=v=>metric===3?h/2-v/mag*(h/2-7):h-7-v/mag*(h-16);
      let html='<defs><linearGradient id="hc-fade" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#ffa367" stop-opacity=".27"/><stop offset="1" stop-color="#ffb87e" stop-opacity=".01"/></linearGradient></defs>';
      for(const t of (metric===3?[-1,0,1]:[0,.5,1])){
        html+=`<path d="M3 ${y(t*mag)}H${w-3}" stroke="${t===0?'#ffffff60':'#ffffff24'}" stroke-dasharray="${t===0?'none':'3 4'}"/>`;
      }
      function line(arr,peer){
        let segment=[];
        function flush(){
          if(!segment.length)return;
          const ink=peer?'#a0efcf':'#ffb47e';
          const coords=segment.map(j=>x(j)+','+y(arr[j])).join(' ');
          if(segment.length===1){
            const j=segment[0];html+=`<circle cx="${x(j)}" cy="${y(arr[j])}" r="2" fill="${ink}"/>`;
          }else{
            if(!peer)html+=`<polygon points="${x(segment[0])},${h-7} ${coords} ${x(segment.at(-1))},${h-7}" fill="url(#hc-fade)"/>`;
            html+=`<polyline points="${coords}" fill="none" stroke="${ink}" stroke-width="${peer?1.8:2.2}" stroke-linejoin="round" stroke-dasharray="${peer?'4 3':'none'}"/>`;
          }
          segment=[];
        }
        arr.forEach((v,j)=>v==null?flush():segment.push(j));
        flush();
      }
      if(metric===3){
        const wide=Math.min(28,step*.66);
        values.forEach((v,j)=>{
          if(v==null)return;
          html+=`<rect x="${x(j)-wide/2}" y="${Math.min(y(0),y(v))}" width="${wide}" height="${Math.max(1,Math.abs(y(0)-y(v)))}" fill="${v>0?'#ff8c78':v<0?'#75dfb5':'#f2faef'}"/>`;
        });
      }else{
        line(values,false);
        if(peers)line(peers,true);
      }
      html+=`<path d="M${x(idx)} 3V${h-5}" stroke="#ffe2bf80" stroke-dasharray="2 3"/>`;
      const selectedValue=values[idx];
      if(selectedValue!=null)html+=`<circle cx="${x(idx)}" cy="${y(selectedValue)}" r="3.5" stroke="white" stroke-width="1.5" fill="${selectedValue<0?'#39ab86':'#ff9e5b'}"/>`;
      svg.innerHTML=html;
    }
    function render(){
      const lastFocus=dialog.contains(document.activeElement)?document.activeElement:null;
      const parent=lastFocus?.closest('[data-stock],[data-id],[data-fig],[data-span],.rangeX');
      const anchor=parent?.getAttributeNames().find(x=>x.startsWith('data-'));
      renderRanks();
      const a=byKey.get(pick);
      const matched=stocks.filter(s=>a&&s.industry===pick&&s.hit);
      const s=matched.find(x=>x.code===selected)||matched[0];
      selected=s?.code;
      q('.detailX').hidden=q('.auditX').hidden=!a;
      if(a)renderFocus(a,s);
      renderBoard();
      if(a)renderEvidence(a);
      if(anchor)q(`[${anchor}="${parent.getAttribute(anchor)}"]`)?.focus({preventScroll:true});
      else if(parent?.classList.contains('rangeX'))q('.rangeX')?.focus({preventScroll:true});
    }
    function load(){
      pendingStudy=true;
      q('.statusX').textContent='正在核验当日周期…';
      loadCycles().then(data=>{
        if(!dialog.open)return;
        study=data;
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
      if(data.mode!=null){mode=Number(data.mode);pick=null;selected=null}
      else if(data.id!=null){pick=history.names[Number(data.id)];selected=null}
      else if(data.span!=null)span=Number(data.span);
      else if(data.fig!=null)metric=Number(data.fig);
      else if(data.stock!=null){
        const stock=stocks[Number(data.stock)];
        pick=stock.industry;selected=stock.code;
        if(!pool().some(a=>a.key===pick)) mode=0;
      }else if(data.op==='next'||data.op==='prev'){
        pick=pool()[(page+(data.op==='next'?1:-1))*per].key;selected=null;
      }else return;
      cur=end;render();
      const focus=q('.detailX');
      if(data.stock!=null&&!focus.hidden){
        const rect=focus.getBoundingClientRect(),host=dialog.getBoundingClientRect();
        if(rect.top<host.top+q('.topline').offsetHeight||rect.bottom>host.bottom)focus.scrollIntoView({block:'nearest'});
      }
    };
    q('.scope input').onchange=e=>{only=e.target.checked;cur=end;render()};
    dialog.refreshRows=fresh=>{
      const map=new Map(fresh.map(a=>[a.id,a.stocks]));
      items.forEach(a=>{a.stocks=map.get(a.id)||[]});
      bindStocks();render();
    };
    const resize=()=>{
      const size=q('.frameX').clientWidth<=635?6:12;
      if(per!==size){per=size;render()}else plot();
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
  }

