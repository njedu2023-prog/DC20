// Local quotes are keyed to this edition's frozen D day, T, T+1, code and rank.
const dc20Exit = (() => {
  const book = /*DC20_PAYLOAD*/;
  const slots = ['09:30','09:38','09:50','10:00'];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  })[c]);
  const fmt = d => d.slice(0,4)+'-'+d.slice(4,6)+'-'+d.slice(6);
  const price = f => (f / 100).toFixed(2);
  const pct = n => (n>0?'+':'') + (100*n).toFixed(2) + '%';
  const fen = n => Number.isSafeInteger(n) && n > 0;
  const times = slots.slice(0,3).map((s,i) => s + '–' + slots[i+1]);
  const heading = '<span class="x3-header">三档退出价</span>';
  const titles = {ACTIVE:'模拟挂价',HOLD:'封板延持',BASE:'10 点退出规则',NO_FILL:'未买入',
    UNKNOWN:'容量待核',MISSING:'资料待补',MISMATCH:'计划待核'};
  const tenRule = '10 点前封住涨停又开板，提前退出。10 点未封板就退出，仍封板则持有到开板再退出。';
  const summaries = {
    BASE:'本次不挂三档。'+tenRule,
    HOLD:'模型判断这只股票偏强，先不挂三档，以免过早卖出。能否封板要看次日走势。'+tenRule,
    NO_FILL:'未确认模拟买入，不生成可执行报价。',
    UNKNOWN:'买入容量尚未核实，三档挂价暂不启用。',
    MISSING:'所需行情尚未齐备，暂不提供挂价。',
    MISMATCH:'计划与当前名单或结算信息不符，已停显挂价。'
  };
  let current, focus = typeof location!=='undefined' && new URLSearchParams(location.search).get('x3')==='1';
  function context(d,t,u,rows,historical=false,go=null) {
    current = null;
    if (!rows.length || ![d,t,u].every(n=>typeof n==='string' && /^\d{8}$/.test(n)) ||
        !(d<t && t<u) || d < book.start) return null;
    const day = book.days[d], now = Date.now();
    const stamp = (date, time) => Date.parse(fmt(date)+'T'+time+':00+08:00');
    const due = now >= stamp(u, '15:00'), ended = now >= stamp(u, '10:00');
    const wait = now < stamp(t,'15:00') ? '待 T 收盘' :
      now < stamp(t,'22:00') ? '待晚间更新' : '待更新';
    const ready = day && day.d===d && day.t===t && day.u===u && day.rows;
    const plans = new Map();
    for (const [code,name,rank,base,baseState] of rows) {
      let r = ready && day.rows[code];
      const prices = r?.prices_fen;
      const valid = Array.isArray(prices) && prices.length===3 && prices.every(fen) &&
        prices[0]>prices[1] && prices[1]>prices[2] && fen(r.close_fen) &&
        prices[0]<Math.floor((r.close_fen*110+50)/100) && prices[2]>=Math.floor((r.close_fen*90+50)/100);
      const hit = r?.result;
      const settled = hit && Number.isInteger(hit.leg) && hit.leg>=1 && hit.leg<=3 &&
        hit.date===u && hit.sell_fen===prices?.[hit.leg-1] && Number.isFinite(hit.net_return) &&
        /^\d\d:[0-5]\d$/.test(hit.minute) && hit.minute>=slots[hit.leg-1] && hit.minute<slots[hit.leg];
      if (!day) r = {state:'WAIT'};
      else if (!r || r.code!==code || r.rank!==(rank??0) || !Object.hasOwn(titles,r.state) ||
          (r.state==='ACTIVE' && (!valid || r.active!==true || !fen(r.shares) ||
            !['PENDING','HIT','REVIEW','MISS'].includes(r.check) ||
            (r.check==='HIT' ? !settled : !!hit))) ||
          (r.state!=='ACTIVE' && (r.active===true || hit))) r={state:'MISMATCH'};
      const active = r.state==='ACTIVE';
      const show = active || (valid && ['BASE','HOLD'].includes(r.state));
      const title = r.state==='WAIT' ? wait : !active ? titles[r.state] :
        r.check==='HIT' ? '第'+hit.leg+'档模拟成交' : r.check==='MISS' ? '未命中 · '+titles.BASE :
        r.check==='REVIEW' || due ? '挂价待核' : ended ? '等待复核' : titles.ACTIVE;
      plans.set(code,{r,code,name,rank,base,baseState,active,show,title,
        canCopy: active && !ended && r.check==='PENDING'});
    }
    const enabled = [...plans.values()].filter(p=>p.active).length;
    const state = !day ? wait + ' · 预计 '+fmt(t).slice(5)+' 22:00' :
      !ready ? '计划待核' : '启用 '+enabled+' 只';
    // Link to an adjacent verified date, never copy that date's prices into this list.
    const previous = !day && now < stamp(t,'10:00') ? Object.keys(book.days).filter(key=>{
      const q=book.days[key];
      return /^\d{8}$/.test(key) && key>=book.start && key<d && q?.d===key && q.t===d && q.u===t &&
        q.rows && Object.keys(q.rows).length && Date.parse(q.frozen_at)<=now;
    }) : [];
    const target=previous.length===1 ? previous[0] : null;
    const jump=target ? '<a data-x3="prior" href="?d='+target+'&amp;x3=1" title="D '+fmt(target)+' · T '+fmt(d)+'">查看 '+
        fmt(t).slice(5).replace('-','/')+' 退出计划 →</a>' :
      historical ? '<a data-x3="latest" href="?">返回最新名单</a>' : '';
    current={d,t,u,day,plans,go,target};
    const bar = '<div class="x3-bar" data-x3-day="'+d+'"><div><b>三档退出＋封板延持</b>' +
      '<span>模拟 · '+state+'</span><span>T+1 '+fmt(u)+'</span></div><div>' + jump +
      '<button type="button" data-x3="focus" aria-pressed="'+focus+'">'+(focus?'完整榜单':'退出视图')+'</button>'+
      (ready ? '<button type="button" data-x3="csv">退出计划 CSV</button>' : '')+'</div></div>';
    function cell(code) {
      const p=plans.get(code),{r}=p;
      const title=esc(p.title);
      const inside=!p.active ? title :
        '<span class="x3-grid">'+r.prices_fen.map((v,i)=>
          '<span'+(r.result?.leg===i+1?' class="x3-sold"':'')+'><small>'+times[i]+'</small><b>'+price(v)+'</b></span>').join('')+'</span>';
      const label=esc(p.name)+' · '+title+(p.active?' · '+r.prices_fen.map((v,i)=>times[i]+' '+price(v)+' 元').join(' / '):'');
      return '<td data-field="exit-plan" data-x3-state="'+r.state+'">'+
          (r.state==='WAIT' ? '<span class="x3-wait">'+title+'</span>' :
            '<button class="x3-cell" type="button" data-x3="open" aria-haspopup="dialog" aria-label="'+label+
              '，查看详情" title="'+label+'">'+inside+'</button>')+'</td>';
    }
    function net(code) {
      const p=plans.get(code),r=p.r;
      if(r.state==='NO_FILL' || r.state==='UNKNOWN')
        return '<span class="truth-badge '+(r.state==='NO_FILL'?'no-fill':'pending')+
          '" title="点击三档退出价查看原榜状态">'+titles[r.state]+'</span>';
      if (!p.active) return '';
      if (r.check==='HIT') {
        const n=r.result.net_return;
        return '<strong title="三档模拟净收益 · 第'+r.result.leg+'档" class="'+
          (n>0?'positive fp-up':n<0?'negative fp-down':'')+'">'+pct(n)+'</strong>';
      }
      if (r.check==='REVIEW' || (r.check==='PENDING' && (due || Number.isFinite(p.base))))
        return '<span class="truth-badge pending" title="点击三档退出价查看原策略">挂价待核</span>';
      return '';
    }
    return {bar,heading,head:'<th scope="col">'+heading+'</th>',cell,net};
  }
  function download(container) {
    const {d,t,u,plans}=current;
    const rows=[['D','T','T+1','代码','名称','盈利排序','T收盘价','三档退出＋封板延持（模拟）',
      ...times,'模拟命中档','模拟命中分钟','三档模拟净收益率','原榜净收益率']];
    for (const tr of container.querySelectorAll('tbody[data-three-rank-body] tr[data-code]')) {
      const p=plans.get(tr.dataset.code);
      if(!p)continue;
      const {r}=p;
      rows.push([d,t,u,p.code,p.name,p.rank,fen(r.close_fen)?price(r.close_fen):'',p.title,
        ...(p.active?r.prices_fen.map(price):['','','']),r.result?.leg,r.result?.minute,
        r.result?.net_return,Number.isFinite(p.base)?p.base:'']);
    }
    const q=v=>'"'+(typeof v==='string'?v.replace(/^\s*([=@+\-])/,"'$1"):String(v??'')).replaceAll('"','""')+'"';
    const csv=rows.map(a=>a.map(q).join(',')).join('\r\n');
    const link=document.createElement('a');
    link.href=URL.createObjectURL(new Blob(['\ufeff'+csv],{type:'text/csv;charset=utf-8'}));
    link.download='DC20_模拟退出计划_'+d+'.csv';
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),2000);
  }
  function show(p) {
    const {d,t,u,day}=current, {r,active}=p;
    const dialog=document.createElement('dialog');
    dialog.id='dc20-exit-detail';
    dialog.setAttribute('aria-labelledby','x3-title');
    const data=p.show ? '<div class="x3-quotes">'+times.map((s,i)=>{
      const px=r.prices_fen[i];
      return '<div'+(r.result?.leg===i+1?' class="x3-mark"':'')+'><span>'+s+'</span><b>'+price(px)+
        '</b><small>'+pct(px/r.close_fen-1)+'</small></div>';
    }).join('')+'</div>' : '';
    const details=active ? data : data ? '<details><summary>查看未启用的候选价</summary>'+data+'</details>':'';
    const mode=active?'全仓只卖一次，不在竞价卖出。上一档未成交才撤换，10:00 停止挂价。挂单未成交时按「'+titles.BASE+'」执行。'+tenRule:summaries[r.state];
    const result=r.result;
    const baseline=Number.isFinite(p.base)?pct(p.base):esc(p.baseState || '待核验');
    const at=r.recovered_at || day.frozen_at;
    const frozen=typeof at==='string' ? at.slice(0,16).replace('T',' '):'';
    dialog.innerHTML='<div class="x3-top"><div><small>三档退出＋封板延持 · 模拟</small><h2 id="x3-title">'+
      esc(p.name)+' <small>'+esc(p.code)+'</small></h2></div><button aria-label="关闭" type="button">×</button></div>'+
      '<p>D '+fmt(d)+'　T '+fmt(t)+(fen(r.close_fen)?' 收盘 '+price(r.close_fen)+' 元':'')+'</p>'+
      '<div class="x3-status"><b>T+1 '+fmt(u)+'</b><span>'+esc(p.title)+'</span></div>'+
      details+(p.show?'<small>单位为元，涨跌幅相对 T 收盘。'+(active?'时段含开始、不含结束。':'候选价仅供复核。')+'</small>':'')+
      '<p>'+esc(mode)+'</p>'+
      (active && Number.isFinite(r.fill_probability)?'<p>三档合计模拟命中估计 '+(100*r.fill_probability).toFixed(1)+'% · 未经前向校准</p>':'')+
      (result?'<p><b>模拟成交 '+esc(result.minute)+' · '+price(result.sell_fen)+' 元 · 净收益 '+pct(result.net_return)+'</b></p>':'')+
      '<p>原榜记录　'+baseline+' · 原账本保持独立</p>'+
      (p.canCopy?'<button class="x3-copy" type="button">复制三档计划</button><div role="status"></div>':'')+
      (frozen?'<small>计划记录于 '+esc(frozen)+' · 仅供模拟复核</small>':'');
    document.body.append(dialog);
    dialog.querySelector('.x3-top button').onclick=()=>dialog.close();
    dialog.addEventListener('close',()=>dialog.remove(),{once:true});
    const btn=dialog.querySelector('.x3-copy');
    if(btn)btn.onclick=async()=>{
      if (!current || current.plans.get(p.code)!==p ||
          Date.now()>=Date.parse(fmt(u)+'T10:00:00+08:00')) {btn.disabled=true;btn.textContent='计划已过期';return;}
      const value=[fmt(u)+' '+p.name+' '+p.code+' · 模拟退出（元）',
        ...times.map((s,i)=>s+'  '+price(r.prices_fen[i])),mode].join('\n');
      const live=dialog.querySelector('[role="status"]');
      try {await navigator.clipboard.writeText(value);live.textContent='已复制模拟计划';}
      catch {const area=document.createElement('textarea');area.readOnly=true;area.value=value;
        live.textContent='请手动复制';live.append(area);area.select();}
    };
    dialog.showModal();
  }
  document.addEventListener('click', event => {
    const b=event.target.closest?.('#stageContent [data-x3]');
    if (!b || !current) return;
    const root=b.closest('#stageContent');
    if(root.querySelector('[data-x3-day]')?.dataset.x3Day!==current.d)return;
    if(b.tagName==='A'){
      if(!current.go || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)return;
      const prior=b.dataset.x3==='prior';
      if(prior && (!current.target || Date.now()>=Date.parse(fmt(current.t)+'T10:00:00+08:00')))return;
      focus=prior;
      if(current.go(prior ? current.target : null)){
        event.preventDefault();
        try{history.replaceState(null,'',b.href);}catch{}
      }
    } else if (b.dataset.x3==='focus') {
      focus=!focus;
      b.setAttribute('aria-pressed',String(focus));
      b.textContent=focus?'完整榜单':'退出视图';
      root.querySelector('.table-wrap')?.scrollTo({left:0});
    } else if (b.dataset.x3==='csv') download(root);
    else {
      const p=current.plans.get(b.closest('tr').dataset.code);
      if(p)show(p);
    }
  });
  return context;
})();

