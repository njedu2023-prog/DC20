"""DC20 D-only offline inference. No broker, publication or network access."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier, CatBoostRegressor

from train import FEATS, KEY, PATHS, engineer

REQUIRED = KEY + FEATS + ["d_close", "d_open", "d_low", "d_high", "d_volume", "old"]


def export_bundle(box, thresholds, target=Path("frozen")):
    """Export native models, with non-pickle arrays for the forest."""
    target.mkdir(exist_ok=True)
    for k in ("edge", "fill", "pay", "tail"):
        box[k]["model"].save_model(str(target / (k + ".cbm")))
    trees = box["forest"]["model"].estimators_
    data = []
    for estimator in trees:
        t = estimator.tree_
        data.append(
            np.column_stack(
                (
                    t.children_left,
                    t.children_right,
                    t.feature,
                    t.threshold,
                    t.value.ravel(),
                    t.missing_go_to_left,
                )
            )
        )
    np.savez_compressed(target / "forest.npz", *data)
    meta = {
        "training_label_cutoff": 20251231,
        "cols": box["edge"]["cols"],
        "cuts": thresholds,
        "research_only": True,
    }
    (target / "config.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))


def apply_model(panel, pathdata, roster, target=Path("frozen"), historical=False):
    """The entire eligible D cohort is needed for cross-sectional context."""
    cfg = json.loads((target / "config.json").read_text())
    x = panel[REQUIRED].copy().reset_index(drop=True)
    # Read the reference separately from the full daily eligible ranking.
    # Checking just the two visible rows cannot detect a truncated universe.
    cols = KEY + ["old"]
    expected = roster.loc[roster.signal_date.isin(x.signal_date), cols]
    observed = x[cols].merge(
        expected, on=cols, how="outer", indicator=True, validate="one_to_one"
    )
    if not observed["_merge"].eq("both").all():
        raise ValueError("D cohort must exactly match the complete eligible roster")
    if x.empty or x.duplicated(KEY).any() or x.duplicated(["signal_date", "old"]).any():
        raise ValueError("Missing cohort or duplicate D, stock or rank")
    if (
        x.old.isna().any()
        or not x.groupby("signal_date")
        .old.apply(lambda s: sorted(s) == list(range(1, len(s) + 1)))
        .all()
    ):
        raise ValueError("Provide all eligible ranks, with no gaps")
    if (x.signal_date < 20260101).any():
        raise ValueError("Frozen fit is for dates after 2025 only")
    pathdata = pathdata[KEY + PATHS].copy()
    z = engineer(x, pathdata)[cfg["cols"]]
    incomplete = ~np.isfinite(z).all(axis=1)
    use_baseline = incomplete.groupby(x.signal_date).transform("any") & (not historical)
    preds = {}
    for k in ("edge", "fill", "pay", "tail"):
        m = CatBoostClassifier() if k == "fill" else CatBoostRegressor()
        m.load_model(str(target / (k + ".cbm")))
        preds[k] = m.predict_proba(z)[:, 1] if k == "fill" else m.predict(z).ravel()
    with np.load(target / "forest.npz", allow_pickle=False) as f:
        features = z.to_numpy(dtype=np.float32)
        tot = np.zeros(len(z))
        for name in f.files:
            tree = f[name]
            pos = np.zeros(len(z), dtype=int)
            while True:
                active = np.flatnonzero(tree[pos, 0] >= 0)
                if len(active) == 0:
                    break
                node = tree[pos[active]]
                values = features[active, node[:, 2].astype(int)]
                left = np.where(
                    np.isnan(values), node[:, 5].astype(bool), values <= node[:, 3]
                )
                pos[active] = np.where(left, node[:, 0], node[:, 1]).astype(int)
            tot += tree[pos, 4]
        preds["forest"] = tot / len(f.files)
    out = x[KEY + ["old"]].copy()
    out["gross"] = (
        0.5 * preds["edge"]
        + 0.25 * preds["forest"]
        + 0.25 * preds["fill"] * preds["pay"]
    )
    out["downside"] = preds["tail"]
    out["status"] = np.where(
        use_baseline,
        "INCOMPLETE_KEEP_ORIGINAL",
        np.where(incomplete, "HISTORICAL_MISSING", "OK"),
    )
    for k in ("gross", "downside"):
        out.loc[use_baseline, k] = np.nan
        out[k + "_cut"] = out.old.map({int(i): v for i, v in cfg["cuts"][k].items()})
        out[k + "_skip"] = out[k] < out[k + "_cut"]
    return out[out.old.isin([1, 2])].sort_values(["signal_date", "old"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Offline D-only validation of two simulated ranks"
    )
    p.add_argument("cohorts")
    p.add_argument("limits")
    p.add_argument("roster")
    p.add_argument("output")
    args = p.parse_args()
    out = apply_model(
        pd.read_csv(args.cohorts), pd.read_csv(args.limits), pd.read_csv(args.roster)
    )
    out.to_csv(args.output, index=False)
