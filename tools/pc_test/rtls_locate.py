"""First RTLS position test: read AT+RANGE from UWB USB ports, compute tag X, Y.

Usage (Windows PowerShell / Linux):
  python rtls_locate.py --sim                      # no hardware, check the program works
  python rtls_locate.py --port COM5                # one device (e.g. A0) reports all anchors
  python rtls_locate.py --port COM5 COM6 COM7 COM8 # each anchor on its own port
  python rtls_locate.py --replay logs/raw_xxx.log  # re-run a saved raw log
  add --plot for a live 2D map (needs matplotlib)

Outputs in logs/: raw_<time>.log (every serial line with PC time) and pos_<time>.csv.
"""
import argparse
import csv
import json
import math
import os
import queue
import random
import sys
import threading
import time

from rtls_parser import parse_range, parse_rdata
from rtls_solver import geometry_ok, solve_xy

HERE = os.path.dirname(os.path.abspath(__file__))


def now_ms():
    return time.time_ns() // 1_000_000


# ---------------------------------------------------------------- sources
def serial_reader(port, baud, out_q, stop):
    import serial  # pyserial

    while not stop.is_set():
        try:
            with serial.Serial(port, baud, timeout=1) as ser:
                print(f"[{port}] opened")
                while not stop.is_set():
                    line = ser.readline().decode("ascii", errors="replace").strip()
                    if line:
                        out_q.put((now_ms(), port, line))
        except Exception as e:  # unplugged, busy port, ...
            print(f"[{port}] error: {e} - retry in 2 s")
            time.sleep(2)


def replay_reader(path, out_q, stop, speed):
    with open(path, encoding="utf-8") as f:
        prev = None
        for row in f:
            parts = row.rstrip("\n").split("\t", 2)
            if len(parts) != 3:
                continue
            ts, port, line = int(parts[0]), parts[1], parts[2]
            if prev is not None and speed > 0:
                time.sleep(max(0, (ts - prev) / 1000 / speed))
            prev = ts
            out_q.put((ts, port, line))
            if stop.is_set():
                return
    out_q.put(None)


def sim_reader(cfg, out_q, stop, hz=10, noise_m=0.05):
    anchors = {int(k): v for k, v in cfg["anchors"].items()}
    xs = [v[0] for v in anchors.values()]
    ys = [v[1] for v in anchors.values()]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    rad = 0.35 * min(max(xs) - min(xs), max(ys) - min(ys))
    zt = cfg.get("default_tag_height", 1.0)
    seq = 0
    t0 = time.time()
    while not stop.is_set():
        t = time.time() - t0
        x, y = cx + rad * math.cos(t / 4), cy + rad * math.sin(t / 4)
        rng, anc = [], []
        for aid in range(8):
            if aid in anchors:
                ax, ay, az = anchors[aid]
                d = math.sqrt((x - ax) ** 2 + (y - ay) ** 2 + (zt - az) ** 2) + random.gauss(0, noise_m)
                rng.append(str(int(round(d * 100))))
                anc.append(str(aid))
            else:
                rng.append("0")
                anc.append("-1")
        mask = sum(1 << a for a in anchors)
        line = (f"AT+RANGE=tid:0,mask:{mask:02X},seq:{seq % 256},range:({','.join(rng)}),"
                f"rssi:({','.join('-80.00' for _ in rng)}),ancid:({','.join(anc)})")
        out_q.put((now_ms(), "SIM", line))
        out_q.put((now_ms(), "TRUTH", f"{x:.3f},{y:.3f}"))
        seq += 1
        time.sleep(1 / hz)


# ---------------------------------------------------------------- fusion
class Locator:
    def __init__(self, cfg):
        self.anchors = {int(k): v for k, v in cfg["anchors"].items()}
        self.tag_h = {int(k): v for k, v in cfg.get("tag_height", {}).items()}
        self.default_h = cfg.get("default_tag_height", 1.0)
        self.window = cfg.get("fuse_window_ms", 300)
        self.max_res = cfg.get("max_residual_m", 0.5)
        self.min_anc = cfg.get("min_anchors", 3)
        self.latest = {}  # (tid, aid) -> (range_m, ts_ms)
        self.last_xy = {}

    def update(self, ts, rec):
        tid = rec["tid"]
        for aid, r in rec["ranges"].items():
            self.latest[(tid, aid)] = (r, ts)
        used = sorted(aid for (t, aid), (_, rts) in self.latest.items()
                      if t == tid and aid in self.anchors and ts - rts <= self.window)
        result = {"ts_ms": ts, "tid": tid, "n_anchors": len(used), "anchors": used,
                  "ranges": {a: round(self.latest[(tid, a)][0], 3) for a in used},
                  "x_m": None, "y_m": None, "residual_m": None, "valid": False, "reason": ""}
        if len(used) < self.min_anc:
            result["reason"] = f"only {len(used)} anchors"
            return result
        axyz = [self.anchors[a] for a in used]
        if not geometry_ok(axyz):
            result["reason"] = "anchors on one line"
            return result
        d = [self.latest[(tid, a)][0] for a in used]
        xy, res = solve_xy(axyz, d, self.tag_h.get(tid, self.default_h), x0=self.last_xy.get(tid))
        result.update(x_m=round(float(xy[0]), 3), y_m=round(float(xy[1]), 3), residual_m=round(res, 3))
        if res > self.max_res:
            result["reason"] = "residual too large"
            return result
        result["valid"] = True
        self.last_xy[tid] = xy
        return result


# ---------------------------------------------------------------- plot
class LivePlot:
    def __init__(self, anchors):
        import matplotlib.pyplot as plt

        self.plt = plt
        plt.ion()
        self.fig, self.ax = plt.subplots(figsize=(6, 6))
        xs = [v[0] for v in anchors.values()]
        ys = [v[1] for v in anchors.values()]
        self.ax.scatter(xs, ys, marker="^", s=120, c="tab:blue")
        for aid, (x, y, _) in anchors.items():
            self.ax.annotate(f"A{aid}", (x, y), textcoords="offset points", xytext=(6, 6))
        pad = 1.0
        self.ax.set_xlim(min(xs) - pad, max(xs) + pad)
        self.ax.set_ylim(min(ys) - pad, max(ys) + pad)
        self.ax.set_aspect("equal")
        self.ax.grid(True, alpha=0.3)
        self.ax.set_xlabel("X (m)")
        self.ax.set_ylabel("Y (m)")
        self.trail = {}
        self.dots = {}
        self.last_draw = 0

    def add(self, res):
        if not res["valid"]:
            return
        tid = res["tid"]
        tr = self.trail.setdefault(tid, [])
        tr.append((res["x_m"], res["y_m"]))
        del tr[:-50]
        if time.time() - self.last_draw < 0.1:
            return
        self.last_draw = time.time()
        for t, pts in self.trail.items():
            if t not in self.dots:
                (self.dots[t],) = self.ax.plot([], [], "-o", ms=3, alpha=0.7, label=f"R{t}")
                self.ax.legend(loc="upper right")
            self.dots[t].set_data([p[0] for p in pts], [p[1] for p in pts])
        self.ax.set_title(f"R{tid}: x={res['x_m']:.2f} y={res['y_m']:.2f} m  res={res['residual_m']:.2f}")
        self.plt.pause(0.001)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--port", nargs="+", help="serial ports, e.g. COM5 or /dev/ttyUSB0")
    src.add_argument("--replay", help="raw log file to replay")
    src.add_argument("--sim", action="store_true", help="simulated tag, no hardware")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--plot", action="store_true")
    ap.add_argument("--speed", type=float, default=1.0, help="replay speed (0 = as fast as possible)")
    ap.add_argument("--quiet", action="store_true", help="print positions only once per second")
    ap.add_argument("--duration", type=float, default=0, help="stop after N seconds (0 = run until Ctrl+C)")
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    loc = Locator(cfg)
    plot = LivePlot(loc.anchors) if args.plot else None

    os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    raw_f = None if args.replay else open(os.path.join(HERE, "logs", f"raw_{stamp}.log"), "w", encoding="utf-8", buffering=1)
    pos_f = open(os.path.join(HERE, "logs", f"pos_{stamp}.csv"), "w", newline="", encoding="utf-8", buffering=1)
    pos_w = csv.writer(pos_f)
    pos_w.writerow(["ts_ms", "tid", "x_m", "y_m", "residual_m", "valid", "n_anchors", "ranges_m", "reason", "truth_xy"])

    q, stop = queue.Queue(), threading.Event()
    if args.port:
        for p in args.port:
            threading.Thread(target=serial_reader, args=(p, args.baud, q, stop), daemon=True).start()
    elif args.replay:
        threading.Thread(target=replay_reader, args=(args.replay, q, stop, args.speed), daemon=True).start()
    else:
        threading.Thread(target=sim_reader, args=(cfg, q, stop), daemon=True).start()

    stats = {"lines": 0, "range": 0, "valid": 0, "rdata": 0}
    truth = ""
    last_print = 0
    t_end = time.time() + args.duration if args.duration > 0 else None
    try:
        while True:
            if t_end and time.time() >= t_end:
                break
            try:
                item = q.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            ts, port, line = item
            if port == "TRUTH":
                truth = line
                continue
            stats["lines"] += 1
            if raw_f:
                raw_f.write(f"{ts}\t{port}\t{line}\n")
            rd = parse_rdata(line)
            if rd:
                stats["rdata"] += 1
                print(f"[{port}] RDATA from {rd['role']}{rd['id']}: {rd['data']}")
                continue
            rec = parse_range(line)
            if rec is None:
                if not line.startswith("AT+RANGE"):
                    print(f"[{port}] {line}")
                continue
            stats["range"] += 1
            res = loc.update(ts, rec)
            stats["valid"] += res["valid"]
            pos_w.writerow([ts, res["tid"], res["x_m"], res["y_m"], res["residual_m"], int(res["valid"]),
                            res["n_anchors"], json.dumps(res["ranges"]), res["reason"], truth])
            if plot:
                plot.add(res)
            if not args.quiet or time.time() - last_print >= 1:
                last_print = time.time()
                rng = " ".join(f"A{a}={r:.2f}" for a, r in res["ranges"].items())
                if res["valid"]:
                    extra = f"  truth=({truth})" if truth else ""
                    print(f"R{res['tid']} x={res['x_m']:6.2f} y={res['y_m']:6.2f} res={res['residual_m']:.2f} | {rng}{extra}")
                else:
                    print(f"R{res['tid']} NO FIX ({res['reason']}) | {rng}")
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if raw_f:
            raw_f.close()
        pos_f.close()
        print(f"\nlines={stats['lines']} range={stats['range']} valid_fix={stats['valid']} rdata={stats['rdata']}")
        print(f"logs saved in {os.path.join(HERE, 'logs')}")


if __name__ == "__main__":
    sys.exit(main())
