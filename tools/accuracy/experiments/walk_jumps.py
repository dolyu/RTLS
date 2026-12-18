"""Walk capture analysis: frame jumps of the published position and what the anchors did around each jump.
usage: python walk_jumps.py FILE [--tag R1]"""
import json, math, sys, statistics as st

f = sys.argv[1]; tag = "R1"
states, rng = [], {}          # rng: anchor -> [(rx_ts_ms, range_m)]
for l in open(f, encoding="utf-8"):
    p = l.rstrip("\n").split(" ", 2)
    if len(p) < 3: continue
    o = json.loads(p[2])
    if o.get("tag_id") != tag: continue
    if p[1].endswith("/state"): states.append(o)
    elif p[1].endswith("/range"): rng.setdefault(o["anchor_id"], []).append((o["rx_ts_ms"], o["range_m"]))
v = [o for o in states if o.get("pos_valid") and not o.get("pos_stale")]
print(f"states {len(states)}, valid {len(v)} ({100*len(v)/max(1,len(states)):.0f}%)")
if len(v) < 2: sys.exit()
t0 = v[0]["ts_ms"]
steps = [(math.hypot(b["x_m"]-a["x_m"], b["y_m"]-a["y_m"]), a, b) for a, b in zip(v, v[1:])]
for thr in (0.10, 0.20, 0.30):
    print(f"frame steps > {100*thr:.0f} cm: {sum(s > thr for s, _, _ in steps)} / {len(steps)}")
sp = [s / max(0.05, (b['ts_ms'] - a['ts_ms']) / 1000) for s, a, b in steps]
print(f"apparent speed median {st.median(sp):.2f} m/s, 95% {sorted(sp)[int(.95*len(sp))]:.2f}")
g = {}
for o in v:
    q = o.get("quality") or {}; k = (q.get("grade"), q.get("n_anchors")); g[k] = g.get(k, 0) + 1
print("grade/n_anchors:", g)

def window(a, t, w=400):
    return [r for ts, r in rng.get(a, []) if t - w <= ts <= t + w]

# per-anchor range jumps (consecutive raw values differing > 0.3 m)
for a in sorted(rng):
    rr = [r for _, r in sorted(rng[a])]
    print(f"{a}: n {len(rr)}, raw step > 30 cm: {sum(abs(y-x) > 0.3 for x, y in zip(rr, rr[1:]))}")
print("\njumps > 20 cm (t s, step, grade/n/residual before->after, anchor range spread in +-0.4 s):")
for s, a, b in steps:
    if s <= 0.20: continue
    qa, qb = a.get("quality") or {}, b.get("quality") or {}
    spread = {k: round(max(w) - min(w), 2) for k in sorted(rng) if (w := window(k, b["ts_ms"]))}
    bad = [k for k, d in spread.items() if d > 0.3]
    print(f" t={(b['ts_ms']-t0)/1000:6.1f} step {100*s:4.0f} cm  {qa.get('grade')}/{qa.get('n_anchors')}/{qa.get('residual_m')} -> "
          f"{qb.get('grade')}/{qb.get('n_anchors')}/{qb.get('residual_m')}  spread {spread}  suspect {bad or '-'}")
