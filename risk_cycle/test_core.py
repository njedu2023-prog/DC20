"""Test the complete cycle with invented data, never with release thresholds fitted to outcomes."""
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest

from core import digest, evaluate, fit, predict, run_task, validate
from publish import validate as validate_delivery
from run import build, SYSTEM, TASKS, policy, BJ


def d(i):
    return (datetime(2026,1,1)+timedelta(days=i)).strftime('%Y%m%d')


def samples(n,flip_after=10000):
    rows=[]
    for i in range(n+1):
        x=1. if i%4==0 else 0.
        known=i+2<=n
        loss=bool(x) != (i>=flip_after)
        rows.append(dict(d=d(i),code='ticker'+str(i%7),x=[x],receipt=digest(i),
            y=int(loss) if known else None,net_fen=(-100 if loss else 120) if known else None,
            known=d(i+2) if known else None,t=d(i+1),u=d(i+2),base=False))
    return rows


def rules():
    return {k:policy(k,['demo'],'synthetic-pin') for k in TASKS}


class Lifecycle(unittest.TestCase):
    def test_real_threshold_training_shadow_promotion_and_rollback(self):
        specs=rules()
        state=None
        history,models=[],{}
        task='X3-1'
        for i in range(100,300):
            rows=samples(i,190)
            state,report,calls=run_task(SYSTEM,task,specs[task],rows,d(i),state,history,models,True)
            if i==100:
                self.assertEqual(report['stage'],'collecting')
            if i==102:
                self.assertEqual(report['stage'],'challenger')
                self.assertEqual(len(models),1)
                self.assertLess(models[state['challenger']]['last_label'],d(i))
            history.append(dict(system=SYSTEM,d=d(i),tasks={task:calls}))
        actions=[x['action'] for x in state['events']]
        self.assertEqual(actions[:3],['train','promote','rollback'])
        self.assertIn('train',actions[3:])
        self.assertEqual(state['events'][1]['validation']['precision'],1.)
        self.assertIsNone(state['active'])
        self.assertTrue(any(h['tasks'][task][0]['research_alert'] for h in history))
        self.assertEqual(len(models),2)

    def test_no_cross_system_or_wrong_version(self):
        key='X3-1'
        spec=rules()[key]
        train=samples(120)[:-3]
        model=fit(SYSTEM,key,spec,train,d(120))
        for sys,task,s in [('DC30',key,spec),(SYSTEM,'X3-2',spec),(SYSTEM,key,dict(spec,pin='changed'))]:
            with self.assertRaises(ValueError):
                predict(model,sys,task,s,d(121),[1.])
        # A separate project supplies its own feature policy, identity and independent data.
        own=dict(spec,pin='DC30-FAKE-FIXTURE',features=['fictional-input'],version='test')
        fresh=fit('DC30','demo',own,train,d(120))
        self.assertNotEqual(digest(fresh),digest(model))
        self.assertTrue(predict(fresh,'DC30','demo',own,d(121),[1.])['alert'])
        with self.assertRaises(ValueError):
            run_task('DC30','demo',own,[],d(125),None,[dict(d=d(124),system=SYSTEM)],{},False)

    def test_invalid_labels_duplicates_and_empty_signals(self):
        x=samples(3)[0]
        spec=rules()['X3-1']
        for malformed in (dict(known=d(4)),dict(known=d(1)),dict(x=[float('nan')]),dict(net_fen=0)):
            with self.assertRaises(ValueError):
                validate([dict(x,**malformed)],spec,d(3))
        with self.assertRaises(ValueError):
            validate([x,x],spec,d(3))
        self.assertIsNone(evaluate([],spec)['precision'])
        with self.assertRaises(ValueError):
            fit(SYSTEM,'X3-1',spec,samples(120)[:-2],d(120))

    def test_concentration_or_few_alerts_cannot_promote(self):
        spec=rules()['X3-2']
        z=[dict(r,alert=bool(r['y'])) for r in samples(120)[:-2]]
        self.assertTrue(evaluate(z,spec)['passed'])
        self.assertFalse(evaluate([dict(r,code='only') for r in z],spec)['passed'])
        self.assertFalse(evaluate([dict(r,d='20260101') for r in z],spec)['passed'])
        self.assertFalse(evaluate(z[:64],spec)['passed'])
        self.assertFalse(evaluate([dict(r,base=r['alert']) for r in z],spec)['passed'])
        self.assertFalse(evaluate([dict(r,alert=True) for r in z],spec)['passed'])
        self.assertTrue(evaluate(z,rules()['R5'])['passed'])

    def test_append_only_inference_replay_and_label_revisions(self):
        with tempfile.TemporaryDirectory() as temp:
            a,b,c,later=(Path(temp)/p for p in ('a','b','c','later'))
            data={k:[] for k in TASKS}
            data['R5']=samples(105)
            when=datetime.strptime(d(105)+'2100','%Y%m%d%H%M').replace(tzinfo=BJ)
            specs=rules()
            first=build(data,specs,d(105),None,a,when,True)
            self.assertEqual(first['tasks']['R5']['predicted'],1)
            self.assertEqual(first['tasks']['X3-1']['ready'],0)
            repeat=build(data,specs,d(105),a,b,when+timedelta(minutes=10),True)
            self.assertEqual(first,repeat)
            self.assertEqual(validate_delivery(a),validate_delivery(b))
            old=build(data,specs,d(105),None,c,when+timedelta(days=1),True)
            self.assertFalse(old['signed_today'])
            self.assertFalse((c/'models').exists())
            missing=build(data,specs,d(105),None,Path(temp)/'gap',when,False)
            self.assertFalse(missing['signed_today'])
            data['R5']=samples(106)
            build(data,specs,d(106),b,later,when+timedelta(days=1),True)
            self.assertEqual(len(list((later/'frozen').glob('*.json'))),2)
            for mutation in [dict(x=[23.]),dict(y=0),dict(receipt=digest('changed'))]:
                old=data['R5'][0]
                data['R5'][0]=dict(old,**mutation)
                with self.assertRaises(ValueError):
                    build(data,specs,d(106),b,Path(temp)/'conflict',when+timedelta(days=1),True)
                data['R5'][0]=old
            model=next((a/'models').glob('*.json'))
            model.write_bytes(b'{}')
            with self.assertRaises(ValueError):
                build(data,specs,d(106),a,Path(temp)/'bad',when+timedelta(days=1),True)

