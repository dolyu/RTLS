#!/usr/bin/env python3
"""RTLS web dashboard backend (pi01).

MQTT (rtls/v1/robot/+/state, rtls/v1/anchor/+/range|alive, rtls/v1/gateway/+/status) -> WebSocket /ws
REST: /api/anchors, /api/status, /api/history?tag=R0&from=<ms>&to=<ms>
Run: uvicorn app:app --host 0.0.0.0 --port 8000 (see rtls-web.service)
"""
import asyncio
import collections
import json
import os
import sqlite3
import time

import paho.mqtt.client as mqtt
from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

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


def load_cfg():
    with open(ENGINE_CFG, encoding="utf-8") as f:
        return json.load(f)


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


@app.get("/api/anchors")
def anchors():
    cfg = load_cfg()
    return {"anchors": cfg["anchors"], "tag_height": cfg.get("tag_height", {})}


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
