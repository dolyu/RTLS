"""2D position from anchor distances (numpy only, no scipy needed).

Gauss-Newton with Huber-style weights (robust to one bad range), Tag height z is known.
"""
import math

import numpy as np


def solve_xy(anchors_xyz, d_m, z_tag, x0=None, iters=30):
    """anchors_xyz: N x 3 (m), d_m: N distances (m), z_tag: tag height (m).

    Returns (xy ndarray[2], rms_residual_m). Needs N >= 3 anchors not on one line.
    Gauss-Newton on (x, y) with Huber weights (0.3 m). Plain Python 2x2 normal equations:
    for 3-8 anchors this is ~50x faster than numpy small-array calls (Pi 4, 100 solves/s).
    """
    a = [(float(p[0]), float(p[1]), float(p[2])) for p in anchors_xyz]
    d = [float(v) for v in d_m]
    if len(a) < 3:
        raise ValueError("need >= 3 anchors")
    dz2 = [(az - z_tag) ** 2 for _, _, az in a]
    if x0 is not None:
        px, py = float(x0[0]), float(x0[1])
    else:
        px, py = sum(p[0] for p in a) / len(a), sum(p[1] for p in a) / len(a)
    for _ in range(iters):
        sxx = sxy = syy = bx = by = 0.0
        for (ax, ay, _), dd, z2 in zip(a, d, dz2):
            dx, dy = px - ax, py - ay
            est = max(math.sqrt(dx * dx + dy * dy + z2), 1e-6)
            r = est - dd
            jx, jy = dx / est, dy / est
            ar = abs(r)
            w = 1.0 if ar <= 0.3 else 0.3 / ar
            sxx += w * jx * jx
            sxy += w * jx * jy
            syy += w * jy * jy
            bx -= w * jx * r
            by -= w * jy * r
        det = sxx * syy - sxy * sxy
        if abs(det) < 1e-12:
            break
        stx = (syy * bx - sxy * by) / det
        sty = (sxx * by - sxy * bx) / det
        px += stx
        py += sty
        if stx * stx + sty * sty < 1e-8:  # 0.1 mm
            break
    sq = 0.0
    for (ax, ay, _), dd, z2 in zip(a, d, dz2):
        r = math.sqrt((px - ax) ** 2 + (py - ay) ** 2 + z2) - dd
        sq += r * r
    return np.array([px, py]), math.sqrt(sq / len(a))


def geometry_ok(anchors_xyz, min_area_m2=0.5):
    key = (tuple(tuple(map(float, p[:2])) for p in anchors_xyz), min_area_m2)
    v = _geom_cache.get(key)
    if v is None:
        v = _geom_cache[key] = _geometry_ok(anchors_xyz, min_area_m2)
    return v


_geom_cache = {}


def _geometry_ok(anchors_xyz, min_area_m2=0.5):
    """False if the used anchors are (nearly) on one line."""
    a = np.asarray(anchors_xyz, dtype=float)[:, :2]
    if len(a) < 3:
        return False
    best = 0.0
    for i in range(len(a)):
        for j in range(i + 1, len(a)):
            for k in range(j + 1, len(a)):
                v1, v2 = a[j] - a[i], a[k] - a[i]
                best = max(best, abs(v1[0] * v2[1] - v1[1] * v2[0]) / 2)
    return best >= min_area_m2
