window.dc20FocusRanks = Object.freeze([1, 2, 13]);
// The independent branch is authoritative. Pages hosts a content-addressed
// recovery copy. Neither the age of HTML nor a packet date proves freshness.
const poolChannel = (() => {
  const release = null; // FULL_POOL_PAGES
  const online = /^https?:$/.test(location.protocol);
  const raw = 'https://raw.githubusercontent.com/njedu2023-prog/DC20/refs/heads/full-pool-data/';
  const api = 'https://api.github.com/repos/njedu2023-prog/DC20/contents/';
  const ensure = ok => { if(!ok)throw Error('快照核验失败'); };
  const wait = ms=>new Promise(resolve=>setTimeout(resolve,ms,null));
  const digest = async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
    b=>b.toString(16).padStart(2,'0')).join('');
  const fingerprint = text=>digest(new TextEncoder().encode(text));
  const last = item=>item.data.days.at(-1).d;
  const floor = item=>item.data.asof >= (release?.asof || '20261216') && last(item) >= (release?.d || '20261216');
  const older = (item,prev)=>prev && (item.data.asof<prev.data.asof || last(item)<last(prev));
  const validHash = s=>/^[0-9a-f]{64}$/.test(s);
  async function read(url, timeout, immutable=false) {
    const controller = new AbortController();
    const timer = setTimeout(()=>controller.abort(),timeout);
    try {
      const response = await fetch(url, {
        headers:{Accept:url.startsWith(api)?'application/vnd.github.raw+json':'application/json'},
        cache:immutable?'default':'no-store', credentials:'omit', redirect:'error', signal:controller.signal
      });
      ensure(response.ok);
      const text=await response.text();
      ensure(text.length <= (url.includes('latest.json') || url.includes('snapshot-') ? 32000000 : 16384));
      return text;
    } finally { clearTimeout(timer); }
  }
  // Give the primary a head start. A failed or stalled request cannot lock out
  // the independent Contents API, and a late response never paints by itself.
  function fallback(primary, secondary, delay) {
    let timer;
    const a=primary();
    const b=new Promise(resolve=>{
      timer=setTimeout(resolve,delay);
      a.catch(()=>resolve());
    }).then(secondary);
    return Promise.any([a,b]).finally(()=>clearTimeout(timer));
  }
  function manifest(text) {
    const a=JSON.parse(text);
    ensure(validHash(a.files?.['latest.json']) && /^\d{8}$/.test(a.asof) && /^\d{8}$/.test(a.d) &&
      a.asof>=a.d && Number.isInteger(a.days) && Number.isInteger(a.rows) &&
      a.d>=(release?.d||'20261216') && a.asof>=(release?.asof||'20261216'));
    return a;
  }
  async function decode(text,hash) {
    const packet=JSON.parse(text);
    ensure(packet.version===1 && typeof packet.payload==='string' && packet.payload.length<30000000);
    let bytes;
    if(Uint8Array.fromBase64)bytes=Uint8Array.fromBase64(packet.payload);
    else {
      const bin=atob(packet.payload);
      bytes=new Uint8Array(bin.length);
      for(let i=0;i<bytes.length;i++)bytes[i]=bin.charCodeAt(i);
    }
    const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    const raw=await new Response(stream).arrayBuffer();
    ensure(await digest(raw)===packet.sha256);
    const data=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw));
    ensure(data.side === 'full' && data.label === '全池研究' && data.asof === packet.asof &&
      /^\d{8}$/.test(data.asof) && data.asof >= '20261216' &&
      data.days.length >= 62 && data.rows.length >= 756 && data.days[61].d === '20261216');
    const byDay = new Map();
    let last='';
    for (const day of data.days) {
      ensure([day.d,day.t,day.scheduled_exit].every(k=>/^\d{8}$/.test(k)) &&
        day.d > last && day.d <= data.asof && day.d < day.t && day.t < day.scheduled_exit);
      byDay.set(day.d, {day, codes:new Set(), ranks:new Set()});
      last=day.d;
    }
    for (const row of data.rows) {
      const group = byDay.get(row.d);
      ensure(group && row.t===group.day.t && row.scheduled_exit===group.day.scheduled_exit &&
        !group.codes.has(row.code) && [2,3].includes(row.stage) && [0,1,2,3,4,5].includes(row.risk_grade) &&
        ['SETTLED','NO_FILL','PENDING','UNKNOWN'].includes(row.state));
      group.codes.add(row.code);
      if (row.rank!==null) {
        ensure(Number.isInteger(row.rank) && row.rank>0 && !group.ranks.has(row.rank));
        group.ranks.add(row.rank);
      }
      ensure(row.state==='SETTLED' || (row.net_return===null && row.net_fen===null));
    }
    for (const group of byDay.values()) ensure(Math.max(0,...group.ranks)===group.ranks.size);
    // Reject markup even in fields used as formatting tokens by the local UI.
    ensure(!/<[a-z!/?]/i.test(JSON.stringify(data)));
    return {data,sha:packet.sha256,text,hash:hash || await fingerprint(text)};
  }
  const cacheKey=new URL('./verified',location.href);
  const store=Promise.resolve().then(()=>online?caches.open('dc20-full-pool-v1'):null).catch(()=>null);
  // Some mobile contexts lose Cache Storage entries across navigations.
  // Retain a single size-bounded copy of the same public compressed packet.
  const mobileKey='dc20:full-pool:verified:v1';
  async function cached() {
    if(!online)return null;
    let text;
    try {
      const entry=await (await store)?.match(cacheKey);
      text=await entry?.text();
    }
    catch { /* Cache Storage can be disabled independently. */ }
    if(!text)text=localStorage.getItem(mobileKey);
    if(!text)return null;
    if(JSON.parse(text).asof<(release?.asof||'20261216'))return null;
    const item=await decode(text);
    return floor(item)?item:null;
  }
  const saved=cached().catch(()=>null);
  const downloads=new Map();
  async function packet(url,hash,immutable=false) {
    if(!downloads.has(url))downloads.set(url,read(url,7200,immutable).then(async text=>{
      ensure(await fingerprint(text)===hash);
      return decode(text,hash);
    }).finally(()=>downloads.delete(url)));
    return downloads.get(url);
  }
  let recovered;
  async function mirrorPacket(hash){
    if(recovered?.hash===hash)return recovered;
    recovered=await packet('./snapshot-'+hash+'.json',hash,true);
    return recovered;
  }
  function check(item,a) {
    ensure(item.hash===a.files['latest.json'] && item.data.asof===a.asof &&
      last(item)===a.d && item.data.days.length===a.days && item.data.rows.length===a.rows);
    return item;
  }
  let best=null, known=null, mounted=null, savedHash, activeMirror, onMirror;
  let offer;
  const early=new Promise(resolve=>{offer=resolve;});
  function remember(item) {
    best=item;
    if(savedHash!==item.hash){
      savedHash=item.hash;
      void store.then(c=>c?.put(cacheKey,new Response(item.text))).catch(()=>{});
      try {
        if(item.text.length<=524288)localStorage.setItem(mobileKey,item.text);
        else localStorage.removeItem(mobileKey);
      } catch { /* Quota or private mode. The live reader stays available. */ }
    }
  }
  const ready=Promise.race([saved,wait(350)]).then(item=>{best=item;savedHash=item?.hash;return item;});
  const available=a=>!best || (a.asof>=best.data.asof && a.d>=last(best));
  async function latest(stamp,mirror) {
    const audit=async url=>{
      const a=manifest(await read(url,2600));
      const m=await Promise.race([mirror,wait(220)]);
      await ready;
      ensure(available(a) && (!m || (a.d>=m.d && a.asof>=m.asof)));
      // A stale raw edge may still serve an earlier edit for the same D.
      // Ask the API to arbitrate conflicting hashes before replacing a cache hit.
      if(url.startsWith(raw)){
        const hash=a.files['latest.json'];
        if(best && a.asof===best.data.asof)ensure(hash===best.hash);
        if(m && a.asof===m.asof && hash===release?.hash)ensure(m.files['latest.json']===hash);
      }
      return a;
    };
    const a=await fallback(()=>audit(raw+'audit.json?v='+stamp),
      ()=>audit(api+'audit.json?ref=full-pool-data&v='+stamp),700);
    known=a;
    const hash=a.files['latest.json'];
    if(best?.hash===hash)return check(best,a);
    const remote=()=>fallback(()=>packet(raw+'latest.json?v='+hash,hash),
      ()=>packet(api+'latest.json?ref=full-pool-data&v='+stamp,hash),2500);
    // The Pages copy can supply exactly the bytes required by the live audit.
    const local=release && (release.hash===hash || mounted?.files['latest.json']===hash);
    const item=local ? await fallback(()=>mirrorPacket(hash),remote,2200) : await remote();
    ensure(!mounted || (a.d>=mounted.d && a.asof>=mounted.asof));
    return check(item,a);
  }
  async function backup(mirror) {
    await ready;
    if(!release){
      if(document.readyState==='loading')await new Promise(r=>document.addEventListener('DOMContentLoaded',r,{once:true}));
      const text=document.getElementById('seed')?.textContent;
      if(!text)return best;
      const item=await decode(text);
      return best && best.data.asof>=item.data.asof?best:item;
    }
    const a=await mirror || {...release,files:{'latest.json':release.hash}};
    if(best && (best.data.asof>=a.asof || last(best)>a.d))return best;
    return check(await mirrorPacket(a.files['latest.json']),a);
  }
  // Start both tiny pointers during HTML transfer. If cross-origin requests
  // stall, start reading the local recovery file without waiting for timeouts.
  async function sync(opening=false) {
    const stamp=Date.now();
    const mirror=online && release ? read('./mirror.json?v='+stamp,2200).then(manifest).then(a=>{
      if(mirror===activeMirror){
        mounted=a;
        onMirror?.();
      }
      return a;
    }).catch(()=>null) : null;
    activeMirror=mirror;
    let recovery, timer;
    const restore=()=>recovery ||= backup(mirror).catch(()=>null);
    if(online){
      if(opening && release)timer=setTimeout(()=>{
        if(!known && !best)restore().then(offer);
      },650);
      try {
        const item=await latest(stamp,mirror);
        ensure(!older(item,best));
        remember(item);
        return {item,mode:'verified'};
      } catch { /* Only an audit match can remove the dated warning. */ }
      finally {clearTimeout(timer);}
    }
    const item=await restore();
    if(item && floor(item) && !older(item,best))best=item;
    return {item:best,mode:'backup'};
  }
  function newVersion(){
    if(!validHash(mounted?.version) || mounted.version===release?.version)return null;
    if(release?.build && (!Number.isSafeInteger(mounted.build) || mounted.build<=release.build))return null;
    return mounted.version;
  }
  const first=online?sync(true):null;
  return {first,ready,sync,online,wait,last,early,latestKnown:()=>known || mounted,newVersion,
    watchMirror:fn=>{onMirror=fn;}};
})();

async function fullPoolData(onChange,initialWaitMs=45) {
  const channel=poolChannel, status=document.getElementById('streamStatus');
  const control=document.getElementById('refreshBtn');
  const originalTitle=control?.title;
  const wanted=()=>new URLSearchParams(location.search).get('d');
  const usable=item=>item && (!wanted() || item.data.days.some(day=>day.d===wanted()));
  const fmt=s=>s.replace(/^(....)(..)(..)$/,'$1-$2-$3');
  const button=(label,action)=>{
    const b=document.createElement('button');
    b.type='button'; b.textContent=label; b.onclick=action;
    status.append(' ',b);
  };
  function show(mode,message='',pageUpdate=false){
    if(control){
      control.toggleAttribute('data-page-update',pageUpdate);
      control.title=pageUpdate?'更新页面并回到最新名单':originalTitle;
      control.setAttribute('aria-label',control.title);
    }
    document.documentElement.dataset.stream=mode;
    status.textContent=message;
    status.hidden=!message;
  }
  let shown, busy=false, timer, lastCheck=0, queued=false;
  function reloadBoard(){
    const url=new URL(location.href);
    const target=channel.newVersion();
    url.searchParams.set('page',target && target!==url.searchParams.get('page')?target:String(Date.now()));
    location.replace(url.href);
  }
  const compact=matchMedia('(max-width: 900px)');
  function versionNotice(){
    if(channel.newVersion() && control && compact.matches){
      // Page-only updates must not displace the board or announce a data alert.
      show('verified','',true);
    } else if(channel.newVersion() && document.getElementById('dailyRoot')){
      show('verified','名单已核验，页面另有更新。');
      button('更新页面',reloadBoard);
    } else show('verified');
  }
  // The mirror may arrive after the live audit. Leave all data notices intact.
  function syncNotice(){
    if(control && document.documentElement.dataset.stream==='verified')versionNotice();
  }
  channel.watchMirror(syncNotice);
  compact.addEventListener('change',syncNotice);
  function paint({item,mode}){
    const updated=usable(item) && (!shown || item.sha===shown.sha || onChange?.(item.data));
    if(updated)shown=item;
    const pending=updated?null:item;
    if(!shown)return;
    const through='全池名单截至 '+fmt(channel.last(shown));
    if(pending){
      show('update',through+'。'+(mode==='verified'?'新数据已核验':'有更新的备用快照')+'，可在查看完后切换。');
      button('加载新数据',reloadBoard);
    } else if(mode==='verified'){
      versionNotice();
      const at=document.getElementById('loadedAt');
      if(at)at.textContent=new Date().toLocaleString('zh-CN',{hour12:false});
    } else if(mode==='checking'){
      show(mode,through+'，正在核验最新数据…');
    } else {
      const newer=channel.latestKnown()?.d;
      show('backup',through+(newer>channel.last(shown)?'，'+fmt(newer)+' 新榜未能下载。':'，在线核验暂不可用。'));
      if(channel.online)button('重新核验',()=>refresh(true));
    }
  }
  function schedule(){
    clearTimeout(timer);
    if(queued){queued=false;void refresh(true);return;}
    lastCheck=Date.now();
    if(channel.online && !document.hidden)
      timer=setTimeout(()=>refresh(),document.documentElement.dataset.stream==='backup'?20000:120000);
  }
  async function refresh(manual=false){
    if(!manual && document.hidden)return;
    if(busy){queued ||= manual;return;}
    busy=true;
    if(manual){
      control?.setAttribute('aria-busy','true');
      show('checking','正在核验最新全池名单…');
    }
    try {
      const result=await channel.sync();
      if(manual && result.mode==='verified' && channel.newVersion() && control){reloadBoard();return;}
      if(!shown && usable(result.item)){location.reload();return;}
      if(shown)paint(result);
      else unavailable();
    } finally {
      control?.removeAttribute('aria-busy');
      busy=false;
      schedule();
    }
  }
  function unavailable(){
    const d=wanted();
    show('backup',d?'无法核验指定日期的全池名单。':'暂时无法核验全池名单，请检查网络。');
    if(d)button('查看最新名单',()=>location.replace('./'));
    button('重试',()=>location.reload());
  }
  const opening=channel.first || channel.sync();
  const local=await channel.ready;
  const canShow=usable(local) && (!channel.latestKnown() ||
    channel.latestKnown().files['latest.json']===local.hash);
  if(!canShow)show('checking','正在核验最新全池名单…');
  const fallback=canShow?channel.wait(initialWaitMs).then(()=>local):channel.early;
  const result=await Promise.race([opening,fallback.then(item=>{
    const a=channel.latestKnown();
    return usable(item) && (!a || a.files['latest.json']===item.hash)?{item,mode:'checking'}:opening;
  })]);
  if(usable(result.item))paint(result);
  else if(usable(local))paint({item:local,mode:'backup'});
  if(channel.online){
    const wake=()=>{
      if(document.hidden || busy)return;
      if(Date.now()-lastCheck>1200)void refresh();
      else schedule();
    };
    document.addEventListener('visibilitychange',()=>document.hidden?clearTimeout(timer):wake());
    window.addEventListener('pageshow',e=>{if(e.persisted)wake();});
    window.addEventListener('online',()=>{if(busy)queued=true;else void refresh();});
    channel.refresh=refresh;
    if(result.mode==='checking'){
      busy=true;
      opening.then(r=>setTimeout(()=>{
        busy=false;
        try {paint(r);} finally {schedule();}
      },0));
    } else schedule();
  }
  if(!shown){
    unavailable();
    // No caller may render another day for a missing explicit date. The
    // retry button and connectivity listeners remain available.
    return null;
  }
  return shown.data;
}
