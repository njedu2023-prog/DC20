/* Research progress is independent of the public warnings and may arrive later. */
(() => {
  'use strict';
  const groups={R:['R1','R2','R4','R5'],X3:['X3-1','X3-2','X3-13']};
  const labels={R1:'R1 竞价未买',R2:'R2 开收急跌',R4:'R4 持仓再跌',R5:'R5 重亏',
    'X3-1':'盈1 净亏损','X3-2':'盈2 净亏损','X3-13':'盈13 净亏损'};
  const stages={collecting:'积累样本',challenger:'候选验证',active:'研究运行',paused:'暂停升级'};
  const raw='https://raw.githubusercontent.com/njedu2023-prog/DC20/risk-full-data/';
  const api='https://api.github.com/repos/njedu2023-prog/DC20/contents/';
  const hash=s=>typeof s==='string' && /^[0-9a-f]{64}$/.test(s);
  const count=n=>Number.isSafeInteger(n) && n>=0;
  const date=s=>s.slice(0,4)+'-'+s.slice(4,6)+'-'+s.slice(6);
  const day=s=>typeof s==='string' && /^\d{8}$/.test(s) &&
    Number.isFinite(Date.parse(date(s))) && new Date(date(s)).toISOString().slice(0,10)===date(s);
  const format=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const mounted=new WeakMap();
  let cache,until=0,loading;
  function valid(t) {
    const v=t?.validation,m=t?.minimum;
    return v && m && Object.hasOwn(stages,t.stage) && [t.active,t.challenger].every(k=>k===null||hash(k)) &&
      [t.rows,t.ready,t.days,t.positive,t.negative,v.days,v.alerts,v.hits].every(count) &&
      [m.rows,m.days,m.positive,m.negative,v.minimum_days,v.minimum_alerts].every(x=>count(x)&&x>0) &&
      t.ready<=t.rows && t.days<=t.ready && t.positive+t.negative===t.ready && v.hits<=v.alerts &&
      (v.alerts===0?v.precision===null:Number.isFinite(v.precision)&&Math.abs(v.precision-v.hits/v.alerts)<1e-6);
  }
  async function read(fallback) {
    const ctrl=new AbortController(), timer=setTimeout(()=>ctrl.abort(),4800);
    try {
      const key='?v='+Math.floor(Date.now()/120000);
      const get=async name=>{
        const r=await fetch(fallback?api+name+'?ref=risk-full-data':raw+name+key,{
          cache:'no-store',credentials:'omit',signal:ctrl.signal,
          headers:fallback?{Accept:'application/vnd.github.raw+json'}:{}});
        if(!r.ok) throw Error('unavailable');
        return r.arrayBuffer();
      };
      const [meta,bytes]=await Promise.all([get('audit.json'),get('latest.json')]);
      const decoder=new TextDecoder(),audit=JSON.parse(decoder.decode(meta));
      const signature=audit?.files?.['latest.json'];
      if(!hash(signature)) return null;
      const sum=await crypto.subtle.digest('SHA-256',bytes);
      if(Array.from(new Uint8Array(sum),b=>b.toString(16).padStart(2,'0')).join('')!==signature) return null;
      const data=JSON.parse(decoder.decode(bytes));
      if(![data,audit].every(x=>x?.schema===1 && x.system==='DC20-FULL') ||
         !day(data.asof) || audit.asof!==data.asof || !data.tasks) return null;
      return data;
    } catch { return null; }
    finally { clearTimeout(timer); ctrl.abort(); }
  }
  function load(asof) {
    if(cache?.asof===asof && Date.now()<until) return Promise.resolve(cache);
    if(!loading) loading=(async()=>{
      let data=await read(false);
      if(data?.asof!==asof) {
        const other=await read(true);
        if(other && (!data || other.asof===asof || (data.asof<other.asof && other.asof<asof))) data=other;
      }
      cache=data; until=Date.now()+120000;
      return data;
    })().finally(()=>loading=null);
    return loading;
  }
  const retry='<button type="button" class="rp-retry">重新核对</button>';
  const meter=(label,n,min)=>'<span class="rp-meter">'+label+'<b>'+n+' / '+min+'</b>'+
    '<progress aria-label="'+label+'" max="'+min+'" value="'+Math.min(n,min)+'"></progress></span>';
  const model=(title,key)=>key?'<span>'+title+' <code title="'+key+'">'+key.slice(0,12)+'</code></span>':'';
  function row(id,t,data) {
    if(!valid(t)) return '<p class="rp-missing">'+labels[id]+' · 本项记录待核</p>';
    const m=t.minimum,v=t.validation;
    const incomplete=count(t.pending)&&count(t.missing)?
      '待定标签 '+t.pending+' 笔，缺特征 '+t.missing+' 笔，两类可能重叠。':'';
    const targets=[['样本',t.ready,m.rows],['成熟日',t.days,m.days],['发生',t.positive,m.positive],['未发生',t.negative,m.negative]];
    const gaps=targets.filter(([,n,min])=>n<min).map(([label,n,min])=>label+'还差 '+(min-n)+(label==='成熟日'?' 日':' 笔'));
    const live=t.challenger||t.active;
    const evidence=live?'<div class="rp-evidence"><b>'+(t.challenger?'候选前向验证':'研究版本监测')+'</b>'+
      '<span>成熟日 '+v.days+' / '+v.minimum_days+'</span><span>已核提示 '+v.alerts+' / '+v.minimum_alerts+'</span>'+
      '<span>命中 '+(v.alerts?v.hits+' / '+v.alerts+'（'+(v.precision*100).toFixed(1)+'%）':'待验证')+'</span>'+
      (count(v.false_alarms)&&count(v.missed)?'<span>误报 '+v.false_alarms+' · 漏报 '+v.missed+'</span>':'')+
      model('候选',t.challenger)+model('研究版本',t.active)+'</div>':'';
    const daily=live && data.signed_today===true && count(t.predicted) && count(t.alerts) && count(t.candidate_alerts)
      ? '<p>当日研究模型已计算 '+t.predicted+' 笔'+(t.active?' · 研究版提示 '+t.alerts+' 笔':'')+
        (t.challenger?' · 候选提示 '+t.candidate_alerts+' 笔':'')+'。<a href="https://github.com/njedu2023-prog/DC20/blob/risk-full-data/frozen/'+
        data.asof+'.json" target="_blank" rel="noopener">查看冻结记录 ↗</a></p>' : '';
    return '<details><summary><b>'+labels[id]+'</b><span class="rp-status rp-'+t.stage+'">'+stages[t.stage]+'</span>'+
      '<span class="rp-meters">'+targets.map(a=>meter(...a)).join('')+'</span></summary>'+
      '<div class="rp-body"><p><b>'+(gaps.join('，')||'试训计数达标')+'。</b> '+format(t.reason)+'</p>'+
      '<p>共 '+t.rows+' 笔，'+(t.rows-t.ready)+' 笔未纳入训练。'+incomplete+'</p>'+evidence+daily+'</div></details>';
  }
  window.dcRiskProgress=async(host,scope,asof)=>{
    if(!host || !Object.hasOwn(groups,scope)) return;
    const token={}; mounted.set(host,token);
    const paint=content=>{
      if(mounted.get(host)!==token) return;
      host.innerHTML='<section class="rp-box panel"><div class="rp-head"><h2>'+
        (scope==='R'?'风险事件':'X3 分席')+' · 候选训练进度</h2>'+content+'</section>';
      const button=host.querySelector('.rp-retry');
      if(button) button.onclick=()=>{until=0;window.dcRiskProgress(host,scope,asof);};
    };
    paint('<small role="status">核对研究记录中…</small></div>');
    const data=day(asof)?await load(asof):null;
    if(!data || data.asof!==asof) {
      const message=!data?'研究记录暂缺或校验未通过。':
        '研究记录截至 '+date(data.asof)+'，与全池 '+date(asof)+' 尚未同步。';
      paint('</div><p class="rp-notice" role="status">'+message+'暂不显示进度。'+retry+'</p>');
      return;
    }
    paint('<small>截至 '+date(data.asof)+'</small></div>'+
      '<p class="rp-lead">每项单独积累，四个计数均达标后才可试训。展开查看缺口和前向验证。研究结果不改变原榜。</p>'+
      groups[scope].map(id=>row(id,data.tasks[id],data)).join(''));
  };
})();
