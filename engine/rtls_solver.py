"""2D position from anchor distances (numpy only, no scipy needed).

Gauss-Newton with Huber-style weights (robust to one bad range), Tag height z is known.
"""
import numpy as np


def solve_xy(anchors_xyz, d_m, z_tag, x0=None, iters=30):
    """anchors_xyz: N x 3 (m), d_m: N distances (m), z_tag: tag height (m).

    Returns (xy ndarray[2], rms_residual_m). Needs N >= 3 anchors not on one line.
    """
    a = np.asarray(anchors_xyz, dtype=float)
    d = np.asarray(d_m, dtype=float)
    if len(a) < 3:
        raise ValueError("need >= 3 anchors")
    # horizontal distance after removing the height difference
    dz = a[:, 2] - z_tag
    p = np.array(x0, dtype=float) if x0 is not None else a[:, :2].mean(axis=0)
    for _ in range(iters):
        diff = p - a[:, :2]
        est = np.sqrt((diff ** 2).sum(axis=1) + dz ** 2)
        est = np.maximum(est, 1e-6)
        r = est - d
        J = diff / est[:, None]
        # Huber weights (0.3 m threshold)
        w = np.where(np.abs(r) <= 0.3, 1.0, 0.3 / np.maximum(np.abs(r), 1e-9))
        W = np.sqrt(w)[:, None]
        step, *_ = np.linalg.lstsq(J * W, -(r * W[:, 0]), rcond=None)
        p = p + step
        if np.linalg.norm(step) < 1e-5:
            break
    diff = p - a[:, :2]
    r = np.sqrt((diff ** 2).sum(axis=1) + dz ** 2) - d
    return p, float(np.sqrt(np.mean(r ** 2)))


def geometry_ok(anchors_xyz, min_area_m2=0.5):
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
