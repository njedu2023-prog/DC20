window.dc20FocusRanks = Object.freeze([1, 2, 13]);
// Start the small manifest check while HTML is in flight. Do not delay local reads.
const poolChannel = (() => {
  const online = /^https?:$/.test(location.protocol);
  const base = 'https://raw.githubusercontent.com/njedu2023-prog/DC20/refs/heads/full-pool-data/';
  const fallback = 'https://api.github.com/repos/njedu2023-prog/DC20/contents/latest.json?ref=full-pool-data';
  async function read(url, timeout=3900) {
    const controller = new AbortController();
    const timer = setTimeout(()=>controller.abort(),timeout);
    try {
      const response = await fetch(url, {
        headers:{Accept:url===fallback?'application/vnd.github.raw+json':'application/json'},
        cache:'no-store',credentials:'omit',redirect:'error',signal:controller.signal
      });
      if(!response.ok)throw Error('快照读取失败');
      return await response.text();
    } finally { clearTimeout(timer); }
  }
  const audit = online ? read(base+'audit.json',2400).then(JSON.parse).then(a=>{
    if(!/^[a-f0-9]{64}$/.test(a.files?.['latest.json'])||!/^\d{8}$/.test(a.asof))return null;
    return a;
  }).catch(()=>null) : Promise.resolve(null);
  const key = new URL('./verified',location.href);
  const cache = Promise.resolve().then(()=>online?caches.open('dc20-full-pool-v1'):null).catch(()=>null);
  const saved = cache.then(async c=>(await c?.match(key))?.text()).catch(()=>null);
  return {online,audit,saved,key,cache,latest:()=>read(base+'latest.json'),retry:()=>read(fallback)};
})();

async function fullPoolData(onChange) {
  const status = document.getElementById('streamStatus');
  const seed = document.getElementById('seed').textContent;
  const channel = poolChannel;
  const digest = async bytes=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
    b=>b.toString(16).padStart(2,'0')).join('');
  const fingerprint = text=>digest(new TextEncoder().encode(text));
  const wait = ms=>new Promise(resolve=>setTimeout(resolve,ms,null));
  const ensure = ok => { if (!ok) throw Error('快照核验失败'); };
  async function decode(text) {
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
    return {data,sha:packet.sha256,text};
  }
  const saved = await Promise.race([channel.saved, wait(75)]);
  let local=null;
  // Keep the freshest independently validated local copy. Do not use a packet
  // header or the date alone to skip the content/identity checks.
  for(const text of saved && saved!==seed?[saved,seed]:[seed]){
    try {
      if(local && JSON.parse(text).asof<=local.data.asof)continue;
      local=await decode(text);
    } catch { /* A broken cache entry cannot displace a valid seed. */ }
  }
  async function current(){
    ensure(channel.online);
    const audit=await channel.audit;
    const expected=audit?.files['latest.json'];
    const check=async text=>{
      if(expected)ensure(await fingerprint(text)===expected);
      const result=text===local?.text?local:await decode(text);
      const {data}=result;
      if(audit)ensure(audit.asof===data.asof && audit.days===data.days.length &&
        audit.rows===data.rows.length && audit.d===data.days.at(-1).d);
      if(local)ensure(data.asof>=local.data.asof && data.days.at(-1).d>=local.data.days.at(-1).d);
      return result;
    };
    if(expected && local && await fingerprint(local.text)===expected)return check(local.text);
    // A same-day correction changes the digest even if the trading date did not move.
    let result;
    try { result=await check(await channel.latest()); }
    catch { result=await check(await channel.retry()); }
    void channel.cache.then(c=>c?.put(channel.key,new Response(result.text))).catch(()=>{});
    return result;
  }
  function show(mode,message=''){
    document.documentElement.dataset.stream=mode;
    status.textContent=message;
    status.hidden=!message;
  }
  const fresh=current().catch(()=>null);
  const wanted=new URLSearchParams(location.search).get('d');
  const hasDay=item=>!wanted || item?.data.days.some(day=>day.d===wanted);
  // An explicit historical URL may name a date absent from an older local copy.
  if(!local || !hasDay(local)){
    const verified=await fresh;
    ensure(verified && hasDay(verified));
    show('verified');
    return verified.data;
  }
  const through='全池快照截至 '+local.data.asof.replace(/^(....)(..)(..)$/,'$1-$2-$3');
  const offline=()=>show('backup',through+'，在线核验暂不可用。');
  const early=await Promise.race([fresh,wait(45)]);
  if(early && hasDay(early)){
    show('verified');
    return early.data;
  }
  show('checking',through+'，正在核验最新数据…');
  fresh.then(result=>setTimeout(()=>{
    if(!result || !hasDay(result))return offline();
    if(result.sha!==local.sha && !onChange?.(result.data)){
      show('update',through+'。已核验新数据，');
      const refresh=document.createElement('button');
      refresh.textContent='加载新数据';
      refresh.onclick=()=>location.reload();
      status.append(refresh);
      return;
    }
    show('verified');
  },0));
  return local.data;
}
