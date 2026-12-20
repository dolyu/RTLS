#!/usr/bin/env python3
"""RTLS engine v2 (pi01): position + Alive state + storage.

In : rtls/v1/anchor/+/range, rtls/v1/anchor/+/alive, rtls/v1/anchor/+/raw (storage only)
Out: rtls/v1/robot/<R>/state  QoS1  {tag_id, ts_ms, x_m, y_m, pos_valid, pos_stale, pos_ts_ms,
                                     alive_state, quality{grade,n_anchors,residual_m}, last_comm_ms, ...}

Position: every AT+RANGE line carries the ranges of one measurement cycle (tid+seq) to all anchors,
so the same cycle arrives once per Pi. Messages are grouped by (tag, seq) for group_window_ms; per
anchor the median is used. Late duplicates (already solved) and data older than max_data_age_ms are
dropped. Fewer than min_anchors, bad geometry or residual > max_residual_m -> pos_valid=false, and the
last valid position is kept but flagged stale.

Alive (work instruction 03, STEP 05 table):
  OFFLINE   no valid node communication (range or status) for offline_after_ms; last position stale
  UNKNOWN   node communicates but no status for status_timeout_ms, or node reports 'U' (booting)
  ALIVE     latest status alive=1 (heartbeat edges seen in the last 2 s on the node)
  NOT_ALIVE latest status alive=0 (heartbeat timeout on the node)
Status packets are de-duplicated by boot_id+status_seq; an older seq of the same boot never updates
the state (no stale/replayed data).

Storage (single writer): <data_dir>/jsonl/YYYYMMDD_<kind>.jsonl and rtls.sqlite (long format, UTC ms).
"""
import json
import collections
import logging
import math
import os
import queue
import signal
import sqlite3
import statistics
import sys
import types
import threading
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rtls_solver import geometry_ok, solve_xy, solve_xyz  # noqa: E402


def crosses_box(p, a, box):
    """True if the floor-plan segment p-a passes through box (x0, y0, x1, y1)."""
    t0, t1 = 0.0, 1.0
    for q, d, lo, hi in ((p[0], a[0] - p[0], box[0], box[2]), (p[1], a[1] - p[1], box[1], box[3])):
        if abs(d) < 1e-9:
            if not lo < q < hi:
                return False
        else:
            u, v = sorted(((lo - q) / d, (hi - q) / d))
            t0, t1 = max(t0, u), min(t1, v)
    return t0 < t1


def hdop_xy(anchors_xyz, xy, z):
    """2D horizontal dilution of precision at (x, y, tag height z) for these anchors (9.0 if singular)."""
    a11 = a22 = a12 = 0.0
    for ax, ay, az in anchors_xyz:
        r = math.dist((xy[0], xy[1], z), (ax, ay, az)) or 1e-6
        hx, hy = (xy[0] - ax) / r, (xy[1] - ay) / r
        a11 += hx * hx; a22 += hy * hy; a12 += hx * hy
    det = a11 * a22 - a12 * a12
    return math.sqrt((a11 + a22) / det) if det > 1e-9 else 9.0

CFG_PATH = os.environ.get("ENGINE_CONFIG", "/etc/rtls/engine.json")
MQTT_HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER")
MQTT_PASS = os.environ.get("MQTT_PASS")
SEQ_MOD = 100000

log = logging.getLogger("engine")
running = True


def now_ms():
    return time.time_ns() // 1_000_000


SCHEMA = """
CREATE TABLE IF NOT EXISTS range (ts_ms INTEGER NOT NULL, tag_id TEXT NOT NULL, anchor_id TEXT NOT NULL,
  src_anchor TEXT NOT NULL, seq INTEGER, range_m REAL NOT NULL);
CREATE INDEX IF NOT EXISTS range_ts ON range(ts_ms);
CREATE INDEX IF NOT EXISTS range_tag_ts ON range(tag_id, ts_ms);
CREATE TABLE IF NOT EXISTS pos (ts_ms INTEGER NOT NULL, tag_id TEXT NOT NULL, seq INTEGER, x_m REAL, y_m REAL,
  residual_m REAL, n_anchors INTEGER, pos_valid INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS pos_ts ON pos(ts_ms);
CREATE INDEX IF NOT EXISTS pos_tag_ts ON pos(tag_id, ts_ms);
CREATE TABLE IF NOT EXISTS alive (ts_ms INTEGER NOT NULL, tag_id TEXT NOT NULL, src_anchor TEXT NOT NULL,
  alive TEXT, boot_id TEXT, status_seq INTEGER, accepted INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS alive_ts ON alive(ts_ms);
CREATE TABLE IF NOT EXISTS state_event (ts_ms INTEGER NOT NULL, tag_id TEXT NOT NULL, field TEXT NOT NULL,
  old TEXT, new TEXT);
CREATE INDEX IF NOT EXISTS state_event_ts ON state_event(ts_ms);
"""


class Store:
    def __init__(self, data_dir):
        self._day_n, self._day = None, None
        self.dir = data_dir
        os.makedirs(os.path.join(data_dir, "jsonl"), exist_ok=True)
        self.db = sqlite3.connect(os.path.join(data_dir, "rtls.sqlite"))
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        cols = [c[1] for c in self.db.execute("PRAGMA table_info(pos)")]
        for c in ("x_raw_m", "y_raw_m", "dropped", "z_m", "z_raw_m", "vdop"):  # 2026-12-14 unfiltered/outlier, 2026-12-16 optional 3D
            if c not in cols:
                self.db.execute(f"ALTER TABLE pos ADD COLUMN {c} {'TEXT' if c == 'dropped' else 'REAL'}")
        self.files = {}
        self.pending = 0
        self.last_commit = time.time()

    def _jsonl(self, kind, ts_ms, obj):
        dn = ts_ms // 86_400_000
        if dn != self._day_n:
            self._day_n, self._day = dn, datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime("%Y%m%d")
        day = self._day
        f = self.files.get((kind, day))
        if f is None:
            for k in [k for k in self.files if k[0] == kind]:
                self.files.pop(k).close()
            f = open(os.path.join(self.dir, "jsonl", f"{day}_{kind}.jsonl"), "a", buffering=1)
            self.files[(kind, day)] = f
        f.write((obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":"))) + "\n")

    def write_line(self, kind, ts_ms, line):
        """Append an already-serialized JSON line (raw / range payload as received)."""
        self._jsonl(kind, ts_ms, line)

    def write(self, kind, obj, line=None):
        ts = obj.get("rx_ts_ms") or obj.get("ts_ms") or now_ms()
        self._jsonl(kind, ts, line if line is not None else obj)
        x = self.db.execute
        if kind == "range":
            # each anchor line repeats the whole cycle; store the reporting anchor's own range only
            own = obj["ranges_m"].get(obj["anchor_id"])
            if own is not None:
                self.db.execute("INSERT INTO range VALUES (?,?,?,?,?,?)",
                                (ts, obj["tag_id"], obj["anchor_id"], obj["anchor_id"], obj.get("range_seq"), own))
                self.pending += 1
        elif kind == "pos":
            x("INSERT INTO pos (ts_ms, tag_id, seq, x_m, y_m, residual_m, n_anchors, pos_valid, x_raw_m, y_raw_m, dropped,"
              " z_m, z_raw_m, vdop) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (ts, obj["tag_id"], obj.get("seq"), obj.get("x_m"), obj.get("y_m"), obj.get("residual_m"), obj.get("n_anchors"),
               int(bool(obj.get("pos_valid"))), obj.get("x_raw_m"), obj.get("y_raw_m"), obj.get("dropped"),
               obj.get("z_m"), obj.get("z_raw_m"), obj.get("vdop")))
            self.pending += 1
        elif kind == "alive":
            x("INSERT INTO alive VALUES (?,?,?,?,?,?,?)", (ts, obj["tag_id"], obj["anchor_id"], obj.get("alive"),
                                                          obj.get("boot_id"), obj.get("status_seq"), int(bool(obj.get("accepted")))))
            self.pending += 1
        elif kind == "event":
            x("INSERT INTO state_event VALUES (?,?,?,?,?)", (ts, obj["tag_id"], obj["field"], obj.get("old"), obj.get("new")))
            self.pending += 1
        if self.pending >= 500 or time.time() - self.last_commit > 1.0:
            self.flush()

    def flush(self):
        if self.pending:
            self.db.commit()
        self.pending = 0
        self.last_commit = time.time()

    def close(self):
        self.flush()
        self.db.close()
        for f in self.files.values():
            f.close()


class Robot:
    def __init__(self, tag_id):
        self.tag_id = tag_id
        self.last_range_ms = None
        self.last_status_ms = None
        self.status = None  # dict alive/boot_id/status_seq
        self.pos = None  # last solved result (valid or not)
        self.last_valid = None  # last valid position
        self.last_range = {}  # anchor -> (range_m after offset, ts_ms) accepted by the range gate
        self.raw_hist = collections.deque(maxlen=15)  # (ts_ms, x, y) unfiltered valid positions
        self.z_hist = collections.deque(maxlen=15)  # (ts_ms, z) unfiltered valid heights (solve_mode 3d)
        self.kf = None  # Kalman state for position_filter type kalman
        self.stages = None  # debug_stages: {stage: [x, y]} of the last valid fix
        self.stage_kf = types.SimpleNamespace(kf=None)  # debug_stages: plain Kalman (no adaptive / speed limit) state
        self.valid_times = collections.deque(maxlen=400)  # ts of valid positions, for pos_hz
        self.out_hist = collections.deque(maxlen=200)  # (ts, x_raw, y_raw, residual, n_anchors, x, y, z or None) valid fixes, for output_median
        self.alive_state = None
        self.grade = None


class Engine:
    def __init__(self, cfg, client):
        self.cfg = cfg
        self.client = client
        self.anchors = cfg["anchors"]
        self.lock = threading.Lock()
        self.groups = {}
        self.done = {}
        self.robots = {}
        self.out = queue.Queue()
        self.counters = {"range_msgs": 0, "late_dup": 0, "too_old": 0, "out_of_range": 0, "alive_msgs": 0,
                         "alive_dup": 0, "alive_old": 0, "pos": 0, "pos_valid": 0, "gate_reject": 0, "loo_drop": 0}

    def robot(self, tag):
        r = self.robots.get(tag)
        if r is None:
            r = self.robots[tag] = Robot(tag)
        return r

    # ---- input -------------------------------------------------------------
    def add_range(self, msg):
        t = now_ms()
        self.counters["range_msgs"] += 1
        if t - msg["rx_ts_ms"] > self.cfg["max_data_age_ms"]:
            self.counters["too_old"] += 1
            return
        key = (msg["tag_id"], msg.get("range_seq"))
        lo, hi = self.cfg["range_min_m"], self.cfg["range_max_m"]
        with self.lock:
            r = self.robot(msg["tag_id"])
            r.last_range_ms = max(r.last_range_ms or 0, msg["rx_ts_ms"])
            if key in self.done:
                self.counters["late_dup"] += 1
                return
            g = self.groups.setdefault(key, {"t0": t, "ranges": {}, "ts": msg["rx_ts_ms"], "src": set()})
            g["src"].add(msg["anchor_id"])
            for a, v in msg["ranges_m"].items():
                if lo <= v <= hi:
                    g["ranges"].setdefault(a, []).append(v)
                else:
                    self.counters["out_of_range"] += 1

    def add_alive(self, msg):
        t = now_ms()
        self.counters["alive_msgs"] += 1
        accepted = False
        with self.lock:
            r = self.robot(msg["tag_id"])
            if t - msg["rx_ts_ms"] > self.cfg["max_data_age_ms"]:
                self.counters["alive_old"] += 1
            else:
                cur = r.status
                if cur is None or cur["boot_id"] != msg["boot_id"]:
                    accepted = True
                else:
                    d = (msg["status_seq"] - cur["status_seq"]) % SEQ_MOD
                    if d == 0:
                        self.counters["alive_dup"] += 1
                    elif d < SEQ_MOD // 2:
                        accepted = True
                    else:
                        self.counters["alive_old"] += 1
                if accepted:
                    r.status = {"alive": msg["alive"], "boot_id": msg["boot_id"], "status_seq": msg["status_seq"]}
                    r.last_status_ms = msg["rx_ts_ms"]
        self.out.put(("alive", {**msg, "accepted": accepted}))

    # ---- periodic ----------------------------------------------------------
    def tick(self):
        t = now_ms()
        ready = []
        with self.lock:
            for key, g in list(self.groups.items()):
                if t - g["t0"] >= self.cfg["group_window_ms"]:
                    ready.append((key, self.groups.pop(key)))
                    self.done[key] = t
            for key, td in list(self.done.items()):
                if t - td > 2000:
                    del self.done[key]
        for key, g in ready:
            self.solve(key, g)

    def solve(self, key, g):
        tag, seq = key
        r = self.robot(tag)
        used = [a for a in sorted(g["ranges"]) if a in self.anchors]
        z = self.cfg.get("tag_height", {}).get(tag, self.cfg.get("default_tag_height", 1.0))
        res = {"tag_id": tag, "seq": seq, "ts_ms": g["ts"], "n_anchors": len(used), "anchors": used,
               "src_anchors": sorted(g["src"]), "pos_valid": False, "x_m": None, "y_m": None, "residual_m": None,
               "x_raw_m": None, "y_raw_m": None, "dropped": None,
               "solve_mode": self.cfg.get("solve_mode", "2d"), "z_m": None, "z_raw_m": None, "z_valid": False, "vdop": None}
        offs = self.cfg.get("range_offset_m_by_anchor", {})
        if len(used) < self.cfg["min_anchors"]:
            res["reason"] = f"only {len(used)} anchors"
        else:
            dist = {a: statistics.median(g["ranges"][a]) * self.cfg["range_scale"] + offs.get(a, self.cfg["range_offset_m"])
                    for a in used}
            dist_all = dict(dist)  # debug_stages "raw": every range, no gate / Huber / leave-one-out
            gated = self.range_gate(r, dist, g["ts"])
            if len(gated) < self.cfg["min_anchors"] <= len(dist) and self.cfg.get("range_gate", {}).get("keep_min_anchors"):
                # the gate would leave too few anchors: use all ranges and restart the gate from them
                # (an outlier is then left to leave-one-out and the position filter)
                for a, v in dist.items():
                    r.last_range[a] = (v, g["ts"])
                self.counters["gate_bypass"] = self.counters.get("gate_bypass", 0) + 1
            else:
                dist = gated
            dist_open = dist
            res["blocked"] = self.blocked_anchors(r, g["ts"], dist)
            dist = {a: v for a, v in dist.items() if a not in res["blocked"]}
            used = res["anchors"] = sorted(dist)
            res["n_anchors"] = len(used)
            axyz = [self.anchors[a] for a in used]
            d = [dist[a] for a in used]
            if len(used) < self.cfg["min_anchors"]:
                res["reason"] = f"only {len(used)} anchors after range gate"
            elif not geometry_ok(axyz, self.cfg["min_area_m2"]):
                res["reason"] = "anchor geometry"
            else:
                x0 = None if r.last_valid is None else (r.last_valid["x_raw_m"], r.last_valid["y_raw_m"])
                rw = self.cfg.get("robust_weights") or {}
                hw = ({"huber_long_m": rw.get("long_m", 0.1), "huber_short_m": rw.get("short_m", 0.3)}
                      if rw.get("enabled") else {})
                xy, rms = solve_xy(axyz, d, z, x0=x0, **hw)
                if res["blocked"] and rms > self.cfg["obstacle_drop"].get("max_residual_after_m", 0.5):
                    # the anchors thought to be clear disagree (wrong last position?): use every anchor again
                    res["blocked"], dist = [], dist_open
                    used = res["anchors"] = sorted(dist)
                    res["n_anchors"] = len(used)
                    axyz, d = [self.anchors[a] for a in used], [dist[a] for a in used]
                    xy, rms = solve_xy(axyz, d, z, x0=x0, **hw)
                lo = self.cfg.get("outlier_leave_one_out", {})
                if lo.get("enabled") and len(used) >= 4 and rms > lo.get("try_above_residual_m", 0.2):
                    # min_excess_long_m: a blocked path only makes a range longer, so an anchor may be dropped only if
                    # its range exceeds the distance from the fix of the others by this much (None = any anchor)
                    long_m, rms_after = lo.get("min_excess_long_m"), lo.get("max_residual_after_m")
                    best = None
                    for k in range(len(used)):
                        sub = [i for i in range(len(used)) if i != k]
                        sa = [axyz[i] for i in sub]
                        if not geometry_ok(sa, self.cfg["min_area_m2"]):
                            continue
                        sxy, srms = solve_xy(sa, [d[i] for i in sub], z, x0=x0, **hw)
                        if rms_after is not None and srms > rms_after:
                            continue
                        if long_m is not None and d[k] - math.dist((sxy[0], sxy[1], z), axyz[k]) < long_m:
                            continue
                        if best is None or srms < best[2]:
                            best = (k, sxy, srms)
                    if best and best[2] < rms * lo.get("improve_ratio", 0.5):
                        res["dropped"] = used[best[0]]
                        xy, rms = best[1], best[2]
                        self.counters["loo_drop"] += 1
                        res["n_anchors"] = len(used) - 1
                kept = [p for a, p in zip(used, axyz) if a != res["dropped"]]
                zr = None
                if res["solve_mode"] == "3d":  # optional height: 3D fix replaces the 2D one when it is well-conditioned
                    xy, rms, zr = self.solve_3d(res, used, axyz, d, z, xy, rms)
                res.update(x_raw_m=round(float(xy[0]), 3), y_raw_m=round(float(xy[1]), 3), residual_m=round(rms, 3))
                if rms <= self.cfg["max_residual_m"]:
                    res["pos_valid"] = True
                    fx, fy = self.smooth(r, g["ts"], float(xy[0]), float(xy[1]), quality=(rms, hdop_xy(kept, xy, z)))
                    if (self.cfg.get("debug_stages") or {}).get("enabled"):
                        self.debug_stages(r, g["ts"], dist_all, z, xy, (fx, fy))
                    res.update(x_m=round(fx, 3), y_m=round(fy, 3))
                    if zr is not None:
                        res.update(z_raw_m=round(zr, 3), z_m=round(self.smooth_z(r, g["ts"], zr), 3), z_valid=True)
                else:
                    res.update(x_m=res["x_raw_m"], y_m=res["y_raw_m"])
                    res["reason"] = "residual"
        self.counters["pos"] += 1
        with self.lock:
            r.pos = res
            if res["pos_valid"]:
                self.counters["pos_valid"] += 1
                r.last_valid = res
        if res["pos_valid"]:
            r.valid_times.append(res["ts_ms"])
            r.out_hist.append((res["ts_ms"], res["x_raw_m"], res["y_raw_m"], res["residual_m"], res["n_anchors"], res["x_m"], res["y_m"],
                               res["z_m"] if res.get("z_valid") else None))
        self.out.put(("pos", res))
        if self.cfg.get("publish_state_on_solve", False):
            self.publish_state(r)

    def blocked_anchors(self, r, ts, dist):
        """Anchors hidden from the last position (< max_age_ms old) by an obstacle of the layout, config obstacle_drop.
        Obstacles are floor-plan boxes {x, y (lowest corner), w, d} in metres, taken as full height.
        Empty when too few anchors would remain."""
        ob = self.cfg.get("obstacle_drop") or {}
        boxes = self.cfg.get("obstacles") or []
        last = r.last_valid
        if not (ob.get("enabled") and boxes and last) or ts - last["ts_ms"] > ob.get("max_age_ms", 1000):
            return []
        m, p = ob.get("margin_m", 0.1), (last["x_m"], last["y_m"])
        hid = sorted(a for a in dist if any(
            crosses_box(p, self.anchors[a], (b["x"] - m, b["y"] - m, b["x"] + b["w"] + m, b["y"] + b["d"] + m)) for b in boxes))
        left = [self.anchors[a] for a in dist if a not in hid]
        if len(left) < self.cfg["min_anchors"] or not geometry_ok(left, self.cfg["min_area_m2"]):
            return []
        return hid

    def solve_3d(self, res, used, axyz, d, z_tag, xy2, rms2):
        """solve_mode "3d" (config z3d): needs >= min_anchors (4), z kept in [z_min_m, z_max_m], vdop <= max_vdop.
        Otherwise keep the 2D fix (tag height fixed) and give the reason in z_reason."""
        zc = self.cfg.get("z3d", {})
        if res.get("dropped"):  # leave-one-out removed an anchor: solve 3D on the same subset
            keep = [i for i, a in enumerate(used) if a != res["dropped"]]
            axyz, d = [axyz[i] for i in keep], [d[i] for i in keep]
        if len(axyz) < zc.get("min_anchors", 4):
            res["z_reason"] = f"3D needs {zc.get('min_anchors', 4)} anchors"
            return xy2, rms2, None
        x, y, zr, rms, vdop = solve_xyz(axyz, d, z_tag, xy0=xy2, z_min=zc.get("z_min_m"), z_max=zc.get("z_max_m"))
        res["vdop"] = None if vdop == float("inf") else round(vdop, 2)
        if vdop > zc.get("max_vdop", 4.0):
            res["z_reason"] = "anchor heights too similar (vdop)"
            self.counters["z_fallback"] = self.counters.get("z_fallback", 0) + 1
            return xy2, rms2, None
        return (x, y), rms, zr

    def smooth_z(self, r, ts, z):
        fc = self.cfg.get("position_filter", {})
        hist = r.z_hist
        hist.append((ts, z))
        n = fc.get("median_n", 0)
        if not fc.get("enabled") or n <= 1:
            return z
        return statistics.median(p[1] for p in list(hist)[-n:] if ts - p[0] <= fc.get("window_ms", 500))

    def range_gate(self, r, dist, ts):
        """Drop a range that changed more than physically possible since the last accepted one (config range_gate)."""
        gc = self.cfg.get("range_gate", {})
        if not gc.get("enabled"):
            return dist
        out = {}
        for a, v in dist.items():
            prev = r.last_range.get(a)
            if prev is not None and ts - prev[1] < gc.get("reset_after_ms", 1000):
                allowed = gc.get("base_m", 0.15) + gc.get("max_speed_mps", 2.0) * (ts - prev[1]) / 1000
                if abs(v - prev[0]) > allowed:
                    self.counters["gate_reject"] += 1
                    continue
            r.last_range[a] = (v, ts)
            out[a] = v
        return out

    def smooth(self, r, ts, x, y, quality=None):
        """Filtered position from the unfiltered valid ones (config position_filter).
        type "kalman" (default): 2D constant-velocity Kalman per axis, see kalman_xy.
        type "median": median of the last median_n positions within window_ms.
        kalman.adaptive {enabled, hdop_ref, residual_ref_m}: meas_sd_m x max(1, hdop/hdop_ref, residual/residual_ref_m), so a
        poor fix (far outside the anchors, one bad range) moves the estimate less.
        outside_speed_limit {enabled, max_mps, margin_m}: outside the anchor box the filtered position moves at most
        max_mps (robot 1.0, person 1.5). 2026-12-18 home replay, 410 s outside: jumps > 50 cm / 0.2 s 39 -> 8,
        inside still jitter unchanged (tools/accuracy/experiments/outvar.py, variant C)."""
        fc = self.cfg.get("position_filter", {})
        r.raw_hist.append((ts, x, y))
        if not fc.get("enabled"):
            return x, y
        if fc.get("type", "kalman") == "kalman":
            kc = fc.get("kalman", {})
            ad = kc.get("adaptive") or {}
            if ad.get("enabled") and quality is not None:
                rms, hdop = quality
                f = max(1.0, hdop / ad.get("hdop_ref", 1.1), rms / ad.get("residual_ref_m", 0.15))
                kc = {**kc, "meas_sd_m": kc.get("meas_sd_m", 0.10) * f}
            fx, fy = self.kalman_xy(r, ts, x, y, kc)
            return self.outside_limit(r, ts, fx, fy, fc.get("outside_speed_limit") or {})
        n = fc.get("median_n", 0)
        if n <= 1:
            return x, y
        pts = [p for p in list(r.raw_hist)[-n:] if ts - p[0] <= fc.get("window_ms", 500)]
        return statistics.median(p[1] for p in pts), statistics.median(p[2] for p in pts)

    def debug_stages(self, r, ts, dist_all, z, xy, fxy):
        """config debug_stages {enabled}: the same fix at each processing stage, sent in state.stages for the dashboard's
        filter comparison (the published position is unchanged): raw = plain least squares of every range (no range gate,
        Huber, leave-one-out); robust = the solve the engine uses (gate + Huber/LOO as configured); kalman = plain Kalman
        of robust; filtered = position_filter output (adaptive Kalman + outside speed limit when on); final = published (+ output_median)."""
        try:
            ids = sorted(a for a in dist_all if a in self.anchors)
            raw, _ = solve_xy([self.anchors[a] for a in ids], [dist_all[a] for a in ids], z, x0=(float(xy[0]), float(xy[1])))
            kc = {k: v for k, v in (self.cfg.get("position_filter", {}).get("kalman") or {}).items() if k != "adaptive"}
            kx, ky = self.kalman_xy(r.stage_kf, ts, float(xy[0]), float(xy[1]), kc)
            r.stages = {"raw": [round(float(raw[0]), 3), round(float(raw[1]), 3)], "robust": [round(float(xy[0]), 3), round(float(xy[1]), 3)],
                        "kalman": [round(kx, 3), round(ky, 3)], "filtered": [round(fxy[0], 3), round(fxy[1], 3)]}
        except Exception as e:  # debug output must never stop the solve
            log.warning("debug_stages: %s", e)

    def outside_limit(self, r, ts, x, y, sc):
        prev, r.lim_prev = getattr(r, "lim_prev", None), None
        if sc.get("enabled") and prev is not None and ts - prev[0] < 1000:
            ax = [a[0] for a in self.anchors.values()]
            ay = [a[1] for a in self.anchors.values()]
            if max(min(ax) - x, x - max(ax), min(ay) - y, y - max(ay)) > sc.get("margin_m", 0.0):
                lim = sc.get("max_mps", 1.5) * max(ts - prev[0], 1) / 1000 + 0.02
                d = math.hypot(x - prev[1], y - prev[2])
                if d > lim:
                    x, y = prev[1] + (x - prev[1]) * lim / d, prev[2] + (y - prev[2]) * lim / d
                    self.counters["speed_limited"] = self.counters.get("speed_limited", 0) + 1
        r.lim_prev = (ts, x, y)
        return x, y

    @staticmethod
    def kalman_xy(r, ts, x, y, kc):
        """Constant-velocity Kalman filter, x and y independent (state: position, velocity).
        q_accel: acceleration noise variance (m/s^2)^2; meas_sd_m: position noise of one fix;
        gate_sigma: an innovation larger than this many sigma is clipped to it (multipath jumps);
        reset_after_ms: no valid fix for this long -> restart at the new fix.
        2026-12-17 field walk replay (data/fieldtest_20261217/kalman_compare): q 0.5, sd 0.10 m
        halved the jumps of median5 while moving (164 -> 86 / 637) with 50 ms instead of 150 ms lag."""
        q = kc.get("q_accel", 0.5)
        rr = kc.get("meas_sd_m", 0.10) ** 2
        gate = kc.get("gate_sigma", 3.0)
        k = r.kf
        if k is None or ts - k["ts"] > kc.get("reset_after_ms", 1000):
            r.kf = {"ts": ts, "ax": [x, 0.0, [[rr, 0.0], [0.0, 1.0]]], "ay": [y, 0.0, [[rr, 0.0], [0.0, 1.0]]]}
            return x, y
        # rx_ts_ms is the serial read time: lines of one burst can be 0-1 ms apart or out of order
        dt = max(ts - k["ts"], 1) / 1000.0
        k["ts"] = max(ts, k["ts"])
        out = []
        for key, z in (("ax", x), ("ay", y)):
            p, v, m = k[key]
            p += v * dt
            m = [[m[0][0] + dt * (m[1][0] + m[0][1]) + dt * dt * m[1][1] + q * dt ** 4 / 4, m[0][1] + dt * m[1][1] + q * dt ** 3 / 2],
                 [m[1][0] + dt * m[1][1] + q * dt ** 3 / 2, m[1][1] + q * dt * dt]]
            s = m[0][0] + rr
            inn = z - p
            lim = gate * math.sqrt(s)
            if abs(inn) > lim:
                inn = math.copysign(lim, inn)
            k0, k1 = m[0][0] / s, m[1][0] / s
            p += k0 * inn
            v += k1 * inn
            m = [[(1 - k0) * m[0][0], (1 - k0) * m[0][1]], [m[1][0] - k1 * m[0][0], m[1][1] - k1 * m[0][1]]]
            k[key] = [p, v, m]
            out.append(p)
        return out[0], out[1]

    # ---- state -------------------------------------------------------------
    def output_median(self, r, t):
        """config output_median {enabled, window_ms, source raw|filtered}: published position = median of the valid (gated, leave-one-out,
        unfiltered) fixes of the last window_ms, quality from their median residual / anchor count. Use with a low
        state_publish_hz (1) when ~0.5 s lag is fine: 2026-12-18 home replay, still tag with one jumpy anchor:
        moves > 10 cm per update 13 / 30 s (kalman, 5 Hz) -> 0 (median 1 s, 1 Hz). None = off or no fix in the window."""
        oc = self.cfg.get("output_median") or {}
        if not oc.get("enabled"):
            return None
        pts = [p for p in r.out_hist if t - p[0] <= oc.get("window_ms", 1000)]
        if not pts:
            return None
        ix = 5 if oc.get("source", "raw") == "filtered" else 1  # raw: gated + leave-one-out fixes; filtered: position_filter output
        zs = [p[7] for p in pts if len(p) > 7 and p[7] is not None]  # 3D: Z (after smooth_z) gets the same window median
        return {"ts_ms": pts[-1][0], "x_m": round(statistics.median(p[ix] for p in pts), 3),
                "z_m": round(statistics.median(zs), 3) if zs else None,
                "y_m": round(statistics.median(p[ix + 1] for p in pts), 3),
                "residual_m": round(statistics.median(p[3] for p in pts), 3),
                "n_anchors": int(statistics.median_low(p[4] for p in pts)), "n_fixes": len(pts)}

    def grade(self, r, om=None):
        p = r.pos
        if p is None or not p["pos_valid"]:
            return "invalid"
        if om is not None:
            p = om
        if p["n_anchors"] >= 4 and p["residual_m"] <= self.cfg["good_residual_m"]:
            return "good"
        return "degraded"

    def alive_state(self, r, t):
        last_comm = max(r.last_range_ms or 0, r.last_status_ms or 0)
        if not last_comm or t - last_comm > self.cfg["offline_after_ms"]:
            return "OFFLINE"
        if r.status is None or r.last_status_ms is None or t - r.last_status_ms > self.cfg["status_timeout_ms"]:
            return "UNKNOWN"
        return {"1": "ALIVE", "0": "NOT_ALIVE"}.get(r.status["alive"], "UNKNOWN")

    def publish_state(self, r):
        t = now_ms()
        with self.lock:
            st = self.alive_state(r, t)
            om = self.output_median(r, t)
            grade = self.grade(r, om)
            if st == "OFFLINE":
                grade = "invalid"
            lv = r.last_valid
            if om is not None and lv is not None:
                lv = {**lv, "x_m": om["x_m"], "y_m": om["y_m"]}
                # Z = median of the window's 3D fixes, also when the latest fix fell back to 2D (3 anchors for a
                # moment): 2026-12-18 home, 15 min at 5 Hz: 'Z 없음' blinks 97 -> 0
                if om.get("z_m") is not None:
                    lv["z_m"], lv["z_valid"] = om["z_m"], True
            cur_valid = r.pos is not None and r.pos["pos_valid"] and t - r.pos["ts_ms"] <= self.cfg["offline_after_ms"]
            msg = {
                "tag_id": r.tag_id, "ts_ms": t,
                "x_m": lv["x_m"] if lv else None, "y_m": lv["y_m"] if lv else None,
                # optional height (solve_mode "3d"): z_valid false -> 2D fix with the configured tag height
                "z_m": lv.get("z_m") if lv else None, "z_valid": bool(lv and lv.get("z_valid")),
                "solve_mode": self.cfg.get("solve_mode", "2d"),
                "pos_valid": bool(cur_valid and st != "OFFLINE"),
                "pos_stale": not (cur_valid and st != "OFFLINE"),
                "pos_ts_ms": lv["ts_ms"] if lv else None,
                "alive_state": st,
                "quality": {"grade": grade, "n_anchors": (om or r.pos)["n_anchors"] if r.pos else 0,
                            "residual_m": (om or r.pos)["residual_m"] if r.pos else None,
                            "reason": r.pos.get("reason") if r.pos else "no data",
                            "blocked": r.pos.get("blocked") or [] if r.pos else [],
                            "vdop": r.pos.get("vdop") if r.pos else None,
                            "z_reason": r.pos.get("z_reason") if r.pos else None},
                "last_comm_ms": max(r.last_range_ms or 0, r.last_status_ms or 0) or None,
                "last_status_ms": r.last_status_ms,
                "status": r.status,
                "pos_hz": round(sum(1 for v in r.valid_times if v > t - 5000) / 5, 1),
            }
            if (self.cfg.get("debug_stages") or {}).get("enabled") and r.stages:
                msg["stages"] = {**r.stages, "final": [msg["x_m"], msg["y_m"]]}
            events = []
            if st != r.alive_state:
                events.append({"ts_ms": t, "tag_id": r.tag_id, "field": "alive_state", "old": r.alive_state, "new": st})
                r.alive_state = st
            if grade != r.grade:
                events.append({"ts_ms": t, "tag_id": r.tag_id, "field": "quality", "old": r.grade, "new": grade})
                r.grade = grade
        for e in events:
            log.info("%s %s: %s -> %s", e["tag_id"], e["field"], e["old"], e["new"])
            self.out.put(("event", e))
        self.client.publish(f"rtls/v1/robot/{r.tag_id}/state", json.dumps(msg), qos=1)

    def publish_all(self):
        for r in list(self.robots.values()):
            self.publish_state(r)


LAYOUT_KEYS = ("anchors", "tag_height", "default_tag_height", "solve_mode", "z3d", "obstacles")


def load_layout(cfg):
    """Site layout edited from the dashboard (anchor coordinates, tag heights) overrides engine.json.
    File: <data_dir>/layout.json, written by the web app. Returns its mtime (0 if absent)."""
    path = os.path.join(cfg.get("data_dir", "/var/lib/rtls"), "layout.json")
    try:
        mt = os.path.getmtime(path)
        with open(path, encoding="utf-8") as f:
            lay = json.load(f)
    except (OSError, ValueError):
        return 0
    for k in LAYOUT_KEYS:
        if k in lay:
            cfg[k] = lay[k]
    return mt


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with open(CFG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    layout_path = os.path.join(cfg.get("data_dir", "/var/lib/rtls"), "layout.json")
    layout_mt = load_layout(cfg)
    if layout_mt:
        log.info("layout.json applied: anchors %s", cfg["anchors"])
    store = Store(cfg.get("data_dir", "/var/lib/rtls"))
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="rtls-engine")
    if MQTT_USER:
        client.username_pw_set(MQTT_USER, MQTT_PASS)
    client.reconnect_delay_set(min_delay=1, max_delay=5)
    eng = Engine(cfg, client)

    def on_connect(c, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.warning("MQTT connect failed: %s", reason_code)
            return
        log.info("MQTT connected")
        # Every anchor line carries the whole cycle (all anchors' ranges, verified identical 2026-12-14),
        # so with 4 anchors two sources lose nothing: if both are down only 2 anchors remain and no fix is possible.
        src = cfg.get("range_sources") or ["+"]
        c.subscribe([(f"rtls/v1/anchor/{a}/range", 0) for a in src] + [("rtls/v1/anchor/+/alive", 1)])
        log.info("range sources: %s", src)  # raw is archived by each collector

    def on_message(c, userdata, m):
        kind = m.topic.rsplit("/", 1)[-1]
        if kind == "raw":  # archive as received, no parsing needed
            eng.out.put(("raw", None, m.payload.decode(errors="replace")))
            return
        try:
            msg = json.loads(m.payload)
        except ValueError:
            log.warning("bad JSON on %s", m.topic)
            return
        try:
            if kind == "range":
                eng.add_range(msg)
                eng.out.put(("range", msg, m.payload.decode()))
            elif kind == "alive":
                eng.add_alive(msg)
        except (KeyError, TypeError, ValueError):
            log.exception("bad message on %s: %r", m.topic, m.payload[:200])

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=15)
    client.loop_start()

    def stop(*_):
        global running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    period = 1.0 / cfg.get("state_publish_hz", 5)
    last_state = 0
    last_log = time.time()
    last_layout_check = 0
    while running:
        if time.time() - last_layout_check >= 2:
            last_layout_check = time.time()
            try:
                mt = os.path.getmtime(layout_path)
            except OSError:
                mt = 0
            if mt and mt != layout_mt:
                layout_mt = load_layout(cfg)
                with eng.lock:
                    eng.anchors = cfg["anchors"]
                    eng.groups.clear()
                log.info("layout.json reloaded: anchors %s, tag_height %s, obstacles %s", cfg["anchors"], cfg.get("tag_height"), cfg.get("obstacles"))
        eng.tick()
        if time.time() - last_state >= period:
            eng.publish_all()
            last_state = time.time()
        for i in range(2000):
            try:
                item = eng.out.get(timeout=0.01 if i == 0 else 0)
            except queue.Empty:
                break
            kind, obj = item[0], item[1]
            try:
                if kind == "raw":
                    store.write_line("raw", now_ms(), item[2])
                else:
                    store.write(kind, obj, item[2] if len(item) > 2 else None)
            except Exception:
                log.exception("store failed for %s", kind)
        if time.time() - store.last_commit > 1.0:
            store.flush()
        if time.time() - last_log >= 60:
            log.info("last 60s: %s", eng.counters)
            client.publish("rtls/v1/engine/stats", json.dumps({"ts_ms": now_ms(), **eng.counters}), qos=0)
            eng.counters = {k: 0 for k in eng.counters}
            last_log = time.time()
    client.loop_stop()
    store.close()


if __name__ == "__main__":
    main()
