"""No network. Check the two published board shapes and the exact X3 identity gate."""
from pathlib import Path
import subprocess

import pytest

from scripts.rc25.pages import render
from scripts.rc25.risk_column import add_risk_column
from scripts.rc25.risk_detail import add_detail_risk
from scripts.x3_column import CELL, PAINT, RING, RING_CELL, RING_PAINT, full_view, SHIELD, VIEW, add_x3_column


ROOT = Path(__file__).resolve().parents[1]


def test_vector_shield_has_no_duplicate_ids_and_a_named_button():
    import xml.etree.ElementTree as ET
    glyph = ET.fromstring(SHIELD)
    assert glyph.attrib['viewBox'] == '0 0 32 36'
    assert glyph.attrib['aria-hidden'] == 'true'
    assert (glyph.attrib['width'], glyph.attrib['height']) == ('24', '27')
    assert glyph.find("path[@class='x3-face']") is not None
    assert glyph.find("path[@class='x3-letter']") is not None
    assert not list(glyph.iterfind('.//*[@id]'))
    assert 'aria-label=' in CELL and 'x3-icon::before' not in VIEW
    for paint in ('dc20-x3-silver', 'dc20-x3-ruby'):
        assert PAINT.count('id="' + paint + '"') == 1
        assert 'url(#' + paint + ')' in VIEW


def test_full_pool_ring_shares_paint_but_not_ids_or_state():
    import xml.etree.ElementTree as ET
    RING_VIEW = full_view()
    glyph = ET.fromstring(RING)
    assert glyph.attrib['aria-hidden'] == 'true'
    assert (glyph.attrib['width'], glyph.attrib['height']) == ('22', '25')
    assert '.x3-ring' in RING_VIEW and 'display:none' in RING_VIEW
    assert 'aria-label="X3 不适用"' in RING_CELL and 'disabled' in RING_CELL
    assert glyph.find('circle') is not None and len(glyph.findall('g/path')) == 2
    assert not list(glyph.iterfind('.//*[@id]'))
    for tone in ('g', 'r'):
        for part in ('face', 'ring'):
            name = f'dc20-x4{tone}-{part}'
            assert RING_PAINT.count(f'id="{name}"') == 1
            rule, = (line for line in RING_VIEW.splitlines() if f'url(#{name})' in line)
            assert ('[data-state="red"]' in rule) == (tone == 'r')
    assert 'dc20X3Study' in RING_VIEW and 'dc20X3Study' not in VIEW
    assert 'training.json' in RING_VIEW and 'training.json' not in VIEW


def test_formal_x3_binds_the_frozen_rc25_seat_and_keeps_historical_reconstructions_grey():
    original = (ROOT / 'decision.html').read_text(encoding='utf-8')
    baseline = render(original, dict(enabled=True, monitor=None, lock_sha256='c'*64))
    raw = add_detail_risk(add_risk_column(baseline)).encode()
    page = add_x3_column(raw, 'formal')
    html = page.decode()
    assert html.count(PAINT) == 1
    assert html.count('X 风除') == html.count(CELL) == 3
    assert 'R5</small></th><th scope="col" class="dc20-x3-cell"' in html
    assert CELL + '<td class="left" data-field="industry">' in html
    assert 'x3Recorded:rc.frozen_at_utc' in html
    assert html.count('window.dc20X3?.(table, contract.signal_date, profitView.x3Recorded)') == 1
    assert add_x3_column(page, 'formal') == page
    drift = raw.replace(b'void displayRiskBands(table, contract);', b'')
    assert add_x3_column(drift, 'formal') == drift


@pytest.mark.parametrize('entry', ['index', 'rescue'])
def test_full_x3_daily_entries_preserve_seed_and_column_sort(entry):
    raw = (ROOT / 'full-pool' / (entry + '.html')).read_bytes()
    page = add_x3_column(raw, 'full')
    html = page.decode()
    assert html.count(RING_PAINT) == 1 and PAINT not in html
    assert html.count(RING_CELL) == 1 and CELL not in html
    assert '${risk(r,true)}</td>' + RING_CELL in html
    assert 'colspan="${head.rows[0].cells.length}">当日无符合条件' in html
    assert 'T晋级结果' not in html and 'data-field="t-promotion"' not in html
    row = html.split('function stock(r) {', 1)[1].split('</tr>', 1)[0]
    assert row.count('<td ') + row.count('<td>') == 15
    assert 'data-field="stock"' in row.split('</td>')[1]
    assert 'data-field="industry"' in row.split('</td>')[2]
    assert 'data-field="t-close-change"' in row.split('</td>')[12]
    nav = html.split('<nav class="workspace-nav"', 1)[1].split('</nav>', 1)[0]
    assert '#rc25Monitor' not in nav and '#compactStatistics' not in nav
    assert "days[index].forward ? days[index].recorded : null" in html
    if entry == 'index':
        from html.parser import HTMLParser
        class Headings(HTMLParser):
            def __init__(self):
                super().__init__()
                self.columns = []
            def handle_starttag(self, tag, attrs):
                if tag == 'th':
                    self.columns.append((dict(attrs).get('data-rank-field'), ''))
            def handle_data(self, text):
                if self.columns and text.strip():
                    key, name = self.columns[-1]
                    self.columns[-1] = (key, name + text.strip())
        head = Headings()
        head.feed(html.split('<tbody id="ranks"', 1)[0].rsplit('<thead>', 1)[1])
        assert [label for _, label in head.columns] == [
            '代码', '股票', '行业', '晋级', '晋级概率', '盈利', 'Ridge 值', 'R5风险等级', 'X3 极致预警',
            '板数变化', '连板路径', '路径变化', 'T收盘', '三档退出价', 'T+1净收益']
        assert [c for c in head.columns if c[0]] == [('promotion_rank', '晋级'), ('rank', '盈利')]
    else:
        heading = html.split('<tbody id="ranks"', 1)[0].rsplit('<thead>', 1)[1]
        assert heading.count('<th ') == 15
        assert '>股票</th><th scope="col" class="left">行业</th>' in heading
        assert heading.index('行业') < heading.index('风险等级') < heading.index('X3 极致预警')
    assert raw.split(b'id="seed">')[1].split(b'</script>')[0] == page.split(b'id="seed">')[1].split(b'</script>')[0]
    assert add_x3_column(page, 'full') == page


def test_x3_marker_requires_single_matching_verified_final_seat():
    js = VIEW.split('<script id="dc20-x3">')[1].split('</script>')[0].replace('__SIDE__', 'formal')
    fixture = r"""
    const assert = require('node:assert/strict');
    const vm = require('node:vm');
    const payload = require('node:fs').readFileSync(0, 'utf8');
    const r = {d:'20261221', side:'formal', code:'603360.SH', stage:2, seat:1,
      recorded:'2026-12-21T11:39:05+00:00', eligible:true, flag:true, reason:'triggered'};
    async function test(patch, expected, duplicate=false, schema={}) {
      const button = {isConnected:true, dataset:{}, setAttribute(){}};
      const row = {dataset:{code:r.code}, querySelector:q=>q==='.x3-icon'?button:{textContent:'2→3'}};
      const body = {querySelectorAll:q=>q==='tr[data-profit-rank="1"]'?[row]:[]};
      const rows = [{...r, ...patch}];
      if (duplicate) rows.push(r);
      const window = {addEventListener(){}};
      vm.runInNewContext(payload, {window, document:{addEventListener(){}}, AbortController, setTimeout, clearTimeout,
        setInterval(){}, fetch:async()=>({ok:true,json:async()=>({rows, version:1, model:'X3', ...schema})})});
      window.dc20X3(body,r.d,'2026-12-21T19:39:05+08:00');
      await new Promise(resolve=>setImmediate(resolve));
      assert.equal(button.dataset.state, expected);
    }
    (async()=>{
      await test({},'red');
      await test({flag:false,reason:'below_threshold'},'clear');
      for (const patch of [{side:'full'}, {stage:3}, {d:'20261222'}, {seat:2}, {eligible:false}, {flag:1},
           {code:'600000.SH'}, {recorded:'2026-12-21T11:40:05Z'}, {reason:'below_threshold'}])
        await test(patch,'missing');
      await test({},'missing',true);
      await test({},'missing',false,{model:'X3.1'});
      await test({},'missing',false,{version:2});
    })().catch(e=>{ console.error(e); process.exitCode=1; });
    """
    subprocess.run(['node', '-e', fixture], input=js.encode(), check=True, timeout=15)


def test_full_public_identity_and_independent_trial_states():
    js = full_view().split('<script id="dc20-x3">')[1].split('</script>')[0]
    fixture = r"""
    const assert = require('node:assert/strict'), vm = require('node:vm'), crypto = require('node:crypto');
    const payload = require('node:fs').readFileSync(0, 'utf8');
    const d='20261231', recorded='2026-12-31T21:00:00+08:00';
    const day={d,t:'20270104',scheduled_exit:'20270105',recorded,forward:true};
    const publicRow={d,side:'full',seat:1,recorded,code:'000001.SZ',stage:2,eligible:true,
      frozen_at:'2026-12-31T21:03:00+08:00',flag:true,reason:'triggered'};
    const row=rank=>({...day,side:'full',rank,code:String(rank).padStart(6,'0')+'.SZ',stage:2,
      verified:true,eligible:true,flag:rank===1,stock:2/3,cycle:2/3,night:2/3,link:2/3,crossed:true,
      frozen_at:publicRow.frozen_at, frozen_sha256:'a'.repeat(64),u:day.scheduled_exit,
      ...rank===1?{}:{trial_id:'X3-F'+rank+'-v1'}});
    async function check(expected,change=()=>{},bad=false,stall='') {
      const map=new Map();
      const stock={appendChild(){assert.fail('X3 must only appear in the warning column')}};
      const body={querySelectorAll(q) {
        const n=+q.match(/"(\d+)"/)[1],button={dataset:{},isConnected:true,querySelector:()=>({}),setAttribute(){}};
        map.set(n,button);
        return [{dataset:{code:row(n).code},querySelector:k=>k==='.x3-icon'?button:
          k.includes('stage-transition')?{textContent:'2→3'}:k.includes('stock')?stock:null}];
      }};
      const rows=[{...publicRow}], trial=[1,2,13].map(row);
      change(rows,trial);
      const encode=x=>Buffer.from(JSON.stringify({model:'X3',version:1,actual_execution_claimed:false,...x}));
      const pack=encode({rows:trial});
      const files={'training.json':pack,'latest.json':encode({rows}),'audit.json':encode({files:{
        'training.json':bad?'wrong':crypto.createHash('sha256').update(pack).digest('hex')}})};
      const window={addEventListener(){}}, events={}, calls=[];
      const fetch=async url=>{
        const f=url.split('?')[0].split('/').at(-1);
        calls.push(url);
        if(f==='training.json' && (stall==='both' || (stall==='raw' && url.includes('raw.githubusercontent'))))
          return new Promise(()=>{});
        return {ok:true,arrayBuffer:async()=>files[f]};
      };
      vm.runInNewContext(payload,{window,document:{createElement:()=>({}),addEventListener(k,fn){events[k]=fn}},
        crypto:crypto.webcrypto,TextDecoder,AbortController,clearTimeout,fetch,setInterval(){},
        setTimeout:(fn,ms,...args)=>setTimeout(fn,ms/50,...args)});
      window.dc20X3(body,d,recorded,day);
      assert.equal(calls.length,3,'cold open starts latest, audit and training together');
      for(let i=0;i<60 && map.get(13).dataset.state==='loading';i++) await new Promise(r=>setTimeout(r,5));
      assert.deepEqual([1,2,13].map(n=>map.get(n).dataset.state),expected);
      if(stall==='both') {
        stall='';
        events.click({target:{closest:q=>q==='#refreshBtn'}});
        for(let i=0;i<60 && map.get(2).dataset.state!=='trial';i++) await new Promise(r=>setTimeout(r,5));
        assert.equal(map.get(2).dataset.state,'trial','manual refresh bypasses failed-batch cache');
      }
    }
    (async()=>{
      await check(['red','trial','trial']);
      await check(['red','trial','trial'],undefined,false,'raw');
      await check(['red','missing','missing'],undefined,false,'both');
      await check(['red','archive','watch'],(_,t)=>{delete t[1].trial_id;t[2].stock=.66;t[2].crossed=false});
      await check(['red','missing','missing'],(_,t)=>{t[1].flag=true;t[2].code='600000.SH'});
      await check(['red','missing','missing'],()=>{},true);
      await check(['red','missing','missing'],(_,t)=>{t[1].link=null;t[2].t='20270105'});
      await check(['clear','trial','trial'],(a,t)=>{a[0].flag=false;a[0].reason='below_threshold';
        t[0].flag=t[0].crossed=false;t[0].link=.2});
      await check(['missing','missing','missing'],a=>a.push(a[0]));
      for(const patch of [{side:'formal'},{seat:2},{code:'000002.SZ'},{stage:3},{flag:1},{recorded:'bad'}])
        await check(['missing','missing','missing'],a=>Object.assign(a[0],patch));
    })().catch(e=>{console.error(e);process.exitCode=1});
    """
    subprocess.run(['node', '-e', fixture], input=js.encode(), check=True, timeout=15)
