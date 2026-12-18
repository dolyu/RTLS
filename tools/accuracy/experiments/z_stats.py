"""Z (3D) summary of one capture: python z_stats.py CAPTURE.txt [true_z]
State x/y/z spread, z steps between updates, grades/VDOP/residual, per-anchor raw range spikes,
and per second: z, residual, which anchor deviates most from its 1 s median."""
import json
import statistics as st
import sys
import datetime as dt

f = sys.argv[1]
tz = float(sys.argv[2]) if len(sys.argv) > 2 else None
S, R = [], {}
for line in open(f, encoding="utf-8"):
    p = line.split(" ", 2)
    if len(p) < 3:
        continue
    o = json.loads(p[2])
    if p[1].endswith("R1/state"):
        S.append(o)
    elif p[1] == "rtls/v1/anchor/A0/range" and o.get("tag_id") == "R1":
        R.setdefault(o["rx_ts_ms"] // 1000, []).append(o["ranges_m"])
v = [s for s in S if s["pos_valid"]]
zs = [s["z_m"] for s in v if s["z_valid"] and s["z_m"] is not None]
print(f"states {len(S)} valid {len(v)} z_valid {len(zs)}")
for k in ("x_m", "y_m"):
    a = [s[k] for s in v]
    print(f"{k} median {st.median(a):.3f} sd {100*st.pstdev(a):.1f} cm range {min(a):.2f}..{max(a):.2f}")
if zs:
    print(f"z_m median {st.median(zs):.3f} sd {100*st.pstdev(zs):.1f} cm range {min(zs):.2f}..{max(zs):.2f}"
          + (f"  bias {100*(st.median(zs)-tz):+.0f} cm vs {tz}" if tz is not None else ""))
    steps = [abs(b - a) for a, b in zip(zs, zs[1:])]
    print(f"z step per update: median {100*st.median(steps):.1f} cm, >10 cm {sum(s>.1 for s in steps)}, >20 cm {sum(s>.2 for s in steps)} of {len(steps)}")
q = [s["quality"] for s in v]
print("grades", {g: sum(x["grade"] == g for x in q) for g in sorted(set(x["grade"] for x in q))},
      "vdop med", st.median([x["vdop"] for x in q if x.get("vdop")] or [0]),
      "resid med", st.median([x["residual_m"] for x in q if x["residual_m"] is not None]),
      "z_reason", sorted({str(x.get("z_reason")) for x in q}))
allr = {}
for rows in R.values():
    for r in rows:
        for a, d in r.items():
            allr.setdefault(a, []).append(d)
for a in sorted(allr):
    r = allr[a]
    m = st.median(r)
    print(f"{a} n {len(r)} median {m:.3f} sd {100*st.pstdev(r):.1f} cm  >30cm off {100*sum(abs(x-m)>.3 for x in r)/len(r):.1f}%")
print("per second: time  z  resid  | anchor sd cm in that second")
bys = {}
for s in v:
    bys.setdefault(s["ts_ms"] // 1000, []).append(s)
for sec in sorted(bys):
    ss = bys[sec]
    z = [s["z_m"] for s in ss if s["z_valid"] and s["z_m"] is not None]
    rr = R.get(sec, [])
    sds = " ".join(f"{a}{100*st.pstdev([r[a] for r in rr if a in r]):4.0f}" for a in sorted(allr) if len([r for r in rr if a in r]) > 1)
    t = dt.datetime.fromtimestamp(sec, dt.timezone(dt.timedelta(hours=9))).strftime("%H:%M:%S")
    zt = f"{st.median(z):.2f}" if z else " -- "
    print(f"{t} {zt} {st.median(s['quality']['residual_m'] for s in ss):.2f} | {sds}")
