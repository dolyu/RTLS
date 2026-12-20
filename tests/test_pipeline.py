"""Offline tests: parser diagnostics, position grouping, Alive/Offline rules.

Run on any PC:  python -m pytest -q tests   (needs numpy, pytest; paho is stubbed)
"""
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "gateway"), os.path.join(ROOT, "engine")]
if "paho" not in sys.modules:  # stub so engine imports without paho installed
    p, pm, pc = (types.ModuleType(n) for n in ("paho", "paho.mqtt", "paho.mqtt.client"))
    p.mqtt, pm.client = pm, pc
    sys.modules.update({"paho": p, "paho.mqtt": pm, "paho.mqtt.client": pc})

import engine  # noqa: E402
from uwb_parser import parse_line  # noqa: E402

CFG = {
    "anchors": {"A0": [0, 0, 1.0], "A1": [1.5, 0, 1.0], "A2": [0, 1.5, 1.0], "A3": [1.5, 1.5, 1.0]},
    "default_tag_height": 1.0, "range_scale": 1.0, "range_offset_m": 0.0, "range_min_m": 0.05, "range_max_m": 30,
    "group_window_ms": 100, "max_data_age_ms": 1000, "max_residual_m": 0.5, "good_residual_m": 0.2,
    "min_anchors": 3, "min_area_m2": 0.5, "offline_after_ms": 2000, "status_timeout_ms": 2000,
}


# ---------------------------------------------------------------- parser
def test_range_ok():
    k, d, p = parse_line("AT+RANGE=tid:0,mask:0F,seq:87,range:(106,107,65,90,0,0,0,0),ancid:(0,1,2,3,-1,-1,-1,-1)")
    assert k == "range" and p == []
    assert d["tid"] == 0 and d["seq"] == 87 and d["mask"] == "0F"
    assert d["ranges"] == {0: 1.06, 1: 1.07, 2: 0.65, 3: 0.90}


def test_range_zero_and_bad_mask_logged():
    k, d, p = parse_line("AT+RANGE=tid:0,mask:07,seq:1,range:(100,0,90,50,0,0,0,0),ancid:(0,1,2,3,-1,-1,-1,-1)")
    assert "zero_range:A1" in p                       # bit set, value 0
    assert "bad_mask:slot3_range_without_bit" in p    # value without bit
    assert d["ranges"] == {0: 1.0, 2: 0.9}


def test_range_parse_fail():
    k, d, p = parse_line("AT+RANGE=tid:x,mask:zz,range:(1,2")
    assert k == "error" and p and p[0].startswith("parse_fail")


def test_rdata_status():
    k, d, p = parse_line("AT+RDATA=0,0,123456,12,1|A3F0|00042")
    assert k == "rdata" and p == []
    assert d["status"] == {"alive": "1", "boot_id": "A3F0", "status_seq": 42}


def test_rdata_unknown_payload():
    k, d, p = parse_line("AT+RDATA=0,0,1,5,hello")
    assert "rdata_unknown_payload" in p and d["status"] is None


# ---------------------------------------------------------------- engine
class FakeClient:
    def __init__(self):
        self.msgs = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.msgs.append((topic, payload))


@pytest.fixture
def eng(monkeypatch):
    clock = {"t": 1_000_000}
    monkeypatch.setattr(engine, "now_ms", lambda: clock["t"])
    e = engine.Engine(dict(CFG), FakeClient())
    e.clock = clock
    return e


def rng(t, seq, src="A0", d=1.0607):
    return {"anchor_id": src, "tag_id": "R0", "range_seq": seq, "rx_ts_ms": t,
            "ranges_m": {"A0": d, "A1": d, "A2": d, "A3": d}}


def st(t, alive, seq, boot="0001", src="A0"):
    return {"anchor_id": src, "tag_id": "R0", "alive": alive, "boot_id": boot, "status_seq": seq, "rx_ts_ms": t}


def test_position_dedup_and_centre(eng):
    t = eng.clock["t"]
    for src in ("A0", "A1", "A2", "A3"):
        eng.add_range(rng(t, 5, src))
    eng.clock["t"] += 150
    eng.tick()
    eng.add_range(rng(t, 5, "A3"))  # late duplicate
    eng.clock["t"] += 150
    eng.tick()
    pos = [o for k, o in list(eng.out.queue) if k == "pos"]
    assert len(pos) == 1 and pos[0]["pos_valid"]
    assert abs(pos[0]["x_m"] - 0.75) < 0.01 and abs(pos[0]["y_m"] - 0.75) < 0.01
    assert eng.counters["late_dup"] == 1


def test_two_anchors_invalid(eng):
    t = eng.clock["t"]
    m = rng(t, 9)
    m["ranges_m"] = {"A0": 1.06, "A1": 1.06}
    eng.add_range(m)
    eng.clock["t"] += 150
    eng.tick()
    pos = [o for k, o in list(eng.out.queue) if k == "pos"][0]
    assert not pos["pos_valid"] and "only 2" in pos["reason"]


def state(eng):
    r = eng.robots["R0"]
    return eng.alive_state(r, eng.clock["t"])


def test_alive_rules(eng):
    t = eng.clock["t"]
    eng.add_range(rng(t, 1))
    assert state(eng) == "UNKNOWN"                  # ranging but no status yet
    eng.add_alive(st(t, "U", 1))
    assert state(eng) == "UNKNOWN"                  # node booting
    eng.add_alive(st(t, "1", 2))
    assert state(eng) == "ALIVE"
    eng.add_alive(st(t, "0", 3))
    assert state(eng) == "NOT_ALIVE"
    eng.add_alive(st(t, "1", 2))                    # older seq: ignored
    assert state(eng) == "NOT_ALIVE" and eng.counters["alive_old"] == 1
    eng.add_alive(st(t, "0", 3, src="A2"))          # same packet via another anchor
    assert eng.counters["alive_dup"] == 1
    eng.add_alive(st(t, "1", 1, boot="BEEF"))       # new boot id: accepted
    assert state(eng) == "ALIVE"


def test_status_only_blocked_gives_unknown(eng):
    t = eng.clock["t"]
    eng.add_alive(st(t, "1", 1))
    eng.add_range(rng(t, 1))
    eng.clock["t"] += 1500
    eng.add_range(rng(eng.clock["t"], 2))            # ranging continues, status stops
    eng.clock["t"] += 1000
    assert state(eng) == "UNKNOWN"                   # 2.5 s after last status


def test_offline_after_2s(eng):
    t = eng.clock["t"]
    eng.add_alive(st(t, "1", 1))
    eng.add_range(rng(t, 1))
    eng.clock["t"] += 1900
    assert state(eng) == "ALIVE"
    eng.clock["t"] += 200
    assert state(eng) == "OFFLINE"


def test_old_data_ignored(eng):
    t = eng.clock["t"]
    eng.add_alive(st(t - 5000, "1", 1))              # replayed / stale after reconnect
    eng.add_range(rng(t, 1))
    assert state(eng) == "UNKNOWN"


# ---------------------------------------------------------------- optional height (solve_mode 3d)
def _solve_once(eng, true_xyz):
    import math
    t = eng.clock["t"]
    rr = {a: math.dist(p, true_xyz) - eng.cfg["range_offset_m"] for a, p in eng.anchors.items()}
    eng.add_range({"anchor_id": "A0", "tag_id": "R0", "range_seq": 7, "rx_ts_ms": t, "ranges_m": rr})
    eng.clock["t"] += 150
    eng.tick()
    return [o for k, o in list(eng.out.queue) if k == "pos"][-1]


def test_2d_default_has_no_height(eng):
    p = _solve_once(eng, (0.75, 0.75, 1.0))
    assert p["solve_mode"] == "2d" and p["z_m"] is None and not p["z_valid"] and p["pos_valid"]


def test_3d_mixed_anchor_heights(eng):
    eng.cfg["solve_mode"] = "3d"
    eng.cfg["z3d"] = {"min_anchors": 4, "max_vdop": 4.0, "z_min_m": 0.0, "z_max_m": 3.0}
    eng.anchors = eng.cfg["anchors"] = {"A0": [0, 0, 2.5], "A1": [1.5, 0, 0.3], "A2": [0, 1.5, 0.3], "A3": [1.5, 1.5, 2.5]}
    p = _solve_once(eng, (0.5, 0.9, 1.6))
    assert p["pos_valid"] and p["z_valid"]
    assert abs(p["x_m"] - 0.5) < 0.02 and abs(p["y_m"] - 0.9) < 0.02 and abs(p["z_m"] - 1.6) < 0.02


def test_3d_flat_anchors_fall_back_to_2d(eng):
    eng.cfg["solve_mode"] = "3d"
    eng.cfg["z3d"] = {"min_anchors": 4, "max_vdop": 4.0, "z_min_m": 0.0, "z_max_m": 3.0}
    p = _solve_once(eng, (0.75, 0.75, 1.0))  # anchors and tag all at 1.0 m: height not observable
    assert p["pos_valid"] and not p["z_valid"] and p["z_m"] is None and "vdop" in p.get("z_reason", "")


def test_3d_brief_3_anchor_fix_keeps_window_z(eng):
    """Latest fix is 2D (one anchor missing) but the 1 s window has 3D fixes: published state keeps Z (no 'Z 없음' blink)."""
    import json
    import math
    eng.cfg["solve_mode"] = "3d"
    eng.cfg["z3d"] = {"min_anchors": 4, "max_vdop": 4.0, "z_min_m": 0.0, "z_max_m": 3.0}
    eng.cfg["output_median"] = {"enabled": True, "window_ms": 1000, "source": "filtered"}
    eng.anchors = eng.cfg["anchors"] = {"A0": [0, 0, 2.5], "A1": [1.5, 0, 0.3], "A2": [0, 1.5, 0.3], "A3": [1.5, 1.5, 2.5]}
    p = _solve_once(eng, (0.5, 0.9, 1.6))
    assert p["z_valid"]
    t = eng.clock["t"]
    rr = {a: math.dist(xyz, (0.5, 0.9, 1.6)) - eng.cfg["range_offset_m"] for a, xyz in eng.anchors.items() if a != "A1"}
    eng.add_range({"anchor_id": "A0", "tag_id": "R0", "range_seq": 8, "rx_ts_ms": t, "ranges_m": rr})
    eng.clock["t"] += 150
    eng.tick()
    last = [o for k, o in list(eng.out.queue) if k == "pos"][-1]
    assert last["pos_valid"] and not last["z_valid"]          # the fix itself is 2D
    eng.publish_state(eng.robots["R0"])
    msg = json.loads(eng.client.msgs[-1][1])
    assert msg["z_valid"] and abs(msg["z_m"] - 1.6) < 0.05      # the published state still has Z


def test_outside_speed_limit_and_adaptive(eng):
    """Outside the anchor box a filtered jump is capped at max_mps; inside it is not. Adaptive Kalman: a poor fix moves less."""
    import math
    eng.anchors = {"A0": [0, 0, 1], "A1": [1.5, 0, 1], "A2": [0, 1.5, 1], "A3": [1.5, 1.5, 1]}
    fc = eng.cfg["position_filter"] = {"enabled": True, "type": "kalman", "kalman": {"q_accel": 0.5, "meas_sd_m": 0.1, "gate_sigma": 3.0,
                                       "reset_after_ms": 1000}, "outside_speed_limit": {"enabled": True, "max_mps": 1.5}}
    r = eng.robot("R0")
    t = 1000
    for i in range(10):
        eng.smooth(r, t + 40 * i, 3.0, 0.75)                   # settled 1.5 m outside (x > 1.5)
    x, y = eng.smooth(r, t + 400, 5.0, 0.75)                     # 2 m jump in 40 ms
    assert x - 3.0 <= 1.5 * 0.04 + 0.02 + 1e-9
    r2 = eng.robot("R2")
    for i in range(10):
        eng.smooth(r2, t + 40 * i, 0.75, 0.75)                 # inside: no cap (the Kalman gate still limits)
    x2, _ = eng.smooth(r2, t + 400, 1.4, 0.75)
    assert x2 - 0.75 > 0.08
    # adaptive: same jump, poor fix (residual 0.6 m) moves the estimate less than a good one
    fc["outside_speed_limit"]["enabled"] = False
    fc["kalman"]["adaptive"] = {"enabled": True, "hdop_ref": 1.1, "residual_ref_m": 0.15}
    res = []
    for tag, q in (("R1", (0.05, 1.0)), ("R3", (0.6, 1.0))):
        rr = eng.robot(tag)
        for i in range(10):
            eng.smooth(rr, t + 40 * i, 0.75, 0.75, quality=(0.05, 1.0))
        res.append(eng.smooth(rr, t + 400, 1.0, 0.75, quality=q)[0] - 0.75)
    assert res[1] < res[0] / 2


def test_debug_stages_in_state(eng):
    """debug_stages on: state carries the fix at each stage (raw, robust, kalman, filtered, final); published x/y unchanged."""
    import json
    eng.cfg["debug_stages"] = {"enabled": True}
    _solve_once(eng, (0.5, 0.9, 1.0))
    eng.publish_state(eng.robots["R0"])
    msg = json.loads(eng.client.msgs[-1][1])
    st = msg["stages"]
    assert set(st) == {"raw", "robust", "kalman", "filtered", "final"}
    assert st["final"] == [msg["x_m"], msg["y_m"]]
    assert abs(st["raw"][0] - 0.5) < 0.05 and abs(st["raw"][1] - 0.9) < 0.05
    eng.cfg["debug_stages"] = {"enabled": False}
    eng.publish_state(eng.robots["R0"])
    assert "stages" not in json.loads(eng.client.msgs[-1][1])


def test_drop_only_anchor_that_reads_long(eng):
    """Centre of the 2026-12-20 site: A2 behind a pillar read 5 m long and plain leave-one-out dropped A3 (6 m error)."""
    eng.cfg.update(solve_mode="2d", max_residual_m=1.5, robust_weights={"enabled": True, "long_m": 0.1, "short_m": 0.3},
                   tag_height={"R0": 0.73}, range_offset_m=-0.6, range_offset_m_by_anchor={}, range_scale=1.0)
    eng.anchors = dict(A0=[0, 0, 2.2], A1=[9.0, 0, 2.0], A2=[0, 6.8, 2.2], A3=[9.0, 6.8, 2.0])
    ranges = {"A0": [6.07], "A1": [5.83], "A2": [11.39], "A3": [6.19]}

    def fix(seq, **lo):
        eng.cfg["outlier_leave_one_out"] = dict({"enabled": True, "try_above_residual_m": 0.5, "improve_ratio": 1.0}, **lo)
        eng.robots.clear()
        eng.solve(("R0", seq), {"ts": eng.clock["t"], "ranges": ranges, "src": {"A0"}})
        while True:
            kind, o = eng.out.get_nowait()
            if kind == "pos":
                return o

    assert fix(1)["dropped"] == "A3"
    o = fix(2, min_excess_long_m=0.5, max_residual_after_m=0.5)
    assert o["dropped"] == "A2" and o["pos_valid"]
    assert abs(o["x_raw_m"] - 4.5) < 0.6 and abs(o["y_raw_m"] - 3.4) < 0.7


def test_pillar_hides_anchor(eng):
    assert engine.crosses_box((4.8, 3.0), (0, 6.8), (0.97, 4.73, 1.905, 5.765))
    assert not engine.crosses_box((2.1, 2.3), (0, 0), (0.97, 4.73, 1.905, 5.765))
    import math
    eng.anchors = dict(A0=[0, 0, 2.2], A1=[9.0, 0, 2.0], A2=[0, 6.8, 2.2], A3=[9.0, 6.8, 2.0])
    eng.cfg.update(tag_height={"R0": 1.2}, max_residual_m=1.5, obstacles=[{"name": "p", "x": 0.97, "y": 4.73, "w": 0.935, "d": 1.035}],
                   obstacle_drop={"enabled": True, "margin_m": 0.1})
    p = (4.8, 3.0, 1.2)

    def fix(seq, **extra):
        rr = {a: [math.dist(q, p) + extra.get(a, 0)] for a, q in eng.anchors.items()}
        eng.solve(("R0", seq), {"ts": eng.clock["t"], "ranges": rr, "src": {"A0"}})
        return [o for k, o in list(eng.out.queue) if k == "pos"][-1]

    assert fix(1)["blocked"] == []  # no earlier position yet
    o = fix(2, A2=0.4)
    assert o["blocked"] == ["A2"] and o["n_anchors"] == 3 and math.dist((o["x_raw_m"], o["y_raw_m"]), p[:2]) < 0.02
    assert fix(3, A0=3.0)["blocked"] == []  # the clear anchors disagree: all are used again
    eng.clock["t"] += 5000
    assert fix(4)["blocked"] == []  # last position too old
    eng.cfg["obstacle_drop"] = {"enabled": False}
    assert fix(5)["blocked"] == []
