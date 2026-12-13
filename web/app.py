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
last_push, last_sig, pos_times = {}, {}, {}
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
    try:
        msg = json.loads(payload)
    except ValueError:
        return
    t = now_ms()
    parts = topic.split("/")
    if topic.startswith("rtls/v1/robot/") and parts[-1] == "state":
        # position rate computed here (browser pushes are throttled, so it cannot count itself)
        q = pos_times.setdefault(msg["tag_id"], collections.deque())
        if msg.get("pos_valid") and msg.get("pos_ts_ms") and (not q or q[-1] != msg["pos_ts_ms"]):
            q.append(msg["pos_ts_ms"])
        while q and q[0] < t - 5000:
            q.popleft()
        msg["pos_hz"] = round(len(q) / 5, 1)
        state["robots"][msg["tag_id"]] = msg
        out = {"type": "state", "data": msg}
    elif topic.startswith("rtls/v1/anchor/") and parts[-1] in ("range", "alive"):
        a = msg["anchor_id"]
        rx = state["anchor_rx"].setdefault(a, {})
        rx[f"last_{parts[-1]}_ms"] = msg.get("rx_ts_ms", t)
        rx["pi"] = msg.get("pi")
        if parts[-1] == "range":
            rx["ranges_m"] = msg.get("ranges_m")
        out = {"type": "anchor", "data": {"anchor_id": a, **rx}}
    elif topic.startswith("rtls/v1/gateway/"):
        state["gateways"][msg.get("pi", parts[3])] = msg
        out = {"type": "gateway", "data": msg}
    else:
        return
    # throttle pushes to browsers (robot 10/s, anchor 4/s, gateway always); state above is always current
    d = out["data"]
    key = (out["type"], d.get("tag_id") or d.get("anchor_id") or d.get("pi"))
    if out["type"] == "state":
        sig = (d.get("pos_valid"), d.get("alive_state"), (d.get("quality") or {}).get("grade"))
        if sig != last_sig.get(key):
            last_sig[key] = sig
            last_push[key] = 0
    gap = {"state": 100, "anchor": 250}.get(out["type"], 0)
    if t - last_push.get(key, 0) < gap:
        return
    last_push[key] = t
    if loop:
        asyncio.run_coroutine_threadsafe(broadcast(out), loop)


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
            limit: int = 20000):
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
    return {"tag": tag, "from": from_ms, "to": to_ms,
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
