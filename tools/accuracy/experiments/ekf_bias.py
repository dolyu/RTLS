"""Offline: range-domain EKF (CV model, per-anchor NIS gate) vs current engine (kalman + LOO) with 1 s median, both at 1 Hz.
run from crois-rtls: python ekf_compare.py SCRATCH"""
import json, math, statistics as st, sys, types, datetime as dt
m = types.ModuleType("paho"); m.mqtt = types.ModuleType("paho.mqtt"); m.mqtt.client = types.ModuleType("paho.mqtt.client")
sys.modules.update({"paho": m, "paho.mqtt": m.mqtt, "paho.mqtt.client": m.mqtt.client})
sys.path.insert(0, "engine"); import engine as E
from rtls_solver import solve_xy
D = sys.argv[1]
A = {"A0": (0, 0, 1.5), "A1": (3.15, 0, 1.5), "A2": (0, 4.5, 1.5), "A3": (3.15, 4.5, 1.5)}; K = sorted(A); OFF = -0.6
u = lambda h, mi, s: int(dt.datetime(2026, 12, 18, h, mi, s, tzinfo=dt.timezone.utc).timestamp() * 1000)
SETS = [  # name, file, tag z, kind, truth, window
    ("still now01 (A1 jumpy)", "now01.txt", .76, "still", None, None),
    ("still (0.4,0)", "still_home_P040.txt", 1.0, "still", (0.4, 0.0), None),
    ("still (2.8,4.0)", "still_home_A3_h076.txt", .76, "still", (2.8, 4.0), None),
    ("still centre floor", "still_home_center.txt", 0.0, "still", (1.575, 2.25), None),
    ("walk01 y=3 (A1 jumpy)", "walk01.txt", .76, "walk", 3.0, (u(11, 15, 30), u(11, 16, 13))),
    ("walk02 y=3 (pi02 fixed)", "walk02.txt", .76, "walk", 3.0, (u(11, 32, 42), u(11, 33, 18))),
]

def cycles(f, win):
    out = []
    for l in open(f"{D}/{f}", encoding="utf-8"):
        p = l.split(" ", 2)
        if p[1] != "rtls/v1/anchor/A0/range": continue
        o = json.loads(p[2])
        if o.get("tag_id") != "R1": continue
        if win and not (win[0] <= o["rx_ts_ms"] <= win[1]): continue
        out.append((o["rx_ts_ms"], o["range_seq"], o["ranges_m"]))
    return out

def engine_1hz(cyc, z):
    cfg = json.load(open("" + D + "/engine.json.pi01-20261218-before-home"))
    cfg["range_offset_m_by_anchor"] = {}; cfg["anchors"] = {k: list(v) for k, v in A.items()}; cfg["tag_height"] = {"R1": z}
    cfg["output_median"] = {"enabled": True, "window_ms": 1000, "source": "filtered"}
    msgs = []
    class C:
        def publish(s, t, p, qos=0): msgs.append(json.loads(p))
    e = E.Engine(cfg, C()); T = [0]; E.now_ms = lambda: T[0]; nxt = None
    for ts, seq, r in cyc:
        T[0] = ts
        e.solve(("R1", seq), {"ts": ts, "ranges": {k: [v] for k, v in r.items()}, "src": {"A0"}})
        if nxt is None: nxt = ts + 1000
        if ts >= nxt: e.publish_all(); nxt += 1000
    return [(mm["ts_ms"], mm["x_m"], mm["y_m"]) for mm in msgs if mm["x_m"] is not None]

def ekf(cyc, z, q=1.0, sr=0.10, gate=3.0, median=True, qb=0.01):
    n = 5; x = None; tl = None; rej = {k: 0 for k in K}; est = []; out = []; nxt = None; stats = [0, 0]
    for ts, seq, r in cyc:
        rr = {k: v + OFF for k, v in r.items() if k in A and v}
        if x is None:
            if len(rr) < 3: continue
            xy, _ = solve_xy([A[k] for k in rr], list(rr.values()), z)
            x = [float(xy[0]), float(xy[1]), 0.0, 0.0, 0.0]
            P = [[0.0] * n for _ in range(n)]; P[0][0] = P[1][1] = .1; P[2][2] = P[3][3] = 1.0; P[4][4] = 0.25; tl = ts
        dtt = max(ts - tl, 1) / 1000; tl = ts
        F = [[1 if i == j else 0 for j in range(n)] for i in range(n)]; F[0][2] = F[1][3] = dtt
        x = [x[0] + dtt * x[2], x[1] + dtt * x[3], x[2], x[3], x[4]]
        FP = [[sum(F[i][k] * P[k][j] for k in range(n)) for j in range(n)] for i in range(n)]
        P = [[sum(FP[i][k] * F[j][k] for k in range(n)) for j in range(n)] for i in range(n)]
        a, b, c = q * dtt ** 4 / 4, q * dtt ** 3 / 2, q * dtt ** 2
        for i in (0, 1): P[i][i] += a; P[i][i + 2] += b; P[i + 2][i] += b; P[i + 2][i + 2] += c
        P[4][4] += qb * qb * dtt
        for k, zk in rr.items():
            ax, ay, az = A[k]; dx, dy = x[0] - ax, x[1] - ay
            h = math.sqrt(dx * dx + dy * dy + (az - z) ** 2); H = [dx / h, dy / h, 0, 0, 1]
            PH = [sum(P[i][j] * H[j] for j in range(n)) for i in range(n)]
            S = sum(H[i] * PH[i] for i in range(n)) + sr * sr; nu = zk - (h + x[4]); stats[1] += 1
            if nu * nu / S > gate * gate:
                rej[k] += 1; stats[0] += 1
                if rej[k] < 12: continue
            rej[k] = 0
            Kg = [PH[i] / S for i in range(n)]
            x = [x[i] + Kg[i] * nu for i in range(n)]
            P = [[P[i][j] - Kg[i] * PH[j] for j in range(n)] for i in range(n)]
        est.append((ts, x[0], x[1]))
        if nxt is None: nxt = ts + 1000
        if ts >= nxt:
            w = [p for p in est if ts - p[0] <= 1000]
            out.append((ts, st.median(p[1] for p in w), st.median(p[2] for p in w)) if median else (ts, x[0], x[1])); nxt += 1000
    return out, stats

def metrics(P, kind, truth):
    xs, ys = [p[1] for p in P], [p[2] for p in P]
    steps = [math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(P, P[1:])]
    if kind == "still":
        mx, my = truth or (st.median(xs), st.median(ys))
        bias = math.hypot(st.mean(xs) - mx, st.mean(ys) - my) if truth else float("nan")
        return f"bias {100*bias:5.1f}  sd {100*st.pstdev(xs):4.1f}/{100*st.pstdev(ys):4.1f}  step max {100*max(steps):5.1f}  >10cm {sum(s > .1 for s in steps):2d}  >20cm {sum(s > .2 for s in steps):2d}"
    dy = [abs(b[2] - a[2]) for a, b in zip(P, P[1:])]; e = sorted(abs(y - truth) for y in ys)
    return (f"side/s med {100*st.median(dy):4.1f} max {100*max(dy):5.1f} >10cm {sum(d > .1 for d in dy):2d} | cross med {100*e[len(e)//2]:4.1f} 95% {100*e[int(.95*len(e))]:4.1f}"
            f" | x {min(xs):.2f}..{max(xs):.2f}")

for name, f, z, kind, truth, win in SETS:
    cyc = cycles(f, win); print(f"== {name}  ({len(cyc)} cycles)")
    print(f"  engine kalman+LOO+median1s : {metrics(engine_1hz(cyc, z), kind, truth)}")
    for q, sr, g, med in ((1.0, .10, 3.0, True), (0.3, .10, 3.0, True), (1.0, .15, 3.0, True), (0.3, .15, 2.5, True)):
        P, s = ekf(cyc, z, q, sr, g, med)
        print(f"  ekf+bias q{q} sr{sr} g{g} {'med' if med else 'raw'} rej {100*s[0]/max(1,s[1]):4.1f}% : {metrics(P, kind, truth)}")
