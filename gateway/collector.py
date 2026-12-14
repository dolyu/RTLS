#!/usr/bin/env python3
"""RTLS USB collector v2 (one per Pi). Topics per work instruction 05-2:

  rtls/v1/anchor/<A>/raw     QoS0  {anchor_id, pi, rx_ts_ms, raw}
  rtls/v1/anchor/<A>/range   QoS0  {anchor_id, tag_id, uwb_tid, range_m (this anchor), range_seq, rx_ts_ms,
                                    mask, ranges_m {A0..}}  (one per AT+RANGE line)
  rtls/v1/anchor/<A>/alive   QoS1  {anchor_id, tag_id, alive, boot_id, status_seq, rx_ts_ms, raw_data}
  rtls/v1/gateway/<pi>/status QoS1 retained {online, last_seen, anchor_id, serial_ok, last_uwb_rx_ms, counters}
                                    LWT = online false

Every bad line (parse failure, bad mask, zero/missing range, unknown RDATA payload) is logged
(rate-limited per kind) and counted; counters are published in the status message every 5 s.
USB and MQTT reconnect by themselves; on reconnect only new serial data is sent (no backlog).
"""
import json
import logging
import os
import signal
import sys
import time
from collections import Counter

import paho.mqtt.client as mqtt
import serial

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from uwb_parser import parse_line  # noqa: E402

ANCHOR_ID = os.environ.get("ANCHOR_ID", "A0")
PI_NAME = os.environ.get("PI_NAME", os.uname().nodename)
PI_SHORT = PI_NAME.replace("rtls-", "")
UWB_PORT = os.environ.get("UWB_PORT", "/dev/ttyUSB0")
UWB_BAUD = int(os.environ.get("UWB_BAUD", "115200"))
MQTT_HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_USER = os.environ.get("MQTT_USER")
MQTT_PASS = os.environ.get("MQTT_PASS")
TAG_MAP_PATH = os.environ.get("TAG_MAP", "/etc/rtls/tag_map.json")
STATUS_EVERY_S = 5

BASE = f"rtls/v1/anchor/{ANCHOR_ID}"
T_STATUS = f"rtls/v1/gateway/{PI_SHORT}/status"

log = logging.getLogger("collector")
running = True
stats = Counter()
total = Counter()
last_warn = {}
serial_ok = False
last_uwb_rx_ms = None


def now_ms():
    return time.time_ns() // 1_000_000


def load_tag_map():
    try:
        with open(TAG_MAP_PATH, encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items() if not k.startswith("_")}
    except (OSError, ValueError):
        return {}


TAG_MAP = load_tag_map()


def tag_name(uwb_id):
    return TAG_MAP.get(uwb_id, f"R{uwb_id}")


def warn(kind, msg, *args):
    stats[kind] += 1
    total[kind] += 1
    t = time.time()
    if t - last_warn.get(kind, 0) >= 5:  # at most one log line per kind per 5 s
        last_warn[kind] = t
        log.warning("[%s] " + msg + " (count %d)", kind, *args, total[kind])


def status_payload(online):
    return json.dumps({
        "pi": PI_SHORT, "anchor_id": ANCHOR_ID, "online": online, "last_seen": now_ms(),
        "serial_ok": serial_ok, "uwb_port": UWB_PORT, "last_uwb_rx_ms": last_uwb_rx_ms,
        "counters_5s": dict(stats), "counters_total": dict(total),
    })


def make_client():
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"gw-{ANCHOR_ID}")
    if MQTT_USER:
        c.username_pw_set(MQTT_USER, MQTT_PASS)
    c.will_set(T_STATUS, json.dumps({"pi": PI_SHORT, "anchor_id": ANCHOR_ID, "online": False}), qos=1, retain=True)
    c.reconnect_delay_set(min_delay=1, max_delay=5)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.warning("MQTT connect failed: %s", reason_code)
            return
        log.info("MQTT connected to %s:%s", MQTT_HOST, MQTT_PORT)
        client.publish(T_STATUS, status_payload(True), qos=1, retain=True)

    def on_disconnect(client, userdata, flags, reason_code, properties):
        log.warning("MQTT disconnected: %s", reason_code)

    c.on_connect = on_connect
    c.on_disconnect = on_disconnect
    c.connect_async(MQTT_HOST, MQTT_PORT, keepalive=5)
    c.loop_start()
    return c


RAW_DIR = os.environ.get("RAW_DIR", "/var/lib/rtls/raw")
_raw_file = [None, None]  # (day, file)


def archive_raw(ts, raw_json):
    """Keep every serial line locally (one JSONL per anchor per UTC day), independent of the network."""
    day = time.strftime("%Y%m%d", time.gmtime(ts / 1000))
    try:
        if _raw_file[0] != day:
            if _raw_file[1]:
                _raw_file[1].close()
            os.makedirs(RAW_DIR, exist_ok=True)
            _raw_file[:] = [day, open(os.path.join(RAW_DIR, f"{ANCHOR_ID}_{day}.jsonl"), "a", buffering=1 << 16)]
        _raw_file[1].write(raw_json + "\n")
    except OSError as e:
        warn("raw_archive", "raw archive write failed: %s", e)


def handle_line(client, line):
    global last_uwb_rx_ms
    ts = now_ms()
    last_uwb_rx_ms = ts
    stats["lines"] += 1
    total["lines"] += 1
    raw_json = json.dumps({"anchor_id": ANCHOR_ID, "pi": PI_SHORT, "rx_ts_ms": ts, "raw": line})
    client.publish(f"{BASE}/raw", raw_json, qos=0)
    archive_raw(ts, raw_json)
    kind, data, problems = parse_line(line)
    for p in problems:
        warn(p.split(":")[0], "%s in %r", p, line)
    if kind == "range":
        stats["range"] += 1
        total["range"] += 1
        if not data["ranges"]:
            return
        own = data["ranges"].get(int(ANCHOR_ID[1:]))
        msg = {
            "anchor_id": ANCHOR_ID, "pi": PI_SHORT, "tag_id": tag_name(data["tid"]), "uwb_tid": data["tid"],
            "range_m": None if own is None else round(own, 3), "range_seq": data["seq"], "rx_ts_ms": ts,
            "mask": data["mask"], "ranges_m": {f"A{a}": round(v, 3) for a, v in sorted(data["ranges"].items())},
        }
        client.publish(f"{BASE}/range", json.dumps(msg), qos=0)
    elif kind == "rdata":
        stats["rdata"] += 1
        total["rdata"] += 1
        st = data.get("status")
        if st is None or data.get("src_id") is None:
            return
        msg = {
            "anchor_id": ANCHOR_ID, "pi": PI_SHORT, "tag_id": tag_name(data["src_id"]), "uwb_tid": data["src_id"],
            "alive": st["alive"], "boot_id": st["boot_id"], "status_seq": st["status_seq"], "rx_ts_ms": ts,
            "raw_data": data["data"],
        }
        client.publish(f"{BASE}/alive", json.dumps(msg), qos=1)
    elif kind == "error":
        stats["parse_fail"] += 1
        total["parse_fail"] += 1


def serial_loop(client):
    global serial_ok
    last_status = 0
    while running:
        try:
            with serial.Serial(UWB_PORT, UWB_BAUD, timeout=0.5) as s:
                serial_ok = True
                log.info("serial open %s", UWB_PORT)
                s.reset_input_buffer()  # drop stale bytes; send newest data first
                buf = b""
                while running:
                    chunk = s.read(512)
                    if chunk:
                        buf += chunk
                        while b"\n" in buf:
                            raw, buf = buf.split(b"\n", 1)
                            line = raw.decode("ascii", errors="replace").strip()
                            if line:
                                handle_line(client, line)
                        if len(buf) > 4096:
                            warn("parse_fail", "line too long, dropped %d bytes%s", len(buf), "")
                            buf = b""
                    if time.time() - last_status >= STATUS_EVERY_S:
                        client.publish(T_STATUS, status_payload(True), qos=1, retain=True)
                        stats.clear()
                        last_status = time.time()
        except (serial.SerialException, OSError) as e:
            if serial_ok:
                log.warning("serial lost on %s: %s", UWB_PORT, e)
            serial_ok = False
            if time.time() - last_status >= STATUS_EVERY_S:
                client.publish(T_STATUS, status_payload(True), qos=1, retain=True)
                last_status = time.time()
            time.sleep(1)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    def stop(*_):
        global running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    client = make_client()
    try:
        serial_loop(client)
    finally:
        try:
            client.publish(T_STATUS, status_payload(False), qos=1, retain=True).wait_for_publish(2)
        except (RuntimeError, ValueError):
            pass
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
