"""Build the auditable, offline DC20 risk research dataset. No downloads or DC20 writes."""
import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

OUT = Path(__file__).resolve().parents[1]
ROOT = OUT.parent
SRC = ROOT / 'research/dc20_1213'
ARCHIVE = ROOT / 'repo-forward-fix-20260830/data'
HASHES = {}
KEY = ['d', 'code']
CUTOFF = 20261215


def read(path):
    HASHES[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return pd.read_csv(path, low_memory=False)


def restore_membership(old):
    """Replicate replay.py's early ranking before its profitability-eligibility filter."""
    ridge = SRC / 'ridge.json'
    HASHES[str(ridge.relative_to(ROOT))] = hashlib.sha256(ridge.read_bytes()).hexdigest()
    cols = json.loads(ridge.read_text())['features'][3:22] + [
        'gap_open', 'high_low_range', 'five_year_price_log', 'five_year_recent_limit_up_count']
    early = pd.concat([read(SRC / 'audit/early.csv'),
                       read(ARCHIVE / 'decision_three_engines/five_year_supervised_ledger.csv.gz')],
                      ignore_index=True)
    early = early[early.signal_date.between(20210101, 20221110)].sort_values(['signal_date','ts_code']).copy()
    early['stage_2'] = early.stage.eq(2) * 1.
    early['stage_3'] = early.stage.eq(3) * 1.
    early['promo'] = early.gap_open.fillna(0) - .01 * early.volume_ratio.fillna(1)
    for date, sub in early.groupby(early.signal_date // 100):
        past = early[(early.buy_date < date * 100) & early.promotion_hit.notna()]
        if len(past) >= 350:
            learner = HistGradientBoostingClassifier(max_iter=60, max_leaf_nodes=7,
                                                      l2_regularization=7, random_state=7)
            learner.fit(past[cols], past.promotion_hit)
            early.loc[sub.index,'promo'] = learner.predict_proba(sub[cols])[:,1]
    early['promotion_rank'] = early.groupby('signal_date').promo.rank(ascending=False, method='first')
    early['source'] = '早期重建'
    bridge = read(SRC / 'archives/bridge.csv')
    bridge['source'] = '过渡回放'
    early = early[early.promotion_rank <= 10].rename(columns={'buy_date':'exec_date'})
    restored = pd.concat([early, bridge], ignore_index=True).rename(
        columns={'signal_date':'d', 'ts_code':'code', 'exec_date':'t'})
    subset = old[old.source.isin(['早期重建','过渡回放'])]
    match = restored.merge(subset[KEY+['promotion_rank']], on=KEY, how='left',
                           validate='1:1', suffixes=('','_original'))
    existing = match[match.promotion_rank_original.notna()]
    # Never override an archived rank or fill gaps on any conflicted day.
    bad = set(existing.loc[existing.promotion_rank.ne(existing.promotion_rank_original),'d'])
    bad.update(subset.merge(restored[KEY],on=KEY,how='left',indicator=True).query('_merge=="left_only"').d)
    print('Conflicting early D dates, original only:',sorted(bad))
    missing = match[match.promotion_rank_original.isna() & ~match.d.isin(bad)].copy()
    missing['label_status'] = 'MISSING_COUNTERFACTUAL_LABEL'
    return missing[KEY + ['t','promotion_rank','stage','focus_pool_size','source',
                          'ret_10d','volatility_20d','volume_ratio','label_status']]


def historical():
    panel = read(SRC / 'panel.csv.gz').rename(
        columns={'signal_date':'d','ts_code':'code','exec_date':'t'})
    old = panel[panel.d < 20260914].copy()
    old['stage'] = old.stage_3 + 2
    return pd.concat([old, restore_membership(old)], ignore_index=True)


def prepare():
    old = historical()
    new = read(ROOT / 'risk_top10_1216/recent.csv')
    new['source'] = '正式名单'
    new['entry_price_source'] = 'OFFICIAL_AUCTION_RULES'
    cols = KEY + ['t','source','promotion_rank','stage','focus_pool_size','ret_10d',
                  'volatility_20d','volume_ratio','label_status','entry_price_source',
                  'label_available_date','actual_exit_date','slot_net_return']
    panel = pd.concat([old[cols+['entry_price']],new[cols]],ignore_index=True)
    panel = panel.sort_values(['d','promotion_rank']).reset_index(drop=True)
    assert panel.promotion_rank.between(1,10).all() and not panel.duplicated(KEY).any()
    assert not panel.duplicated(['d','promotion_rank']).any()
    cal = read(ARCHIVE / 'market/trade_cal_sse.csv').query('is_open == 1').cal_date.tolist()
    nxt = dict(zip(cal,cal[1:]))
    assert panel.d.map(nxt).eq(panel.t).all()
    panel['t1'] = panel.t.map(nxt)
    stages = read(ROOT / 'risk_review_1216/stages.csv.gz')
    factors = ['first_time','last_time','open_times','seal','turnover_ratio','amount']
    prior = stages.groupby('t').intra.agg(['size','count','mean']).reset_index()
    prior = prior[prior['size'].eq(prior['count'])].set_index('t')['mean']
    panel['prior_intra'] = panel.d.map(prior)
    q = stages[KEY+['t','stage','op','close','preclose','down_limit']+factors]
    last = read(ROOT / 'investigation_1215/market/20261215/limit_list_d.csv').query('limit_type=="U"').copy()
    last['seal'] = last.fd_amount / last.amount
    last['t'] = nxt[CUTOFF]
    last = last.rename(columns={'trade_date':'d','ts_code':'code','limit_times':'stage'})
    q = pd.concat([q,last[KEY+['t','stage']+factors]],ignore_index=True).rename(
        columns={'stage':'quote_stage','op':'t_open','close':'t_close','preclose':'t_preclose','down_limit':'t_down_limit'})
    a = panel.merge(q,how='left',on=KEY+['t'],validate='1:1')
    a['quote_ok'] = a.stage.eq(a.quote_stage).astype(int)
    a.loc[a.quote_ok.eq(0),factors] = np.nan
    trades = read(ROOT/'risk_review_1216/loss_agent/decomposition.csv').rename(columns={'D':'d','T':'t'})
    a = a.merge(trades[KEY+['t','exit','buy','close_T','exit_price','net_pct']],
                on=KEY+['t'],how='left',validate='1:1')
    checked = a.buy.notna()
    assert checked.sum()==323 and a.loc[checked,'exit'].eq(a.loc[checked,'actual_exit_date']).all()
    assert a.loc[checked,'close_T'].eq(a.loc[checked,'t_close']).all()
    assert (a.loc[checked,'slot_net_return'] - a.loc[checked,'net_pct']/100).abs().max()<1e-8
    a.loc[checked,'entry_price'] = a.loc[checked,'buy']
    a.loc[checked,'slot_net_return'] = a.loc[checked,'net_pct']/100
    a = a.drop(columns=['buy','exit','close_T','net_pct'])
    done = a.label_status.str.startswith('SETTLED')
    no = a.label_status.str.startswith('NO_FILL')
    known = a.label_available_date.between(a.t,CUTOFF)
    a.loc[~done,'slot_net_return'] = np.nan
    a['excluded'] = (a.d.eq(20261020)&a.code.eq('002929.SZ')).astype(int)
    a.loc[a.excluded.eq(1),'slot_net_return'] = np.nan
    mature = done & known & a.slot_net_return.notna() & a.actual_exit_date.between(a.t1,a.label_available_date)
    # Historical adjusted exits reconstructed on the same price basis as the original research.
    old_closed = mature & a.d.lt(20260914)
    a.loc[old_closed,'exit_price'] = a.entry_price[old_closed]*(1.0045+a.slot_net_return[old_closed])
    a['R1'] = no.astype(float).where((no|done)&known)
    valid_t = a.t_open.gt(0)&a.t_close.gt(0)&a.t.le(CUTOFF)
    a['R2'] = (a.t_close/a.t_open<=.95+1e-12).astype(float).where(valid_t)
    a['R3'] = (a.slot_net_return<=-.08+1e-12).astype(float).where(mature)
    a['R4'] = (a.exit_price/a.t_close<=.95+1e-12).astype(float).where(
        mature&valid_t&a.exit_price.gt(0)&a.entry_price.eq(a.t_open))
    a['event'] = a.d
    prior_d = a[['d','code','stage','t']].query('stage==2').set_index(['t','code']).d
    a['event'] = pd.Series(prior_d.reindex(pd.MultiIndex.from_frame(a[KEY])).to_numpy()).where(
        a.stage.eq(3)).fillna(a.d)
    for col in ['d','t','t1','stage','promotion_rank','focus_pool_size','event',
                'label_available_date','actual_exit_date','R1','R2','R3','R4']:
        a[col] = a[col].astype('Int64')
    official = a[a.d>=20260914]
    assert len(official)==514 and official.quote_ok.sum()==514
    assert official[['R1','R2','R3','R4']].count().tolist()==[450,508,323,323]
    assert official[['R1','R2','R3']].sum().tolist()==[126,117,93]
    a.to_csv(OUT/'history.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    with sqlite3.connect(OUT/'history.sqlite') as db:
        a.to_sql('risk_history',db,index=False,if_exists='replace')
        db.execute('CREATE UNIQUE INDEX d_code ON risk_history(d,code)')
        db.execute('CREATE UNIQUE INDEX d_rank ON risk_history(d,promotion_rank)')
    (OUT/'sources.json').write_text(json.dumps(HASHES,ensure_ascii=False,indent=2)+'\n')
    print(a.groupby('source').agg({'d':['nunique','size'],'quote_ok':'sum','R1':'count','R2':'count','R3':'count','R4':'count'}))
    print(official[['R1','R2','R3','R4']].sum())


if __name__ == '__main__':
    prepare()
