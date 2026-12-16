"""Fixed R5 transformations from the frozen research pipeline. No label lookahead, no fitting."""
import numpy as np
import pandas as pd

KEY = ["d", "code"]
PRICE = ["open", "high", "low", "close", "pre_close", "vol"]
WINDOW = 62


def _from_auction(x):return (x//10000)*60+(x//100)%100+x%100/60-565
def tape(a):
    f,l=_from_auction(a.first_time),_from_auction(a.last_time)
    s=np.log(a.seal.clip(lower=0.0001))
    t=np.log1p(a.turnover_ratio)
    v=np.log(a.amount)
    b=np.log1p(a.open_times)
    z=np.log1p(a.focus_pool_size)
    k=a.promotion_rank
    X=pd.DataFrame(dict(stage=a.stage,rank=k,pool=z,first=f,span=l-f,breaks=b,seal=np.log1p(a.seal),turn=t,cash=v))
    X=X.assign(logseal=s,sealamt=s+v,first5=np.log1p(f),last=np.log1p(l),immediate=(f==0)*1.,early=(l<=10)*1.,
        late=(l>=285)*1.,firstbreak=(b>0)*1.,locked=((f==0)&(l==0))*1.,illiquid=(t<.65)*1.,
        relrank=k/a.focus_pool_size.clip(upper=10),first_rank=(k==1)*1.,frontrank=(k<=2)*1.,
        concentration=v-np.log(a.turnover_ratio.clip(lower=.03)), excess=s-t)
    for name in ['logseal','first','turn','cash','breaks','span']:
        X['r_'+name]=X[name].groupby(a.d).rank(pct=True)
    return X


def broad(data):
    arr,alt,_=data
    o,h,l,c,p,v=arr.T
    ret=c/p-1
    intra=c/o-1
    strength=(ret>0).mean()
    high=h/p-1
    return dict(pos=strength,med=np.median(ret),low5=(ret<=-.05).mean(),high5=(ret>=.05).mean(),
                low9=(ret<=-.095).mean(),gap=np.median(o/p)-1,intra=np.median(intra),
                dispersion=np.percentile(ret,90)-np.percentile(ret,10),
                range_med=np.median((h-l)/p),draw_med=np.median(h/c)-1,
                reversal=((high>=.05)&(ret<=0)).mean(),
                highfail=((high>=.095)&(ret<.095)).sum()/max(1,(high>=.095).sum()),
                cash_proxy=np.log(np.sum(((h+l+c+o)/4)*v)))
def yesterday(data,prior,is_now):
    _,_,q=data
    # D-1 stock cohort measured on D, including stocks that failed to close at the upper limit.
    items=[(c,q[c]) for c in sorted(prior) if c in q]
    if not items:return {}
    o,h,l,c,p,v=np.asarray([v for k,v in items]).T
    names=[k for k,v in items]
    ret=c/p-1
    intra=c/o-1
    failed=np.array([k not in is_now for k in names])
    fatigue=intra[failed]
    return dict(gap=np.mean(o/p)-1,intra=np.mean(intra),close=np.mean(ret),
                drop=(intra<=-.05+1e-10).mean(),crash=(ret<=-.095).mean(),weak=(ret<=0).mean(),
                amplitude=np.mean((h-l)/p),giveback=np.mean(1.-c/h),
                failed_intra=fatigue.mean() if len(fatigue) else None,
                n_obs=len(items),n_missing=len(prior)-len(items))


def prev(s,n):
    """Only preceding n exchange sessions, no use of D; require a complete window."""
    return s.shift(1).rolling(n,min_periods=n).mean()

def eligible(u):
    # Drop three all-zero quotes from cohorts and limit-list aggregates.
    return u.loc[(u.amount>0) & (u.d_close>0)].copy()

def market(u,breadth,days,h):
    idx = pd.Index(days,name='d')
    assert idx.is_monotonic_increasing and idx.is_unique and set(days)==set(u.d)==set(breadth.d)
    u = eligible(u)
    assert set(u.d)==set(idx)
    u['early'] = (u.first_time<=93500).astype(float).where(u.first_time.between(92500,150000))
    u['late'] = (u.last_time>=140000).astype(float).where(u.last_time.between(92500,150000))
    u['broken'] = (u.open_times>0).astype(float).where(u.open_times>=0)
    u['seal'] = np.log1p((u.fd_amount/u.amount).clip(0,20))
    u['turn'] = np.log1p(u.turnover_ratio.where(u.turnover_ratio>0))
    u['weight'] = u.amount/u.groupby('d').amount.transform('sum')
    u['squared'] = u.weight**2
    group = u.groupby('d')
    count = group.size().reindex(idx)
    a = pd.DataFrame(index=idx)
    a['log_u'] = np.log1p(count)
    a['log_u_delta5'] = a.log_u - prev(a.log_u,5)
    a['height'] = group.stage.max()
    a['hhi'] = group.squared.sum()
    a['early'] = group.early.mean()
    a['late'] = group.late.mean()
    a['broken'] = group.broken.mean()
    a['seal'] = group.seal.median()
    a['turn'] = group.turn.median()
    chain = u.loc[u.stage>=2].groupby('d')
    chain_n = chain.size().reindex(idx,fill_value=0)
    a['chain_share'] = chain_n/count
    a['chain_liq'] = chain.weight.sum().reindex(idx,fill_value=0)
    a['depth'] = u[u.stage>=4].groupby('d').size().reindex(idx,fill_value=0)/chain_n.replace(0,np.nan)
    a['chain_broken'] = chain.broken.mean()
    a['chain_early'] = chain.early.mean()
    a['chain_late'] = chain.late.mean()
    a['chain_seal'] = chain.seal.median()
    a['chain_turn'] = chain.turn.median()
    a['chain_broken_delta5'] = a.chain_broken-prev(a.chain_broken,5)
    a['height_delta1'] = a.height.diff()
    # Previous session by exchange calendar; no rolling by available candidate dates.
    last = pd.Series(idx,index=idx).shift(1)
    prior_idx = pd.MultiIndex.from_arrays([u.d.map(last),u.code],names=['d','code'])
    u['previous_stage'] = u.set_index(['d','code']).stage.reindex(prior_idx).values
    def advance(n):
        base = u[u.stage==n].groupby('d').size().reindex(idx,fill_value=0).shift(1)
        advanced = u[(u.stage==n+1)&(u.previous_stage==n)].groupby('d').size().reindex(idx,fill_value=0)
        return advanced/base.where(base>0)
    a['first_up'] = advance(1)
    a['first_up_prev5'] = prev(a.first_up,5)
    a['first_up_delta5'] = a.first_up-a.first_up_prev5
    a['second_up'] = advance(2)
    a['third_up'] = advance(3)
    # D-1 market cohort performance in D quotes; zero volume names are excluded.
    b = breadth.set_index('d').reindex(idx)
    fields = ['pos','med','low5','high5','low9','gap','intra','dispersion','range_med','draw_med','reversal','highfail',
              'first_gap','first_intra','first_drop','first_giveback',
              'chain_gap','chain_intra','chain_close','chain_drop','chain_crash','chain_weak','chain_giveback',
              'chain_failed_intra','tall_intra','tall_drop']
    a = a.join(b[fields])
    a['cash_dev5'] = b.cash_proxy-prev(b.cash_proxy,5)
    a['pos_prev3'] = prev(a.pos,3)
    a['pos_delta3'] = a.pos-a.pos_prev3
    a['low5_prev5'] = prev(a.low5,5)
    a['highfail_prev5'] = prev(a.highfail,5)
    a['chain_intra_prev3'] = prev(a.chain_intra,3)
    a['chain_drop_prev5'] = prev(a.chain_drop,5)
    a['chain_gap_reversal'] = a.chain_intra-a.first_intra
    a['chain_shock'] = a.chain_intra-a.chain_intra_prev3
    # Same board context including the stock itself where included by the source.
    env = []
    for n in (2,3):
        grp = u[u.stage==n].groupby('d')
        p = pd.DataFrame(index=idx)
        p['stage'] = n
        p['peer_n'] = grp.size().reindex(idx,fill_value=0)
        p['peer_early'] = grp.early.mean()
        p['peer_broken'] = grp.broken.mean()
        p['peer_seal'] = grp.seal.median()
        p['peer_liq'] = grp.weight.sum().reindex(idx,fill_value=0)
        p['stage_up'] = a.second_up if n==2 else a.third_up
        p['stage_up_prev5'] = prev(p.stage_up,5)
        env.append(p)
    out = (h.merge(a.add_prefix('m_'),how='left',on='d',validate='m:1')
            .merge(pd.concat(env).reset_index().rename(columns=lambda k:k if k in ['d','stage'] else 'm_'+k),
                   how='left',on=['d','stage'],validate='m:1').drop(columns='stage'))
    assert not np.isinf(out.filter(regex='^m_').values).any()
    return out


def minutes(hhmmss):
    """Trading minutes since 09:30; auction in [-5,0], exclude the lunch break."""
    hh=hhmmss//10000
    mm=hhmmss//100%100
    ss=hhmmss%100
    clock=60*hh+mm+ss/60
    m=clock-570-np.clip(clock-690,0,90)
    return m.where(mm.between(0,59)&ss.between(0,59)&clock.between(565,900))


def limit_panel(ac):
    # All same-day main-board limit-up names, not just the ranked subset.
    tab = ac[ac.d_close.gt(0)&ac.amount.gt(0)&ac.stage.ge(1)].copy()
    tab["first_min"]=minutes(tab.first_time)
    tab["last_min"]=minutes(tab.last_time)
    tab["span_min"]=(tab.last_min-tab.first_min).where(tab.last_min>=tab.first_min)
    tab["open_count"]=tab.open_times.where(tab.open_times>=0)
    tab["turnover"]=tab.turnover_ratio/100
    tab["log_amount"]=np.log(tab.amount)
    tab["log_seal"]=np.log1p(tab.fd_amount.where(tab.fd_amount>=0))
    tab["seal_ratio"]=tab.fd_amount/tab.amount
    tab["seal_log"]=np.log1p(tab.seal_ratio)
    tab["seal_float"]=tab.seal_ratio*tab.turnover
    tab["log_float_proxy"]=tab.log_amount-np.log(tab.turnover.where(tab.turnover>0))
    # Use a smoothed midrank so thin cohorts are not assigned extreme ranks.
    for fld in ("first_min","last_min","open_count","turnover","seal_log","log_amount","seal_float"):
        g=tab.groupby(["d","stage"])[fld]
        tab[fld+"_peer"]=g.rank(method="average")/(g.transform("count")+1)
    return tab


def make(names,dates,ac,prices):
    day=dates.searchsorted(names.d.to_numpy())
    stage=names.stage.to_numpy(dtype=int)
    ix=np.arange(len(names))
    lag=day[:,None]-np.arange(WINDOW+1)
    lagday=np.where(lag>=0,dates[np.maximum(0,lag)],-1)
    assert np.all(lagday<=names.d.to_numpy()[:,None])
    code=names.code.to_numpy()
    def aligned(t,days):
        k=pd.MultiIndex.from_arrays([days.ravel(),np.repeat(code,days.shape[1])],names=KEY)
        return t.set_index(KEY).reindex(k)
    q=aligned(prices,lagday)
    def price(f):
        x=q[f].to_numpy(dtype=float).reshape(lagday.shape)
        return np.where(x>0,x,np.nan)
    o,h,l,c,pc,v=map(price,PRICE)
    assert np.isfinite(o[:,0]+h[:,0]+l[:,0]+c[:,0]+pc[:,0]+v[:,0]).all()
    assert np.all(h[:,0]>=np.maximum(o[:,0],c[:,0])) and np.all(l[:,0]<=np.minimum(o[:,0],c[:,0]))
    gap=o/pc-1
    body=c/o-1
    pull=l/o-1
    ret=c/pc-1
    swing=(h-l)/pc
    lv=np.log(v)
    out={}
    # The pre-window ends on the trading day BEFORE the first limit of the streak.
    # Missing sessions or suspensions do not get silently replaced with zero returns.
    def pre(x,n):
        return x[ix[:,None],stage[:,None]+np.arange(n)]
    for w in [5,20,60]:
        a=pre(ret,w)
        logs=np.log1p(a)
        out[f"pre_return_{w}"]=np.expm1(logs.sum(axis=1))
        out[f"pre_volatility_{w}"]=a.std(axis=1)
        out[f"pre_downside_{w}"]=np.sqrt(np.mean(np.minimum(a,0)**2,axis=1))
        out[f"pre_range_{w}"]=pre(swing,w).mean(axis=1)
        out[f"pre_pos_share_{w}"]=np.where(np.isfinite(a),a>0,np.nan).mean(axis=1)
        out[f"pre_rise95_count_{w}"]=np.where(np.isfinite(a),a>=.095,np.nan).sum(axis=1)
        trail=np.column_stack((np.zeros(len(a)),np.cumsum(logs[:,::-1],axis=1)))
        out[f"pre_drawdown_{w}"]=np.expm1((trail-np.maximum.accumulate(trail,axis=1)).min(axis=1))
        out[f"pre_dist_high_{w}"]=np.expm1(trail[:,-1]-trail.max(axis=1))
        out[f"pre_log_volume_disp_{w}"]=pre(lv,w).std(axis=1)
    out["pre_body_5"]=pre(body,5).mean(axis=1)
    out["pre_gap_5"]=pre(gap,5).mean(axis=1)
    out["pre_vol_surge_5"]=pre(lv,5).mean(axis=1)-pre(lv,20)[:,5:].mean(axis=1)
    out["pre_last_vol_surge"]=pre(lv,1)[:,0]-pre(lv,20)[:,1:].mean(axis=1)
    out["pre_trend_5_20"]=out["pre_return_5"]-out["pre_return_20"]/4
    out["pre_risk_shift"]=out["pre_volatility_5"]-out["pre_volatility_20"]
    out["pre_drop95_count_20"]=np.where(np.isfinite(pre(ret,20)),pre(ret,20)<=-.095,np.nan).sum(axis=1)
    out["d_log_price"]=np.log(c[:,0])
    log_volume_20=lv[:,:3]-np.median(pre(lv,20),axis=1)[:,None]
    # Board path must agree with the independent D roster and be consecutive.
    board=limit_panel(ac)
    bp=aligned(board,lagday[:,:3])
    def at(f):
        return bp[f].to_numpy(dtype=float).reshape(-1,3)
    same=(at("stage")==stage[:,None]-np.arange(3)) & (np.abs(at("d_close")-c[:,:3])<.005)
    streak_position=np.arange(3)<stage[:,None]
    valid=np.logical_and.accumulate(same,axis=1)&streak_position
    good_path=valid[ix,stage-1]
    def summarize(x):
        x=np.where(streak_position,x,0)
        return np.where(good_path,x.sum(axis=1),np.nan)
    def flag(x,a):
        return np.where(np.isfinite(a),x,np.nan)
    data={f:np.where(valid,at(f),np.nan) for f in
          ("first_min","last_min","span_min","open_count","turnover","log_amount","log_seal",
           "seal_log","seal_float")}
    data.update(gap=gap[:,:3],open_pullback=pull[:,:3],log_volume=lv[:,:3],
                log_volume_20=log_volume_20,range=swing[:,:3])
    # Amount in CNY, daily volume in hundreds of shares. Infer the premium over daily VWAP.
    vwap=at("amount")/(100*v[:,:3])
    good_vwap=(vwap<=h[:,:3]+.005)&(vwap>=l[:,:3]-.005)&valid
    data["vwap_gap"]=np.where(good_vwap,np.where(h[:,:3]==l[:,:3],0,c[:,:3]/vwap-1),np.nan)
    for f,x in data.items():
        first=np.where(good_path,x[ix,stage-1],np.nan)
        out["d_"+f]=x[:,0]
        out["first_"+f]=first
        if f not in ("log_volume_20","log_volume"):
            out["prev_"+f]=np.where(valid[:,1],x[:,1],np.nan)
        if f!="log_volume_20":
            out["delta_"+f]=x[:,0]-first
            out["last_step_"+f]=np.where(valid[:,1],x[:,0]-x[:,1],np.nan)
    out["d_log_float_proxy"]=np.where(valid[:,0],at("log_float_proxy")[:,0],np.nan)
    for f in ("first_min","last_min","open_count","turnover","seal_log","log_amount","seal_float"):
        out["d_"+f+"_peer"]=np.where(valid[:,0],at(f+"_peer")[:,0],np.nan)
    ft,lt,op=data["first_min"],data["last_min"],data["open_count"]
    early=flag(ft<=5,ft)
    auction=flag(ft<0,ft)
    late=flag(lt>=180,lt)
    broken=flag(op>0,op)
    one=flag(h[:,:3]==l[:,:3],swing[:,:3])
    out["d_auction"]=auction[:,0]
    out["d_early_reopen"]=(early*broken)[:,0]
    out["d_early_late_reseal"]=(early*broken*late)[:,0]
    out["d_early_clean"]=(early*(1-broken))[:,0]
    out["d_late_reseal"]=(late*broken)[:,0]
    out["d_one_price"]=one[:,0]
    out["d_reopen_per_hour"]=op[:,0]*60/np.maximum(240-ft[:,0],5)
    out["d_span_per_break"]=data["span_min"][:,0]/np.maximum(op[:,0],1)
    out["d_span_share"]=data["span_min"][:,0]/np.maximum(240-ft[:,0],5)
    out["path_early_count"]=summarize(early)
    out["path_auction_count"]=summarize(auction)
    out["path_one_price_count"]=summarize(one)
    out["path_broken_days"]=summarize(broken)
    out["path_break_count"]=summarize(op)
    out["path_total_span"]=summarize(data["span_min"])
    out["path_total_turnover"]=summarize(data["turnover"])
    out["path_late_reseal_count"]=summarize(late*broken)
    out["path_gap_mean"]=summarize(data["gap"])/stage
    out["path_lowest_pullback"]=np.where(good_path,np.where(streak_position,pull[:,:3],0).min(axis=1),np.nan)
    out["path_turnover_range"]=np.where(good_path,np.where(streak_position,data["turnover"],-np.inf).max(axis=1)-
                                     np.where(streak_position,data["turnover"],np.inf).min(axis=1),np.nan)
    out["path_seal_floor"]=np.where(good_path,np.where(streak_position,data["seal_log"],np.inf).min(axis=1),np.nan)
    # Count all adverse transitions, including the middle board of a three-board streak.
    for f,sign in (("seal_log",-1),("last_min",1),("gap",-1),("open_count",1)):
        step=(data[f][:,:2]-data[f][:,1:])*sign
        out["path_worse_steps_"+f]=np.where(good_path,np.where(streak_position[:,1:],
                                      flag(step>0,step),0).sum(axis=1),np.nan)
    out["d_seal_vs_first_amount"]=np.log1p(np.where(good_path,at("fd_amount")[:,0]/
                                                     at("amount")[ix,stage-1],np.nan))
    out["d_amount_vs_path"]=np.where(good_path,at("amount")[:,0]/summarize(at("amount")),np.nan)
    out["d_congestion"]=out["d_turnover"]*out["d_span_share"]
    out["d_volume_pullback"]=np.maximum(out["d_log_volume_20"],0)*(-out["d_open_pullback"])
    out["path_weakening_seal_pressure"]=np.maximum(-out["delta_seal_log"],0)*np.maximum(out["delta_log_amount"],0)
    frame=pd.concat([names[KEY].reset_index(drop=True),pd.DataFrame(out).add_prefix("p_")],axis=1)
    quality=names.copy()
    quality["board_d"]=valid[:,0]
    quality["full_path"]=good_path
    quality["pre20"]=np.isfinite(out["pre_return_20"])
    quality["pre60"]=np.isfinite(out["pre_return_60"])
    quality["vwap"]=good_vwap[:,0]
    assert not np.isinf(frame.drop(columns=KEY).to_numpy()).any()
    return frame,quality


def lagged(a,days):
    """Aggregate matured outcomes by availability date, strictly before each D."""
    q=a.loc[a.graded,['label_available_date','stage','net']].copy()
    q['date']=q.label_available_date.astype(int)
    assert set(q.date)<=set(days)
    q=q.assign(n=1.,loss=(q.net<=0)*1.,tail=(q.net<=-.08+1e-12)*1.,ret=q.net.clip(-.20,.20))
    prior={'loss':.5,'tail':.2,'ret':0.}
    def sums(frame):
        v=frame.groupby('date')[['n',*prior]].sum().reindex(days,fill_value=0.)
        v.index.name='d'
        return v.shift(1,fill_value=0.)
    s=sums(q)
    def roll(frame,span):return frame.rolling(span,min_periods=1).sum()
    short,mid,long=(roll(s,n) for n in [5,20,60])
    stage={k:roll(sums(q[q.stage==k]),20) for k in (2,3)}
    z=pd.DataFrame(index=days)
    z.index.name='d'
    tiers={k:pd.DataFrame(index=days) for k in stage}
    for name,base in prior.items():
        p60=(long[name]+15*base)/(long.n+15)
        p20=(mid[name]+15*p60)/(mid.n+15)
        p5=(short[name]+10*p20)/(short.n+10)
        z[name+'_20']=p20
        z[name+'_5v20']=p5-p20
        z[name+'_20v60']=p20-p60
        for k,r in stage.items():
            tiers[k].index.name='d'
            tiers[k]['same_'+name]=(r[name]-r.n*p20)/(r.n+25)
    z['arrival']=np.log((short.n+4)/(mid.n/4+4))
    tiers=pd.concat([v.assign(stage=k) for k,v in tiers.items()]).reset_index()
    return a[['d','stage']].merge(z.reset_index(),on='d',how='left',validate='m:1').merge(
         tiers,on=['d','stage'],how='left',validate='m:1').drop(columns=['d','stage']).add_prefix('lag_')

def cross(X,a):
    """No future percentile transforms, venue changes, labels or test calibration."""
    def fraction(x):
        return x.where(a.ready).groupby(a.d).transform('mean')
    Z=pd.DataFrame(index=X.index)
    Z['locked_share']=fraction(X.locked)
    Z['late_share']=fraction(X.late)
    Z['leader_share']=fraction((a.stage==3).astype(float))
    Z['body_logseal']=fraction(X.logseal)
    Z['seal_rel']=X.logseal-Z.body_logseal
    Z['crowd']=np.log1p(X.m_peer_n)
    amt=a.amount.where(a.ready)
    wt=amt/amt.groupby(a.d).transform('sum')
    Z['cash_hhi']=wt.pow(2).groupby(a.d).transform('sum')
    Z['stock_cash_share']=wt
    Z['overheat']=Z.locked_share*Z.crowd
    Z['seal_crowded']=Z.crowd*Z.seal_rel
    Z['broken_crowded']=X.firstbreak*Z.crowd
    Z['crowd_tail']=Z.crowd*X.lag_tail_5v20
    Z['leader_tail']=(a.stage-2)*X.lag_tail_5v20
    Z['liquid_loss']=(X.turn-2)*X.lag_loss_5v20
    Z['seal_loss']=Z.seal_rel*X.lag_loss_5v20
    Z['break_decline']=X.firstbreak*(X.m_pos-.5)
    Z['break_crowd']=X.firstbreak*X.m_chain_broken
    Z['open_cold']=X.locked*X.m_chain_intra
    Z['gap_risk']=X.early*X.m_chain_drop
    Z['leader_reversal']=(a.stage-2)*X.m_chain_intra
    Z['climate_turn']=X.m_log_u_delta5*X.lag_tail_5v20
    Z['rebound']=(X.m_pos-.5)*X.lag_ret_20
    Z['turn_vs_crowd']=(X.turn-X.m_chain_turn)*(X.m_pos-.5)
    return Z.add_prefix('ctx_')
