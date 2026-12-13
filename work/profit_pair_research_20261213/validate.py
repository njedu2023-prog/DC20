"""Read no future label columns when checking the 2026 predictions."""

import pandas as pd

from predict import KEY, REQUIRED, apply_model, engineer


def run():
    a = pd.read_csv("panel.csv.gz", usecols=REQUIRED)
    a = a[(a.signal_date >= 20260101)].copy()
    li = pd.read_csv("archives/limits.csv")
    roster = pd.read_csv("archives/roster.csv")
    z = engineer(a.reset_index(drop=True), li)
    print(
        "incomplete rows", z.isna().any(axis=1).sum(), list(z.columns[z.isna().any()])
    )
    out = apply_model(a, li, roster, historical=True)
    excel = pd.read_csv("results/scores_2026.csv")
    k = KEY + ["old"]
    m = out.merge(excel, on=k, validate="one_to_one")
    assert len(out) == len(m) == len(excel)
    for c in ["gross", "downside"]:
        err = abs(m[c + "_x"] - m[c + "_y"]).max()
        print(c, "max_abs_error", err)
        assert err < 1e-10
        assert (m[c + "_skip_x"] == m[c + "_skip_y"]).all()
    for d in [20260105, 20260914, 20261204]:
        day = apply_model(
            a[a.signal_date == d].sample(frac=1, random_state=11),
            li[li.signal_date == d],
            roster,
            historical=True,
        )
        assert (
            day.gross.to_numpy() - out[out.signal_date == d].gross.to_numpy()
        ).__abs__().max() < 1e-10
    strict = apply_model(a[a.signal_date >= 20260914], li, roster)
    assert len(strict) == 110 and strict.status.eq("OK").all()
    try:
        apply_model(a[(a.signal_date == 20260914) & a.old.le(2)], li, roster)
    except ValueError as err:
        assert "exactly match" in str(err)
    else:
        raise AssertionError("Truncated roster accepted")
    bad = apply_model(
        a[a.signal_date == 20260914], li[li.signal_date != 20260914], roster
    )
    assert bad.status.eq("INCOMPLETE_KEEP_ORIGINAL").all()
    assert not bad[["gross_skip", "downside_skip"]].to_numpy().any()
    print("Verified truncated slate rejection and missing evidence fallback")
    print(
        "verified",
        len(m),
        "decisions",
        out.signal_date.nunique(),
        "days, including pending dates",
    )


if __name__ == "__main__":
    run()
