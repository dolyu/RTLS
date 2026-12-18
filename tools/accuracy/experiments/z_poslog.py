"""Per-second Z from the engine pos log (jsonl or .gz): python z_poslog.py POS.jsonl[.gz] [tag]
Prints, per second: x, y, z (median), z_raw spread, residual, 2D fallbacks, and marks seconds where z moves > 10 cm."""
import gzip
import json
import statistics as st
import sys
import datetime as dt

f = sys.argv[1]
tag = sys.argv[2] if len(sys.argv) > 2 else "R1"
op = gzip.open if f.endswith(".gz") else open
by = {}
for line in op(f, "rt", encoding="utf-8"):
    o = json.loads(line)
    if o.get("tag_id") != tag or not o.get("pos_valid"):
        continue
    by.setdefault(o["ts_ms"] // 1000, []).append(o)
prev = None
for sec in sorted(by):
    ps = by[sec]
    zv = [p["z_m"] for p in ps if p.get("z_valid")]
    zr = [p["z_raw_m"] for p in ps if p.get("z_valid") and p.get("z_raw_m") is not None]
    x = st.median(p["x_m"] for p in ps)
    y = st.median(p["y_m"] for p in ps)
    z = st.median(zv) if zv else None
    mark = ""
    if z is not None and prev is not None and abs(z - prev) > 0.10:
        mark = f"  <-- z {100*(z-prev):+.0f} cm"
    t = dt.datetime.fromtimestamp(sec, dt.timezone(dt.timedelta(hours=9))).strftime("%H:%M:%S")
    zs = f"{z:5.2f}" if z is not None else "  -- "
    zrs = f"{min(zr):5.2f}..{max(zr):5.2f}" if zr else "     --     "
    print(f"{t} x {x:5.2f} y {y:5.2f} z {zs} raw {zrs} res {st.median(p['residual_m'] for p in ps):.2f} n2d {len(ps)-len(zv):2d}{mark}")
    if z is not None:
        prev = z
