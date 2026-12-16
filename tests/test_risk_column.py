"""R5 grades are tied to the original D board and frozen before the T auction."""
from copy import deepcopy
import json
import math
from pathlib import Path
import re
import subprocess
from unittest.mock import Mock

import pytest

from risk import levels
from risk.archive import date_at
from risk.build import RATE_BASE_SHA, checked
from risk.r5core import predict
from scripts.rc25.pages import panel, render
from scripts.rc25.risk_column import HEADER, SCRIPT, UNKNOWN, add_risk_column
from scripts.rc25.risk_detail import add_detail_risk


ROOT = Path(__file__).resolve().parents[1]
BASE = checked(ROOT / 'risk/rate_base.json', RATE_BASE_SHA)


def test_r5_frozen_engine_and_cut_boundaries():
    meta, _ = predict.model()  # verifies each part and the assembled numerical model
    assert levels.VARIANT == BASE['variant'] == 'roll_core'
    assert levels.MODEL == BASE['model']
    assert levels.ENGINE == BASE['engine'] == predict.MODEL_SHA
    assert levels.CUTS == predict.CUTS == tuple(meta['cuts'])
    assert len(set(levels.CUTS)) == 4
    for n, cut in enumerate(levels.CUTS, 1):
        assert levels.grade(math.nextafter(cut, -math.inf)) == n
        assert levels.grade(cut) == levels.grade(math.nextafter(cut, math.inf)) == n + 1
    for value in (None, True, '0.2', math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError, match='invalid R5 score'):
            levels.grade(value)


def test_r5_verified_replay_all_boards():
    assert min(BASE['days']) == levels.FIRST == '20260914'
    assert max(BASE['days']) == BASE['through'] == '20261216'
    assert len(BASE['days']) == 62
    forecast = Mock(side_effect=AssertionError('replay cannot call live inference'))
    total = 0
    for d, snap in sorted(BASE['days'].items()):
        doc = dict(signal_date=d, bundle_sha256=snap['bundle'], rows=[
            dict(ts_code=c, promotion_rank=s[0]) for c, s in snap['scores'].items()])
        rows = [dict(code=r['ts_code'], prom=r['promotion_rank'], r1=False, r2=True, ridge=None)
                for r in reversed(doc['rows'])]
        day = dict(d=d, kind='forward' if d == '20261216' else 'replay', rows=rows)
        entry = levels.daily_levels(day, doc, snap['board_sha'], BASE, {}, None, forecast)
        assert entry['kind'] == day['r5_kind'] == 'replay' and day['r5_stamp'] is None
        assert len(entry['rows']) == len(rows) <= 10
        for row in rows:
            c = row['code']
            rank, level, score = snap['scores'][c]
            assert entry['rows'][c] == [level, rank, False, True, None]
            assert (row['r5_level'], row['r5_score']) == (level, score)
        total += len(rows)
    assert total == 519
    assert entry['rows']['003021.SZ'][:2] == [1, 5]
    with pytest.raises(ValueError, match='fingerprint mismatch'):
        levels.daily_levels(day, doc, '0'*64, BASE, {}, None)
    with pytest.raises(ValueError, match='membership changed'):
        levels.daily_levels(day, dict(doc, rows=doc['rows'][:-1]), snap['board_sha'], BASE, {}, None)


def test_r5_first_forward_frozen_once_and_revalidated():
    d, t, code, board = '20261217', '20261218', '003021.SZ', 'b'*64
    assert levels.START == d
    doc = dict(signal_date=d, bundle_sha256='a'*64, rows=[dict(ts_code=code, promotion_rank=1)])
    day = dict(d=d, t=t, kind='forward', rows=[dict(code=code, prom=1, r1=False, r2=True, ridge=1)])
    record = dict(t=t, list=board, stamp=date_at(d, '1910').isoformat(), scores={code:[False, True]})
    book = {d:record}
    forecast = Mock(return_value={code:(4, levels.CUTS[2])})
    now, late = date_at(d, '1920'), date_at(t, '0910')

    def project(clock, archive):
        return levels.daily_levels(day, doc, board, BASE, archive, clock, forecast)

    assert project(now, {}) is None and project(late, book) is None
    assert 'r5' not in record
    forecast.assert_not_called()
    frozen = project(now, book)
    assert frozen['kind'] == day['r5_kind'] == 'forward'
    assert frozen['rows'] == {code:[4, 1, False, True, 1]}
    assert record['r5']['stamp'] == day['r5_stamp'] == now.isoformat()
    saved = deepcopy(book)
    day['rows'][0].update(pnl_fen=-900000, r4=True)
    assert project(late, book) == frozen and book == saved
    forecast.assert_called_once_with()
    for change in (dict(model='0'*64), dict(engine='1'*64), dict(variant='fit_wide'),
                   dict(stamp=late.isoformat()), dict(bundle='2'*64), dict(board_sha='3'*64),
                   dict(scores={code:[1, 3, levels.CUTS[2]]}), dict(scores={code:[2, 4, levels.CUTS[2]]})):
        tampered = deepcopy(saved)
        tampered[d]['r5'].update(change)
        with pytest.raises(ValueError, match='R5'):
            project(late, tampered)


def test_stock_then_grade_then_industry_and_template_drift():
    original = (ROOT / 'decision.html').read_text(encoding='utf-8')
    html = add_detail_risk(add_risk_column(original))
    assert html.count(HEADER) == html.count(UNKNOWN) == 1
    assert html.count('<td class="risk-cell" data-field="risk-level">') == 3
    assert '股票</th>' + HEADER + '<th scope="col" class="left">行业' in html
    assert 'dc20-risk-detail' not in html.split('function renderThreeRankWatchlist')[1].split(
        'function renderD23SupplementTable')[0]
    assert html.index('data-field="stock"', html.index('function renderThreeRankWatchlist')) < html.index(
        UNKNOWN + '<td class="left" data-field="industry">')
    assert add_risk_column('<table></table>') == '<table></table>'


def test_sort_switch_and_missing_evidence():
    checks = r"""
    const assert = require('node:assert/strict');
    const data = JSON.parse(process.argv[1]);
    const contract = {signal_date:'20261216', bundle_sha256:'a'.repeat(64)};
    const day = data.days[contract.signal_date] = {kind:'replay', board_sha:'b'.repeat(64), bundle:contract.bundle_sha256, rows:{}};
    const document = {createElement:()=>({dataset:{},setAttribute(){}})};
    const caption = {};
    const body = {querySelectorAll:()=>rows,closest:()=>({querySelector:()=>caption})};
    const rows = [1,2,3,4,5].map(n=>{
      const code = '00000'+n+'.SZ';
      day.rows[code]=[n,n,n===2,n===3,n===5?null:5-n];
      const row = {dataset:{code,promotionRank:String(n)},isConnected:true,
                   querySelector:()=>({replaceChildren(a){row.label=a;}})};
      return row;
    });
    const sha256Hex = bytes=>require('node:crypto').createHash('sha256').update(bytes).digest('hex');
    let corrupt=false;
    const fetchPagesOnlyPath = async (path,kind)=>{
      assert.equal(kind,'bytes');
      const raw=Buffer.from(JSON.stringify(data));
      return path==='risk/levels.json'?raw:Buffer.from((corrupt?'0'.repeat(64):sha256Hex(raw))+'\n');
    };
    (async()=>{
      await displayRiskBands(body,contract);
      assert.equal(caption.textContent,'R5 回看');
      assert.deepEqual(rows.map(r=>r.label.textContent),['低风险','一般风险','较高风险','高风险','极高风险']);
      assert.ok(rows[1].label.title.includes('R1') && rows[2].label.title.includes('R2'));
      assert.ok(rows[0].label.title.includes('猎锋防守 R5（核心版）') && rows[0].label.title.includes('历史复算'));
      assert.equal(rows[0].label.href,'risk/?d=20261216');
      rows.reverse().forEach(r=>delete r.label);
      rows[1].dataset.promotionRank='1';
      rows[2].isConnected=false;
      delete day.rows[rows[3].dataset.code];
      await displayRiskBands(body,contract);
      assert.deepEqual(rows.map(r=>r.label?.dataset.level),['5',undefined,undefined,undefined,'1']);
      const ok={...data};
      for(const change of [()=>day.bundle='x',()=>day.kind='forward',()=>data.model='x',()=>data.variant='fit_wide',
                           ()=>data.engine='x',()=>corrupt=true,()=>data.schema='unknown',()=>data.asof='20261215']){
        Object.assign(data,ok);day.bundle=contract.bundle_sha256;day.kind='replay';corrupt=false;
        change(); rows.forEach(r=>delete r.label);
        await displayRiskBands(body,contract);
        assert.ok(rows.every(r=>!r.label));
      }
      Object.assign(data,ok);data.asof=contract.signal_date='20261217';
      data.days[contract.signal_date]={...day,kind:'forward'};
      await displayRiskBands(body,contract);
      assert.equal(caption.textContent,'R5 观察');
      assert.ok(rows[0].label.title.includes('D 日冻结'));
      assert.equal(rows[0].label.href,'risk/?d=20261217');
    })().catch(e=>{console.error(e);process.exitCode=1});
    """
    data = dict(schema='dc20_r5_levels_v1',variant='roll_core',asof='20261216',
                model=levels.MODEL, engine=levels.ENGINE, days={})
    subprocess.run(['node', '-e', SCRIPT + checks, json.dumps(data)], check=True, timeout=15)


def test_rc25_each_seat_uses_own_code_and_signal_date():
    first = dict(name='盈一', ts_code='000001.SZ', status='PENDING')
    second = dict(name='原二', ts_code='600001.SH', status='NO_FILL_CAPACITY')
    third = dict(name='换入', ts_code='600002.SH', status='PENDING')
    missing = dict(name=None, ts_code=None, status='MISSING')
    rows = [dict(signal_date=d, decision=choice, slots=[first, selected], ridge_second=original,
                 paired_delta_cny=None)
            for d, choice, selected, original in (
                ('20261214', 'KEEP_SECOND', second, second),
                ('20261215', 'CONFIRMED_THIRD', third, second),
                ('20261216', 'INSUFFICIENT_POOL', missing, missing))]
    group = dict(settled=0, no_fill=0, pending=3, missing=0, win_rate=None, mean_net_return=None,
                 net_pnl_cny=None)
    ledger = dict(as_of_date='20261216', signal_days=3, complete_days=0, switch_days=1, fallback_days=0,
                  invalid_labels=0, paired_days=0, paired_delta_cny=None, rows=rows,
                  groups=dict(candidate_top1=group, candidate_top2=group))
    html = panel(dict(enabled=True, monitor=ledger))
    matched = re.findall(r'<td>([^<]+)<span class="dc20-risk-detail" data-d="(\d{8})" '
                         r'data-code="([^"]+)">证据不足</span>', html)
    assert matched == [(s['name'], r['signal_date'], s['ts_code']) for r in reversed(rows)
                       for s in [*r['slots'], r['ridge_second']] if s['ts_code']]
    assert html.count('dc20-risk-detail') == 7
    assert html.count('　缺席') == 2


def test_supplement_grade_position_and_original_board_after_sort():
    source = render((ROOT / 'decision.html').read_text(encoding='utf-8'),
                    dict(enabled=True, monitor=None, lock_sha256='c'*64))
    html = add_detail_risk(add_risk_column(source))
    js = r"""
    const assert = require('node:assert/strict');
    const fs = require('node:fs');
    const html = fs.readFileSync(0,'utf8');
    const {extractFunction} = require('./scripts/build_profit_paper_account.cjs');
    const archive = JSON.parse(fs.readFileSync('risk/rate_base.json')).days;
    const state = {lateResearch:JSON.parse(fs.readFileSync('outputs/decision/late_candidate_research/day_20261119.json'))};
    const raw = html.split('<section id="d23IndependentSupplement"')[1].split('</section>')[0];
    const document = {querySelectorAll:()=>[...raw.matchAll(/<tr><td>(.*?)<\/td><\/tr>/g)].map(m=>({
      cells:m[1].split('</td><td>').map(textContent=>({textContent}))
    }))};
    const body = {};
    const els = {stagePanel:{},stageSignalDate:{},stageGeneratedTime:{},stageCount:{},
      stageContent:{querySelector:()=>body,querySelectorAll:()=>[]}};
    const code = ['escapeHtml','renderLateResearchTable','renderD23SupplementTable']
      .map(name=>extractFunction(html,name)).join('\n');
    const renderers = new Function('state','document','els','dateText','beijingDateTimeText','LATE_RESEARCH_ROOT',
      code+'\nreturn {20260923:renderD23SupplementTable,20261119:renderLateResearchTable};')(
        state,document,els,String,String,'study');
    for(const [d,paint] of Object.entries(renderers)) {
      const {bundle,scores}=archive[d];
      for (const sort of ['promotion','profit']) {
        state.supplementSort=state.lateResearchSort=sort;
        paint();
        const rows = [...body.innerHTML.matchAll(/<tr>([\s\S]*?)<\/tr>/g)];
        assert.equal(rows.length,Object.keys(scores).length);
        for(const [,tr] of rows) {
          const cells = tr.split('</td>');
          const code = cells[0].split('>').at(-1);
          assert.match(cells[1],/company-line/);
          assert.equal((tr.match(/dc20-risk-detail/g)||[]).length,1);
          assert.ok(cells[2].includes('data-d="'+d+'" data-code="'+code+'" data-prom="'+scores[code][0]+
            '" data-bundle="'+bundle+'">证据不足</span>'));
        }
      }
    }
    """
    subprocess.run(['node', '-e', js], cwd=ROOT, input=html, text=True, check=True, timeout=15)


def test_observer_badge_follows_name_in_board_and_expansion():
    html = (ROOT / 'risk/dashboard.html').read_text(encoding='utf-8')
    js = html[html.index('  const esc = value'):html.index('  function ratio(')]
    setup = """
    const assert = require('node:assert/strict');
    const location = {href:'https://example.test/'};
    const data = JSON.parse(process.argv[1]);
    """
    checks = r"""
    const day={d:'20261216',r5_kind:'replay',rows:[{name:'A&B',code:'000001.SZ',r5_level:1}]};
    for(const review of [true,false]) {
      for(const [kind,expected] of [['replay','低风险'],['partial','证据不足']]) {
        day.r5_kind=kind;
        const rendered=board(day,review);
        const labels=[...rendered.matchAll(/<b>A&amp;B<\/b><span class="pill level [^"]+"[^>]*>([^<]+)<\/span>/g)];
        assert.deepEqual(labels.map(m=>m[1]),[expected,expected]);
      }
    }
    """
    data = dict(asof='20261216', r5Variant=levels.VARIANT, r5Model=levels.MODEL)
    subprocess.run(['node', '-e', setup + js + checks, json.dumps(data)], check=True, timeout=15)
