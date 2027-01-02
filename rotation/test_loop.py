"""No network, no real credentials, no dependence on system date."""
from datetime import datetime,timedelta
from unittest.mock import patch
import copy,unittest
from engine import CN,gate,empty,verify,learn,train,score,same_clock,rt_eligible,close_cycle
from adapter import clock,SLOTS,POINTS
import minute,run

D='20261231';T='20270104'
def now(point):return datetime.fromisoformat('2027-01-04T'+point+':00+08:00')
def bars(pt,codes,lag=3):
    return [(c,dict(freq='30MIN',time=now(pt).isoformat(),open=9.8,high=10.1,low=9.7,
                    close=10,vol=7,amount=70),now(pt)+timedelta(minutes=lag)) for c in codes]

class Rotation(unittest.TestCase):
    def setUp(self):
        self.members={f'{i:06}.SZ':'K' for i in range(10)}
        self.prices={c:9.9 for c in self.members}
        self.e={'t':T,'d':D,'forward':True,'end3':'20270106','next3':[T,'20270105','20270106'],
                'ticks':{},'sector':[dict(id='K',use=.2,base=.2,score=.22)],
                'stock':[dict(id='000001.SZ',industry='K',use=.3,base=.3,score=.35)],
                'models':{'stock_rt':{'coef':[]},'sector_rt':{'coef':[]}}}
    def test_schedule(self):
        seen=[]
        for cron,pt in SLOTS.items():
            date=now(pt)+timedelta(minutes=6)
            self.assertEqual(clock(date,{T:1},cron)[1],pt)
            self.assertEqual(clock(date,{T:0},cron),('休市',None))
            seen.append(pt)
        self.assertEqual(seen,list(POINTS)+['16:00'])
        self.assertEqual(clock(now('10:32'),{T:1},'3 2 * * 1-5')[0],'错过本轮')
        self.assertEqual(clock(now('13:15'),{T:1})[0],'非采集时间')
        with self.assertRaises(ValueError):clock(now('12:00'),{})
    def test_reject(self):
        pt='10:30';ts=now('10:35')
        for wrong in [bars('10:00',self.members),bars('11:00',self.members),bars(pt,list(self.members)[:7]),bars(pt,self.members,7)]:
            with self.assertRaises(ValueError):minute.aligned(wrong,self.members,ts,pt)
        for item in ({'freq':'1MIN'},{'time':'2027-01-01 10:30:00'},{'high':9},{'close':float('nan')},{'vol':0}):
            a=bars(pt,self.members)
            for _,r,_ in a:r.update(item)
            with self.assertRaises(ValueError):minute.aligned(a,self.members,ts,pt)
        a=bars(pt,self.members)
        for _,r,_ in a:del r['freq']
        self.assertEqual(len(minute.aligned(a,self.members,ts,pt)[1]),10)
        with self.assertRaises(ValueError):minute.aligned(a,self.members,now('11:00'),pt)
    def fill(self,pt):
        ts=now(pt)+timedelta(minutes=4)
        kind=clock(ts,{T:1})[0]
        return minute.update(self.e,self.members,self.prices,{},bars(pt,self.members),ts,kind,pt)
    def reviewed(self):
        for pt in POINTS:self.fill(pt)
        self.assertTrue(minute.review(self.e,self.members,now('16:04'),lambda *_:[
            dict(ts_code=c,trade_date=T,close=10,vol=1700) for c in self.members]))
    def accepted(self):
        self.reviewed()
        self.e['nightly']=dict(checked=now('21:30').isoformat(),matched=True,covered=8,review_received=True)
        self.assertTrue(rt_eligible(self.e))
    def test_lifecycle(self):
        for pt in POINTS:
            self.assertTrue(self.fill(pt));self.assertFalse(self.fill(pt))
        self.assertEqual(len(self.e['ticks']),8)
        self.assertEqual(self.e['ticks']['11:30']['kind'],'午休')
        self.assertEqual(self.e['ticks']['15:00']['kind'],'收盘')
        self.assertIsNone(self.e['ticks']['15:00']['stock_rt'][0]['score'])
        self.assertTrue(minute.review(self.e,self.members,now('16:04'),lambda *_:[
            dict(ts_code=c,trade_date=T,close=10,vol=1700) for c in self.members]))
        self.assertEqual(self.e['review']['missing'],[])
        self.assertEqual(len(self.e['ticks']),8)
        st=empty();st['days'][D]=self.e
        mk={T:dict(by={'K':set(self.members)},all=set(self.members))}
        row=dict(state='UNKNOWN',promoted=None)
        b=dict(asof=T,index={(D,'000001.SZ'):row})
        stamp=now('21:30').isoformat()
        verify(st,mk,b,stamp)
        self.assertNotIn('y',self.e['stock'][0])
        row['promoted']=True
        verify(st,mk,b,stamp)
        self.assertEqual(self.e['stock'][0]['y'],1)
        self.assertNotIn('y',self.e['ticks']['15:00']['stock_rt'][0])
        self.assertFalse(rt_eligible(self.e))
        self.assertEqual(learn(st,T,stamp)['stock_rt']['n'],0)
        self.e['nightly']=dict(checked=stamp,matched=True,covered=8,review_received=True)
        a=learn(st,T,stamp)
        self.assertEqual(a['sector_rt']['n'],7)
        self.assertEqual(a['stock_rt']['n'],7)
        self.assertEqual(learn(st,D,stamp)['stock']['n'],0)
        self.assertEqual(learn(st,T,now('20:30').isoformat())['stock']['n'],0)
        row['promoted']=False
        with self.assertRaises(ValueError):verify(st,mk,b,stamp)
    def test_missing_close(self):
        self.fill('10:00')
        self.assertFalse(minute.review(self.e,self.members,now('16:00'),lambda *_:[]))
        self.assertIn('15:00',self.e['review']['missing'])
        self.assertNotIn('15:00',self.e['ticks'])
        self.assertFalse(self.e['review']['complete'])
    def test_inconsistent_review_cannot_pass_on_retry(self):
        self.fill('15:00')
        bad=lambda *_:[dict(ts_code=c,trade_date=T,close=9.99,vol=999) for c in self.members]
        for _ in range(2):
            self.assertFalse(minute.review(self.e,self.members,now('16:10'),bad))
            self.assertFalse(self.e['review']['complete'])
            self.assertFalse(self.e['review']['match'])
    def test_paired_intraday(self):
        a={d:[dict(slot='10:00/limit',y=1)]*3+[dict(slot='10:30/limit',y=0)] for d in range(10)}
        self.assertFalse(same_clock(a,range(9)))
        ratios=same_clock(a,range(10))
        self.assertAlmostEqual(ratios['10:00/limit']['rate'],10.5/11)
        self.assertAlmostEqual(ratios['10:30/limit']['rate'],.5/11)
        self.accepted()
        e=self.e
        e['ticks']['10:00']['stock_rt'][0].update(base=.1,ref=.9,score=.7,y=1,confirmed='2027-01-04',x=[0])
        st=empty();st['days'][D]=e
        # Better than D score, worse than the fair concurrent baseline.
        fit=learn(st,T,'2027-01-05')['stock_rt']
        self.assertEqual(fit['days'],1)
        self.assertAlmostEqual(fit['delta'],.08)
        e['ticks']['10:00']['stock_rt'][0]['ref']=None
        self.assertEqual(learn(st,T,'2027-01-05')['stock_rt']['days'],0)
    def test_quarantine_only_intraday(self):
        self.accepted()
        stamp=now('20:00').isoformat()
        for key in ('sector','stock'):
            self.e[key][0].update(y=1,confirmed=stamp)
            self.e['ticks']['10:00'][key+'_rt'][0].update(y=1,confirmed=stamp,score=.9,ref=.8)
        self.assertFalse(rt_eligible(self.e,stamp))
        for corrupt in (lambda e:e.pop('nightly'),lambda e:e.pop('review'),
                lambda e:e['review'].update(match=False),lambda e:e['review'].update(complete=False),
                lambda e:e['nightly'].update(matched=None),lambda e:e['nightly'].update(matched=1),
                lambda e:e['ticks'].pop('11:30'),lambda e:e['ticks']['10:30'].update(date=D),
                lambda e:e['ticks']['15:00'].update(kind='盘中'),lambda e:e.update(forward=False)):
            e=copy.deepcopy(self.e);corrupt(e)
            self.assertFalse(rt_eligible(e))
            st=empty();st['days'][D]=e
            saved=copy.deepcopy(st)
            with patch('engine.same_clock',wraps=same_clock) as baseline:
                models=learn(st,T,now('22:00').isoformat())
            self.assertEqual(len(baseline.call_args_list),2)
            self.assertTrue(all(not c.args[0] and not c.args[1] for c in baseline.call_args_list))
            for key in ('sector','stock'):
                self.assertEqual(models[key]['n'],1)
                self.assertEqual(models[key+'_rt']['n'],0)
                self.assertEqual(models[key+'_rt']['days'],0)
            self.assertEqual(st,saved)
    def test_nightly_precedes_fit_and_retries_preserve_frozen_scores(self):
        # Two real close_cycle calls, with only the external adapters stubbed.
        ts=datetime.fromisoformat('2026-12-31T21:00:00+08:00')
        cal=[(ts-timedelta(days=i)).strftime('%Y%m%d') for i in reversed(range(23))]
        cal+=[T,'20270105','20270106','20270107']
        market={d:dict(by={'K':set(self.members)},all=set(self.members),amt={},sha=d,
                       known=ts.isoformat()) for d in cal[:-3]}
        dates={D:dict(t=T,forward=True,recorded=ts.isoformat())}
        stock=dict(code='000001.SZ',industry='K',name='A',rank=1,stage=2,promotion_prob=.2)
        book=dict(asof=D,dates=dates,rows={D:[stock],T:[stock]},index={},sha='packet')
        initial=empty()
        self.e=close_cycle(initial,book,{k:v for k,v in market.items() if k<=D},cal,ts,{})
        self.reviewed()
        dates[T]=dict(t='20270105',forward=True,recorded=now('21:00').isoformat())
        book.update(asof=T,index={(D,stock['code']):dict(state='PENDING',promoted=True)})
        market[T]['known']=now('20:00').isoformat()
        def cycle(state,price,hour):
            with patch.object(run,'phase_update'),patch.object(run,'ROOT'),patch.object(run,'calendar',return_value=({T:1},cal)), \
                 patch.object(run,'nowcn',return_value=now(hour)),patch.object(run,'market',return_value=market), \
                 patch.object(run,'board',return_value=book),patch.object(run,'stage'),patch.object(run,'outputs'), \
                 patch.object(run,'channel') as remote,patch.object(run,'closes') as final,patch('builtins.print'), \
                 patch.dict(run.os.environ,GITHUB_SHA='a'*40,GITHUB_EVENT_NAME='schedule',SCHEDULE=''):
                remote.restore.return_value=('parent',state)
                remote.head.return_value='b'*40
                remote.sha.return_value='a'*40
                if price is None:final.side_effect=RuntimeError('daily archive unavailable')
                else:final.return_value={c:float(price) for c in self.members}
                run.run()
        for price in (10,9.9,None):
            st=copy.deepcopy(initial)
            cycle(st,price,'22:13')
            prev=st['days'][D];frozen=st['days'][T]['models']
            self.assertEqual(rt_eligible(prev),price==10)
            for key in ('sector','stock'):
                self.assertEqual(frozen[key]['n'],1)
                self.assertEqual(frozen[key+'_rt']['n'],7 if price==10 else 0)
                self.assertIn('y',prev['ticks']['10:00'][key+'_rt'][0])
            saved=copy.deepcopy(st)
            cycle(st,price,'23:43')
            self.assertEqual(st,saved)
            if price is None:
                cycle(st,10,'23:43')
                self.assertTrue(rt_eligible(prev))
                self.assertEqual(st['days'][T],saved['days'][T])
    def test_renewal_vs_persistence(self):
        for route,expected in [('延续观察',0),('回流观察',1),('冷启动观察',1)]:
            e=copy.deepcopy(self.e)
            e['stock']=[]
            r=e['sector'][0]
            r.update(route=route,three=dict(strong=[1,1,1],sustained=1,new_and_sustained=1))
            st=empty();st['days'][D]=e
            mk={day:dict(by={'K':set(self.members)},all=set(self.members)) for day in e['next3']}
            args=(st,mk,dict(asof=e['end3'],index={}),'2027-01-06T22:00:00+08:00')
            verify(*args);verify(*args)
            self.assertEqual(r['three']['new_and_sustained'],expected)
            self.assertEqual(r['three']['sustained'],1)
            r['three']['strong'][1]=0
            with self.assertRaises(ValueError):verify(*args)
    def test_model(self):
        self.assertFalse(gate([-.1]*59)['active'])
        self.assertTrue(gate([-.01]*60)['active'])
        self.assertFalse(gate([-.01]*60+[.4]*20)['active'])
        self.assertFalse(gate([-.1]+[.0001]*59)['active'])
        r=[dict(x=[i%2],base=.4,y=i%2) for i in range(4)]
        m=train([r]*20)
        self.assertGreater(score(m,r[1]),score(m,r[0]))
        self.assertIsNone(score(train([r]*19),r[0]))
    def test_calls(self):
        calls=[]
        def ask(api,params,fields=''):
            if api=='rt_min':
                self.assertEqual(params['freq'],'30MIN');calls.append(len(params['ts_code'].split(',')))
            return []
        minute.collect({str(n):'K' for n in range(636)},T,ask,lambda:now('10:03'),lambda _:None)
        self.assertEqual(calls,[250,250,136])
if __name__=='__main__':
    # The scheduled workflow uses this entry point for all offline checks.
    from test_evidence import Evidence
    unittest.main()
