"""No external data or writes to the original DC20 checkout."""
import csv
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from risk.outcomes import Outcomes, RESEARCH, SETTLED, SUMMARY, _pnl

D, T, U, V = CAL = ['20261214','20261215','20261216','20261217']
CODE = '600000.SH'


def write(root, name, data):
    raw = (data if isinstance(data,str) else json.dumps(data)).encode()
    path = root / name
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def fake(root, *, asof=U, status=SETTLED, fill=1, held=False, legacy=False,
         discontinuity=False, rank=1):
    for date in CAL[1:]:
        pre = 8 if discontinuity and date==U else 10
        write(root,f'data/market/raw/2026/{date}/daily.csv',
              'trade_date,ts_code,open,close,pre_close\n'+f'{date},{CODE},11,10,{pre}\n')
        write(root,f'data/market/raw/2026/{date}/stk_limit.csv',
              'trade_date,ts_code,down_limit\n'+f'{date},{CODE},9\n')
    exit_date = (V if held else U) if status==SETTLED else None
    known = exit_date if fill!=0 else T
    net = 9/11-1-.0045 if status==SETTLED else (0 if fill==0 else None)
    o = dict(status=status,proxy_fill=fill,label_available_date=known,
             actual_exit_date=exit_date,net_return=net,basis='FORMAL_SELECTED_PROXY')
    row = dict(signal_date=D,exec_date=T,scheduled_exit_date=U,ts_code=CODE,profit_rank=rank,
               profit_eligible=True,outcome=o,features={'ret_10d':.17,'volatility_20d':.05})
    groups = {'candidate_top1':{'daily_sequence':[]},'candidate_top2':{'daily_sequence':[]}}
    if rank<=2:
        seq = dict(o,signal_date=D,exec_date=T,exit_date=U,ts_code=CODE,
                   candidate_rank=rank,slot_net_return=net,entry_price=11,exit_price=9,
                   actual_exit_time='2026-12-'+str(exit_date)[-2:]+'T10:00:00+08:00')
        groups[f'candidate_top{rank}']['daily_sequence'].append(seq)
    else:
        b = {'path':f'{RESEARCH}/labels/{D}/{CODE}.json','sha256':'c'*64}
        o.update(basis='COUNTERFACTUAL_NATIVE_POLICY',source_binding=b)
        row['entry_observation'] = dict(source_binding=b,status='CAPTURED',
             values=dict(entry_price=11,daily_open_cent_match=True,entry_price_source='TUSHARE_STK_AUCTION'))
        if legacy:
            row['entry_observation'].update(status='NOT_CAPTURED_IN_EXISTING_LABEL',values={})
            base = f'data/market/raw/2026/{T}/'
            sha = write(root,base+'stk_auction.csv',
                        'trade_date,ts_code,price,vol\n'+f'{T},{CODE},11,1200\n')
            write(root,base+'_sync_meta.json',dict(trade_date=T,files=[
                dict(name='stk_auction',source_trade_date=T,success=True,sha256=sha)]))
    summary = dict(groups=groups,as_of_date=asof,model_canonical_sha256='a'*64,round_trip_cost_rate=.0045)
    bound = write(root,SUMMARY,summary)
    doc = dict(as_of_date=asof,schema_version='dc20_profit_research_v1',
               source_bindings=[dict(path=SUMMARY,sha256=bound)],
               model=dict(sha256='a'*64,round_trip_cost_rate=.0045),
               days=[dict(date=D,records=[row])])
    content = json.dumps(doc)
    digest = hashlib.sha256(content.encode()).hexdigest()
    path = 'versions/'+digest+'.json'
    write(root,RESEARCH+'/'+path,content)
    write(root,RESEARCH+'/latest.json',dict(as_of_date=asof,path=path,sha256=digest,
                                           schema_version='dc20_profit_research_pointer_v1'))


class TestOutcomes(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_official_and_research_from_same_budget(self):
        self.assertEqual(_pnl(29.70,29.70),-441.05)  # 98,010 * 45bp = 441.045
        for rank,legacy in ((1,False),(2,False),(3,False),(10,True)):
            with self.subTest(rank=rank):
                fake(self.root,rank=rank,legacy=legacy)
                obs = Outcomes(self.root,U,CAL)
                result = obs.get(D,T,U,CODE)
                self.assertFalse(obs.issues)
                self.assertEqual(result['pnl'],-18445.5)
                self.assertAlmostEqual(result['net'],9/11-1-.0045)
                self.assertAlmostEqual(result['after'],-.1)
                self.assertAlmostEqual(result['oc'],10/11-1)
                self.assertEqual(result['exit'],U)
                self.assertEqual(result['ret10'],.17)

    def test_holding_and_price_continuity(self):
        fake(self.root,asof=V,held=True)
        self.assertEqual(Outcomes(self.root,V,CAL).get(D,T,U,CODE)['exit'],V)
        fake(self.root,asof=V,held=True,discontinuity=True)
        r = Outcomes(self.root,V,CAL).get(D,T,U,CODE)
        self.assertTrue(r['fill'])
        self.assertIn('价格衔接待核',r['status'])
        for k in ('net','after','pnl'):
            self.assertIsNone(r[k])

    def test_pending_not_observed_no_fill_and_wrong_calendar(self):
        for fill in (1,None,0):
            fake(self.root,status='PENDING_T1' if fill!=0 else 'NO_FILL_CAPACITY',asof=T,fill=fill)
            obs = Outcomes(self.root,T,CAL)
            r = obs.get(D,T,U,CODE)
            self.assertIs(r['fill'],None if fill is None else bool(fill))
            if fill==0:
                self.assertIn('未买入',r['status'])
            self.assertEqual(r['t_close'],10)
            self.assertIsNone(r['pnl'])
            self.assertIsNone(obs.get(D,T,V,CODE)['oc'])
        fake(self.root,status='PENDING_T',asof=D,fill=None)
        future = Outcomes(self.root,D,CAL).get(D,T,U,CODE)
        self.assertIsNone(future['oc'])
        self.assertIsNone(future['t_close'])

    def test_no_settlement_on_future_label_or_broken_binding(self):
        fake(self.root,asof=T)
        self.assertIsNone(Outcomes(self.root,T,CAL).get(D,T,U,CODE)['pnl'])
        for filename in (SUMMARY, f'data/market/raw/2026/{T}/stk_auction.csv'):
            fake(self.root,rank=10,legacy=True)
            path = self.root/filename
            path.write_bytes(path.read_bytes()+b' ')
            obs = Outcomes(self.root,U,CAL)
            self.assertIsNone(obs.get(D,T,U,CODE)['pnl'])
            self.assertTrue(obs.issues)

    def test_optional_offline_audit(self):
        base = Path(__file__).resolve().parents[1]
        audit = base.parent / 'rc25_release/rank1216/budget_audit/inputs.json'
        root = base/'fixture'
        if not (audit.is_file() and (root/'data/market/trade_cal_sse.csv').is_file()):
            self.skipTest('local reconciliation archive not installed')
        with (root/'data/market/trade_cal_sse.csv').open(encoding='utf-8-sig') as handle:
            cal = [r['cal_date'] for r in csv.DictReader(handle) if r['is_open']=='1']
        obs = Outcomes(root,'20261215',cal)
        rows = {(d,c):obs.get(d,r['exec_date'],r['scheduled_exit_date'],c)
                for (d,c),r in obs.records.items()}
        self.assertFalse(obs.issues)
        self.assertEqual(len(rows),514)
        self.assertEqual(sum(r['oc'] is not None for r in rows.values()),508)
        self.assertEqual(sum(r['fill'] is False for r in rows.values()),126)
        self.assertEqual(sum(r['pnl'] is not None for r in rows.values()),323)
        for item in json.loads(audit.read_text()):
            r = rows[item['signal_date'],item['ts_code']]
            if item['status']=='CLOSED':
                self.assertEqual(r['pnl'],item['pnl_cents']/100)
            else:
                self.assertIsNone(r['pnl'])
