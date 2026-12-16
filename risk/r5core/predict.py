"""Numerical inference for the frozen 2026 roll_core. No estimator deserialization or refitting."""
import hashlib
import io
import json
import lzma
from functools import lru_cache
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
MODEL_SHA = '9af9086adc8bd2af3e6bcd65025a72b40336c406d97c95945fdcdc23ff9a132f'
PARTS = (
    'e765af8eb9175eb59b19da507a66e6b794ecf25cddd1eddd3e6bc8c7657c4ebe',
    'c79ff7baae356819b80d7c3f870acda04097a08162b354f52862dee84fcf206a',
    '9847f36cad32fcda609726b0c2293da20e0d1f1cd7bcf1fd3ca757694ef33800',
    '9a569d2049b46aecb4a45ff0fd29995f1294707056df67977f952c8cc2ac63ee',
    '75fa1f05615309f4fd65c90a278610c5076365570e835ec12f45e245040a7ca1',
)
CUTS = (0.3649903506362817, 0.48991768035335226, 0.6226459234955065, 0.7280782705447247)


@lru_cache(maxsize=1)
def model():
    pieces = [(HERE / f'core.{i:02}.bin').read_bytes() for i in range(len(PARTS))]
    if tuple(hashlib.sha256(p).hexdigest() for p in pieces) != PARTS:
        raise ValueError('R5 model part mismatch')
    raw = b''.join(pieces)
    if hashlib.sha256(raw).hexdigest() != MODEL_SHA:
        raise ValueError('R5 numerical artifact digest')
    with np.load(io.BytesIO(lzma.decompress(raw)), allow_pickle=False) as z:
        arrays = {k: z[k] for k in z.files}
    meta = json.loads(arrays.pop('meta').tobytes())
    if tuple(meta['cuts']) != CUTS or arrays['weights'].shape != (84,):
        raise ValueError('R5 parameters')
    return meta, arrays


def _cdf(ref, v):
    hi = np.searchsorted(ref, v, side='right')
    lo = np.searchsorted(ref, v, side='left')
    return (hi + lo) / (2. * len(ref))


def _ensemble(x, spec, a, k):
    """Preorder trees store leaf value or threshold and relative child offsets."""
    et = spec['kind'] == 'et'
    # ExtraTreesRegressor predicts on float32 inputs, hist gradient boosting uses float64.
    if et:
        x = x.astype(np.float32)
    values, feature, left, right, heads = (a[k + '_' + s] for s in ('values', 'feat', 'left', 'right', 'heads'))
    positions = np.broadcast_to(heads, (len(x), len(heads))).copy()
    rows = np.arange(len(x))[:, None]
    for _ in range(12):
        cols = feature[positions]
        if (cols < 0).all():
            break
        positions += np.where(x[rows, cols] <= values[positions], left[positions], right[positions])
    else:
        raise ValueError('R5 tree depth')
    # Preserve the original order of summation, including ties in the empirical CDF.
    sums = np.full(len(x), float(spec['bias']))
    for v in values[positions].T:
        sums += v
    return sums / len(heads) if et else sums


def infer(frame):
    meta, a = model()
    if (frame.empty or not frame.columns.is_unique or set(frame) != set(meta['columns'])
            or frame[meta['required']].isna().any().any()):
        raise ValueError('R5 input matrix')
    x = frame[meta['columns']].to_numpy(dtype=float)
    if np.isinf(x).any():
        raise ValueError('R5 nonfinite input')
    p = {}
    for name, spec in meta['models'].items():
        z = x[:, spec['cols']]
        z = np.where(np.isnan(z), a[name + '_imp'], z)
        if spec['kind'] == 'linear':
            lo, hi, mean, scale, coef = a[name + '_linear']
            z = (np.clip(z, lo, hi) - mean) / scale
            value = z @ coef + spec['bias']
        else:
            value = _ensemble(z, spec, a, name)
        p[name] = _cdf(a[name + '_ref'], value)
    p['eco_blend'] = _cdf(a['eco_ref'], np.mean([p[k] for k in meta['eco']], axis=0))
    raw = np.column_stack([p[k] for k in meta['forecasts']]) - .5
    aux = frame[meta['scales']].to_numpy(dtype=float)
    residual = np.clip((aux - a['med']) / a['dev'], -3, 3)
    z = np.column_stack((raw, np.nan_to_num(residual, nan=0.) / 3.))
    score = .5 + z @ a['weights']
    if not np.isfinite(score).all():
        raise ValueError('R5 nonfinite output')
    return score, np.searchsorted(CUTS, score, side='right') + 1

