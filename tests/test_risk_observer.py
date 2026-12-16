import json
import hashlib
from copy import deepcopy
from pathlib import Path
import pytest
from risk.archive import date_at,pack,unpack,capture,encode,sha
from risk.build import MODEL_SHA,board,events,progress,factor_source,clock_label,ranks

D,T,U='20261216','20261217','20261218'
CODE='600000.SH'
FEATURES={CODE:{'open_times':1,'first_time':92500,'last_time':100030,'turnover_ratio':7.2,'seal':0.1,'amount':100000.0}}
BIND={'list':'0'*64,'evidence':FEATURES,'factors':sha(encode(FEATURES))}
PRED={CODE:[False,True,False]}

def snap(book,day=D,hm='1946',pred=None,t_score=None,live=True,binding=BIND):
    data={'d':D,'t':T,'u':U}
    v=capture(book,data,binding,PRED if pred is None else pred,{CODE:t_score},date_at(day,hm),live)
    return data,v

def test_strict_first_observation_then_separate_hold():
    book={}
    assert snap(book,live=False)[0]['kind']=='replay' and not book
    assert snap(book,T,'0910')[0]['kind']=='late' and not book
    assert snap(book,pred={})[0]['kind']=='partial' and not book
    assert snap(book,pred={CODE:[True,None,False]})[0]['kind']=='partial' and not book
    assert snap(book,T,'0909')[0]['kind']=='forward'
    before=deepcopy(book)
    assert snap(book,T,'1459',pred={CODE:[False]*3},t_score=True)[1][0]==PRED and book==before
    assert not snap(book,T,'1500',t_score=False)[1][1][CODE]
    assert not snap(book,U,'0911',t_score=True)[1][1][CODE]
    assert snap(book,T,binding={**BIND,'list':'1'*64})[0]['kind']=='partial'
    assert book[D]['scores']==PRED and len(book)==1
    saved=pack(book,MODEL_SHA)
    assert unpack(saved,MODEL_SHA)==book
    with pytest.raises(ValueError):
        unpack(saved,'x')
    tampered=deepcopy(saved)
    tampered['days'][D]['scores'][CODE][0]=True
    with pytest.raises(ValueError):
        unpack(tampered,MODEL_SHA)

def test_board_membership_and_unranked_security():
    raw=dict(schema_version='decision_three_rank_top10_v1',signal_date=D,exec_date=T,exit_date=U,
             feature_as_of_date=D,top10_count=1,promotion_pool_size=1,
             rows=[dict(ts_code=CODE,promotion_rank=1,stage_transition='2→3')])
    assert board(encode(raw),D,T,U)==raw
    assert ranks(None,None,None,raw)==({},{})
    raw.update(top10_count=0,rows=[])
    assert board(encode(raw),D,T,U)['rows']==[]
    for n in (2,11):
        raw.update(rows=[dict(ts_code=CODE,promotion_rank=i+1) for i in range(n)],top10_count=n,promotion_pool_size=n)
        with pytest.raises(ValueError):
            board(encode(raw),D,T,U)

def test_factor_timestamp_and_bound_receipt(tmp_path):
    path=tmp_path/'data/market/raw/2026'/D
    path.mkdir(parents=True)
    f=path/'limit_list_d.csv'
    f.write_text('ts_code,trade_date,limit_type,limit_times,first_time,last_time,turnover_ratio,open_times,amount,fd_amount\n'
                 f'{CODE},{D},U,2,92500,100030.0,7.2,1,100000,10000\n')
    file=dict(name='limit_list_d',success=True,source_trade_date=D,sha256=hashlib.sha256(f.read_bytes()).hexdigest())
    (path/'_sync_meta.json').write_text(json.dumps(dict(trade_date=D,files=[file])))
    assert factor_source(tmp_path,D,None,{},{CODE:2})==FEATURES
    assert clock_label(100030.0)=='10:00:30'
    assert clock_label(126002) is None
    f.write_bytes(f.read_bytes()+b' ')
    with pytest.raises(ValueError):
        factor_source(tmp_path,D,None,{},{CODE:2})

def test_ten_ranks_not_required_rc25_final_preserved(tmp_path):
    codes=['600001.SH','600002.SH','600003.SH']
    doc=dict(signal_date=D,exec_date=T,exit_date=U,rows=[dict(ts_code=c) for c in codes+[CODE]])
    b={**doc,'p0_file_sha256':'abc','rows':[dict(ts_code=c,candidate_rank=i) for i,c in enumerate(codes,1)],
       'rc25':dict(final_codes=[codes[0],codes[2],codes[1]])}
    p=tmp_path/f'day_{D}.json'
    p.write_bytes(encode(b))
    entry=dict(p0_file_sha256='abc',path='outputs/decision/candidate_profit_v1/'+p.name,sha256=sha(encode(b)))
    ridge,profit=ranks(tmp_path,entry,'abc',doc)
    assert ridge[codes[1]]==2 and profit[codes[2]]==2 and CODE not in profit and profit[codes[0]]==1

def test_event_denominators_and_first_120():
    r=dict(fill=True,exit=U,oc=-.05,net=-.08,after=-.05,r1=False,r2=True,r3=True,r4=True,pnl=-7999.12)
    assert all(events(r)[1:])
    win={**r,'net':.09,'pnl':8302.19}
    miss={**r,'r3':False}
    skip={**r,'fill':False,'exit':None,'pnl':None,'net':None,'after':None,'r4':None}
    days=[dict(d=str(i),kind='forward',rows=[r,win,miss,skip]) for i in range(121)]
    assert '120' not in progress(days[:119])['milestones']
    result=progress([dict(d='old',kind='replay',rows=[r]),*days])
    assert result['n']==121 and result['settledDays']==121
    fixed=result['milestones']['120']
    assert fixed['n']==120 and fixed['through']=='119'
    m=fixed['stats'][2]
    assert (m['n'],m['alerts'],m['missed'],m['falseAlerts'])==(360,240,120,120)
    assert m['saved']==959894.4 and m['foregone']==996262.8
    assert fixed['stats'][0]['n']==480 and fixed['stats'][3]['n']==360
    assert not progress([])['milestones']

