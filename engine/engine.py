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
import logging
import os
import queue
import signal
import sqlite3
import statistics
import sys
import threading
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rtls_solver import geometry_ok, solve_xy  # noqa: E402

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
        self.dir = data_dir
        os.makedirs(os.path.join(data_dir, "jsonl"), exist_ok=True)
        self.db = sqlite3.connect(os.path.join(data_dir, "rtls.sqlite"))
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)
        self.files = {}
        self.pending = 0
        self.last_commit = time.time()

    def _jsonl(self, kind, ts_ms, obj):
        day = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime("%Y%m%d")
        f = self.files.get((kind, day))
        if f is None:
            for k in [k for k in self.files if k[0] == kind]:
                self.files.pop(k).close()
            f = open(os.path.join(self.dir, "jsonl", f"{day}_{kind}.jsonl"), "a", buffering=1)
            self.files[(kind, day)] = f
        f.write(json.dumps(obj, separators=(",", ":")) + "\n")

    def write(self, kind, obj):
        ts = obj.get("rx_ts_ms") or obj.get("ts_ms") or now_ms()
        self._jsonl(kind, ts, obj)
        x = self.db.execute
        if kind == "range":
            rows = [(ts, obj["tag_id"], a, obj["anchor_id"], obj.get("range_seq"), v) for a, v in obj["ranges_m"].items()]
            self.db.executemany("INSERT INTO range VALUES (?,?,?,?,?,?)", rows)
            self.pending += len(rows)
        elif kind == "pos":
            x("INSERT INTO pos VALUES (?,?,?,?,?,?,?,?)", (ts, obj["tag_id"], obj.get("seq"), obj.get("x_m"), obj.get("y_m"),
                                                           obj.get("residual_m"), obj.get("n_anchors"), int(bool(obj.get("pos_valid")))))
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
                         "alive_dup": 0, "alive_old": 0, "pos": 0, "pos_valid": 0}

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
               "src_anchors": sorted(g["src"]), "pos_valid": False, "x_m": None, "y_m": None, "residual_m": None}
        offs = self.cfg.get("range_offset_m_by_anchor", {})
        if len(used) < self.cfg["min_anchors"]:
            res["reason"] = f"only {len(used)} anchors"
        else:
            axyz = [self.anchors[a] for a in used]
            d = [statistics.median(g["ranges"][a]) * self.cfg["range_scale"] + offs.get(a, self.cfg["range_offset_m"]) for a in used]
            if not geometry_ok(axyz, self.cfg["min_area_m2"]):
                res["reason"] = "anchor geometry"
            else:
                x0 = None if r.last_valid is None else (r.last_valid["x_m"], r.last_valid["y_m"])
                xy, rms = solve_xy(axyz, d, z, x0=x0)
                res.update(x_m=round(float(xy[0]), 3), y_m=round(float(xy[1]), 3), residual_m=round(rms, 3))
                if rms <= self.cfg["max_residual_m"]:
                    res["pos_valid"] = True
                else:
                    res["reason"] = "residual"
        self.counters["pos"] += 1
        with self.lock:
            r.pos = res
            if res["pos_valid"]:
                self.counters["pos_valid"] += 1
                r.last_valid = res
        self.out.put(("pos", res))
        self.publish_state(r)

    # ---- state -------------------------------------------------------------
    def grade(self, r):
        p = r.pos
        if p is None or not p["pos_valid"]:
            return "invalid"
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
            grade = self.grade(r)
            if st == "OFFLINE":
                grade = "invalid"
            lv = r.last_valid
            cur_valid = r.pos is not None and r.pos["pos_valid"] and t - r.pos["ts_ms"] <= self.cfg["offline_after_ms"]
            msg = {
                "tag_id": r.tag_id, "ts_ms": t,
                "x_m": lv["x_m"] if lv else None, "y_m": lv["y_m"] if lv else None,
                "pos_valid": bool(cur_valid and st != "OFFLINE"),
                "pos_stale": not (cur_valid and st != "OFFLINE"),
                "pos_ts_ms": lv["ts_ms"] if lv else None,
                "alive_state": st,
                "quality": {"grade": grade, "n_anchors": r.pos["n_anchors"] if r.pos else 0,
                            "residual_m": r.pos["residual_m"] if r.pos else None,
                            "reason": r.pos.get("reason") if r.pos else "no data"},
                "last_comm_ms": max(r.last_range_ms or 0, r.last_status_ms or 0) or None,
                "last_status_ms": r.last_status_ms,
                "status": r.status,
            }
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


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with open(CFG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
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
        c.subscribe([("rtls/v1/anchor/+/range", 0), ("rtls/v1/anchor/+/alive", 1), ("rtls/v1/anchor/+/raw", 0)])

    def on_message(c, userdata, m):
        try:
            msg = json.loads(m.payload)
        except ValueError:
            log.warning("bad JSON on %s", m.topic)
            return
        kind = m.topic.rsplit("/", 1)[-1]
        try:
            if kind == "range":
                eng.add_range(msg)
                eng.out.put(("range", msg))
            elif kind == "alive":
                eng.add_alive(msg)
            elif kind == "raw":
                eng.out.put(("raw", msg))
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
    while running:
        eng.tick()
        if time.time() - last_state >= period:
            eng.publish_all()
            last_state = time.time()
        for i in range(2000):
            try:
                kind, obj = eng.out.get(timeout=0.01 if i == 0 else 0)
            except queue.Empty:
                break
            try:
                store.write(kind, obj)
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
