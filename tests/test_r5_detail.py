"""Every stock-bearing detail view binds the risk label to its own signal row."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from scripts.rc25.risk_detail import add_detail_risk, annotate_supplements
from scripts.rc25.risk_column import add_risk_column
from risk.levels import MODEL, VARIANT, ENGINE, SCHEMA
from risk.build import HERE, RATE_BASE_SHA, checked

ROOT = HERE.parent


def test_stock_name_detail_templates_compile():
    html = add_detail_risk(add_risk_column((ROOT/'decision.html').read_text()))
    assert html.count('class="dc20-risk-detail"') == 9
    assert html.count('id="dc20-detail-risk"') == 1
    for key in ['t.signal_date', 'r.signal_date', 'entry.signal_date', 'shadow.signal_date',
                'projection.signal_date', 'plan?.signal_date','data.signal_date',"'20260923'"]:
        assert 'data-d="${escapeHtml(String('+key+' ?? ""))}"' in html
    for source in re.findall(r'<script[^>]*>(.*?)</script>',html,re.S):
        subprocess.run(['node','--check','-'], input=source, text=True, check=True)


def test_research_reports_keep_source_identity(tmp_path):
    folder = Path('outputs/decision/late_candidate_research')
    (tmp_path/folder).mkdir(parents=True)
    days = {}
    base = checked(HERE/'rate_base.json', RATE_BASE_SHA)
    counts = {'20261022':8,'20261102':9,'20261119':7}
    for d in counts:
        p = folder/f'day_{d}.html'
        shutil.copyfile(ROOT/p,tmp_path/p)
        raw = Path(f'outputs/decision/three_rank_top10_{d}.json')
        shutil.copyfile(ROOT/raw,tmp_path/raw)
        day = base['days'][d]
        days[d] = dict(board_sha=day['board_sha'],bundle=day['bundle'],kind='replay',
                       rows={c:[g,r,None,None,None] for c,(r,g,_) in day['scores'].items()})
    packet = json.dumps(dict(schema=SCHEMA,model=MODEL,engine=ENGINE,variant=VARIANT,days=days)).encode()
    (tmp_path/'risk').mkdir()
    (tmp_path/'risk/levels.json').write_bytes(packet)
    (tmp_path/'risk/levels.sha256').write_text(hashlib.sha256(packet).hexdigest())
    def display():
        annotate_supplements(tmp_path,lambda s,p:(s/p).read_bytes(),lambda s,p,b:(s/p).write_bytes(b))
    display()
    for d,n in counts.items():
        p = folder/f'day_{d}.html'
        html = (tmp_path/p).read_text()
        assert html.count('risk/?d='+d+'"') == n and '证据不足' not in html
        assert html.count('<tr>') == (ROOT/p).read_text().count('<tr>')
        shutil.copyfile(ROOT/p,tmp_path/p)
    (tmp_path/'risk/levels.sha256').write_text('0'*64)
    display()
    for d,n in counts.items():
        assert (tmp_path/folder/f'day_{d}.html').read_text().count('证据不足') == n

