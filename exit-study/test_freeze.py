import json, unittest
from datetime import datetime
from unittest.mock import patch
import freeze as f
D,T,U='20261216','20261217','20261218'
def clock(d,h):return datetime.strptime(d+h,'%Y%m%d%H%M').replace(tzinfo=f.TZ)
def case():
    row=dict(code='600001.SH',d=D,t=T,stage=2,rank=1,entry=1100,high=1125,low=900,prev=1090,close=1060,limit=1199,
             t_net_mf_amount=11.,t_large_net=25.,d_net_mf_amount=20.,d_large_net=10.,d_amount=2000.,t_amount=3200.)
    return dict(d=D,t=T,u=U,signal='1'*40,market='2'*40,rows=[row])
class Freeze(unittest.TestCase):
    def test_before_after(self):
        for date,h in [(T,'2159'),(U,'0900'),(U,'0930'),(U,'2200')]:
            with self.assertRaises(ValueError):f.assemble(case(),clock(date,h))
        for date,h in [(T,'2200'),(U,'0745')]:
            answer=f.assemble(case(),clock(date,h))
            plan,=answer['rows']
            self.assertIn('fund',plan)
            for p in (plan,plan['fund']):
                self.assertTrue('09:30'<=p['a']<p['b']<'10:00')
                self.assertTrue(p['c'] is None or '10:00'<=p['c']<p['end']<='11:29')
                self.assertTrue(9.54<p['p1']<11.66 and 9.54<p['p2']<11.66)
    def test_no_lookahead(self):
        b=case();now=clock(T,'2204')
        a=f.assemble(b,now)
        b['rows'][0].update(net_fen=-100000000,exit_price=120000,postmarket=[1,2])
        self.assertEqual(f.assemble(b,now)['rows'],a['rows'])
        b['rows'][0].pop('t_net_mf_amount')
        row,=f.assemble(b,now)['rows']
        self.assertNotIn('fund',row)
        self.assertEqual(row['p1'],a['rows'][0]['p1'])
        b['rows']*=2
        with self.assertRaises(ValueError):f.assemble(b,now)
    def test_no_overwrite(self):
        old=dict(version=1,days=[dict(t=D)])
        record=f.assemble(case(),clock(T,'2201'))
        saved=dict(version=1,days=old['days']+[record])
        with patch.object(f,'call',return_value={'sha':'7'*40}) as op,patch.object(f,'read_book',return_value=('7'*40,saved)):
            self.assertEqual(f.publish('6'*40,old,record),'7'*40)
            self.assertEqual(op.call_args.args,('git/refs/heads/exit-plan-data',{'sha':'7'*40,'force':False},'PATCH'))
            with self.assertRaises(ValueError):f.publish('7'*40,saved,record)
            self.assertEqual(op.call_count,3)
            self.assertEqual(len(old['days']),1)
    def test_main_protected(self):
        with self.assertRaises(ValueError):f.call('git/refs/heads/main',{'sha':'a'*40},'PATCH')
        with self.assertRaises(ValueError):f.call('git/refs',{'ref':'refs/heads/main','sha':'a'*40})
        with self.assertRaises(ValueError):f.assemble(dict(case(),fixture_only=True),clock(T,'2201'))
if __name__=='__main__':unittest.main()
