"""Replay A0 range lines through the engine in 3D and compare published Z: before (last fix's smoothed z) vs
after (1 s window median, output_median). python replay_z.py RANGES.jsonl[.gz] ENGINE_JSON LAYOUT_JSON [tag]"""
import gzip
import json
import math
import os
import statistics as st
import sys
import types

for n in ("paho", "paho.mqtt", "paho.mqtt.client"):
    sys.modules[n] = types.ModuleType(n)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "engine"))
import engine as E  # noqa: E402

rng, cfgp, layp = sys.argv[1:4]
tag = sys.argv[4] if len(sys.argv) > 4 else "R1"
cfg = json.load(open(cfgp, encoding="utf-8"))
lay = json.load(open(layp, encoding="utf-8"))
for k in E.LAYOUT_KEYS:
    if k in lay:
        cfg[k] = lay[k]


class C:
    def __init__(self):
        self.msgs = []

    def publish(self, t, p, qos=0):
        self.msgs.append(json.loads(p))


c = C()
e = E.Engine(cfg, c)
T = [0]
E.now_ms = lambda: T[0]
before = []
nxt = None
op = gzip.open if rng.endswith(".gz") else open
for line in op(rng, "rt", encoding="utf-8"):
    o = json.loads(line)
    if o.get("tag_id") != tag or o.get("anchor_id") != "A0":
        continue
    ts = o["rx_ts_ms"]
    T[0] = ts
    e.solve((tag, o["range_seq"]), {"ts": ts, "ranges": {k: [v] for k, v in o["ranges_m"].items()}, "src": {"A0"}})
    if nxt is None:
        nxt = ts + 200
    if ts >= nxt:
        r = e.robot(tag)
        lv = r.last_valid
        before.append(lv["z_m"] if lv and lv.get("z_valid") else None)
        e.publish_state(r)
        nxt += 200
after = [m["z_m"] if m.get("z_valid") else None for m in c.msgs]


def stats(name, z):
    z = [v for v in z if v is not None]
    steps = [abs(b - a) for a, b in zip(z, z[1:])]
    big = sum(s > 0.10 for s in steps)
    sec = [abs(z[i + 5] - z[i]) for i in range(len(z) - 5)]  # change over 1 s (5 updates)
    print(f"{name:28s} n {len(z):5d}  sd {100*st.pstdev(z):5.1f} cm  step med {100*st.median(steps):4.1f} max {100*max(steps):5.1f} cm"
          f"  steps>10cm {big:4d}  1s-change>10cm {sum(s>0.10 for s in sec):4d}")


stats("before (5-fix median)", before)
stats("after (1 s median)", after)
