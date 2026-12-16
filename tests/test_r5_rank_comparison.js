// Run with node --test tests/test_r5_rank_comparison.js. Requires no network.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const {createHash,webcrypto} = require('node:crypto');
const html=fs.readFileSync(path.join(__dirname,'../outputs/decision/profit_research/index.html'),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1].replace(/\binit\(\);\s*$/,'');
function fixture(){
 const elem=new Map(),document={getElementById(id){
  if(!elem.has(id))elem.set(id,{value:'',textContent:'',innerHTML:''});
  return elem.get(id);
 }};
 const sha='a'.repeat(64),asOf='20261218';
 const source={schema:'dc20_r5_levels_v1',model:'f6d10dc27c0e4c376bc926dc9d33f08b0e75ffd41c59857ce61d00ee8af81e05',
   variant:'roll_core',engine:'9af9086adc8bd2af3e6bcd65025a72b40336c406d97c95945fdcdc23ff9a132f',research_sha256:sha,asof:asOf,days:{}};
 const days=[],trades=[];
 for (const [i,d] of ['20261216','20261217','20261218'].entries()){
  const h=String(i+1).repeat(64), rows={}, records=[];
  source.days[d]={bundle:'c'.repeat(64),board_sha:h,kind:i?'forward':'replay',rows};
  days.push({date:d,records,source_bindings:[{path:'outputs/decision/three_rank_top10_'+d+'.json',sha256:h}]});
  for(const rank of [1,2,10]){
   const code='6000'+String(rank).padStart(2,'0')+'.SH',promo=11-rank;
   rows[code]=[i===1&&rank===1?4:1,promo,false,false,rank];
   const pending=rank===10;
   records.push({signal_date:d,ts_code:code,promotion_rank:promo,profit_rank:rank,
     training_pair_ready:!pending,outcome:{status:pending?'NO_FILL_CAPACITY':'SETTLED_1000_LIMIT_HOLD_MINUTE_PROXY',proxy_fill:pending?0:1,net_return:pending?null:[.1,-.08,.03][i]}});
   if(!pending){
    const notVerified=i===2&&rank===2;
    trades.push({signal_date:d,ts_code:code,rank,status:notVerified?'CORPORATE_ACTION_UNVERIFIED':'CLOSED',net_fen:notVerified?null:[992300,-787800,299900][i]});
   }
  }
 }
 const budget={schema_version:'dc20_ridge_budget_v1',dataset_sha256:sha,as_of_date:asOf,per_trade_budget:100000,cost_rate:.0045,trades};
 const ctx=vm.createContext({document,source,sha,budget,crypto:webcrypto,TextDecoder,dataset:{as_of_date:asOf,days}});
 const run=x=>vm.runInContext(x,ctx);
 run(script);run('data=dataset;rankBudget=bindRankBudget(data,sha,budget)');
 const get=document.getElementById;
 const rows=()=>[...get('ranks').innerHTML.matchAll(/<tr[^>]*>([\s\S]*?)<\/tr>/g)]
  .map(m=>[...m[1].matchAll(/<td>(.*?)<\/td>/g)].map(cell=>cell[1].replace(/<[^>]*>/g,'')));
 return {source,ctx,run,get,rows,render:()=>run('rankRisk=bindRankRisk(data,sha,source);renderRanks(choose().flatMap(d=>d.records))')};
}
test('Ridge pairs keep the same seat and simulation ledger, filters and exclusions',()=>{
 const p=fixture();p.render();const r=p.rows();
 assert.equal(r.length,20);
 assert.deepEqual(r[1],['盈1【低风险】','2','2','100.00%','+6.50%','+6.50%','+12,922.00','+3.00%','+10.00%']);
 assert.equal(r[0][6],'+5,044.00');assert.equal(r[3][6],'+2,045.00已计 2/3 笔');
 assert.equal((p.get('rankBudgetStatus').textContent.match(/价格不连续/g)||[]).length,1);
 assert.deepEqual(r[19].slice(0,5),['盈10【低风险】','3','0','—','—']);
 p.get('from').value='2026-12-17';p.render();
 assert.equal(p.rows()[1][6],'+2,999.00');
});
test('Promotion, income, bundle, snapshot and model mixups cannot create low risk',()=>{
 for(const change of [d=>d.rows['600001.SH'][1]=7,d=>d.rows['600001.SH'][4]=4,d=>d.board_sha='5'.repeat(64),
  d=>d.kind='forward',d=>d.rows['600001.SH'][0]=null,d=>delete d.rows['600001.SH'],d=>d.bundle='']){
  const p=fixture();change(p.source.days['20261216']);p.render();
  assert.equal(p.rows()[0][6],'+5,044.00');assert.equal(p.rows()[1][6],'+2,999.00');assert.match(p.get('rankRiskStatus').textContent,/不完整/);
 }
 for(const edit of [{variant:'fit_wide'},{model:'x'.repeat(64)},{research_sha256:'d'.repeat(64)},{asof:'20261216'}]){
  const p=fixture();Object.assign(p.source,edit);assert.throws(p.render);
 }
});
test('A corrupted levels document is rejected independently of Ridge data',async()=>{
 const p=fixture(),buf=Buffer.from(JSON.stringify(p.source));
 const hash=createHash('sha256').update(buf).digest('hex');
 let payload=buf;
 p.ctx.fetch=async url=>url.startsWith('../../../risk/levels.sha256')?{ok:true,text:async()=>hash}:
  {ok:url.startsWith('../../../risk/levels.json?v='+hash),arrayBuffer:async()=>payload};
 await p.run('loadRankRisk({sha256:sha})');
 assert.equal(p.rows()[1][6],'+12,922.00');
 payload=Buffer.concat([buf,Buffer.from(' ')]);
 await p.run('loadRankRisk({sha256:sha})');const rows=p.rows();
 assert.equal(rows[0][6],'+5,044.00');assert.equal(rows[1][1],'—');assert.match(p.get('rankRiskStatus').textContent,/未通过/);
});
test('Evidence and details include unranked names, while Ridge totals exclude them',()=>{
 const p=fixture(),d='20261218',day=p.ctx.dataset.days.at(-1),code='002666.SZ';
 p.render();
 const before=p.rows();
 day.records.push({signal_date:d,ts_code:code,name:'无排名',promotion_rank:3,profit_rank:null,
   training_pair_ready:false,outcome:{proxy_fill:null,net_return:null,status:'PENDING_T'}});
 p.source.days[d].rows[code]=[5,3,false,false,null];
 p.render();p.run('renderRows(choose())');
 assert.deepEqual(p.rows(),before);
 const row=p.get('rows').innerHTML;
 assert.match(row,/无排名<\/strong><a class="risk-band" data-day="20261218" data-stock="002666.SZ" data-level="5"/);
 assert.equal((row.match(/极高风险/g)||[]).length,2);
 assert.match(p.get('rankBudgetStatus').innerHTML,/600002.SH<a class="risk-band".*低风险/);
 p.source.days[d].rows[code][1]=8;
 p.render();p.run('renderRows(choose())');
 assert.match(p.get('rows').innerHTML,/无排名<\/strong><span class="risk-band".*证据不足/);
});
test('RC25 names use the selected stock and its original Ridge seat, with both source hashes',()=>{
 const p=fixture(),d='20261218',day=p.ctx.dataset.days.at(-1),sha='9'.repeat(64);
 day.source_bindings.push({path:'outputs/decision/candidate_profit_v1/day_'+d+'.json',sha256:sha});
 // The second RC25 seat takes a different stock. Do not inherit the old second grade.
 const code='600003.SH';
 day.records.push({signal_date:d,ts_code:code,promotion_rank:2,profit_rank:3,training_pair_ready:false,
                   outcome:{proxy_fill:0,net_return:null}});
 p.source.days[d].rows[code]=[4,2,false,false,3];
 p.ctx.current={signal_date:d,sha256:sha,p0_file_sha256:p.source.days[d].board_sha,rows:[
  {ts_code:'600001.SH',name:'甲',rank:1,ridge_rank:1},{ts_code:code,name:'乙',rank:2,ridge_rank:3}]};
 const picks=()=>p.get('rcCheck').innerHTML;
 p.run("attachRcRisk(current,'已核验')");
 assert.match(picks(),/证据不足/);
 p.render();p.run('refreshRcNames()');
 assert.match(picks(),/盈1 甲<a .*?低风险.*盈2 乙<a .*?data-level="4".*?高风险/);
 for(const field of ['sha256','p0_file_sha256','signal_date']){
  const original=p.ctx.current[field];
  p.ctx.current[field]='0'.repeat(64);p.run('refreshRcNames()');
  assert.equal((picks().match(/证据不足/g)||[]).length,2);
  p.ctx.current[field]=original;
 }
 p.ctx.current.rows[1].ridge_rank=2;p.run('refreshRcNames()');
 assert.match(picks(),/盈2 乙<span .*证据不足/);
});
