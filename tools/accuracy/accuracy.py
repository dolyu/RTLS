"""Accuracy test for one tag: still error and slow-move (cross-track) error.

Capture (PC, via ssh to pi01; Ctrl+C or --sec to stop):
  python accuracy.py capture --tag R1 --sec 60 --out still_A.txt
Analyse:
  python accuracy.py still still_A.txt --true 2.00,1.50
  python accuracy.py line  move_AB.txt --from 0.5,0.5 --to 3.5,0.5
  python accuracy.py capture --tag R1 --sec 60 --ranges --out noise_A.txt   (+ raw anchor ranges)
  python accuracy.py noise noise_A.txt [noise_B.txt ...]                      (no ground truth; side by side)
    (walk the tag slowly along a taped straight line; error = distance from the line,
     plus how far the track starts/ends from the taped end points)
Uses the engine's published position (rtls/v1/robot/<tag>/state), valid fixes only.
"""
import argparse, json, math, statistics as st, subprocess, sys, time

def load(path, tag=None):
    out = []
    for l in open(path, encoding="utf-8"):
        p = l.rstrip("\n").split(" ", 2)
        if len(p) < 3 or not p[1].endswith("/state"):
            continue
        o = json.loads(p[2])
        if tag and o.get("tag_id") != tag:
            continue
        out.append(o)
    return out

def pct(v, q):
    v = sorted(v); return v[min(len(v) - 1, int(q * len(v)))]

def summary(states):
    v = [o for o in states if o.get("pos_valid") and not o.get("pos_stale")]
    g = {}
    for o in states:
        k = (o.get("quality") or {}).get("grade"); g[k] = g.get(k, 0) + 1
    print(f"states {len(states)}, valid {len(v)} ({100 * len(v) / max(1, len(states)):.1f}%), grade {g}")
    return v

def plot(path, v, true=None, line=None, r95=None):
    try:
        import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    except ImportError:
        return
    fig, ax = plt.subplots(figsize=(6, 6), dpi=120)
    ax.plot([o["x_m"] for o in v], [o["y_m"] for o in v], ".-" if line else ".", ms=3, lw=0.5, color="#0072B2", label="measured")
    if true:
        ax.plot(*true, "k+", ms=14, mew=2, label="true")
        if r95: ax.add_patch(plt.Circle(true, r95, fill=False, ls="--", color="#D55E00", label=f"95% = {100 * r95:.0f} cm"))
    if line:
        ax.plot([line[0][0], line[1][0]], [line[0][1], line[1][1]], "k-", lw=2, label="taped line")
    ax.set_aspect("equal"); ax.grid(alpha=.3); ax.legend(); ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
    fig.tight_layout(); fig.savefig(path); print(f"plot -> {path}")

def cmd_capture(a):
    cmd = ("set -a; . /etc/rtls/rtls.env; set +a; "
           f"timeout {a.sec} mosquitto_sub -h 127.0.0.1 -u \"$MQTT_USER\" -P \"$MQTT_PASS\" "
           f"-F '%U %t %p' -t rtls/v1/robot/{a.tag}/state"
           + (" -t 'rtls/v1/anchor/+/range'" if a.ranges else ""))
    print(f"capturing {a.tag} for {a.sec}s -> {a.out}")
    with open(a.out, "w", encoding="utf-8") as f:
        subprocess.run(["ssh", "-o", "BatchMode=yes", f"crois@{a.host}", cmd], stdout=f)
    print(f"{sum(1 for _ in open(a.out, encoding='utf-8'))} lines")

def cmd_still(a):
    tx, ty = map(float, a.true.split(","))
    v = summary(load(a.file, a.tag))
    if not v: return
    e = [math.hypot(o["x_m"] - tx, o["y_m"] - ty) for o in v]
    mx, my = st.mean(o["x_m"] for o in v), st.mean(o["y_m"] for o in v)
    print(f"mean position ({mx:.3f}, {my:.3f}) vs true ({tx}, {ty}): bias {100 * math.hypot(mx - tx, my - ty):.1f} cm "
          f"(dx {100 * (mx - tx):+.1f}, dy {100 * (my - ty):+.1f})")
    print(f"jitter sd x/y {100 * st.pstdev(o['x_m'] for o in v):.1f} / {100 * st.pstdev(o['y_m'] for o in v):.1f} cm")
    print(f"error to true: median {100 * st.median(e):.1f} cm, 95% {100 * pct(e, .95):.1f} cm, max {100 * max(e):.1f} cm")
    plot(a.file.rsplit(".", 1)[0] + "_still.png", v, true=(tx, ty), r95=pct(e, .95))

def cmd_line(a):
    (x0, y0), (x1, y1) = (map(float, a.frm.split(",")), map(float, a.to.split(",")))
    L = math.hypot(x1 - x0, y1 - y0); ux, uy = (x1 - x0) / L, (y1 - y0) / L
    v = summary(load(a.file, a.tag))
    if not v: return
    along = [(o["x_m"] - x0) * ux + (o["y_m"] - y0) * uy for o in v]
    cross = [abs(-(o["x_m"] - x0) * uy + (o["y_m"] - y0) * ux) for o in v]
    moving = [c for s, c in zip(along, cross) if -0.2 <= s <= L + 0.2]
    print(f"line length {L:.2f} m; track covers {min(along):.2f} .. {max(along):.2f} m along it")
    print(f"cross-track error (on the line segment, n={len(moving)}): median {100 * st.median(moving):.1f} cm, "
          f"95% {100 * pct(moving, .95):.1f} cm, max {100 * max(moving):.1f} cm")
    t = [(o["pos_ts_ms"] - v[0]["pos_ts_ms"]) / 1000 for o in v]
    jumps = sum(1 for p, q in zip(v, v[1:]) if math.hypot(q["x_m"] - p["x_m"], q["y_m"] - p["y_m"]) > 0.3)
    plot(a.file.rsplit(".", 1)[0] + "_line.png", v, line=((x0, y0), (x1, y1)))
    print(f"duration {t[-1]:.1f} s, mean speed {abs(along[-1] - along[0]) / max(t[-1], 0.1):.2f} m/s, frame jumps >0.3 m: {jumps}")

def load_ranges(path, tag):
    """anchor id -> own range_m list (raw, before engine offsets), from rtls/v1/anchor/<A>/range lines."""
    r = {}
    for l in open(path, encoding="utf-8"):
        p = l.rstrip("\n").split(" ", 2)
        if len(p) < 3 or not p[1].endswith("/range"):
            continue
        o = json.loads(p[2])
        if tag and o.get("tag_id") != tag:
            continue
        r.setdefault(o.get("anchor_id"), []).append(o.get("range_m"))
    return r

def noise_stats(path, tag, thr):
    out = {}
    states = load(path, tag)
    v = [o for o in states if o.get("pos_valid") and not o.get("pos_stale")]
    out["states"] = len(states)
    out["valid %"] = 100 * len(v) / max(1, len(states))
    g = {}
    for o in states:
        k = (o.get("quality") or {}).get("grade"); g[k] = g.get(k, 0) + 1
    out["grades"] = g
    if len(v) >= 2:
        for key, xk, yk in (("filt", "x_m", "y_m"), ("raw", "x_raw_m", "y_raw_m")):
            pts = [(o[xk], o[yk]) for o in v if o.get(xk) is not None and o.get(yk) is not None]
            if len(pts) < 2:
                continue
            mx, my = st.median(p[0] for p in pts), st.median(p[1] for p in pts)
            out[f"{key} median xy"] = f"{mx:.3f}, {my:.3f}"
            out[f"{key} sd x/y cm"] = f"{100 * st.pstdev(p[0] for p in pts):.1f} / {100 * st.pstdev(p[1] for p in pts):.1f}"
            out[f"{key} >{thr*100:.0f}cm from median %"] = 100 * sum(math.hypot(x - mx, y - my) > thr for x, y in pts) / len(pts)
            out[f"{key} jumps >{thr*100:.0f}cm %"] = 100 * sum(math.hypot(q[0] - p[0], q[1] - p[1]) > thr for p, q in zip(pts, pts[1:])) / (len(pts) - 1)
    rng = load_ranges(path, tag)
    for aid in sorted(k for k in rng if k):
        vals = rng[aid]; ok = [x for x in vals if isinstance(x, (int, float)) and x > 0]
        if not ok:
            out[f"{aid} range"] = f"n {len(vals)}, no valid"; continue
        med = st.median(ok)
        out[f"{aid} range"] = (f"n {len(vals)}, miss {100 * (len(vals) - len(ok)) / len(vals):.0f}%, mean {st.mean(ok):.3f} m, "
                               f"sd {100 * st.pstdev(ok):.1f} cm, min/max {min(ok):.2f}/{max(ok):.2f}, >{thr*100:.0f}cm off median {100 * sum(abs(x - med) > thr for x in ok) / len(ok):.1f}%")
    return out, v

def cmd_noise(a):
    res = [(f, *noise_stats(f, a.tag, a.thr)) for f in a.files]
    keys = []
    for _, o, _ in res:
        keys += [k for k in o if k not in keys]
    def fmt(x):
        return f"{x:.1f}" if isinstance(x, float) else str(x)
    if len(res) == 1:
        for k in keys: print(f"{k:28s} {fmt(res[0][1].get(k, '-'))}")
    else:
        for f, o, _ in res:
            print(f"== {f}")
            for k in keys: print(f"  {k:28s} {fmt(o.get(k, '-'))}")
    for f, _, v in res:
        if v: plot(f.rsplit(".", 1)[0] + "_noise.png", v)
    if not any(k.endswith(" range") for k in keys):
        print("(no anchor ranges in file: capture with --ranges)")

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sp = ap.add_subparsers(dest="cmd", required=True)
c = sp.add_parser("capture"); c.add_argument("--tag", default="R1"); c.add_argument("--sec", type=int, default=60)
c.add_argument("--out", required=True); c.add_argument("--host", default="192.168.50.3")
c.add_argument("--ranges", action="store_true", help="also record rtls/v1/anchor/+/range (raw ranges)")
n = sp.add_parser("noise", help="still-tag noise without ground truth; several files = side by side")
n.add_argument("files", nargs="+"); n.add_argument("--tag", default="R1")
n.add_argument("--thr", type=float, default=0.30, help="outlier / jump threshold in m (default 0.30)")
s = sp.add_parser("still"); s.add_argument("file"); s.add_argument("--true", required=True); s.add_argument("--tag")
l = sp.add_parser("line"); l.add_argument("file"); l.add_argument("--from", dest="frm", required=True)
l.add_argument("--to", required=True); l.add_argument("--tag")
a = ap.parse_args()
{"capture": cmd_capture, "still": cmd_still, "line": cmd_line, "noise": cmd_noise}[a.cmd](a)
