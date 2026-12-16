"""Daily risk labels must follow the stock, not its row position or future outcome."""
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from risk import levels
from risk.build import MODEL_SHA
from scripts.rc25.risk_column import HEADER, SCRIPT, UNKNOWN, add_risk_column


ROOT = Path(__file__).resolve().parents[1]
MODEL = json.loads((ROOT / 'risk/model.json').read_bytes())
ROW = dict(code='003021.SZ', stage=2, prom=5, r1=False, r2=False, r3=False)
FEATURES = dict(amount=2012110512., first_time=93139, last_time=111609,
                open_times=1, seal=.09903592164126619, turnover_ratio=8.97)


def test_fixed_thresholds_and_unavailable_grade():
    assert levels.MODEL == MODEL_SHA and levels.CUTS[2] == MODEL['models']['R3']['threshold']
    for n, value in enumerate((0., *levels.CUTS), 1):
        result = dict(status='ok', threshold=levels.CUTS[2], alert=n >= 4, score=value)
        with patch.object(levels, 'score', return_value=result):
            assert levels.grade(MODEL, FEATURES, dict(ROW, r3=n >= 4), 5) == n
            assert levels.grade(MODEL, FEATURES, dict(ROW, r3=n < 4), 5) is None
    assert levels.grade(MODEL, {}, ROW, 5) is None


def test_only_verified_freeze_or_matching_replay():
    d = '20261216'
    doc = dict(signal_date=d, bundle_sha256='a'*64)
    day = dict(d=d, kind='forward', pool=5, rows=[dict(ROW, pnl_fen=-900000, r4=True)])
    history = {d: dict(sha='b', rows={ROW['code']:FEATURES})}
    book = {d: dict(list='b', evidence={ROW['code']:FEATURES})}

    def project(archive, board='b', digest=MODEL_SHA):
        return levels.daily_levels(MODEL, digest, day, doc, board, history, archive)

    assert project({}) is None
    assert project(book, 'c') is None
    assert project(book, digest='0'*64) is None
    assert project(book)['rows'] == {'003021.SZ':[1, 5, False, False]}
    day['rows'] = [ROW]
    assert project(book)['rows']['003021.SZ'][0] == 1
    day['kind'] = 'replay'
    assert project(book) is None
    day['d'] = '20261215'
    history['20261215'] = history[d]
    assert project({}) is None  # wrong contract date
    doc['signal_date'] = day['d']
    assert project({})['kind'] == 'replay'
    assert project({}, 'c') is None


def test_stock_then_grade_then_industry_and_template_drift():
    original = (ROOT / 'decision.html').read_text(encoding='utf-8')
    html = add_risk_column(original)
    assert html.count(HEADER) == html.count(UNKNOWN) == 3
    assert '股票</th>' + HEADER + '<th scope="col" class="left">行业' in html
    assert html.index('data-field="stock"', html.index('function renderThreeRankWatchlist')) < html.index(
        UNKNOWN + '<td class="left" data-field="industry">')
    assert add_risk_column('<table></table>') == '<table></table>'


def test_sort_switch_and_missing_evidence():
    checks = r"""
    const assert = require('node:assert/strict');
    const data = JSON.parse(process.argv[1]);
    const contract = {signal_date:'20261216', bundle_sha256:'a'.repeat(64)};
    const day = data.days[contract.signal_date] = {kind:'forward', bundle:contract.bundle_sha256, rows:{}};
    const document = {createElement:()=>({dataset:{},setAttribute(){}})};
    const caption = {};
    const body = {querySelectorAll:()=>rows,closest:()=>({querySelector:()=>caption})};
    const rows = [1,2,3,4,5].map(n=>{
      const code = '00000'+n+'.SZ';
      day.rows[code]=[n,n,n===2,n===3];
      const row = {dataset:{code,promotionRank:String(n)},isConnected:true,
                   querySelector:()=>({replaceChildren(a){row.label=a;}})};
      return row;
    });
    const fetchPagesOnlyPath = async path=>data;
    (async()=>{
      await displayRiskBands(body,contract);
      assert.deepEqual(rows.map(r=>r.label.textContent),['低风险','一般风险','较高风险','高风险','极高风险']);
      assert.ok(rows[1].label.title.includes('R1') && rows[2].label.title.includes('R2'));
      assert.equal(rows[0].label.href,'risk/?d=20261216');
      rows.reverse().forEach(r=>delete r.label);
      rows[1].dataset.promotionRank='1';
      rows[2].isConnected=false;
      delete day.rows[rows[3].dataset.code];
      await displayRiskBands(body,contract);
      assert.deepEqual(rows.map(r=>r.label?.dataset.level),['5',undefined,undefined,undefined,'1']);
      for(const change of [()=>day.bundle='x',()=>day.kind='replay',()=>data.model='x']){
        day.bundle=contract.bundle_sha256;day.kind='forward';
        change(); rows.forEach(r=>delete r.label);
        await displayRiskBands(body,contract);
        assert.ok(rows.every(r=>!r.label));
      }
    })().catch(e=>{console.error(e);process.exitCode=1});
    """
    data = dict(schema=levels.SCHEMA, model=MODEL_SHA, days={})
    subprocess.run(['node', '-e', SCRIPT + checks, json.dumps(data)], check=True, timeout=15)
