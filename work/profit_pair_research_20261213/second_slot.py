"""DC20 盈2双重确认，离线研究用。无网络、文件写入或正式发布入口。

2026 年固定模型的 D 日截面。输入使用 train.py 的预测列和全精度
fixed 原分数。complete 为同日每股工程特征是否完整，需用 engineer
结果判断。独立名册需包含日、代码、原排名及全精度原分数。cuts 使用
predict.py 导出的 config["cuts"]["gross"]。仅输出研究选择，不判断成交。

H 为原两名按各自历史门槛过滤。O 锁定原第一后用胜负概率组合重选第二。
R 仅允许原第三替换第二。RC 还须通过猎锋收益分确认。未通过时回到 H
的盈2，可能跳过。若 O 选中原第二，沿用 O 的动作。收益分和胜负组合分
均为研究排序量。RC 为看过样本后提出的探索假设。单独运行本文件自检。
"""

import numpy as np
import pandas as pd

KEY = ["signal_date", "ts_code"]
BASE = KEY + ["old", "fixed"]
INPUT = BASE + ["complete", "edge", "forest", "fill", "pay", "win", "risk"]


def decide(scored, roster, cuts):
    """Pass all eligible stocks for each D, with no T or outcome fields."""
    if scored.empty or not scored.columns.is_unique or not roster.columns.is_unique:
        raise ValueError("Expected a nonempty cohort with unique columns")
    x = scored[INPUT].sort_values(KEY).reset_index(drop=True)
    y = (
        roster.loc[roster.signal_date.isin(x.signal_date), BASE]
        .sort_values(KEY)
        .reset_index(drop=True)
    )
    if x.duplicated(KEY).any() or x[BASE].isna().any().any() or not x[BASE].equals(y):
        raise ValueError("Incomplete or inconsistent D roster")
    d = x.signal_date
    if not pd.api.types.is_integer_dtype(d) or not d.between(20260101, 20261231).all():
        raise ValueError("Only the 2026 model vintage is supported")
    dates = pd.to_datetime(d, format="%Y%m%d", errors="coerce")
    if (
        dates.isna().any()
        or dates.dt.weekday.ge(5).any()
        or not x.ts_code.str.fullmatch(r"[0-9]{6}\.(SZ|SH)").all()
    ):
        raise ValueError("Invalid D key")
    if (
        not np.isfinite(x.fixed).all()
        or not x.fixed.groupby(d).rank(method="first", ascending=False).eq(x.old).all()
        or x.old.max() > 10
    ):
        raise ValueError("Original scores and ranks disagree")
    if (
        not pd.api.types.is_bool_dtype(x.complete)
        or x.complete.isna().any()
        or not np.isfinite([cuts["1"], cuts["2"]]).all()
    ):
        raise ValueError("Missing completeness flag or thresholds")
    ok = x.complete.groupby(d).transform("all")
    for k in ["fill", "win", "risk", "edge", "pay", "forest"]:
        vals = x.loc[ok, k]
        if not np.isfinite(vals).all() or (
            k in ["fill", "win", "risk"] and not vals.between(0, 1).all()
        ):
            raise ValueError("Invalid prediction for " + k)
        x.loc[~ok, k] = 0

    def norm(z):
        g = z.groupby(d)
        return ((z - g.transform("mean")) / g.transform("std").clip(lower=1e-8)).fillna(
            0
        )

    payoff = 0.5 * x.edge + 0.25 * x.forest + 0.25 * x["fill"] * x.pay
    prob = x["fill"] * (x.win - 0.46 - 0.6 * (x.risk - 0.25))
    score = 0.75 * norm(x.fixed) + 0.25 * norm(prob)
    rows = []
    for day, g in x.groupby("signal_date"):
        indices = g.sort_values("old").index
        for slot, i in enumerate(indices[:2], 1):
            code = x.ts_code.at[i]
            h = code if not ok.at[i] or payoff.at[i] >= cuts[str(slot)] else ""
            o = r = rc = h
            reason = "KEEP_FIRST" if ok.at[i] else "FALLBACK_D"
            if ok.at[i] and slot == 2:
                j = score[g.index[g.old != 1]].idxmax()
                o = x.ts_code.at[j]
                if j == i:
                    r = rc = o
                    reason = "UNCHANGED" if h else "RESTORE_SECOND"
                elif x.old.at[j] != 3:
                    reason = "RANK_VETO"
                else:
                    r = o
                    if payoff.at[j] > payoff.at[i]:
                        rc = o
                        reason = "CONFIRMED_THIRD"
                    else:
                        reason = "PAYOFF_VETO"
            rows.append([day, slot, code, h, o, r, rc, reason])
    return pd.DataFrame(
        rows, columns=["signal_date", "slot", "original", "H", "O", "R", "RC", "reason"]
    )


def _self_test():
    fixture = pd.DataFrame(
        [
            [20260105, "000001.SZ", 1, 1.0, True, -0.05, 0, 1, 0, 0, 0],
            [20260105, "000002.SZ", 2, 0.02, True, 0.01, 0, 1, 0, 0.1, 0],
            [20260105, "000003.SZ", 3, 0.01, True, 0.02, 0, 1, 0, 0.9, 0],
            [20260105, "000004.SZ", 4, 0.00, True, 0.03, 0, 1, 0, 0.2, 0],
        ],
        columns=INPUT,
    )

    def run(t):
        return decide(t, fixture[BASE], {"1": 0.0, "2": 0.0})

    assert run(fixture.iloc[::-1]).RC.tolist() == ["", "000003.SZ"]
    assert run(fixture.assign(edge=0.0)).iloc[1].reason == "PAYOFF_VETO"
    assert run(fixture.assign(win=[0, 0.1, 0.2, 0.95])).iloc[1].RC == "000002.SZ"
    assert (
        run(fixture.assign(complete=[True, True, True, False])).RC.tolist()
        == fixture.ts_code[:2].tolist()
    )
    assert run(fixture.assign(edge=[0, -0.01, -0.02, 0])).RC.iloc[1] == ""
    assert (
        run(fixture.assign(edge=-0.01, win=[0, 0.9, 0.2, 0.1])).RC.iloc[1]
        == "000002.SZ"
    )
    single = fixture.iloc[:1]
    assert decide(single, single[BASE], {"1": 0.0, "2": 0.0}).slot.tolist() == [1]
    try:
        run(fixture.iloc[:2])
    except ValueError:
        return
    raise AssertionError("Truncated slate accepted")


if __name__ == "__main__":
    _self_test()
