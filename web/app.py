#!/usr/bin/env python3
"""RTLS web dashboard backend (pi01).

MQTT (rtls/v1/robot/+/state, rtls/v1/anchor/+/range|alive, rtls/v1/gateway/+/status) -> WebSocket /ws
REST: /api/anchors (GET; POST saves the site layout), /api/status, /api/history?tag=R0&from=<ms>&to=<ms>
Run: uvicorn app:app --host 0.0.0.0 --port 8000 (see rtls-web.service)
"""
import asyncio
import logging
import threading
import csv
import gzip
import zlib
import io
import re
import collections
import json
import os
import sqlite3
import time

import paho.mqtt.client as mqtt
from fastapi import Body, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse

import timesync

ENGINE_CFG = os.environ.get("ENGINE_CONFIG", "/etc/rtls/engine.json")
DB_PATH = os.environ.get("RTLS_DB", "/var/lib/rtls/rtls.sqlite")
MQTT_HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER")
MQTT_PASS = os.environ.get("MQTT_PASS")
HERE = os.path.dirname(os.path.abspath(__file__))

app = FastAPI(title="CROIS RTLS")
state = {"robots": {}, "anchor_rx": {}, "gateways": {}}
pos_times = {}
clients = set()
loop = None


def now_ms():
    return time.time_ns() // 1_000_000


DATA_DIR = os.environ.get("RTLS_DATA_DIR", "/var/lib/rtls")
LAYOUT_PATH = os.path.join(DATA_DIR, "layout.json")  # read by the engine every 2 s (overrides engine.json)
LAYOUT_KEYS = ("anchors", "tag_height", "default_tag_height", "solve_mode", "z3d", "obstacles")


def load_cfg():
    with open(ENGINE_CFG, encoding="utf-8") as f:
        cfg = json.load(f)
    try:
        with open(LAYOUT_PATH, encoding="utf-8") as f:
            lay = json.load(f)
        for k in LAYOUT_KEYS:
            if k in lay:
                cfg[k] = lay[k]
        cfg["_layout"] = {k: lay.get(k) for k in ("updated_ms", "note", "input")}
    except (OSError, ValueError):
        cfg["_layout"] = None
    return cfg


def num(v, lo, hi, what):
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{what}: 숫자가 아님")
    if not (lo <= v <= hi) or v != v:
        raise HTTPException(400, f"{what}: {lo}~{hi} 범위를 벗어남 ({v})")
    return round(v, 3)


async def broadcast(msg):
    dead = []
    text = json.dumps(msg)
    for ws in list(clients):
        try:
            await ws.send_text(text)
        except Exception:
            dead.append(ws)
    for ws in dead:
        clients.discard(ws)


def on_mqtt(topic, payload):
    """Only update the latest state here; browsers get one batched 'tick' message every TICK_S (see ticker)."""
    t = now_ms()
    parts = topic.split("/")
    if parts[2] == "anchor" and parts[-1] == "range":
        # 100 lines/s per anchor at 4 tags x 25 Hz: no JSON parsing, the arrival time is all the UI needs
        rx = state["anchor_rx"].setdefault(parts[3], {})
        rx["last_range_ms"] = t
        rng_count[parts[3]] = rng_count.get(parts[3], 0) + 1
        return
    try:
        msg = json.loads(payload)
    except ValueError:
        return
    if parts[2] == "robot" and parts[-1] == "state":
        # position rate computed here (the browser only sees 5 Hz ticks)
        q = pos_times.setdefault(msg["tag_id"], collections.deque())
        if msg.get("pos_valid") and msg.get("pos_ts_ms") and (not q or q[-1] != msg["pos_ts_ms"]):
            q.append(msg["pos_ts_ms"])
        while q and q[0] < t - 5000:
            q.popleft()
        if "pos_hz" not in msg:  # engine >= 2026-12-14 sends its own 25 Hz-based value
            msg["pos_hz"] = round(len(q) / 5, 1)
        state["robots"][msg["tag_id"]] = msg
    elif parts[2] == "anchor" and parts[-1] == "alive":
        rx = state["anchor_rx"].setdefault(msg["anchor_id"], {})
        rx["last_alive_ms"] = msg.get("rx_ts_ms", t)
        rx["pi"] = msg.get("pi")
    elif parts[2] == "gateway":
        if msg.get("online") and msg.get("last_seen"):  # that Pi's clock minus ours, seconds (message delay included)
            msg["clock_diff_s"] = round((msg["last_seen"] - t) / 1000, 1)
        state["gateways"][msg.get("pi", parts[3])] = msg


rng_count = {}  # range messages per anchor since the last rate update (source comparison on the dashboard)
rng_win = collections.deque()  # (t_ms, {anchor: count}) for the last RATE_WIN_MS
RATE_WIN_MS = 10000


def update_rates():
    """Per-anchor range lines/s over 10 s and the gap to the best anchor (= cycles this source missed)."""
    global rng_count
    t = now_ms()
    rng_win.append((t, rng_count))
    rng_count = {}
    while rng_win and rng_win[0][0] < t - RATE_WIN_MS:
        rng_win.popleft()
    if len(rng_win) < 2:
        return
    span = (rng_win[-1][0] - rng_win[0][0]) / 1000 or 1
    tot = collections.Counter()
    for _, c in list(rng_win)[1:]:
        tot.update(c)
    best = max(tot.values(), default=0)
    for a, n in tot.items():
        rx = state["anchor_rx"].setdefault(a, {})
        rx["range_hz"] = round(n / span, 1)
        rx["miss_vs_best_pct"] = round(100 * (best - n) / best, 2) if best else None


TICK_S = 0.2  # 5 Hz to browsers: one message with every robot, anchor and gateway


async def ticker():
    n = 0
    while True:
        await asyncio.sleep(TICK_S)
        n += 1
        if n % 5 == 0:  # once a second
            update_rates()
        if clients:
            try:  # MQTT thread may add a key while we serialise; skip that tick
                await broadcast({"type": "tick", "data": {"server_ts_ms": now_ms(), **state}})
            except RuntimeError:
                pass


@app.on_event("startup")
async def startup():
    global loop
    loop = asyncio.get_running_loop()
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="rtls-web")
    if MQTT_USER:
        c.username_pw_set(MQTT_USER, MQTT_PASS)
    c.reconnect_delay_set(1, 10)
    c.on_connect = lambda cl, u, f, rc, p: cl.subscribe(
        [("rtls/v1/robot/+/state", 1), ("rtls/v1/anchor/+/range", 0), ("rtls/v1/anchor/+/alive", 1),
         ("rtls/v1/gateway/+/status", 1)])
    c.on_message = lambda cl, u, m: on_mqtt(m.topic, m.payload)
    c.connect_async(MQTT_HOST, MQTT_PORT, keepalive=30)
    c.loop_start()
    app.state.mqtt = c
    app.state.ticker = asyncio.create_task(ticker())


@app.get("/")
def index():
    return FileResponse(os.path.join(HERE, "static", "index.html"))


VIEW_PATH = os.path.join(DATA_DIR, "view.json")  # dashboard view settings shared by every screen (not read by the engine)
VIEW_DEFAULT = {"margin_m": {"l": 10.0, "r": 10.0, "t": 10.0, "b": 10.0}}


@app.get("/api/view")
def get_view():
    try:
        with open(VIEW_PATH, encoding="utf-8") as f:
            v = json.load(f)
    except (OSError, ValueError):
        v = {}
    return {**VIEW_DEFAULT, **v}


@app.post("/api/view")
def save_view(body: dict = Body(...)):
    """{"margin_m": {"l": -X, "r": +X, "t": +Y, "b": -Y}} in metres: how far the map shows beyond the anchor box."""
    m = body.get("margin_m") or {}
    v = get_view()
    v["margin_m"] = {k: num(m.get(k, v["margin_m"][k]), 0, 500, f"여백 {k}") for k in ("l", "r", "t", "b")}
    tmp = VIEW_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(v, f)
    os.replace(tmp, VIEW_PATH)
    return v


@app.get("/api/anchors")
def anchors():
    cfg = load_cfg()
    return {"anchors": cfg["anchors"], "tag_height": cfg.get("tag_height", {}),
            "default_tag_height": cfg.get("default_tag_height", 1.0), "layout": cfg["_layout"],
            "solve_mode": cfg.get("solve_mode", "2d"), "z3d": cfg.get("z3d", {}),
            "obstacles": cfg.get("obstacles") or [], "obstacle_drop": cfg.get("obstacle_drop") or {}}


@app.post("/api/anchors")
def save_anchors(body: dict = Body(...)):
    """Save the site layout: {"anchors": {"A0": [x, y, z], ...}, "tag_height": {"R0": 1.0}, "default_tag_height": 1.0,
    "note": "...", "input": {...how it was entered...}}. The previous file is kept in layout_history/."""
    cfg = load_cfg()
    known = set(cfg["anchors"])
    src = body.get("anchors") or {}
    if set(src) != known:
        raise HTTPException(400, f"앵커 {sorted(known)} 전부 필요 (받음 {sorted(src)})")
    anchors = {}
    for a, v in src.items():
        if not isinstance(v, (list, tuple)) or len(v) != 3:
            raise HTTPException(400, f"{a}: [x, y, z] 필요")
        anchors[a] = [num(v[0], -500, 500, f"{a} x"), num(v[1], -500, 500, f"{a} y"), num(v[2], -5, 30, f"{a} z")]
    pts = [anchors[a][:2] for a in ("A0", "A1", "A3", "A2") if a in anchors] or [anchors[a][:2] for a in sorted(anchors)]
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            if (pts[i][0] - pts[j][0]) ** 2 + (pts[i][1] - pts[j][1]) ** 2 < 0.25 ** 2:
                raise HTTPException(400, "두 앵커가 25 cm보다 가까움 — 입력 확인")
    xs, ys = zip(*pts)
    hull_area = 0.5 * abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1])))
    if max(xs) - min(xs) < 0.5 or max(ys) - min(ys) < 0.5:
        raise HTTPException(400, "앵커가 거의 한 줄로 놓임 — 위치 계산 불가")
    th = {t: num(v, 0, 10, f"{t} 높이") for t, v in (body.get("tag_height") or cfg.get("tag_height", {})).items()}
    mode = body.get("solve_mode", cfg.get("solve_mode", "2d"))
    if mode not in ("2d", "3d"):
        raise HTTPException(400, "solve_mode는 2d 또는 3d")
    z3 = dict(cfg.get("z3d") or {})
    zin = body.get("z3d") or {}
    if "z_min_m" in zin:
        z3["z_min_m"] = num(zin["z_min_m"], -5, 30, "Z 최소")
    if "z_max_m" in zin:
        z3["z_max_m"] = num(zin["z_max_m"], -5, 30, "Z 최대")
    if z3.get("z_min_m", 0) >= z3.get("z_max_m", 3):
        raise HTTPException(400, "Z 최소가 최대보다 크거나 같음")
    lay = {"anchors": anchors, "tag_height": th, "solve_mode": mode, "z3d": z3,
           "obstacles": cfg.get("obstacles") or [],
           "default_tag_height": num(body.get("default_tag_height", cfg.get("default_tag_height", 1.0)), 0, 10, "기본 태그 높이"),
           "updated_ms": now_ms(), "note": str(body.get("note", ""))[:200], "input": body.get("input")}
    write_layout(lay, cfg)
    return {"ok": True, "layout": lay, "polygon_area_m2": round(hull_area, 2)}


@app.post("/api/obstacles")
def save_obstacles(body: dict = Body(...)):
    """{"obstacles": [{"name", "x", "y" (lowest corner), "w" (x size), "d" (y size)}, ...]} in metres: replaces the list."""
    src = body.get("obstacles")
    if not isinstance(src, list) or len(src) > 30:
        raise HTTPException(400, "obstacles: 목록 필요 (최대 30개)")
    obs = []
    for i, o in enumerate(src, 1):
        if not isinstance(o, dict):
            raise HTTPException(400, f"기둥 {i}: 형식 오류")
        n = str(o.get("name") or f"기둥 {i}")[:40]
        obs.append({"name": n, "x": num(o.get("x"), -500, 500, f"{n} X"), "y": num(o.get("y"), -500, 500, f"{n} Y"),
                    "w": num(o.get("w"), 0.05, 100, f"{n} 가로"), "d": num(o.get("d"), 0.05, 100, f"{n} 세로")})
    cfg = load_cfg()
    for o in obs:
        for a, p in cfg["anchors"].items():
            if o["x"] < p[0] < o["x"] + o["w"] and o["y"] < p[1] < o["y"] + o["d"]:
                raise HTTPException(400, f"{o['name']} 안에 앵커 {a}가 들어감. 위치를 확인하세요")
    lay = {**{k: cfg[k] for k in LAYOUT_KEYS if k in cfg}, **{k: v for k, v in (cfg["_layout"] or {}).items() if v is not None},
           "obstacles": obs}
    lay.setdefault("updated_ms", now_ms())
    write_layout(lay, cfg)
    return {"ok": True, "obstacles": obs}


def write_layout(lay, cfg):
    hist = os.path.join(DATA_DIR, "layout_history")
    os.makedirs(hist, exist_ok=True)
    if os.path.exists(LAYOUT_PATH):
        os.replace(LAYOUT_PATH, os.path.join(hist, time.strftime("layout_%Y%m%d_%H%M%S.json")))
    else:  # first save: keep the engine.json layout as the original
        with open(os.path.join(hist, "layout_original_engine_json.json"), "w", encoding="utf-8") as f:
            json.dump({k: cfg.get(k) for k in LAYOUT_KEYS}, f, indent=1)
    tmp = LAYOUT_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(lay, f, indent=1, ensure_ascii=False)
    os.replace(tmp, LAYOUT_PATH)


TIME_PATH = os.path.join(DATA_DIR, "time_sync.json")
time_lock = threading.Lock()


@app.post("/api/time")
def browser_time(request: Request, body: dict = Body(...)):
    """{"client_ms": <browser UTC epoch ms>, "force": true for the button}: see timesync.decide(). Returns the Pi - browser difference and what was done."""
    c = body.get("client_ms")
    if isinstance(c, bool) or not isinstance(c, (int, float)) or not 0 < c < 4e12:
        raise HTTPException(400, "client_ms: UTC epoch ms")
    with time_lock:  # two screens opened together must not set it twice
        s = now_ms()
        cfg = load_cfg().get("auto_time") or {}
        big = cfg.get("enabled") and abs(c - s) > 1000 * cfg.get("min_diff_s", 2)
        do, why = timesync.decide(cfg, c, s, state["gateways"], bool(big) and timesync.internet_synced(), timesync.already_done(TIME_PATH),
                                   force=body.get("force") is True)
        if do:
            who = request.client.host if request.client else ""
            try:
                timesync.apply(c, s, TIME_PATH, who)
            except Exception as e:
                logging.getLogger("uvicorn.error").error("time set failed: %s", e)
                do, why = False, "failed"
            else:
                logging.getLogger("uvicorn.error").warning("clock set from browser %s: %+.1f s", who, (c - s) / 1000)
    return {"set": do, "reason": why, "pi_minus_browser_s": round((s - c) / 1000, 1)}


@app.get("/api/status")
def status():
    return {"server_ts_ms": now_ms(), **state}


@app.get("/api/history")
def history(tag: str = "R0", from_ms: int = Query(None, alias="from"), to_ms: int = Query(None, alias="to"),
            limit: int = 20000, step_ms: int = 200):
    to_ms = to_ms or now_ms()
    from_ms = from_ms or to_ms - 10 * 60 * 1000
    db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT ts_ms, x_m, y_m, residual_m, n_anchors, pos_valid FROM pos "
            "WHERE tag_id=? AND ts_ms BETWEEN ? AND ? ORDER BY ts_ms LIMIT ?",
            (tag, from_ms, to_ms, limit)).fetchall()
    finally:
        db.close()
    if step_ms > 0:  # thin out to one point per step (25 Hz x 4 tags is far more than a chart needs)
        kept, last = [], None
        for r in rows:
            if last is None or r[0] - last >= step_ms:
                kept.append(r)
                last = r[0]
        rows = kept
    return {"tag": tag, "from": from_ms, "to": to_ms, "step_ms": step_ms,
            "points": [{"ts_ms": r[0], "x_m": r[1], "y_m": r[2], "residual_m": r[3], "n_anchors": r[4],
                        "pos_valid": bool(r[5])} for r in rows]}


# ---- data download (dashboard "데이터 다운로드") ---------------------------------------------
DL_TABLES = {  # table -> columns (all times are UTC epoch ms; ts_iso_kst added for reading)
    "pos": ["ts_ms", "tag_id", "seq", "x_m", "y_m", "z_m", "residual_m", "n_anchors", "pos_valid",
            "x_raw_m", "y_raw_m", "z_raw_m", "vdop", "dropped"],
    "range": ["ts_ms", "tag_id", "anchor_id", "src_anchor", "seq", "range_m"],
    "alive": ["ts_ms", "tag_id", "src_anchor", "alive", "boot_id", "status_seq", "accepted"],
    "state_event": ["ts_ms", "tag_id", "field", "old", "new"],
}
DL_MAX_MS = 7 * 86_400_000
KST = 9 * 3600


def _iso_kst(ms):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ms / 1000 + KST)) + f".{ms % 1000:03d}"


@app.get("/api/download/table")
def download_table(kind: str, from_ms: int = Query(..., alias="from"), to_ms: int = Query(..., alias="to"),
                   tag: str = ""):
    """CSV of one SQLite table for a time window (max 7 days), optionally one tag. Streams, so large windows are fine."""
    if kind not in DL_TABLES:
        raise HTTPException(400, f"kind: {sorted(DL_TABLES)}")
    if not 0 < to_ms - from_ms <= DL_MAX_MS:
        raise HTTPException(400, "기간은 0보다 크고 7일 이하")
    db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    have = {c[1] for c in db.execute(f"PRAGMA table_info({kind})")}
    cols = [c for c in DL_TABLES[kind] if c in have]
    sql = f"SELECT {', '.join(cols)} FROM {kind} WHERE ts_ms >= ? AND ts_ms < ?"
    args = [from_ms, to_ms]
    if tag:
        sql += " AND tag_id = ?"
        args.append(tag)
    sql += " ORDER BY ts_ms"

    def gen():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["ts_iso_kst"] + cols)
        try:
            cur = db.execute(sql, args)
            while True:
                rows = cur.fetchmany(5000)
                if not rows:
                    break
                for r in rows:
                    w.writerow([_iso_kst(r[0])] + list(r))
                yield buf.getvalue().encode("utf-8")
                buf.seek(0)
                buf.truncate()
        finally:
            db.close()
        if buf.getvalue():
            yield buf.getvalue().encode("utf-8")

    name = f"rtls_{kind}_{tag or 'all'}_{time.strftime('%Y%m%d_%H%M', time.gmtime(from_ms / 1000 + KST))}" \
           f"-{time.strftime('%Y%m%d_%H%M', time.gmtime(to_ms / 1000 + KST))}.csv"
    return StreamingResponse(gen(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


FILE_DIRS = {"raw": "raw", "jsonl": "jsonl"}  # raw: this Pi's anchor lines as received; jsonl: engine logs
FILE_RE = re.compile(r"^[A-Za-z0-9_]+\.jsonl(\.gz)?$")


@app.get("/api/download/files")
def download_files():
    """Files kept on this Pi (pi01): raw/A0_<UTC day>.jsonl[.gz] (anchor A0 serial lines with Pi receive time —
    every line carries the ranges to all anchors) and jsonl/<day>_<kind>.jsonl[.gz] (engine logs)."""
    out = []
    for k, d in FILE_DIRS.items():
        p = os.path.join(DATA_DIR, d)
        if not os.path.isdir(p):
            continue
        for n in sorted(os.listdir(p)):
            if FILE_RE.match(n):
                st = os.stat(os.path.join(p, n))
                out.append({"dir": k, "name": n, "bytes": st.st_size, "mtime_ms": int(st.st_mtime * 1000)})
    return {"files": out}


RAW_MAX_MS = 86_400_000
RAW_TS = re.compile(rb'"rx_ts_ms": ?(\d+)')


@app.get("/api/download/raw")
def download_raw(from_ms: int = Query(..., alias="from"), to_ms: int = Query(..., alias="to")):
    """This Pi's raw anchor lines (A0 on pi01) received in [from, to), max 24 h, as one .jsonl.gz.
    Reads the UTC-day files that cover the window (plain or .gz); lines are in receive order,
    so reading stops once it is 5 s past the end."""
    if not 0 < to_ms - from_ms <= RAW_MAX_MS:
        raise HTTPException(400, "기간은 0보다 크고 24시간 이하")
    rdir = os.path.join(DATA_DIR, "raw")
    days = sorted({time.strftime("%Y%m%d", time.gmtime(t / 1000)) for t in range(from_ms - from_ms % 86_400_000, to_ms, 86_400_000)})
    paths = []
    for d in days:
        for n in sorted(os.listdir(rdir)) if os.path.isdir(rdir) else []:
            if FILE_RE.match(n) and n.split("_", 1)[-1].split(".")[0] == d:
                paths.append(os.path.join(rdir, n))
    if not paths:
        raise HTTPException(404, "그 기간의 원본 파일이 없음 (보존 기간이 지났거나 Pi가 꺼져 있었음)")

    def gen():
        z = zlib.compressobj(6, zlib.DEFLATED, 31)  # gzip container
        out = []
        size = 0
        for path in paths:
            with (gzip.open(path, "rb") if path.endswith(".gz") else open(path, "rb")) as f:
                for line in f:
                    m = RAW_TS.search(line, 0, 120)
                    if not m:
                        continue
                    t = int(m.group(1))
                    if t >= to_ms + 5000:
                        break
                    if from_ms <= t < to_ms:
                        out.append(line)
                        size += len(line)
                        if size > 1 << 20:
                            yield z.compress(b"".join(out))
                            out, size = [], 0
        yield z.compress(b"".join(out)) + z.flush()

    name = f"rtls_raw_{os.path.basename(paths[0]).split('_')[0]}_{time.strftime('%Y%m%d_%H%M%S', time.gmtime(from_ms / 1000 + KST))}" \
           f"-{time.strftime('%Y%m%d_%H%M%S', time.gmtime(to_ms / 1000 + KST))}.jsonl.gz"
    return StreamingResponse(gen(), media_type="application/gzip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/download/file")
def download_file(dir: str, name: str):
    if dir not in FILE_DIRS or not FILE_RE.match(name):
        raise HTTPException(400, "잘못된 파일")
    path = os.path.join(DATA_DIR, FILE_DIRS[dir], name)
    if not os.path.isfile(path):
        raise HTTPException(404, "없음 (보존 기간이 지나 삭제됐을 수 있음)")
    return FileResponse(path, filename=name, media_type="application/gzip" if name.endswith(".gz") else "application/x-ndjson")


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    await ws.send_text(json.dumps({"type": "snapshot", "data": {"server_ts_ms": now_ms(), **state}}))
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        clients.discard(ws)
