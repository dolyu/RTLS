"""Set pi01's clock once per boot from the browser that opens the dashboard (the site has no internet, the Pis no RTC).

pi02-04 follow pi01 by chrony. Rules are in decide(); apply() is the only part that touches the system.
engine.json: "auto_time": {"enabled": true, "min_diff_s": 2, "max_diff_days": 400, "gateways": ["pi01", ...]} (absent = off)
"""
import json
import os
import subprocess

MIN_VALID_MS = 1_767_225_600_000  # 2026-01-01 UTC: an earlier browser clock is wrong


def decide(cfg, client_ms, server_ms, gateways, internet_synced, done, force=False):
    """-> (set?, reason). Automatic: forward only (going back would mix new records into old ones), once per boot, all Pis online.
    force = the dashboard button: those three limits do not apply."""
    if not cfg.get("enabled"):
        return False, "off"
    diff_s = (client_ms - server_ms) / 1000
    if abs(diff_s) <= cfg.get("min_diff_s", 2):
        return False, "ok"
    if internet_synced:
        return False, "internet"
    if done and not force:
        return False, "already_set"
    if client_ms < MIN_VALID_MS or abs(diff_s) > cfg.get("max_diff_days", 400) * 86400:
        return False, "browser_clock"
    if force:
        return True, "set"
    if diff_s < 0:
        return False, "pi_ahead"
    missing = [p for p in cfg.get("gateways", ["pi01", "pi02", "pi03", "pi04"]) if not (gateways.get(p) or {}).get("online")]
    if missing:
        return False, "waiting:" + ",".join(missing)
    return True, "set"


def boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return ""


def already_done(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("boot_id") == boot_id()
    except (OSError, ValueError):
        return False


def internet_synced():
    """True when chrony follows a real NTP server (not its own local clock)."""
    try:
        out = subprocess.run(["chronyc", "-c", "-n", "tracking"], capture_output=True, text=True, timeout=3).stdout.split(",")
        return len(out) > 2 and out[0] not in ("00000000", "7F7F0101", "") and int(out[2]) > 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def apply(client_ms, server_ms, path, who):
    """Set the clock, note it in <data_dir>/time_sync.json (once per boot) and restart the engine."""
    subprocess.run(["sudo", "-n", "date", "-u", "-s", f"@{int(client_ms) / 1000:.3f}"], check=True, capture_output=True, timeout=5)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"boot_id": boot_id(), "set_ms": int(client_ms), "was_ms": server_ms, "from": who}, f)
    os.replace(tmp, path)
    subprocess.run(["sudo", "-n", "systemctl", "restart", "rtls-engine"], check=True, capture_output=True, timeout=30)
