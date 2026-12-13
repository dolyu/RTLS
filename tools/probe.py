#!/usr/bin/env python3
"""Wait for the first MQTT message matching a topic (and optional JSON field=value) and print the delay.

  probe.py --topic 'rtls/v1/anchor/A1/range' [--field alive_state --value OFFLINE] [--timeout 60] [--after-ms <epoch ms>]
Prints JSON {"topic", "elapsed_ms", "msg_ts_ms"} or {"timeout": true}. Uses MQTT_* env (rtls.env).
"""
import argparse
import json
import os
import sys
import threading
import time

import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("--topic", required=True)
ap.add_argument("--field")
ap.add_argument("--value")
ap.add_argument("--timeout", type=float, default=60)
ap.add_argument("--after-ms", type=int, default=0, help="ignore messages whose rx/ts is older than this")
a = ap.parse_args()

start = time.time_ns() // 1_000_000
ref = a.after_ms or start
done = threading.Event()
result = {}


def on_connect(c, u, f, rc, p):
    c.subscribe(a.topic, qos=1)


def on_message(c, u, m):
    try:
        msg = json.loads(m.payload)
    except ValueError:
        msg = {}
    ts = msg.get("rx_ts_ms") or msg.get("ts_ms") or msg.get("last_seen") or (time.time_ns() // 1_000_000)
    if ts < ref:
        return
    if a.field:
        v = msg
        for k in a.field.split("."):
            v = v.get(k) if isinstance(v, dict) else None
        if str(v) != a.value:
            return
    now = time.time_ns() // 1_000_000
    result.update(topic=m.topic, elapsed_ms=now - ref, msg_ts_ms=ts)
    done.set()


c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"probe-{os.getpid()}")
if os.environ.get("MQTT_USER"):
    c.username_pw_set(os.environ["MQTT_USER"], os.environ.get("MQTT_PASS"))
c.on_connect, c.on_message = on_connect, on_message
c.reconnect_delay_set(1, 2)
c.connect_async(os.environ.get("MQTT_HOST", "127.0.0.1"), int(os.environ.get("MQTT_PORT", "1883")))
c.loop_start()
ok = done.wait(a.timeout)
c.loop_stop()
print(json.dumps(result if ok else {"timeout": True, "topic": a.topic}))
sys.exit(0 if ok else 1)
