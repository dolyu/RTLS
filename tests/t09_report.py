#!/usr/bin/env python3
"""T09 continuous-operation report from pi01 SQLite.

  python3 t09_report.py --start-ms <ms> [--end-ms <ms>] [--db /var/lib/rtls/rtls.sqlite] [--hz 5]
Valid-position rate = valid results / expected slots (end-start) * hz   (work instruction 07, fixed 5 Hz)
Also: per-hour counts, longest gap between valid positions, and range rows per reporting anchor.
"""
import argparse
import json
import sqlite3
import time

ap = argparse.ArgumentParser()
ap.add_argument("--start-ms", type=int, required=True)
ap.add_argument("--end-ms", type=int, default=0)
ap.add_argument("--db", default="/var/lib/rtls/rtls.sqlite")
ap.add_argument("--hz", type=float, default=5.0)
ap.add_argument("--tag", default="R0")
ap.add_argument("--all-tags", action="store_true", help="report every tag seen in the window")
a = ap.parse_args()
end = a.end_ms or time.time_ns() // 1_000_000
db = sqlite3.connect(f"file:{a.db}?mode=ro", uri=True)
q = lambda s, *p: db.execute(s, p).fetchall()  # noqa: E731

dur_s = (end - a.start_ms) / 1000
n_all, n_valid = q("SELECT count(*), sum(pos_valid) FROM pos WHERE tag_id=? AND ts_ms BETWEEN ? AND ?", a.tag, a.start_ms, end)[0]
ts = [r[0] for r in q("SELECT ts_ms FROM pos WHERE tag_id=? AND pos_valid=1 AND ts_ms BETWEEN ? AND ? ORDER BY ts_ms", a.tag, a.start_ms, end)]
gaps = sorted(((b - x), x) for x, b in zip([a.start_ms] + ts, ts + [end]))
hourly = q("SELECT (ts_ms-?)/3600000 AS h, count(*), sum(pos_valid) FROM pos WHERE tag_id=? AND ts_ms BETWEEN ? AND ? GROUP BY h",
           a.start_ms, a.tag, a.start_ms, end)
src = q("SELECT src_anchor, count(DISTINCT seq || '-' || (ts_ms/60000)) FROM range WHERE tag_id=? AND ts_ms BETWEEN ? AND ? GROUP BY 1",
        a.tag, a.start_ms, end)
nanc = q("SELECT n_anchors, count(*) FROM pos WHERE tag_id=? AND ts_ms BETWEEN ? AND ? GROUP BY 1", a.tag, a.start_ms, end)
out = {
    "tag": a.tag, "start_ms": a.start_ms, "end_ms": end, "duration_h": round(dur_s / 3600, 3),
    "positions": n_all, "valid": n_valid or 0,
    "mean_valid_hz": round((n_valid or 0) / dur_s, 3) if dur_s else None,
    "expected_slots_at_hz": int(dur_s * a.hz), "hz_basis": a.hz,
    # work instruction: valid results / expected results at a fixed 5 Hz -> count 200 ms slots holding >= 1 valid position
    "valid_slots": len(set((t - a.start_ms) * a.hz // 1000 for t in ts)),
    "valid_position_rate_pct": round(100 * len(set((t - a.start_ms) * a.hz // 1000 for t in ts)) / int(dur_s * a.hz), 2) if dur_s else None,
    "valid_of_computed_pct": round(100 * (n_valid or 0) / n_all, 2) if n_all else None,
    "longest_valid_gaps_s": [{"gap_s": round(g / 1000, 1), "from_ms": x} for g, x in gaps[-5:][::-1]],
    "n_anchors_hist": dict(nanc),
    "hourly": [{"hour": h, "positions": n, "valid": v} for h, n, v in hourly],
    "range_cycles_by_reporting_anchor": dict(src),
}
print(json.dumps(out, indent=1))
