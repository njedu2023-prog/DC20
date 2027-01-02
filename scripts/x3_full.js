/* Full-pool only. Official warnings come exclusively from the frozen 盈1 feed.
   Supplementary pressure data and forward trials cannot set a red warning. */
(() => {
  'use strict';
  const ranks = [1, 2, 13], fields = ['stock','cycle','link','night'];
  const factors = ['个股压力','接力环境','联动股','分钟压力'];
  const raw = 'https://raw.githubusercontent.com/njedu2023-prog/DC20/x3-data/latest.json';
  const api = 'https://api.github.com/repos/njedu2023-prog/DC20/contents/';
  const format = d => d.replace(/^(\d{4})(\d\d)(\d\d)$/, '$1-$2-$3');
  const esc = x => String(x ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const dayOK = d => typeof d === 'string' && /^\d{8}$/.test(d);
  const fraction = v => Number.isFinite(v) && v>=0 && v<=1;
  const ratio = (n,d) => d ? (100*n/d).toFixed(1)+'%' : '—';
  const unique = rows => rows?.length===1 ? rows[0] : null;
  const byButton = new WeakMap();
  let current, pending, expires=0, saved, verified;
  async function get(file, fallback, signal) {
    try {
      const url = fallback ? api+file+'?ref=x3-data' :
        raw.replace('latest.json',file)+'?v='+Math.floor(Date.now()/120000);
      const response = await fetch(url,{signal,credentials:'omit',cache:'no-store',
        headers:fallback?{Accept:'application/vnd.github.raw+json'}:{}});
      if(!response.ok) return null;
      const bytes = await response.arrayBuffer();
      const data = JSON.parse(new TextDecoder().decode(bytes));
      if(data?.version!==1 || data.model!=='X3' || (file!=='audit.json' && !Array.isArray(data.rows))) return null;
      if(file==='latest.json') return data;
      if(data.actual_execution_claimed!==false) return null;
      if(file==='audit.json') return data.files;
      const digest = await crypto.subtle.digest('SHA-256',bytes);
      const sha = Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('');
      return {data,sha};
    } catch { return null; }
  }
  // Give raw a head start. Only a validated result wins, and even a stalled
  // body reader cannot hold the board in its loading state indefinitely.
  async function bounded(read) {
    const controller=new AbortController();
    let hedge, deadline;
    const attempt=async fallback=>{
      const value=await read(fallback,controller.signal);
      if(!value) throw Error('X3 unavailable');
      return value;
    };
    const primary=attempt(false);
    const secondary=new Promise(resolve=>{
      hedge=setTimeout(resolve,800);
      primary.catch(()=>resolve());
    }).then(()=>attempt(true));
    try {
      return await Promise.race([
        Promise.any([primary,secondary]).catch(()=>null),
        new Promise(resolve=>{deadline=setTimeout(resolve,4500,null);})
      ]);
    } finally {
      clearTimeout(hedge);
      clearTimeout(deadline);
      controller.abort();
    }
  }
  async function supplement(fallback,signal) {
    // Fetch both files in parallel on cold open. On repeat checks, reuse
    // only the exact packet certified by this source's current audit.
    const audit=get('audit.json',fallback,signal);
    const download=verified?null:get('training.json',fallback,signal);
    const hash=(await audit)?.['training.json'];
    if(!/^[0-9a-f]{64}$/.test(hash)) return null;
    if(verified?.sha===hash) return verified;
    const pack=await (download || get('training.json',fallback,signal));
    if(pack?.sha!==hash) return null;
    return {sha:hash,rows:pack.data.rows.filter(r=>r?.side==='full' && ranks.includes(r.rank))};
  }
  function load() {
    if(Date.now()<expires && saved) return saved;
    if(pending) return pending;
    const main = bounded((fallback,signal)=>get('latest.json',fallback,signal))
      .then(x=>x?.rows.filter(r=>r?.side==='full')||null);
    const extra = bounded(supplement).then(pack=>{
      if(pack) verified=pack;
      return pack?.rows || null;
    });
    const batch = {main,extra};
    pending = batch;
    Promise.all([main,extra]).then(([a,b])=>{
      saved=batch; expires=Date.now()+(a&&b?120000:30000); pending=null;
    });
    return batch;
  }
  function binding(day, rows, first) {
    const a=unique(rows?.filter(r=>r.d===day.d));
    if(!a || !first || !dayOK(day.d) || !day.forward || typeof day.recorded!=='string' ||
       a.seat!==1 || a.code!==first.code || a.stage!==first.stage || ![2,3].includes(a.stage) ||
       !/^\d{6}\.(SH|SZ|BJ)$/.test(a.code) || typeof a.recorded!=='string' ||
       Date.parse(a.recorded)!==Date.parse(day.recorded) ||
       !(Date.parse(a.frozen_at)>=Date.parse(a.recorded) &&
         Date.parse(a.frozen_at)<Date.parse(format(day.d)+'T23:59:59.999+08:00') &&
         Date.parse(a.recorded)>=Date.parse(format(day.d)+'T15:00:00+08:00')) ||
       typeof a.flag!=='boolean' || typeof a.eligible!=='boolean' ||
       (a.eligible ? a.reason!==(a.flag?'triggered':'below_threshold') : a.flag)) return null;
    return a;
  }
  function matched(day, row, a, extra) {
    if(!a || !row || !extra) return null;
    const q=unique(extra.filter(x=>x.d===day.d && x.rank===row.rank));
    if(!q || q.code!==row.code || q.stage!==row.stage || ![2,3].includes(q.stage) ||
       q.frozen_at!==a.frozen_at || q.t!==day.t || q.u!==day.scheduled_exit ||
       !/^[0-9a-f]{64}$/.test(q.frozen_sha256) || !fields.every(k=>q[k]===null||fraction(q[k]))) return null;
    const valid=q.verified===true && fields.every(k=>fraction(q[k]));
    const crossed=valid && fields.every(k=>q[k]>=2/3);
    if(q.eligible!==valid || q.crossed!==crossed || q.flag!==(q.rank===1 && crossed)) return null;
    if(row.rank===1) return a.flag===q.flag && a.eligible===q.eligible ? q : null;
    const first=unique(extra.filter(x=>x.d===day.d && x.rank===1));
    if(first?.code!==a.code || first.frozen_sha256!==q.frozen_sha256 ||
       (q.trial_id!==undefined && q.trial_id!=='X3-F'+q.rank+'-v1')) return null;
    return q;
  }
  function status(rank,a,q) {
    const unavailable = ['missing','待核','记录缺失、尚未发布或与当日冻结名单不一致。'];
    if(!a || (rank!==1 && !q)) return unavailable;
    if(rank!==1 && !q.trial_id)
      return ['archive','历史对照','试验启用前只保存了候选数据，不计入试验，也不发红标。'];
    if(!(rank===1?a:q).eligible) {
      const reason = {unavailable_link:'联动股证据不足',unavailable_stock:'个股证据不足',
        unavailable_night:'分钟证据不足',unavailable_cycle:'接力环境证据不足'}[q?.reason||a.reason];
      return ['missing','待核',(reason||'四项压力证据不全')+'，无法判断是否触发。'];
    }
    if(rank===1) return a.flag ? ['red','极危','四项压力均达到门槛，触发盈1亏损预警。']
      : ['clear','未触发','四项压力未同时达到门槛，仍可能亏损。'];
    return q.crossed ? ['trial','试验触发','四项压力同时达标。仅作独立试验，不发正式红标。']
      : ['watch','试验未触发','试验未达到全部门槛，仍可能亏损。'];
  }
  function meters(q) {
    if(!q) return '<p class="xf-muted">分项数据暂不可用。</p>';
    return '<div class="xf-meters">'+fields.map((k,i)=>{
      const v=q[k], ok=fraction(v), w=ok?100*v:0;
      return '<div class="xf-meter"><span>'+factors[i]+'</span><i><b style="width:'+w+'%"></b></i><strong>'+
        (ok?w.toFixed(1)+'%':'缺项')+'</strong><small>'+(ok?(v>=2/3?'达标':'未达'):'待核')+'</small></div>';
    }).join('')+'</div>';
  }
  function show(view,a,q,override) {
    const {button,rank,day,code}=view;
    const [state,label,info]=override||status(rank,a,q);
    button.dataset.state=state;
    button.disabled=state==='loading';
    const text=button.querySelector('.x3-label');
    if(text) text.textContent=label;
    else button.textContent='X3 · '+label;
    button.title='X3 · 盈'+rank+' · '+label+'。'+info;
    button.setAttribute('aria-label',button.title);
    byButton.set(button,{day,rank,code,a,q,state,label,info});
    if(view.mini) {
      view.mini.dataset.state=state;
      view.mini.disabled=button.disabled;
      view.mini.textContent='X3 · '+label;
      view.mini.setAttribute('aria-label',button.title);
      byButton.set(view.mini,byButton.get(button));
    }
  }
  function popup({day,rank,code,a,q,state,label,info}) {
    document.getElementById('dc20-x3-note')?.remove();
    const dialog=document.createElement('dialog');
    dialog.id='dc20-x3-note';
    dialog.setAttribute('aria-labelledby','xf-title');
    dialog.innerHTML='<div class="xf-top"><span>X3 极致预警 · 盈'+rank+'</span>'+
      '<button type="button" aria-label="关闭预警详情">×</button></div>'+
      '<h2 id="xf-title">'+esc(q?.name || code)+' <span class="xf-badge" data-state="'+state+'">'+label+'</span></h2>'+
      '<div class="xf-muted">D '+format(day.d)+' · '+esc(code)+' · '+(rank===1?'正式观察':'研究席位')+'</div>'+
      '<p>'+esc(info)+'</p>'+meters(q)+
      '<div class="xf-muted">同板位历史分位，四项均须达到 2/3。分位值不代表亏损概率。</div>'+
      '<div class="xf-foot"><span>目标为扣费后净亏损，R5 另看重亏。</span>'+
      '<a href="risk.html?view=x3&amp;d='+day.d+'&amp;seat='+rank+'">分席验证 →</a></div>';
    document.body.append(dialog);
    dialog.querySelector('button').onclick=()=>dialog.close();
    dialog.onclose=()=>dialog.remove();
    dialog.showModal();
  }
  document.addEventListener('click',e=>{
    if(e.target.closest?.('#refreshBtn')) recheck();
    const button=e.target.closest?.('.x3-icon,.xf-mini,.xf-inline');
    if(button && byButton.has(button) && !button.disabled) popup(byButton.get(button));
  });
  async function refresh(view) {
    const {day,items}=view, first=items.find(x=>x.rank===1);
    const batch=load();
    const valid=()=>current===view && items.every(x=>x.button.isConnected);
    const main=await batch.main;
    if(!valid()) return;
    const a=binding(day,main,view.firstRow||first);
    // Never wait on the research file to display the official result.
    if(first) show(first,a,null);
    if(!a) {
      for(const item of items) if(item!==first) show(item,null,null);
      return;
    }
    const extra=await batch.extra;
    if(!valid()) return;
    for(const item of items) {
      const q=matched(day,item,a,extra);
      show(item,a,q);
    }
  }
  window.dc20X3Risk=(root,day)=>{
    current=null;
    if(!day?.forward || day.d<'20261221') return;
    const items=[];
    for(const rank of ranks) {
      const row=unique(day.rows.filter(x=>x.rank===rank));
      if(!row || !/^\d{6}\.(SH|SZ|BJ)$/.test(row.code)) continue;
      const cell=root.querySelector('#row-'+row.code.slice(0,6)+' td:nth-child(2)');
      if(!cell) continue;
      const button=document.createElement('button');
      button.type='button'; button.className='xf-inline xf-badge';
      cell.appendChild(button);
      const item={day,rank,code:row.code,stage:row.stage,button};
      items.push(item);
      show(item,null,null,['loading','核对中','正在读取当夜记录。']);
    }
    if(items.length) {
      current={day,items,firstRow:unique(day.rows.filter(x=>x.rank===1))};
      void refresh(current);
    }
  };
  window.dc20X3=(body,d,recorded,day)=>{
    current=null;
    const items=[];
    for(const rank of ranks) {
      const nodes=body.querySelectorAll('tr[data-profit-rank="'+rank+'"]');
      for(const tr of nodes) {
        const button=tr.querySelector('.x3-icon');
        if(!button) continue;
        const value=tr.querySelector('[data-field="stage-transition"]')?.textContent.trim();
        const stage=value==='2→3'?2:value==='3→4'?3:null;
        const item={day,button,code:tr.dataset.code,rank,stage};
        if(!day || !dayOK(d) || day.d!==d || !recorded || !day.forward || d<'20261221') {
          if(day && dayOK(day.d)) show(item,null,null,['history','未登记','该日早于 X3 前向登记或没有当夜冻结。']);
          continue;
        }
        // A small-screen reader can check the warning without scrolling past Ridge.
        const name=tr.querySelector('[data-field="stock"]');
        if(name) {
          const mini=document.createElement('button');
          mini.type='button'; mini.className='xf-mini xf-badge';
          name.appendChild(mini); item.mini=mini;
        }
        if(nodes.length!==1 || !stage || !/^\d{6}\.(SH|SZ|BJ)$/.test(item.code)) { show(item,null,null);continue; }
        items.push(item);
        show(item,null,null,['loading','核对中','正在读取当夜记录。']);
      }
    }
    if(items.length) { current={day,items};void refresh(current); }
  };
  function retry() {
    if(!document.hidden && current?.items[0]?.button.isConnected && Date.now()>=expires && !pending)
      void refresh(current);
  }
  function recheck() {
    expires=0;
    retry();
  }
  window.addEventListener('online',recheck);
  window.addEventListener('pageshow',retry);
  document.addEventListener('visibilitychange',retry);
  setInterval(retry,30000);

  const cash = fen => (fen>0?'+':'')+(fen/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
  const amount = fen => '<b class="'+(fen>0?'up':fen<0?'down':'')+'">'+cash(fen)+' 元</b>';
  function observation(day, row, a, q, asof) {
    const rank=row.rank, archive=rank!==1 && q && !q.trial_id;
    const [state,label,info]=status(rank,a,q);
    const out=rank===1?q?.result:q?.trial_result;
    const strict=row.strictSale && out?.strict===true && out.state==='SETTLED' && out.capacity==='VERIFIED' &&
      out.net_fen===row.net_fen && out.known_date===row.known_date && out.exit_date===row.exit_date &&
      out.asof<=asof && out.known_date<=out.asof;
    const judged=!!(q?.eligible && !archive);
    const verified=judged && strict;
    const result=archive ? '不计前向' : !q ? '记录待核' : strict ? amount(row.net_fen) :
      out?.state==='NO_FILL' && row.noBuy ? '未买入' :
      out?.state==='PENDING' && row.state==='PENDING' ? '待结算' : '结算待核';
    return {day,row,q,archive,judged,verified,trigger:judged && q.crossed,state,label,info,result};
  }
  function metrics(rows,rank) {
    const live=rows.filter(x=>x.q && !x.archive), prior=rows.filter(x=>x.archive).length;
    const eligible=live.filter(x=>x.judged), crossed=eligible.filter(x=>x.trigger);
    const settled=eligible.filter(x=>x.verified), marks=settled.filter(x=>x.trigger);
    const losses=arr=>arr.filter(x=>x.row.net_fen<0);
    const hits=losses(marks).length, n=marks.length, total=losses(settled).length;
    const severe=arr=>arr.filter(x=>x.row.net_return<=-.08+1e-12).length;
    const delta=-marks.reduce((sum,x)=>sum+x.row.net_fen,0);
    const absent=rows.length-live.length-prior;
    const stages=[['已冻结',live.length],['可判断',eligible.length],['已触发',crossed.length],['触发已核',n]];
    const hint=!rows.length?'本期未出现该席位，不用其他名次递补。':
      !live.length && prior?'试验启用前的记录只作历史对照。':
      !live.length?'尚无匹配的冻结记录。':
      !crossed.length?'尚无触发，暂不能计算命中率。':
      !n?'触发后尚无可核退出，暂不能计算命中率。':'仅为已核样本结果，稳定性仍需检验。';
    const metric=n?ratio(hits,n):(!rows.length?'暂无席位':!live.length?'待首次登记':!crossed.length?'尚未触发':'等待结算');
    const explain=n?'触发后亏损 '+hits+' / '+n:'命中率待验证';
    return '<article class="xf-card"><div class="xf-top"><h3>盈'+rank+'</h3><span class="xf-badge" data-state="'+
      (rank===1?'official':'watch')+'">'+(rank===1?'正式观察':'独立试验')+'</span></div>'+
      '<div class="xf-value">'+metric+' <span>'+explain+'</span></div>'+
      '<div class="xf-stages">'+stages.map(([key,value])=>'<div><strong>'+value+'</strong>'+key+'</div>').join('')+'</div>'+
      '<p>'+hint+'</p><dl>'+
      '<div><dt>同席基准亏损</dt><dd>'+(settled.length?total+' / '+settled.length:'—')+'</dd></div>'+
      '<div><dt>误报 / 漏报</dt><dd>'+(settled.length?(n-hits)+' / '+(total-hits):'—')+'</dd></div>'+
      '<div><dt>重亏识别</dt><dd>'+(severe(settled)?severe(marks)+' / '+severe(settled):'—')+'</dd></div>'+
      '<div><dt>跳过模拟净增</dt><dd>'+(n?amount(delta):'—')+'</dd></div>'+
      '</dl><small>历史对照 '+prior+' · 证据待核 '+(absent+live.length-eligible.length)+'</small></article>';
  }
  function record(x) {
    const {day,row,state,label,info,q,result}=x;
    return '<details class="xf-record"><summary><span>'+format(day.d)+'</span><b>'+esc(row.name)+'</b>'+
      '<span class="xf-badge" data-state="'+state+'">'+label+'</span><span>'+result+'</span></summary>'+
      '<div class="xf-detail"><p>'+esc(info)+(q && !q.eligible?' 不计入命中率和同席基准。':'')+'</p>'+meters(q)+
      '<div class="xf-foot"><span>'+esc(row.code)+' · T '+format(day.t)+' · T+1 '+format(day.scheduled_exit)+
      (row.sold && !x.archive?' · 退出 '+format(row.exit_date):'')+'</span>'+
      '<a href="./?d='+day.d+'">回看当日榜单 →</a></div></div></details>';
  }
  window.dc20X3Study=async(host,days,asof)=>{
    const batch=load();
    const [main,extra]=await Promise.all([batch.main,batch.extra]);
    if(!host.isConnected) return;
    if(!main || !extra) {
      host.innerHTML='<h2>X3 数据待核</h2><p>暂时无法核实冻结记录或研究数据摘要，统计已暂停。</p><button class="text">重新核对</button>';
      host.querySelector('button').onclick=()=>{expires=0;host.textContent='正在核对…';window.dc20X3Study(host,days,asof);};
      return;
    }
    const groups=new Map(ranks.map(n=>[n,[]]));
    const period=days.filter(d=>d.forward && d.d>='20261221');
    for(const day of period.slice().reverse()) {
      const first=unique(day.rows.filter(x=>x.rank===1));
      const a=binding(day,main,first);
      for(const rank of ranks) {
        const row=unique(day.rows.filter(x=>x.rank===rank));
        if(!row) continue;
        const q=matched(day,row,a,extra);
        groups.get(rank).push(observation(day,row,q?a:null,q,asof));
      }
    }
    host.innerHTML='<div class="xf-top"><h2>X3 · 分席验证</h2><span class="xf-muted">全池模拟 · 截至 '+format(asof)+'</span></div>'+
      '<p class="xf-lead">看触发后有多少笔扣费亏损。仅盈1发红标，盈2、盈13按相同门槛分别试验。三个席位互不补样。</p>'+
      '<div class="xf-cards">'+ranks.map(n=>metrics(groups.get(n),n)).join('')+'</div>'+
      '<details class="xf-guide"><summary>如何计算命中率、误报和漏报</summary>'+
      '<p>同板位的个股、接力环境、联动股和分钟压力都达到历史分位 2/3 才触发。80%–90% 是研究目标，分位值不代表亏损概率。旧对照不补签。</p>'+
      '<p>同席基准只看有完整判断且竞价容量和退出均核实的模拟成交。命中率只看其中触发的交易，扣费净额小于零算命中。触发但未亏算误报，未触发却亏损算漏报。重亏识别单列触发且亏损至少 8% 的笔数和全部重亏笔数。</p>'+
      '<p>每笔独立预算 10 万元，整手，扣费 0.45%。跳过后不递补，模拟净增为避开亏损减去错过盈利。未买入、未退出、容量待核均不计命中。数据只供研究，不改变交易和原账本。</p></details>'+
      '<div class="xf-top"><h3>逐日证据</h3><div class="switch">'+ranks.map(r=>'<button type="button" data-xf-seat="'+r+'">盈'+r+'</button>').join('')+'</div></div>'+
      '<div class="xf-rows"></div>';
    const buttons=host.querySelectorAll('[data-xf-seat]');
    function select(n) {
      for(const b of buttons) b.setAttribute('aria-pressed',String(+b.dataset.xfSeat===n));
      host.querySelector('.xf-rows').innerHTML=groups.get(n).map(record).join('')||
        '<p class="xf-empty">本期没有盈'+n+'，该席位暂未积累样本。</p>';
    }
    for(const b of buttons) b.onclick=()=>{
      const url=new URL(location.href);
      url.searchParams.set('seat',b.dataset.xfSeat);
      history.replaceState(null,'',url);
      select(+b.dataset.xfSeat);
    };
    const n=Number(new URLSearchParams(location.search).get('seat'));
    select(ranks.includes(n)?n:1);
  };
})();
