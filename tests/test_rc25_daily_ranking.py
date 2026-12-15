"""Exercise the deployed daily list, including delayed profit data and manual sorts."""
from pathlib import Path
import subprocess

import pytest

from scripts.rc25 import pages
from scripts.rc25.daily_ranking import daily_ranking

ROOT = Path(__file__).resolve().parents[1]


def test_daily_projection_checks_template_anchors():
    source = (ROOT / "decision.html").read_text()
    with pytest.raises(ValueError, match="TEMPLATE_DAILY_RANKING"):
        daily_ranking(source + 'else renderRows("promotion_rank");')


def test_verified_profit_order_badges_and_clicks():
    html = pages.render((ROOT / "decision.html").read_text(),
                        {"enabled": True, "lock_sha256": "c"*64, "monitor": None})
    js = r"""
    const assert = require('node:assert/strict');
    const html = require('node:fs').readFileSync(0, 'utf8');
    const {extractFunction} = require('./scripts/build_profit_paper_account.cjs');
    const code = ['candidateUnifiedProfitView','unifiedProfitView','renderThreeRankWatchlist',
      'escapeHtml','finiteNumber','verifiedPathDisplay','beijingDateTimeText','pathClass',
      'truthClass','pct','number','valueTone','signedPct','continuationLabel','threeRankTruthStatusLabel',
      'dateText'].map(name => extractFunction(html, name)).join('\n');
    const fields = ['promotion_rank','mixed_profit_rank'];
    const controls = fields.map(field => ({
      dataset:{threeRankSort:field, rankField:field}, classList:{toggle(){}},
      setAttribute(k,v){this[k]=v}, addEventListener(k,handler){this[k]=handler}
    }));
    const body = {};
    const els = {stageCount:{}, stageGeneratedTime:{}, stageContent:{
      querySelector:()=>body, querySelectorAll:()=>controls
    }};
    const config = {}, lock = 'c'.repeat(64);
    const state = {index:0, candidateProfitActivation:{config,revision:{rc25_release:{lock_sha256:lock}}}};
    const render = new Function('state','els','candidateProfitApplies','candidatePublicOriginalRows',
      'INDEPENDENCE_CUTOVER_SIGNAL_DATE','threeRankRowTruth', code+'\nreturn renderThreeRankWatchlist;')(
        state, els, ()=>true, (_,c)=>c.rows, '20260821', ()=>null);
    function check(order, sort, badges) {
      const rows = [...body.innerHTML.matchAll(/<tr data-code="([^"]+)"[^>]*data-profit-rank="(\d*)"[\s\S]*?<\/tr>/g)];
      assert.deepEqual(rows.map(r=>r[1]),order);
      assert.deepEqual(controls.map(c=>c['aria-pressed']), fields.map((_,i)=>String(i===sort)));
      assert.equal(controls[sort]['aria-sort'],'ascending');
      assert.equal((body.innerHTML.match(/aria-label="晋级排序第/g)||[]).length,3);
      assert.equal((body.innerHTML.match(/aria-label="盈利排序第/g)||[]).length,badges.length);
      for (const [row,,rank] of rows)
        assert.equal(row.includes('aria-label="盈利排序第'+rank+'名">盈'+rank+'</span>'),badges.includes(+rank));
    }
    for (const [day,n,scored] of [['20260911',10,10], ['20260914',10,10], ['20260915',6,0],
                                   ['20261214',6,6], ['20261214',10,10], ['20261214',10,9]]) {
      const rows = Array.from({length:n}, (_,i)=>({ts_code:'stock'+(i+1),promotion_rank:i+1}));
      const dates = {signal_date:day};
      const contract = {...dates, bundle_sha256:n+'-'+scored, models:{promotion:{status:'READY'}}, rows};
      const promotion = rows.map(r=>r.ts_code);
      const pool = rows.slice(0,scored).reverse().map((r,i)=>({...r,candidate_rank:i+1,candidate_score:-i}));
      const codes = pool.map(r=>r.ts_code);
      const projection = {...dates, rows:pool, snapshot_file_sha256:'d'.repeat(64)};
      if (day==='20261214') {
        [codes[1], codes[2]] = [codes[2], codes[1]];
        projection.rc25={
        model_id:'hunter1_rc25_v1', signal_date:dates.signal_date, lock_sha256:lock,
        ridge_snapshot_sha256:'d'.repeat(64), decision:'CONFIRMED_THIRD', final_codes:codes};
      }
      const before = JSON.stringify({contract,projection});
      const profit = codes.concat(promotion.slice(scored));
      const badges = scored===10 && day>='20260914' ? [1,2,10] : [1,2];
      state.currentExecutableProfitResearch = null;
      render({},contract);
      check(promotion,0,[]);
      state.currentExecutableProfitResearch = {status:'ready',kind:'candidate_fixed_ridge',activation:config,projection};
      render({},contract);
      if (!scored) {
        assert.match(els.stageContent.innerHTML,/data-three-rank-sort="mixed_profit_rank"[^>]*disabled/);
        controls[1].click();
        check(promotion,0,[]);
        continue;
      }
      if (day==='20260911') check(promotion,0,badges);
      else check(profit,1,badges);
      controls[0].click();
      check(promotion,0,badges);
      render({},contract);
      check(promotion,0,badges);
      controls[1].click();
      check(profit,1,badges);
      controls[0].click(); // The next D or replacement bundle should still open in profit order.
      assert.equal(JSON.stringify({contract,projection}),before);
    }
    """
    subprocess.run(["node", "-e", js], cwd=ROOT, check=True, input=html, text=True)


def test_research_only_dates_keep_notices_and_manual_choice():
    html = pages.render((ROOT / "decision.html").read_text(),
                        {"enabled": True, "lock_sha256": "c"*64, "monitor": None})
    js = r"""
    const assert = require('node:assert/strict');
    const html = require('node:fs').readFileSync(0,'utf8');
    const {extractFunction} = require('./scripts/build_profit_paper_account.cjs');
    const state = {lateResearch:{signal_date:'20261119', promotion:['A','B'].map((ts_code,i)=>({
      ts_code, name:ts_code, promotion_rank:i+1, predicted_promotion_probability:.5
    })), prediction:{rows:[{ts_code:'B',candidate_rank:1,candidate_score:.1}]}}};
    const document = {querySelectorAll:()=>['A','B'].map((name,i)=>({
      cells:[String(i+1),name,name,'50%',i?'盈1':'—',''].map(textContent=>({textContent}))
    }))};
    const buttons = ['promotion','profit'].map(field=>({
      dataset:{lateSort:field, supplementSort:field}, classList:{toggle(){}},
      setAttribute(k,v){this[k]=v}, addEventListener(k,fn){this[k]=fn}
    }));
    const body = {};
    const els = {stagePanel:{},stageCount:{},stageSignalDate:{},stageGeneratedTime:{},stageContent:{
      querySelector:()=>body, querySelectorAll:()=>buttons
    }};
    const order = ()=>[...body.innerHTML.matchAll(/<td[^>]*>([AB])<\/td>/g)].map(m=>m[1]).join('');
    for (const name of ['renderLateResearchTable','renderD23SupplementTable']) {
      const code = ['dateText','escapeHtml','beijingDateTimeText',name].map(n=>extractFunction(html,n)).join('\n');
      const render = new Function('state','els','document','LATE_RESEARCH_ROOT', code+'\nreturn '+name)(
        state,els,document,'research');
      render();
      assert.match(els.stageContent.innerHTML,/非正式冻结|不是当晚正式冻结/);
      assert.equal(order(),'BA');
      buttons[0].click();
      assert.equal(order(),'AB');
      render();
      assert.equal(order(),'AB');
      buttons[1].click();
      assert.equal(order(),'BA');
      assert.ok(!body.innerHTML.includes('盈10'));
    }
    """
    subprocess.run(["node", "-e", js], cwd=ROOT, check=True, input=html, text=True)
