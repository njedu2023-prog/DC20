"""Read-only evidence for DC20 risk. No provider calls, ranking or ledger writes."""
import csv
import hashlib
import io
import json
import math
import re
from pathlib import Path

RESEARCH = 'outputs/decision/profit_research'
SUMMARY = 'outputs/decision/candidate_profit_v1/summary.json'
SETTLED = 'SETTLED_1000_LIMIT_HOLD_MINUTE_PROXY'
FEE = .0045
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError,
          OverflowError, csv.Error)


def _check(ok, reason='数据不一致'):
    if not ok:
        raise ValueError(reason)


def _json(path, digest=None):
    raw = path.read_bytes()
    if digest is not None:
        _check(hashlib.sha256(raw).hexdigest() == digest, '文件指纹不符')
    return json.loads(raw)


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def _positive(value):
    n = _number(value)
    return n if n is not None and n > 0 else None


def _fen(price):
    _check(_positive(price) and abs(round(price * 100)/100 - price) < 1e-8, '价格精度待核')
    return round(price * 100)


def _pnl(entry, sale):
    # Same 100-share lots, 100,000 yuan inclusive budget, single half-up fee as budgetTrade.
    buy, sell = _fen(entry), _fen(sale)
    bp = round(FEE * 10000)
    shares = 100000 * 100 * 10000 // (buy * 100 * (10000 + bp)) * 100
    _check(shares > 0, '不足一手')
    costs = (buy * shares * bp + 5000) // 10000
    return ((sell-buy) * shares - costs)/100


class Outcomes:
    """Data as published through asof. D features are isolated from T/exit results."""

    def __init__(self, root: Path, asof: str, calendar: list[str]):
        self.root = Path(root)
        self.asof = asof
        self.calendar = list(calendar)
        self.index = {d:i for i,d in enumerate(self.calendar)}
        self.issues = []
        self.research_sha = None
        self.records, self.formal, self.cache = {}, {}, {}
        _check(self.calendar == sorted(self.index) and asof in self.index
               and all(re.fullmatch(r'\d{8}', d) for d in self.calendar), '开市日历无效')
        try:
            self._load()
        except ERRORS as error:
            self.issues.append('研究数据或对照账本未核验，保留独立行情观察。' + self._reason(error))
        self.codes = {code for _,code in self.records}

    @staticmethod
    def _reason(error):
        # Do not expose local filesystem paths or arbitrary input in published diagnostics.
        return str(error) if type(error) is ValueError else '请检查数据完整性'

    def _load(self):
        base = self.root / RESEARCH
        pointer = _json(base/'latest.json')
        sha = pointer['sha256']
        _check(pointer['schema_version']=='dc20_profit_research_pointer_v1'
               and re.fullmatch('[a-f0-9]{64}',sha) and pointer['path']==f'versions/{sha}.json'
               and pointer['as_of_date']==self.asof, '研究版本或截至日不符')
        doc = _json(base/pointer['path'],sha)
        _check(doc['schema_version']=='dc20_profit_research_v1'
               and doc['as_of_date']==self.asof and doc['model']['round_trip_cost_rate']==FEE,
               '研究数据版本、截至日或费用不符')
        bindings = [b for b in doc['source_bindings'] if b['path']==SUMMARY]
        _check(len(bindings)==1 and bindings[0]['sha256'], '缺少正式统计指纹')
        summary = _json(self.root/SUMMARY,bindings[0]['sha256'])
        _check(summary['as_of_date']==self.asof and summary['round_trip_cost_rate']==FEE
               and summary['model_canonical_sha256']==doc['model']['sha256'], '正式对照版本不符')
        records, formal = {}, {}
        for day in doc['days']:
            d = day['date']
            _check(d in self.index and d <= self.asof and len(day['records'])<=10)
            for r in day['records']:
                key = (d,r['ts_code'])
                _check(key not in records and r['signal_date']==d,'候选重复或信号日错位')
                records[key] = r
        for rank in (1,2):
            for row in summary['groups'][f'candidate_top{rank}']['daily_sequence']:
                key = (row['signal_date'],rank)
                _check(key not in formal,'正式统计名次重复')
                formal[key] = row
        self.records,self.formal = records,formal
        self.research_sha = sha

    def _market(self, date, kind, code):
        """Cache date/code projections. Only legacy entry prices require archived auction receipts."""
        key = (date,kind)
        if key not in self.cache:
            self.cache[key] = {}
            try:
                _check(date in self.index and date<=self.asof)
                folder = self.root/'data/market/raw'/date[:4]/date
                raw = (folder/(kind+'.csv')).read_bytes()
                if kind=='stk_auction':
                    meta = _json(folder/'_sync_meta.json')
                    files = [f for f in meta['files'] if f['name']==kind]
                    _check(meta['trade_date']==date and len(files)==1 and files[0]['success'] is True
                           and files[0]['source_trade_date']==date
                           and files[0]['sha256']==hashlib.sha256(raw).hexdigest(), '历史竞价凭证不符')
                rows = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
                cols = {'daily':('open','close','pre_close'), 'stk_limit':('down_limit',),
                        'stk_auction':('price','vol')}[kind]
                _check(set(cols+('trade_date','ts_code'))<=set(rows.fieldnames or []), '行情缺列')
                values = {}
                for row in rows:
                    ticker = row['ts_code']
                    if self.codes and ticker not in self.codes and ticker!=code:
                        continue
                    _check(row['trade_date']==date and ticker not in values, '行情日期或唯一性待核')
                    values[ticker] = tuple(_positive(row[c]) for c in cols)
                self.cache[key] = values
            except ERRORS as error:
                self.issues.append(f'{date} {kind} 行情未核验。' + self._reason(error))
        return self.cache[key].get(code)

    def _formal(self, record):
        rank, outcome = record['profit_rank'],record['outcome']
        row = self.formal[(record['signal_date'],rank)]
        _check(outcome['basis']=='FORMAL_SELECTED_PROXY' and row['candidate_rank']==rank
               and row['ts_code']==record['ts_code'] and row['exec_date']==record['exec_date']
               and row['exit_date']==record['scheduled_exit_date']
               and row['slot_net_return']==outcome['net_return']
               and all(row[k]==outcome[k] for k in
                       ('status','actual_exit_date','label_available_date','proxy_fill')), '正式成交记录不符')
        return row

    def _research_entry(self, record):
        d, t, code = record['signal_date'],record['exec_date'],record['ts_code']
        outcome, obs = record['outcome'],record['entry_observation']
        binding = outcome['source_binding']
        _check(outcome['basis']=='COUNTERFACTUAL_NATIVE_POLICY'
               and binding['path']==f'{RESEARCH}/labels/{d}/{code}.json'
               and re.fullmatch('[a-f0-9]{64}',binding['sha256'])
               and obs['source_binding']==binding, '研究标签指纹不一致')
        if obs['status']=='CAPTURED':
            v = obs['values']
            _check(v['daily_open_cent_match'] is True and v['entry_price_source']=='TUSHARE_STK_AUCTION')
            return _positive(v['entry_price'])
        _check(obs['status']=='NOT_CAPTURED_IN_EXISTING_LABEL')
        legacy = self._market(t,'stk_auction',code)
        _check(legacy and legacy[0] and legacy[1], '缺历史竞价证据')
        return legacy[0]

    def _resolve(self, result, record):
        o = record['outcome']
        d,t,u,code = (record[k] for k in ('signal_date','exec_date','scheduled_exit_date','ts_code'))
        status,rank = o['status'],record['profit_rank']
        if status=='MISSING_COUNTERFACTUAL_LABEL':
            result['status'] = '缺标签'
            return
        if status=='PENDING_T':
            result['status'] = '等待 T 日核验'
            return
        if status.startswith('PENDING_') and o['proxy_fill'] is None:
            result['status'] = '等待成交核验'
            return
        _check(isinstance(rank,int) and 1<=rank<=10 and record['profit_eligible'] is True)
        formal = self._formal(record) if rank<=2 else None
        if status.startswith('PENDING_'):
            _check(o['proxy_fill']==1 and o['net_return'] is None)
            result.update(fill=True,status='已模拟买入 · 等待退出核验')
            return
        known = o['label_available_date']
        _check(known in self.index and t<=known<=self.asof,'标签尚未成熟')
        if status.startswith('NO_FILL_'):
            _check(o['proxy_fill']==0 and o['net_return'] in (None,0))
            reason = {'NO_FILL_CAPACITY':'竞价容量不足',
                      'NO_FILL_OPENING_LIMIT_UP_UNCONFIRMED':'涨停成交未确认',
                      'NO_FILL_SUSPENDED':'停牌'}.get(status,'模拟规则')
            result.update(fill=False,status='未买入 · '+reason)
            return
        exit_date,net = o['actual_exit_date'],_number(o['net_return'])
        _check(status==SETTLED and o['proxy_fill']==1 and net is not None
               and exit_date in self.index and u<=exit_date<=known,'退出记录待核验')
        entry = _positive(formal['entry_price']) if formal else self._research_entry(record)
        _check(entry and entry==result['t_open'] and result['t_close'],'买入价与 T 日开盘不符')
        previous = result['t_close']
        for date in self.calendar[self.index[t]+1:self.index[exit_date]+1]:
            quote = self._market(date,'daily',code)
            _check(quote and quote[2] and previous,'持有期行情缺失')
            if _fen(quote[2]) != _fen(previous):
                result.update(fill=True,exit=exit_date,status='已成交 · 价格衔接待核')
                return
            previous = quote[1]
        raw = entry*(1+net+FEE)
        sale = _positive(formal['exit_price']) if formal else round(raw,2)
        _check(sale and abs(sale-raw)<=1e-7,'模拟退出价与扣费收益不符')
        if formal:
            stamp = formal['actual_exit_time']
            iso = f'{exit_date[:4]}-{exit_date[4:6]}-{exit_date[6:]}'
            _check(re.fullmatch(iso+r'T\d\d:\d\d:\d\d(?:\.\d+)?\+08:00',stamp)
                   and '09:30:00'<=stamp[11:19]<='15:00:00','模拟退出时点待核')
        result.update(fill=True,status='已模拟退出',exit=exit_date,net=net,known=known,
                      after=sale/result['t_close']-1,pnl=_pnl(entry,sale))

    def get(self, d, t, u, code):
        r = dict.fromkeys(('ret10','vol20','oc','change','net','after','pnl','exit','fill',
                           't_open','t_close','t_preclose','t_down_limit'))
        r['status'] = '缺标签'
        try:
            _check(d in self.index and d<=self.asof and
                   self.calendar[self.index[d]+1:self.index[d]+3]==[t,u], 'D、T、T+1 日期不符')
            record = self.records.get((d,code))
            if record:
                _check(record['exec_date']==t and record['scheduled_exit_date']==u,'研究记录交易日不符')
                features = record.get('features') or {}
                r.update(ret10=_number(features.get('ret_10d')),vol20=_number(features.get('volatility_20d')))
            if t>self.asof:
                r['status'] = '等待 T 日'
                return r
            quote = self._market(t,'daily',code)
            limit = self._market(t,'stk_limit',code)
            if quote:
                op,close,pre = quote
                r.update(t_open=op,t_close=close,t_preclose=pre,
                         oc=close/op-1 if close and op else None,
                         change=close/pre-1 if pre and close else None,
                         t_down_limit=limit[0] if limit else None)
            if record:
                self._resolve(r,record)
        except ERRORS as error:
            r['status'] = '数据待核验'
            self.issues.append(f'{d} {code} ' + self._reason(error))
        return r
