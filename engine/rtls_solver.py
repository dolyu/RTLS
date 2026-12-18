"""2D position from anchor distances (numpy only, no scipy needed).

Gauss-Newton with Huber-style weights (robust to one bad range), Tag height z is known.
"""
import math

import numpy as np


def solve_xy(anchors_xyz, d_m, z_tag, x0=None, iters=30, huber_long_m=0.3, huber_short_m=0.3):
    """anchors_xyz: N x 3 (m), d_m: N distances (m), z_tag: tag height (m).

    Returns (xy ndarray[2], rms_residual_m). Needs N >= 3 anchors not on one line.
    Gauss-Newton on (x, y) with Huber weights (0.3 m). huber_long_m / huber_short_m: Huber threshold for a range
    longer / shorter than the geometry; NLOS only makes ranges longer, so a smaller huber_long_m (e.g. 0.1) distrusts
    multipath spikes sooner (2026-12-18 home replay: still tag with one spiking anchor, sd 3.1 -> 1.3 cm). Plain Python 2x2 normal equations:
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
            c = huber_long_m if r < 0 else huber_short_m  # r < 0: measured range longer than the geometry
            w = 1.0 if ar <= c else c / ar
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


def solve_xyz(anchors_xyz, d_m, z0, xy0=None, z_min=None, z_max=None, iters=40):
    """Optional 3D fix (solve_mode "3d"): Gauss-Newton on (x, y, z) with Huber weights (0.3 m).

    z0: start height (the configured tag height), kept inside [z_min, z_max] to avoid the mirror
    solution when anchors are (nearly) at one height. Returns (x, y, z, rms_m, vdop).
    vdop = sqrt(Q_zz) of (J^T J)^-1 at the solution: Z error ~= vdop x range error. Needs >= 4 anchors.
    """
    a = [(float(p[0]), float(p[1]), float(p[2])) for p in anchors_xyz]
    d = [float(v) for v in d_m]
    if len(a) < 4:
        raise ValueError("need >= 4 anchors for 3D")
    if xy0 is not None:
        px, py = float(xy0[0]), float(xy0[1])
    else:
        px, py = sum(p[0] for p in a) / len(a), sum(p[1] for p in a) / len(a)
    pz = float(z0)

    def clampz(z):
        if z_min is not None and z < z_min:
            return z_min
        if z_max is not None and z > z_max:
            return z_max
        return z

    def normal(weighted):
        m = [[0.0] * 3 for _ in range(3)]
        b = [0.0] * 3
        for (ax, ay, az), dd in zip(a, d):
            dx, dy, dz = px - ax, py - ay, pz - az
            est = max(math.sqrt(dx * dx + dy * dy + dz * dz), 1e-6)
            r = est - dd
            j = (dx / est, dy / est, dz / est)
            w = 1.0
            if weighted and abs(r) > 0.3:
                w = 0.3 / abs(r)
            for i in range(3):
                b[i] -= w * j[i] * r
                for k in range(3):
                    m[i][k] += w * j[i] * j[k]
        return m, b

    def inv3(m):
        (a11, a12, a13), (a21, a22, a23), (a31, a32, a33) = m
        det = a11 * (a22 * a33 - a23 * a32) - a12 * (a21 * a33 - a23 * a31) + a13 * (a21 * a32 - a22 * a31)
        if abs(det) < 1e-12:
            return None
        return [[(a22 * a33 - a23 * a32) / det, (a13 * a32 - a12 * a33) / det, (a12 * a23 - a13 * a22) / det],
                [(a23 * a31 - a21 * a33) / det, (a11 * a33 - a13 * a31) / det, (a13 * a21 - a11 * a23) / det],
                [(a21 * a32 - a22 * a31) / det, (a12 * a31 - a11 * a32) / det, (a11 * a22 - a12 * a21) / det]]

    for _ in range(iters):
        m, b = normal(True)
        q = inv3(m)
        if q is None:
            break
        s = [sum(q[i][k] * b[k] for k in range(3)) for i in range(3)]
        px += s[0]
        py += s[1]
        nz = clampz(pz + s[2])
        s[2] = nz - pz
        pz = nz
        if s[0] * s[0] + s[1] * s[1] + s[2] * s[2] < 1e-8:
            break
    sq = sum((math.sqrt((px - ax) ** 2 + (py - ay) ** 2 + (pz - az) ** 2) - dd) ** 2 for (ax, ay, az), dd in zip(a, d))
    q = inv3(normal(False)[0])
    vdop = math.sqrt(q[2][2]) if q and q[2][2] > 0 else float("inf")
    return px, py, pz, math.sqrt(sq / len(a)), vdop
