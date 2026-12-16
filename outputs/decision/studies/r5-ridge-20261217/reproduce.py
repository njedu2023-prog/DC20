"""DC20 盈利席位与猎锋防守 R5 核心版。Python 3.9+，仅依赖标准库。
与 evidence.csv、manifest.json、comparison.csv 放在同一目录。运行 python3 reproduce.py 对账。
如需重建 CSV，运行 python3 reproduce.py --csv > rebuilt.csv 。不访问网络或交易系统。
"""
import csv
import hashlib
import io
import json
from pathlib import Path
import statistics as st
import sys

ROOT = Path(__file__).resolve().parent
SEATS = tuple(range(1, 11))
LIMITS = (5, 1, 2, 3, 4)
NAMES = {5: '全买', **{n: '前%d档' % n for n in range(1, 5)}}
GROUPS = ('低风险', '一般风险', '较高风险', '高风险', '极高风险')


def load():
    data = (ROOT / 'evidence.csv').read_bytes()
    ref = json.loads((ROOT / 'manifest.json').read_bytes())
    if hashlib.sha256(data).hexdigest() != ref['evidence_sha256']:
        raise ValueError('逐笔数据校验失败')
    rows = list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'))))
    for row in rows:
        for key in ('rank', 'grade', 'net_fen', 'prior_net_fen'):
            row[key] = int(row[key]) if row[key] else None
        row['net_return'] = float(row['net_return']) if row['net_return'] else None
    if len(rows) != 471 or len({(r['d'], r['rank']) for r in rows}) != len(rows):
        raise ValueError('原席位缺失或重复')
    return rows


def groups(rows):
    early, late, bridge = [], [], []
    for r in rows:
        if r['d'] >= '20261102':
            late.append(r)
        elif r['known'] and r['known'] <= '20261030' and r['exit'] and r['exit'] <= '20261030' and r['net_fen'] is not None:
            early.append(r)
        elif r['net_fen'] is not None:
            bridge.append(r)
    return early, late, bridge


def evaluate(rows, rule, prior=False, exact=False):
    chosen = [r for r in rows if r['rank'] in rule and
              (r['grade'] == rule[r['rank']] if exact else r['grade'] <= rule[r['rank']])]
    amounts = [r['prior_net_fen' if prior else 'net_fen'] for r in chosen]
    amounts = [f for f in amounts if f is not None]
    ret = [r['net_return'] for r in chosen if r['net_return'] is not None]
    wins = sum(v > 0 for v in ret)
    return dict(n=len(chosen), closed=len(ret), wins=wins, paid=len(amounts),
                money=sum(amounts)/100 if amounts else None,
                win=wins/len(ret) if ret else None, mean=st.mean(ret) if ret else None,
                median=st.median(ret) if ret else None, worst=min(ret, default=None),
                best=max(ret, default=None))


def uniform(n, k):
    return dict.fromkeys(SEATS[:n], k)


def best(rows, i, key='money', allow_empty=False):
    # 平手时保留全部并列结果。分段回放固定先选全买，再按从严到宽的顺序选择。
    values = {k: evaluate(rows, {i: k})[key] for k in LIMITS}
    valid = {k: (0 if v is None else v) for k, v in values.items() if v is not None or allow_empty}
    return [k for k, v in valid.items() if v == max(valid.values())]


def mixed(rows, n=10, allow_empty=False):
    return {i: best(rows, i, allow_empty=allow_empty)[0] for i in SEATS[:n]}


def generate(rows):
    early, late, bridge = groups(rows)
    output = io.StringIO(newline='')
    writer = csv.writer(output, lineterminator='\n')
    writer.writerow(['版本', '样本', '席位', '条件', '风险上限或单档', '入组记录', '结算', '盈利', '计金额', '累计盈亏元',
                     '胜率%', '平均扣费%', '中位%', '最差%', '最强%'])
    for name, prior in [('核验版', False), ('讨论版', True)]:
        for part, sample in [('全段', rows), ('截至10月30日已知金额', early), ('11月2日起信号', late), ('跨期已核金额', bridge)]:
            def add(label, tag, rule, exact=False):
                s = evaluate(sample, rule, prior, exact)
                writer.writerow([name, part, label, tag, '/'.join(map(str, rule.values())),
                                 s['n'], s['closed'], s['wins'], s['paid'],
                                 '' if not s['paid'] else format(s['money'], '.2f'),
                                 *['' if s[k] is None else format(100*s[k], '.6f') for k in ('win','mean','median','worst','best')]])
            for k in LIMITS:
                for i in SEATS:
                    add(f'盈{i}', NAMES[k], {i:k})
                    if part == '全段':
                        add(f'盈{i}', '单档·'+GROUPS[k-1], {i:k}, True)
                for n in (2, 3, 10):
                    add(f'前{n}席', NAMES[k], uniform(n, k))
                if part == '全段':
                    add('前10席', '单档·'+GROUPS[k-1], uniform(10, k), True)
            for n in (2, 3, 10):
                for tag, rule in [('事后按全段选档', mixed(rows,n)), ('前段有金额才参选', mixed(early,n)),
                                  ('前段空组按零参选',mixed(early,n,True))]:
                    add(f'前{n}席', tag, rule)
    return output.getvalue()


if __name__ == '__main__':
    source = load()
    report = generate(source)
    if sys.argv[1:] == ['--csv']:
        sys.stdout.buffer.write(report.encode('utf-8-sig'))
    elif (ROOT/'comparison.csv').read_bytes() != report.encode('utf-8-sig'):
        raise SystemExit('复算结果有差异')
    else:
        print('复算一致。471 条记录，两个版本，十个席位，五种累计筛选，含单档拆解与时间分段。')
