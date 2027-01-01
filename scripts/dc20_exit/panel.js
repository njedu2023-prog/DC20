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
  const edition = book.side==='formal' ? '正式版' : book.side==='full' ? '全池版' : '';
  // Only the full-pool template with a ledger route opts in. Older templates
  // and the formal edition keep their existing controls and dialog.
  const ledgerPage = book.side==='full' && !!document.querySelector?.('#dailyRoot[data-exit-ledger]');
  // The plan is the roster. Never join a trade to a different edition, date, code or seat.
  function account(day, r) {
    const fallback = {state:r.state==='NO_FILL'?'NO_FILL':
      ['UNKNOWN','MISSING'].includes(r.state)?'UNKNOWN':'PENDING'};
    if (!edition || !day || !r.code) return fallback;
    const line=book.ledger?.[day.d]?.[r.code];
    if (!line) return fallback;
    if (day.side!==book.side || line.rank!==r.rank || (line.code && line.code!==r.code) ||
        (line.d && line.d!==day.d) || !['PENDING','REVIEW','SETTLED','NO_FILL','UNKNOWN'].includes(line.state))
      return {state:'REVIEW'};
    if (['UNKNOWN','NO_FILL'].includes(fallback.state)) return fallback;
    if (['UNKNOWN','NO_FILL'].includes(line.state)) return {state:line.state};
    for (const k of ['combo','base','fixed']) {
      const v=line[k];
      if (!v && line.state!=='SETTLED') continue;
      if (!v || !Number.isSafeInteger(v.net_fen) || !Number.isFinite(v.net_return) ||
          !fen(v.sell_fen) || !/^\d{8}$/.test(v.date) || v.date<day.u) return {state:'REVIEW'};
    }
    return line;
  }
  let current, focus = typeof location!=='undefined' && new URLSearchParams(location.search).get('x3')==='1';
  function context(d,t,u,rows,historical=false,go=null) {
    // Full-pool reports are inserted after the daily board during the same render.
    if (edition && !ledgerPage && document.querySelectorAll) queueMicrotask(ledgerLinks);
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
    for (const [code,name,rank,base,baseState,halted] of rows) {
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
      // A verified T-day halt rules out an entry. This is display-only and
      // must never mask an actual plan, a settled amount or a roster mismatch.
      const fullHalt = book.side==='full' && day?.side==='full' && r.state==='NO_FILL' &&
        r.shares===0 && r.halt?.code===code && r.halt.t===t && !prices;
      const suspended = ((book.side==='formal' && halted===true) || fullHalt) && !Number.isFinite(base) &&
        ['WAIT','MISSING','UNKNOWN','NO_FILL'].includes(r.state) && !book.ledger?.[d]?.[code]?.combo;
      const title = suspended ? '停牌未买入' : r.state==='WAIT' ? wait : !active ? titles[r.state] :
        r.check==='HIT' ? '第'+hit.leg+'档模拟成交' : r.check==='MISS' ? '未命中 · '+titles.BASE :
        r.check==='REVIEW' || due ? '挂价待核' : ended ? '等待复核' : titles.ACTIVE;
      plans.set(code,{r,code,name,rank,base,baseState,active,show,title,suspended,line:account(day,r),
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
      (ledgerPage ? '<a class="xl-entry" href="#exit-ledger">组合退出账本</a>' :
        edition ? '<button type="button" data-x3="ledger" aria-haspopup="dialog">组合退出账本</button>' : '')+
      '<button type="button" data-x3="focus" aria-pressed="'+focus+'">'+(focus?'完整榜单':'退出视图')+'</button>'+
      (ready ? '<button type="button" data-x3="csv">退出计划 CSV</button>' : '')+'</div></div>';
    function cell(code) {
      const p=plans.get(code),{r}=p;
      if (p.suspended) return '<td data-field="exit-plan" title="T 日全天停牌，不生成三档退出价">不适用</td>';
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
      if (p.suspended) return '<span class="truth-badge no-fill">停牌未买入</span>';
      if (p.line.combo) {
        const n=p.line.combo.net_return;
        return '<strong title="组合模拟 · '+fmt(String(p.line.combo.date))+' 退出" class="'+
          (n>0?'positive fp-up':n<0?'negative fp-down':'')+'">'+pct(n)+'</strong>';
      }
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
    saveCsv(rows,'DC20_模拟退出计划_'+d+'.csv');
  }
  function saveCsv(rows,filename) {
    const q=v=>'"'+(typeof v==='string'?v.replace(/^\s*([=@+\-])/,"'$1"):String(v??'')).replaceAll('"','""')+'"';
    const csv=rows.map(a=>a.map(q).join(',')).join('\r\n');
    const link=document.createElement('a');
    link.href=URL.createObjectURL(new Blob(['\ufeff'+csv],{type:'text/csv;charset=utf-8'}));
    link.download=filename;
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),2000);
  }
  const yuan = new Intl.NumberFormat('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
  const money = n => Number.isSafeInteger(n) ? (n>0?'+':'')+yuan.format(n/100) : '—';
  const amount = n => '<b class="'+(n>0?'xl-gain':n<0?'xl-loss':'')+'">'+money(n)+'</b>';
  const seatName = n => n ? '盈'+n : '未排名';
  const statusName = {SETTLED:'已结算',NO_FILL:'未买入',PENDING:'待结算',REVIEW:'待核验',UNKNOWN:'待核验'};
  function entries() {
    const rows=[];
    for (const [d,day] of Object.entries(book.days)) {
      if (!/^\d{8}$/.test(d) || day.d!==d || day.side!==book.side || d<book.start) continue;
      for (const [code,plan] of Object.entries(day.rows)) {
        if (plan.code!==code) continue;
        const line=account(day,plan);
        const settled=line.state==='SETTLED';
        // A limit sale may settle earlier than either benchmark. Compare only complete triples.
        const combo=line.combo?.net_fen, base=line.base?.net_fen, fixed=line.fixed?.net_fen;
        const hit=plan.active && plan.check==='HIT';
        rows.push({d,code,day,plan,line,rank:plan.rank,name:book.names?.[d]?.[code] || '',
          settled,combo,base,fixed,hit,
          delta:settled?combo-base:null,delta10:settled?combo-fixed:null,
          label:hit?'第'+plan.result.leg+'档命中':plan.active?
            (plan.check==='MISS'?'三档未命中':plan.check==='REVIEW'?'挂价待核':'三档启用'):titles[plan.state]});
      }
    }
    return rows.sort((a,b)=>b.d.localeCompare(a.d) ||
      (a.rank||Infinity)-(b.rank||Infinity) || a.code.localeCompare(b.code));
  }
  function exportLedger(rows) {
    const fields=['版本','D','T','T+1','代码','名称','席位','三档状态','三组核验','组合退出日','组合净额元',
      '原规则退出日','原规则净额元','固定10点退出日','固定10点净额元','组合较原规则元','组合较固定10点元'];
    const num=v=>Number.isSafeInteger(v)?v/100:'';
    saveCsv([fields,...rows.map(r=>[edition,r.d,r.day.t,r.day.u,r.code,r.name,seatName(r.rank),
      r.label,statusName[r.line.state],r.line.combo?.date,num(r.combo),r.line.base?.date,num(r.base),
      r.line.fixed?.date,num(r.fixed),num(r.delta),num(r.delta10)])],
      'DC20_'+edition+'_组合退出模拟_'+rows[rows.length-1].d+'_'+rows[0].d+'.csv');
  }
  function ledgerLinks() {
    const href=book.side==='formal'?'?view=paper-account':'#paper';
    for (const a of document.querySelectorAll('.workspace-nav a, .paper-entry a')) {
      if (a.getAttribute('href')!==href || a.dataset.xlLinked) continue;
      const b=document.createElement('button');
      b.type='button';
      b.className='xl-entry';
      b.textContent='组合退出账本';
      b.setAttribute('aria-haspopup','dialog');
      b.onclick=openLedger;
      if (a.hasAttribute('data-current-only')) {
        b.setAttribute('data-current-only','');
        b.hidden=a.hidden;
      }
      a.insertAdjacentText('afterbegin','原规则 · ');
      a.dataset.xlLinked='1';
      a.after(b);
    }
  }
  // Validation belongs to the edition, not the selected D date or seat.
  function trainingPanel(training) {
    if (!Number.isSafeInteger(training?.samples)) return '';
    const known=String(training.known||'');
    const summary='本版候选重训 · '+training.samples.toLocaleString('zh-CN')+' 条样本'+
      (/^\d{8}$/.test(known)?' · 结果截至 '+fmt(known):'')+
      (training.ready?' · 候选已训练，未上线':' · 继续积累样本');
    if (!training.replay && !training.walk && !training.forward)
      return '<div class="xl-training">'+summary+'</div>';
    function column(key,title,description) {
      const metrics=key==='replay'?[['vs_base_fen','较原规则'],['vs_fixed_fen','较固定10点']]:
        [['vs_combo_fen','较现行组合']];
      const groups=[['all','全体'],['seat1','盈1'],['seat2','盈2']];
      return '<div class="xl-study" data-study="'+key+'"><strong>'+title+'</strong>'+
        '<div>'+description+'</div><div role="table" aria-label="'+title+'">'+
        '<div role="row"><span role="columnheader">席位</span>'+
        metrics.map(([,label])=>'<span role="columnheader">'+label+'</span>').join('')+'</div>'+
        groups.map(([group,label])=>{
          const item=training[key]?.[group];
          const valid=Number.isSafeInteger(item?.n) && item.n>=0;
          return '<div role="row"><span role="rowheader">'+label+
            (valid?' · '+item.n+' 笔':'')+'</span>'+
            (valid && item.n ? metrics.map(([field])=>'<span role="cell">'+amount(item[field])+'</span>').join(''):
              '<span role="cell" aria-colspan="'+metrics.length+'">'+(valid?'待积累':'待补齐')+'</span>')+
            '</div>';
        }).join('')+'</div></div>';
    }
    return '<details class="xl-training"><summary>历史与前向验证 <span>'+summary+'</span></summary>'+
      '<div class="xl-research">候选仅供研究，日常计划沿用现行模型。以下为本版全期同笔模拟净额差（元），'+
      '独立于账本筛选与合计。全体已包含盈1、盈2。<div class="xl-studies">'+
      column('replay','现行组合 · 历史回放','用现行规则重算历史持仓')+
      column('walk','候选 · 滚动验证','分时段训练并验证后续持仓')+
      column('forward','候选 · 前向验证','仅含 T 晚冻结且双方已结算的持仓')+
      '</div></div></details>';
  }
  function openLedger() { renderLedger(null); }
  function renderLedger(host) {
    const all=entries(), ledger=host || document.createElement('dialog'), size=30;
    const extra=[...new Set(all.map(r=>r.rank).filter(n=>n!==1&&n!==2))].sort((a,b)=>(a||Infinity)-(b||Infinity));
    const dates=[...new Set(all.map(r=>r.d))];
    let filter='pair', page=0, rows=[];
    ledger.id='dc20-exit-ledger';
    ledger.setAttribute('aria-labelledby','xl-title');
    const research=trainingPanel(book.training);
    ledger.innerHTML=(host?'':'<div class="xl-top"><h2 id="xl-title">组合退出账本 <span>'+edition+' · 模拟</span></h2>'+
      '<button type="button" aria-label="关闭账本" id="xl-close" autofocus>×</button></div>')+
      '<div class="xl-body"><div class="xl-tools"><div class="xl-seats" role="group" aria-label="盈利席位">'+
      [['pair','盈1＋盈2'],['1','盈1'],['2','盈2'],['all','全榜']].map(([value,label])=>
        '<button type="button" data-xl-seat="'+value+'">'+label+'</button>').join('')+
      (extra.length?'<select id="xl-more" aria-label="其他席位"><option value="">其他席位</option>'+
        extra.map(n=>'<option value="'+n+'">'+seatName(n)+'</option>').join('')+'</select>':'')+
      '</div><div class="xl-filters"><select id="xl-day" aria-label="信号日 D"><option value="">'+(host?'全部信号日':'全部 D 日')+'</option>'+
      dates.map(d=>'<option value="'+d+'">D '+fmt(d)+'</option>').join('')+'</select>'+
      '<button type="button" id="xl-export">导出筛选 CSV</button></div></div>'+
      '<div id="xl-summary" aria-live="polite"></div><div class="xl-note">每笔独立预算 10 万元，扣费后按分累加。'+
      '原规则含开板退出与封板延持。增量仅比较同一持仓三种规则均已结算的记录。金额为模拟盈亏，单位元。</div>'+
      (host?'<div class="xl-section"><h2>逐笔明细</h2><span>扣费后净额 · 元</span></div>':research)+
      '<div id="xl-detail"></div><div class="xl-pages">'+
      '<button type="button" id="xl-prev">上一页</button><span id="xl-count"></span>'+
      '<button type="button" id="xl-next">下一页</button></div>'+(host?research:'')+'</div>';
    const $=selector=>ledger.querySelector(selector);
    function details() {
      const headers=['信号日 · 席位','股票 · 代码','退出计划','组合净额','原规则','固定10点','较原规则','较固定10点'];
      const cell=(k,n,v)=>'<td data-col="'+headers[k]+'">'+amount(n)+
        (v?'<small>'+fmt(String(v.date))+'</small>':'')+'</td>';
      const table=rows.slice(page*size,(page+1)*size).map(r=>
        '<tr><td>'+fmt(r.d)+'<small>'+seatName(r.rank)+'</small></td><td><b>'+esc(r.name||r.code)+'</b>'+
        '<small>'+esc(r.code)+'</small></td><td>'+esc(r.label)+
        (host && r.label===statusName[r.line.state]?'':'<small data-state="'+r.line.state+'">'+statusName[r.line.state]+'</small>')+'</td>'+
        cell(3,r.combo,r.line.combo)+cell(4,r.base,r.line.base)+cell(5,r.fixed,r.line.fixed)+
        cell(6,r.delta)+cell(7,r.delta10)+'</tr>').join('');
      $('#xl-detail').innerHTML=table?'<table aria-label="每笔模拟退出净额与可比增量"><thead><tr>'+
        headers.map(h=>'<th scope="col">'+h+'</th>').join('')+'</tr></thead><tbody>'+table+'</tbody></table>':
        '<div class="xl-empty">所选范围内暂无冻结计划</div>';
      $('.xl-pages').hidden=rows.length<=size;
      $('#xl-prev').disabled=page===0;
      $('#xl-next').disabled=(page+1)*size>=rows.length;
      $('#xl-count').textContent=(page+1)+' / '+Math.ceil(rows.length/size)+' 页';
    }
    function render() {
      for (const b of ledger.querySelectorAll('[data-xl-seat]'))
        b.setAttribute('aria-pressed',String(b.dataset.xlSeat===filter));
      const d=$('#xl-day').value;
      rows=all.filter(r=>(!d||d===r.d) && (filter==='all'||(filter==='pair'?
        r.rank===1||r.rank===2:String(r.rank)===filter)));
      const count=pred=>rows.filter(pred).length;
      const closed=rows.filter(r=>Number.isSafeInteger(r.combo));
      const paired=rows.filter(r=>r.settled);
      const sum=(set,k)=>set.length?set.reduce((total,r)=>total+r[k],0):null;
      const metrics=[
        ['组合已结算净额',sum(closed,'combo'),'组合已退出 '+closed.length+' 笔'],
        ['较原规则',sum(paired,'delta'),'原规则 '+money(sum(paired,'base'))],
        ['较固定10点',sum(paired,'delta10'),'固定10点 '+money(sum(paired,'fixed'))]
      ];
      const counters=[['已结算',paired.length],['待结算',count(r=>r.line.state==='PENDING')],
        ['待核验',count(r=>['UNKNOWN','REVIEW'].includes(r.line.state))],['未买入',count(r=>r.line.state==='NO_FILL')],
        ['三档命中 / 启用',count(r=>r.hit)+' / '+count(r=>r.plan.active)]];
      $('#xl-summary').innerHTML='<div class="xl-metrics">'+metrics.map(([name,n,desc])=>
        '<div>'+name+amount(n)+'<small>'+desc+'</small></div>').join('')+'</div>'+
        '<div class="xl-tally"><span>共 '+rows.length+' 笔 · 三组核验</span>'+
        counters.map(([name,n])=>'<span>'+name+' <b>'+n+'</b></span>').join('')+'</div>'+
        '<div class="xl-pair">'+(paired.length?
          '同笔对照 '+paired.length+' 笔 · 组合净额 '+money(sum(paired,'combo'))+' 元':
          '尚无三组均已结算的持仓，暂不计算增量。')+'</div>';
      $('#xl-export').disabled=!rows.length;
      page=0;
      details();
    }
    for (const b of ledger.querySelectorAll('[data-xl-seat]')) b.onclick=()=>{
      filter=b.dataset.xlSeat;
      if (extra.length) $('#xl-more').value='';
      render();
    };
    if (extra.length) $('#xl-more').onchange=e=>{filter=e.target.value||'pair';render()};
    $('#xl-day').onchange=render;
    $('#xl-export').onclick=()=>{if(rows.length)exportLedger(rows)};
    function move(delta) {
      page+=delta;details();
      $('#xl-detail').scrollIntoView({block:'start'});
    }
    $('#xl-prev').onclick=()=>move(-1);
    $('#xl-next').onclick=()=>move(1);
    render();
    if (host) return;
    $('#xl-close').onclick=()=>ledger.close();
    ledger.addEventListener('close',()=>ledger.remove(),{once:true});
    document.body.append(ledger);
    ledger.showModal();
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
      (p.line.combo?'<p>组合退出　'+fmt(String(p.line.combo.date))+' · '+price(p.line.combo.sell_fen)+
        ' 元 · 扣费净额 '+money(p.line.combo.net_fen)+' 元</p>':'')+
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
    } else if (b.dataset.x3==='ledger') openLedger();
    else if (b.dataset.x3==='csv') download(root);
    else {
      const p=current.plans.get(b.closest('tr').dataset.code);
      if(p)show(p);
    }
  });
  if (ledgerPage) context.renderLedger=renderLedger;
  return context;
})();

