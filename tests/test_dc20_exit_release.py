"""Offline release tests using the dated public plan and synthetic T+1 candles."""
import copy
import re
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
import unittest

from scripts.dc20_exit import core, nightly
from scripts.dc20_exit.inference import MODEL_SHA256

ROOT=Path(__file__).resolve().parents[1]
D,T,U='20261217','20261218','20261221'


class ExitTests(unittest.TestCase):
    def setUp(self):
        self.doc=core.load(ROOT)
        self.day=copy.deepcopy(self.doc['formal'][D])
        self.active=copy.deepcopy(self.day['rows']['601777.SH'])
        self.active.update(check='PENDING',result=None)
        self.day['rows']['601777.SH']=self.active
        self.session=dict(code='601777.SH',date=U,bars=[[720,725,718,722,2500000] for _ in range(240)],
                          pre_close=724,up=796,down=652)

    def test_rank_identity(self):
        src=core.formal(ROOT,D)
        self.assertEqual(self.day['roster_sha256'],core.digest(core.encode(src)))
        for side in core.SIDES:
            day=self.doc[side][D]
            self.assertEqual(day['model_sha256'],MODEL_SHA256)
            self.assertEqual(day['rows']['601777.SH']['prices_fen'],[795,794,793])
            self.assertEqual(sum(x['active'] for x in day['rows'].values()),1)
            self.assertEqual(day['rows']['000586.SZ']['state'],'HOLD')
            self.assertEqual(day['rows']['600877.SH']['state'],'UNKNOWN')
            self.assertEqual(day['rows']['002045.SZ']['state'],'NO_FILL')
        html=core.overlay(ROOT,(ROOT/'full-pool/index.html').read_bytes(),'full')
        self.assertIn(b'dc20-exit-style',html)
        self.assertIn('三档退出＋封板延持'.encode(),html)

    def test_full_pool_exit_view_keeps_close_plan_and_return(self):
        page=core.overlay(ROOT,(ROOT/'full-pool/index.html').read_bytes(),'full').decode()
        # X3 is optional. The exit view must keep the trailing three columns
        # even when injection shifts their absolute positions on small screens.
        heading=page.split('<tbody id="ranks"',1)[0].rsplit('<thead>',1)[1]
        cells=re.findall(r'<th\b[^>]*>(.*?)</th>',heading)
        self.assertEqual(cells[-3:],['T收盘', "${exitView?.heading || '三档退出价'}", 'T+1净收益'])
        row=page.split('function stock(r) {',1)[1].split('</tr>',1)[0]
        self.assertEqual(re.findall(r'data-field="([^"]+)"',row)[-3:],
                         ['t-close-change','exit-plan','net-return'])
        self.assertIn('exitView.cell(r.code)',row)
        self.assertRegex(page,r'\[data-x3="focus"\]\[aria-pressed="true"\][^{]+'
                              r':nth-last-child\(-n\+3\)\{\s*display:table-cell')

    def test_full_pool_report_order(self):
        page=(ROOT/'full-pool/index.html').read_text(encoding='utf-8')
        reports=page[page.index('function reports()'):page.index('function monthlyView(')]
        self.assertIn("fpLedger()+fpMonitor()+section('compactStatistics'", ''.join(reports.split()))

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the board calendar')
    def test_full_pool_signal_calendar(self):
        page=core.overlay(ROOT,(ROOT/'full-pool/index.html').read_bytes(),'full').decode()
        nav=page[page.index('<nav class="controls"'):].split('</nav>',1)[0]
        self.assertEqual(re.findall(r'<button id="(\w+)" class="icon-btn"',nav),
                         ['calendarBtn','prevBtn','refreshBtn','nextBtn'])
        # Exercise the shipped date grid, including gaps, partial months and leap day.
        grid=page[page.index('function calendarGrid('):page.index('function showBoardMonth(')]
        script="""
const assert=require('node:assert/strict');
const fmt=String;
"""+grid+"""
const signals=new Set(['20240201','20240229','20240301']);
const feb=calendarGrid('202402',signals,'20240229');
assert.equal(feb.match(/<button /g).length,29);
assert.equal(feb.match(/ disabled/g).length,27);
assert.ok(feb.includes('grid-column:4'));
assert.ok(feb.includes('aria-current="date" data-signal="20240229"'));
const march=calendarGrid('202403',signals,'20240229');
assert.equal(march.match(/<button /g).length,31);
assert.equal(march.match(/data-signal=/g).length,1);
assert.ok(!march.includes('aria-current'));
"""
        subprocess.run(['node','-'],input=script,text=True,check=True,timeout=15)

    def test_full_pool_focus_seats(self):
        page=(ROOT/'full-pool/index.html').read_text(encoding='utf-8')
        self.assertIn("window.dc20FocusRanks = Object.freeze([1, 2, 13])", page)
        self.assertIn("fpSeats.includes(pr)", page)
        self.assertIn("const ranks = [...window.dc20FocusRanks, 10]",page)
        self.assertIn('id="ledgerSlot"',page)
        self.assertIn("...p.current.map(slot)",page)
        merged=core.overlay(ROOT,page.encode(),'full').decode()
        self.assertIn("...window.dc20FocusRanks.map(n=>[String(n),'盈'+n])",merged)
        self.assertIn("...window.dc20FocusRanks.map(n=>['seat'+n,'盈'+n])",merged)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for monitor rendering')
    def test_full_pool_focus_forward(self):
        page=(ROOT/'full-pool/index.html').read_text(encoding='utf-8')
        logic=page[page.index('const fpSeats ='):page.index('function fpRiskLink(')]
        monitor=page[page.index('function fpMonitor()'):page.index('function fpCurve(')]
        script="""
const assert=require('node:assert/strict');
const window={dc20FocusRanks:[1,2,13]};
const days=[{d:'20261217',forward:true},{d:'20261218',forward:true}];
const rows=days.flatMap((day,i)=>Array.from({length:i?13:2},(_,j)=>({
 ...day,code:'stock'+j,name:'name'+j,base_rank:j+1,rank:j+1,promotion_rank:j+1,
 score:1,state:'SETTLED',net_return:0.1,net_fen:1000
})));
const fmt=String,esc=String,mean=a=>a[0],pct=String,mark=String,cash=String;
const fpIcon=()=>'',fpRange=()=>'',fpExtra=()=>'',fpRiskLink=()=>'',note=String,fpFigure=String;
let result,daily;
const fpSummary=(id,h,r)=>{result=r;return ''},fpGrid=(h,r)=>{daily=r;return ''};
"""+logic+monitor+"""
assert(fpMonitor().includes('盈1、盈2 共同结算 2 日'));
assert.deepEqual(result.map(r=>r[0]),['盈1','盈2','盈13']);
assert.deepEqual(result[2].slice(1,5),[1,0,1,0]);
assert.equal(result[2].at(-1),'1000');
assert(daily[0][3].includes('name12'));
assert.equal(daily[1][3],'自然空仓');
Object.assign(rows.at(-1),{state:'PENDING',net_return:null,net_fen:null});
assert(fpMonitor().includes('盈1、盈2 共同结算 2 日'));
assert.deepEqual(result[2].slice(1,5),[0,0,1,1]);
"""
        subprocess.run(['node','-'],input=script,text=True,check=True,timeout=15)

    def test_full_pool_exit_overlay_retains_both_daily_icon_targets(self):
        # The heatmap and X3 hooks are bound after the exit toolbar is mounted.
        page=core.overlay(ROOT,(ROOT/'full-pool/index.html').read_bytes(),'full').decode()
        for anchor in ('<div class="three-rank-sort">', '<!-- full-pool-x3-heading -->',
                       '${risk(r,true)}</td>', "for(const b of document.querySelectorAll('[data-three-rank-sort]')){"):
            self.assertEqual(page.count(anchor),1,anchor)
        self.assertIn('data-field="stage-transition"',page)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the industry detail check')
    def test_full_pool_heatmap_receives_ranks_even_without_top_badges(self):
        # The heatmap reads frozen row data, including stocks with no visible top badge.
        page=core.overlay(ROOT,(ROOT/'full-pool/index.html').read_bytes(),'full').decode()
        start=page.index('function stock(r) {')
        source=page[start:page.index('\n}',start)+2]
        script="""
const assert=require('node:assert/strict');
const fpSeats=[1,2,13], data={}, asof='20261228', exitView=null;
const esc=String, mark=String, pct=String, risk=String, fpSign=String, planCell=String, netCell=String;
""" + source + """
for (const rank of [6,null]) {
    const tr=stock({code:'002474.SZ',rank,promotion_rank:5}).split('>')[0];
    assert(tr.includes('data-code="002474.SZ"'));
    assert(tr.includes('data-profit-rank="'+(rank??'')+'"'));
    assert(tr.includes('data-promotion-rank="5"'));
}
"""
        subprocess.run(['node','-'],input=script,text=True,check=True,timeout=15)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for monthly ledger checks')
    def test_full_pool_monthly_filters_and_settled_curve(self):
        page=core.overlay(ROOT,(ROOT/'full-pool/index.html').read_bytes(),'full').decode()
        view=page[page.index('function monthlyView('):page.index('function detailView(')]
        # Scope changes summary only. Filters and ordering must not affect the export.
        self.assertIn("aggregate=all?fpBaseline:selectedMonth()",view)
        self.assertIn("...selectedMonth().map(",view[view.index("el('Export').onclick="):])
        stats=page[page.index('const fpSign='):page.index('function fpRiskLink(')]
        spark=view[view.index('function spark('):view.index('function seat(')]
        filters=view[view.index('function filterMonth('):view.index('function paintRows(')]
        script="""
const assert=require('node:assert/strict');
const mean=a=>a.length?a.reduce((s,x)=>s+x,0)/a.length:null;
"""+stats+spark+filters+"""
const settled={d:'20261201',base_rank:13,rank:13,state:'SETTLED',name:'测试',code:'ABC',net_return:.1,net_fen:100};
const flat={d:'20261202',base_rank:13,state:'FLAT'};
const pending={d:'20261203',base_rank:13,state:'PENDING',forward:true,code:'DEF'};
const missing={d:'20261204',base_rank:13,state:'MISSING'};
const next={...settled,d:'20261203',base_rank:2,rank:3,code:'GHI',forward:true};
const list=[settled,flat,next,pending,missing];
const select=(slot='',kind='',q='',hide=false,desc=false)=>filterMonth(list,slot,kind,q,hide,desc);
assert.deepEqual(select('13','flat'),[flat]);
assert.deepEqual(select('13','','',true),[settled,pending,missing]);
assert.deepEqual(select('','forward','',false,true),[next,pending]);
assert.deepEqual(select('2','settled'),[next]);
assert.deepEqual(select('13','supplement',' abc '),[settled]);
assert.deepEqual(select('','missing'),[missing]);
assert.deepEqual(select('','','',false,true),[missing,next,pending,flat,settled]);
assert.deepEqual(list,[settled,flat,next,pending,missing]);
const partial=[settled,flat,pending];
assert.equal(spark(partial,fpSample(partial),13),spark([settled],fpSample([settled]),13));
assert.equal(spark(list,fpSample(list),13),'');
assert.equal(spark([flat],fpSample([flat]),13),'');
"""
        subprocess.run(['node','-'],input=script,text=True,check=True,timeout=15)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for monthly entry checks')
    def test_monthly_direct_entry_keeps_daily_fast_path(self):
        page=core.overlay(ROOT,(ROOT/'full-pool/index.html').read_bytes(),'full').decode()
        boot=page[page.index('const openingMonthly='):page.index('let {days,rows,asof}=data;')]
        script="""
const assert=require('node:assert/strict');
async function open(hash,search=''){
 const location={hash,search},root={hidden:false},status={classList:new Set()};
 status.classList.remove=status.classList.delete;
 const $=id=>id==='dailyRoot'?root:status;
 const installSnapshot=()=>{};
 const fullPoolData=async(handler,ms=45)=>[ms,root.hidden,status.textContent];
"""+boot+"""
 assert(!status.classList.has('ml-loading'));
 return data;
}
(async()=>{
 const [ms,hidden,label]=await open('#monthly','?month=202612');
 assert(ms>45 && ms<=3000 && hidden && label.includes('核验'));
 assert.equal((await open('','?view=profit-ledger'))[0],ms);
 for(const hash of ['#daily','#paper','#exit-ledger','#research','']){
  assert.deepEqual(await open(hash),[45,false,undefined]);
 }
})().catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(['node','-'],input=script,text=True,check=True,timeout=15)

    def test_full_pool_ledger_typography(self):
        # Check the merged template: the exit toolbar is injected at release time.
        page=core.overlay(ROOT,(ROOT/'full-pool/index.html').read_bytes(),'full').decode()
        self.assertIn('href="#exit-ledger"', page)
        css='\n'.join(re.findall(r'<style\b[^>]*>(.*?)</style>', page, re.S))
        for selector,token in (
            ('.compact-dashboard .panel-head h2','--board-heading'),
            ('#reports .fp-report h2','--board-heading'),
            ('#reports .fp-account h2','--board-heading'),
            ('.compact-dashboard .three-rank-btn','--board-text'),
            ('.compact-dashboard table.three-rank-table td','--board-text'),
            ('#reports .fp-summary :is(th,td)','--board-text'),
            ('.x3-bar a.xl-entry','--board-text'),
            ('#reports .paper-entry a','--board-text'),
            ('#reports .ledger-detail-link','--board-text'),
        ):
            with self.subTest(selector=selector):
                rules=re.findall(re.escape(selector)+r'\s*(?:,[^{}]+)?\{([^{}]*)\}',css)
                sizes=re.findall(r'font-size\s*:\s*([^;}]+)',';'.join(rules))
                self.assertTrue(sizes, 'Missing font size')
                self.assertEqual(sizes[-1].strip(), f'var({token})')

    def test_full_pool_account_links_open_separately(self):
        page=(ROOT/'full-pool/index.html').read_text(encoding='utf-8')
        entry=re.search(r'<div class="paper-entry"[^>]*>(.*?)</div>',page,re.S)
        self.assertIsNotNone(entry)
        links=re.findall(r'<a [^>]+>',entry.group(1))
        self.assertEqual(len(links),2)
        for href,link in zip(('#paper','#exit-ledger'),links):
            with self.subTest(href=href):
                self.assertIn(f'href="{href}"',link)
                self.assertIn('target="_blank"',link)
                self.assertIn('rel="noopener noreferrer"',link)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the Ridge browser calculations')
    def test_full_pool_ridge_flat_day(self):
        page=(ROOT/'full-pool/index.html').read_text(encoding='utf-8')
        # Run the deployed calculations against small rosters, without a browser or network.
        logic=page[page.index('const fpSeats ='):page.index('function fpRiskLink(')]
        curve=page[page.index('function fpCurve('):page.index('function fpLedger(')]
        self.assertIn("'平均扣费收益','10 万注累计收益','合成累计收益'",page)
        script="""
const assert=require('node:assert/strict');
const window={dc20FocusRanks:Object.freeze([1,2,13])};
const days=[{d:'20261120'}];
const mean=a=>a.length?a.reduce((s,n)=>s+n,0)/a.length:null;
const first={d:days[0].d,code:'002579.SZ',rank:1,base_rank:1,promotion_rank:1,score:-0.006,state:'NO_FILL'};
const rows=[first];
"""+logic+curve+"""
const cash=fen=>(fen/100).toFixed(2);
const fpFigure=(n,format)=>format(n);
assert.deepEqual(fpBaseline.map(r=>r.base_rank),[1,2,13]);
assert.equal(fpStatus(fpBaseline[2]),'flat');
const flat=fpBaseline[1];
assert.equal(fpStatus(flat),'flat');
assert.equal(fpStatus(fpBaseline[0]),'no-fill');
assert.equal(fpDailyReturn(flat),0);
assert.equal(fpDailyReturn(first),0);
const pending={state:'PENDING',reason:'PENDING_T1'};
assert.equal(fpDailyReturn(pending),null);
const cohort=[{state:'SETTLED',net_return:0.25},flat,first,{state:'SETTLED',net_return:-0.25},pending];
const p=fpSample(cohort),c=fpCurve(cohort);
assert.deepEqual([p.n,p.wins,p.win,p.avg,p.flat,p.noBuy,p.pending,p.missing],[2,1,0.5,0,1,1,1,0]);
assert.deepEqual(c,{gain:-0.0625,dd:-0.25});
const amounts=[{...cohort[0],net_fen:2499911},{...cohort[3],net_fen:-2498823},flat,first,pending];
assert.equal(fpRidgeAmount(fpSample(amounts)),'10.88 元');
assert.equal(fpRidgeAmount(fpSample(cohort)),'待验证');
assert.equal(fpRidgeAmount(fpSample([pending])),'—');
assert.equal(fpRidgeAmount(fpSample([flat,first])),'0.00 元');
const second={...first,base_rank:2,rank:2,code:'B'};
for(const roster of [[],[{...first,score:null}],[first,{...second,base_rank:3}],
                      [first,second,{...second,code:'C'}],[first,{...second,state:'UNKNOWN'}],
                      [first,{...second,state:'PENDING',reason:'PENDING_EXIT_MISSING_DAILY'}]]){
 rows.splice(0,rows.length,...roster);
 indexSnapshot();
 assert.equal(fpStatus(fpBaseline[1]),'missing');
 assert.equal(fpCurve([...cohort,fpBaseline[1]]),null);
}
const pick13=roster=>{
 rows.splice(0,rows.length,...roster);
 indexSnapshot();
 assert.deepEqual(fpBaseline.map(r=>r.base_rank),[1,2,13]);
 return fpBaseline[2];
};
const ranked=n=>({...first,code:'stock'+n,rank:n,base_rank:n,promotion_rank:n});
const dozen=Array.from({length:12},(_,i)=>ranked(i+1));
const unrated={...ranked(13),score:null,rank:null,base_rank:null,unrated:'缺少完整的 21 个交易日行情'};
for(const roster of [dozen,[...dozen,unrated]]){
 const blank=pick13(roster);
 assert.equal(fpStatus(blank),'flat');
 assert.equal(blank.code,undefined);
 assert.equal(fpDailyReturn(blank),0);
 assert.deepEqual([fpSample([blank]).flat,fpSample([blank]).n],[1,0]);
}
const filled={...ranked(13),state:'SETTLED',net_return:0.04,net_fen:398700};
const hit=pick13([...dozen,filled,ranked(14)].reverse());
assert.equal(hit.code,'stock13');
assert.equal(fpRidgeAmount(fpSample([hit])),'3987.00 元');
const later=pick13([...dozen,{...ranked(13),...pending}]);
assert.equal(fpStatus(later),'pending');
assert.equal(fpDailyReturn(later),null);
assert.equal(fpCurve([later]),null);
assert.equal(fpSample([hit,later]).pending,1);
assert.deepEqual(fpCurve([hit,later]),fpCurve([hit]));
for(const invalid of [[],[...dozen,{...unrated,unrated:''}],[...dozen,{...unrated,rank:13}],
                      [...dozen.slice(0,11),{...ranked(12),base_rank:14}],
                      [...dozen.slice(0,11),{...ranked(12),promotion_rank:14}],
                      [...dozen.slice(0,11),{...ranked(12),code:'stock1'}],
                      [...dozen,ranked(14)],[...dozen,filled,{...ranked(14),base_rank:13}]]){
 const missing=pick13(invalid);
 assert.equal(fpStatus(missing),'missing');
 assert.equal(fpCurve([hit,missing]),null);
 assert.equal(fpRidgeAmount(fpSample([hit,missing])),'待验证');
}
"""
        subprocess.run(['node','-'],input=script,text=True,check=True,timeout=15)

    @unittest.skipUnless(shutil.which('node'), 'Node is required for browser rendering')
    def test_full_pool_next_day_cards(self):
        page=(ROOT/'full-pool/index.html').read_text(encoding='utf-8')
        index=page[page.index('const fpSeats ='):page.index('const fpSign=')]
        mark=next(line for line in page.splitlines() if line.startswith('const mark=(v,type)=>'))
        render=mark+'\n'+page[page.index('const marketRanks='):page.index('function stats(a,rank)')]
        reports=page[page.index('function reports()'):page.index('function monthlyView(')]
        script="""
const assert=require('node:assert/strict');
const window={dc20FocusRanks:Object.freeze([1,2,13])};
const days=['20261217','20261218','20261221','20261222'].map(d=>({d}));
const asof='20261222',fmt=String,note=String;
const mean=a=>a.length?a.reduce((s,x)=>s+x,0)/a.length:null;
const median=mean,pct=x=>x==null?'—':(x*100).toFixed(2)+'%',fpPercent=pct,fpSign=()=>'';
const rows=days.flatMap(({d},i)=>Array.from({length:i===3?12:13},(_,j)=>{
 const n=j+1;
 const close_return=n===1?[0.1,0.03,0,null][i]:n===13?[0.1,-0.02,0.09][i]:null;
 return {d,code:'stock'+n,score:0.01,rank:n,base_rank:n,promotion_rank:n,
  state:i===0?'NO_FILL':'PENDING',close_return,
  promoted:close_return===null||(n===13&&i===2)?null:i===0};
}));
"""+index+render+reports+"""
const host={},$=()=>host,fpLedger=()=>'',fpMonitor=()=>'',fpAccountLinks=()=>'';
reports();
for(const [group,names] of [['promotion',['晋1','晋2','晋3']],['profit',['盈1','盈2','盈13']]]){
 for(const name of names){
  const badge=mark(name,group);
  assert.equal(host.innerHTML.split(badge).length-1,2);
  assert(host.innerHTML.includes('<dt>'+badge+'</dt>'));
 }
}
assert(host.innerHTML.includes('<dt>全名单</dt>'));
assert.deepEqual(marketRanks(true),[1,2,13]);
assert.equal(fpBaseline.filter(r=>r.base_rank===13&&r.state==='FLAT').length,1);
const third=markets(true).split('</div>')[2];
assert(third.includes('<dt>'+mark('盈13','profit')+'</dt>'));
assert(third.includes('<dd class="success-rate">50.00%'));
assert(third.includes('涨停率 · 已验证 2 次 · 涨停 1 次'));
assert(third.includes('上涨率</span><strong class="">50.00%'));
assert(third.includes('平均涨跌幅</span><strong class="">4.00%'));
assert.equal(third.match(/class="limit-rate-badge"/g).length,1);
for(const profit of [false,true]){
 const label=profit?'涨停':'晋级成功';
 const [card,empty]=markets(profit).split('</div>');
 assert(card.includes('<dd class="success-rate">33.33%'+
   '<span class="limit-rate-badge" aria-hidden="true">涨停率</span></dd>'+
   '<dd class="success-sample">'+label+'率 · 已验证 3 次 · '+label+' 1 次</dd>'+
   '<dd class="market-metric"><span>上涨率</span><strong class="">66.67%</strong>'));
 assert.equal(card.match(/class="market-metric"/g).length,3);
 assert.equal(card.match(/class="limit-rate-badge"/g).length,1);
 assert(empty.includes('<dd class="success-rate">—</dd>'));
 assert(!empty.includes('limit-rate-badge'));
}
"""
        subprocess.run(['node','-'],input=script,text=True,check=True,timeout=15)

    def test_quote_identity(self):
        self.active['prices_fen'][1]=792
        with self.assertRaises(ValueError):core.check_day(self.day)

    def test_windows(self):
        for i,k in [(0,1),(7,1),(8,2),(19,2),(20,3),(29,3),(30,None)]:
            with self.subTest(i=i):
                s=copy.deepcopy(self.session)
                s['bars'][i]=[725,796,718,725,1240000]
                res=core.fill(self.active,s)
                if k is None:
                    self.assertIsNone(res)
                    continue
                self.assertEqual((res['leg'],res['minute'],res['sell_fen']),(k,'09:'+str(30+i),796-k))
                self.assertEqual(res['net_fen'],(796-k-self.active['entry_fen'])*12400-
                                 (self.active['entry_fen']*12400*45+5000)//10000)

    def test_one_fill_only(self):
        self.session['bars'][0]=[720,795,720,725,1240000]
        self.session['bars'][1]=[720,796,720,725,1239999]
        self.assertIsNone(core.fill(self.active,self.session))
        for i in [7,9,25]:
            self.session['bars'][i]=[720,796,720,725,1240000]
        self.assertEqual(core.fill(self.active,self.session)['minute'],'09:37')
        self.active['active']=False
        self.assertIsNone(core.fill(self.active,self.session))

    def test_prior_open_break_cancels(self):
        self.session['bars'][0]=[796]*4+[100]
        self.session['bars'][4]=[720,796,720,725,2500000]
        self.assertIsNone(core.fill(self.active,self.session))
        self.session['pre_close']=713
        with self.assertRaises(ValueError):core.fill(self.active,self.session)

    def test_pending_and_missing_data(self):
        class Fake:
            def session(inner, day, code):
                return self.session
        client=Fake()
        self.session['bars'][11]=[720,796,720,725,2500000]
        nightly.settle(self.day,client,core.at(U,14))
        self.assertEqual(self.active['check'],'PENDING')
        self.session['date']=T
        nightly.settle(self.day,client,core.at(U,17))
        self.assertEqual(self.active['check'],'REVIEW')
        self.assertIsNone(self.active['result'])
        self.session['date']=U
        nightly.settle(self.day,client,core.at(U,18))
        self.assertEqual(self.active['check'],'HIT')
        self.assertEqual(self.active['result']['leg'],2)
        self.session['bars']=[]
        nightly.settle(self.day,client,core.at(U,19))
        self.assertEqual(self.active['check'],'HIT')
        self.assertEqual(self.day['plan_sha256'],core.lock_hash(self.day))

    def test_cutoff_and_holidays(self):
        class Fake:
            def calendar(self,*args):return [D,T,U,'20261222']
        market=Fake()
        for hour in [core.at(T,22),core.at(U,8),core.at(U,9)-timedelta(seconds=1)]:
            self.assertEqual(nightly.slot(market,hour),(D,T,U))
        for hour in [core.at(T,21),core.at(U,9),core.at(U,18)]:
            self.assertIsNone(nightly.slot(market,hour))
        doc=dict(self.doc,formal={D:self.doc['formal'][D]},full={D:self.doc['full'][D]})
        out,issues=nightly.update(doc,market,None,clock=lambda:core.at(T,23))
        self.assertEqual(issues,[])
        self.assertEqual(out,doc)
