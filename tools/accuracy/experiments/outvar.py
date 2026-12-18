"""Offline replay of R1 range rounds through the engine with outside-anchor variants (A base, B residual/HDOP-adaptive Kalman,
C B + speed limit outside, D aggressive leave-one-out outside). python outvar.py ENGINE_DIR RANGES ENGINE_JSON LAYOUT_JSON"""
import json, sys, types, math, statistics as st, bisect, copy
for n in ("paho", "paho.mqtt", "paho.mqtt.client"): sys.modules[n] = types.ModuleType(n)
sys.path.insert(0, sys.argv[1]); import engine as E
base = json.load(open(sys.argv[3], encoding="utf-8")); lay = json.load(open(sys.argv[4], encoding="utf-8"))
for k in E.LAYOUT_KEYS:
    if k in lay: base[k] = lay[k]
AX = [a[0] for a in base["anchors"].values()]; AY = [a[1] for a in base["anchors"].values()]
X0, X1, Y0, Y1 = min(AX), max(AX), min(AY), max(AY)
def outd(x, y): return max(X0 - x, x - X1, Y0 - y, y - Y1)
# rounds: first line per range_seq within 1 s
rounds, last = [], {}
for l in open(sys.argv[2], encoding="utf-8"):
    o = json.loads(l)
    if o.get("tag_id") != "R1": continue
    s, t = o["range_seq"], o["rx_ts_ms"]
    if s in last and abs(t - last[s]) < 1000: continue
    last[s] = t; rounds.append(o)
rounds.sort(key=lambda o: o["rx_ts_ms"])
orig_solve_xy = E.solve_xy
STASH = {}
def solve_xy_wrap(axyz, d, z, *a, **k):
    if "args" not in STASH: STASH["args"] = (axyz, d, z)
    return orig_solve_xy(axyz, d, z, *a, **k)
E.solve_xy = solve_xy_wrap

class V(E.Engine):
    mode = "A"
    def solve(self, key, g):
        STASH.clear()
        r = self.robot(key[0]); lv = r.last_valid
        if self.mode == "D":
            out = lv is not None and outd(lv["x_m"], lv["y_m"]) > 0
            self.cfg["outlier_leave_one_out"] = ({"enabled": True, "try_above_residual_m": 0.10, "improve_ratio": 0.7} if out else self.lo0)
        return super().solve(key, g)
    def smooth(self, r, ts, x, y):
        if self.mode in ("B", "C") and "args" in STASH:
            axyz, d, z = STASH["args"]
            rs = [math.dist((x, y, z), a) - di for a, di in zip(axyz, d)]
            rms = math.sqrt(sum(e * e for e in rs) / len(rs))
            H = [((x - a[0]) / max(1e-6, math.dist((x, y, z), a)), (y - a[1]) / max(1e-6, math.dist((x, y, z), a))) for a in axyz]
            a11 = sum(h[0] ** 2 for h in H); a22 = sum(h[1] ** 2 for h in H); a12 = sum(h[0] * h[1] for h in H)
            det = a11 * a22 - a12 * a12; hdop = math.sqrt((a11 + a22) / det) if det > 1e-9 else 9
            kc = dict(self.cfg["position_filter"]["kalman"])
            f = max(1.0, hdop / 1.1, rms / 0.15)
            kc["meas_sd_m"] = kc.get("meas_sd_m", 0.1) * f
            fx, fy = self.kalman_xy(r, ts, x, y, kc)
            r.raw_hist.append((ts, x, y))
        else:
            fx, fy = super().smooth(r, ts, x, y)
        if self.mode == "C":
            p = getattr(r, "_cprev", None)
            if p and outd(fx, fy) > 0 and ts - p[0] < 1000:
                lim = 1.5 * max(ts - p[0], 1) / 1000 + 0.02
                dd = math.hypot(fx - p[1], fy - p[2])
                if dd > lim: fx, fy = p[1] + (fx - p[1]) * lim / dd, p[2] + (fy - p[2]) * lim / dd
            r._cprev = (ts, fx, fy)
        return fx, fy

def run(mode):
    cfg = copy.deepcopy(base)
    class C:
        def __init__(s): s.m = []
        def publish(s, t, p, qos=0, retain=False): s.m.append(json.loads(p))
    c = C(); e = V(cfg, c); e.mode = mode; e.lo0 = cfg.get("outlier_leave_one_out", {})
    T = [0]; E.now_ms = lambda: T[0]; nxt = None
    for o in rounds:
        ts = o["rx_ts_ms"]; T[0] = ts
        e.solve(("R1", o["range_seq"]), {"ts": ts, "ranges": {k: [v] for k, v in o["ranges_m"].items() if v}, "src": {o["anchor_id"]}})
        if nxt is None: nxt = ts + 200
        while ts >= nxt:
            e.publish_state(e.robot("R1")); nxt += 200
    return [(m["ts_ms"], m["x_m"], m["y_m"]) for m in c.m if m.get("x_m") is not None]

res = {m: run(m) for m in "ABCD"}
A = res["A"]; ta = [p[0] for p in A]
def lab(P):
    ts = [p[0] for p in P]; L = []
    for p in P:
        if outd(p[1], p[2]) > 0: L.append("out"); continue
        a = P[bisect.bisect_left(ts, p[0] - 1000)]; b = P[min(len(P) - 1, bisect.bisect_right(ts, p[0] + 1000) - 1)]
        L.append("move" if math.hypot(b[1] - a[1], b[2] - a[2]) > 0.15 else "still")
    return L
LA = lab(A)  # zones from the base run so every variant is scored on the same time spans
zone = {p[0]: l for p, l in zip(A, LA)}
print(f"rounds {len(rounds)}, publishes {len(A)}, base zones: " + ", ".join(f"{z} {sum(l == z for l in LA) / 5:.0f} s" for z in ("still", "move", "out")))
print("var | out jumps>30cm | out max 1s move | in-still sd cm (x/y) | in-move mean diff vs A cm")
for m, P in res.items():
    Z = [zone.get(p[0]) for p in P]
    j = sum(1 for a, b, z in zip(P, P[1:], Z[1:]) if z == "out" and math.hypot(b[1] - a[1], b[2] - a[2]) > 0.30)
    j5 = sum(1 for a, b, z in zip(P, P[1:], Z[1:]) if z == "out" and math.hypot(b[1] - a[1], b[2] - a[2]) > 0.50)
    ts = [p[0] for p in P]
    mx = max((math.hypot(P[i + 5][1] - P[i][1], P[i + 5][2] - P[i][2]) for i in range(len(P) - 5) if Z[i] == "out" and Z[i + 5] == "out"), default=0)
    still = [p for p, z in zip(P, Z) if z == "still"]
    sx = 100 * st.pstdev([p[1] for p in still]) if len(still) > 2 else float("nan")
    # still sd over the whole still set mixes spots: use per-second deviations from a 5 s rolling median instead
    dev = []
    for i, p in enumerate(P):
        if Z[i] != "still": continue
        w = [q for q in P[max(0, i - 12):i + 13] if zone.get(q[0]) == "still"]
        dev.append((p[1] - st.median(q[1] for q in w), p[2] - st.median(q[2] for q in w)))
    sdx = 100 * st.pstdev([d[0] for d in dev]) if dev else float("nan"); sdy = 100 * st.pstdev([d[1] for d in dev]) if dev else float("nan")
    Ad = {p[0]: p for p in A}
    md = [math.hypot(p[1] - Ad[p[0]][1], p[2] - Ad[p[0]][2]) for p, z in zip(P, Z) if z == "move" and p[0] in Ad]
    print(f"{m}   | {j:4d} (>50cm {j5:3d}) | {100 * mx:5.0f} cm | {sdx:4.1f}/{sdy:4.1f} | {100 * st.mean(md) if md else 0:4.1f}")
