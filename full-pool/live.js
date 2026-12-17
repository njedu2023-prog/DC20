// Read only the public, data-only stream. This loader never executes downloaded code.
async function fullPoolData() {
  const status = document.getElementById('streamStatus');
  const seed = document.getElementById('seed');
  const ensure = ok => { if (!ok) throw Error('快照核验失败'); };
  const decode = async packet => {
    ensure(packet.version === 1 && packet.payload.length < 30000000);
    const bytes = Uint8Array.from(atob(packet.payload), c => c.charCodeAt(0));
    const input = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    const raw = await new Response(input).arrayBuffer();
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256',raw));
    ensure(Array.from(hash,b=>b.toString(16).padStart(2,'0')).join('') === packet.sha256);
    const body = new TextDecoder().decode(raw);
    const data = JSON.parse(body);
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
    return {body, asof:data.asof};
  };
  let snapshot, hint='';
  if(location.protocol==='https:' || location.protocol==='http:'){
    try {
      const read=async (url,accept) => {
        const response=await fetch(url,{headers:{Accept:accept},cache:'no-store',credentials:'omit',
          redirect:'error',signal:AbortSignal.timeout(3900)});
        ensure(response.ok);
        const packet=await response.json();
        return [packet,await decode(packet)];
      };
      const [packet,verified]=await read('https://raw.githubusercontent.com/njedu2023-prog/DC20/refs/heads/full-pool-data/latest.json','application/json')
        .catch(()=>read('https://api.github.com/repos/njedu2023-prog/DC20/contents/latest.json?ref=full-pool-data','application/vnd.github.raw+json'));
      snapshot=verified;
      document.documentElement.dataset.stream='verified';
      if (window.caches) {
        caches.open('dc20-full-pool-v1').then(c=>c.put(new URL('./verified',location.href),new Response(JSON.stringify(packet)))).catch(()=>{});
      }
    } catch {
      hint='全池在线数据暂不可用，正在显示已核验的历史快照。';
    }
  }
  if(!snapshot){
    document.documentElement.dataset.stream='backup';
    snapshot=await decode(JSON.parse(seed.textContent));
    if(hint && window.caches) {
      try {
        const cached=await (await caches.open('dc20-full-pool-v1')).match(new URL('./verified',location.href));
        if(cached) {
          const backup=await decode(await cached.json());
          if (backup.asof>=snapshot.asof) snapshot=backup;
        }
      } catch {}
    }
  }
  if(hint) {
    status.hidden=false;
    status.textContent=hint+' 数据截至 '+snapshot.asof+'，请稍后刷新。';
  }
  document.getElementById('snapshot').textContent=snapshot.body;
  return JSON.parse(snapshot.body);
}
