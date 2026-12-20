"""Rules for setting pi01's clock from the browser (no system access)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"))
import timesync  # noqa: E402

ON = {"enabled": True}
T = 1_797_750_000_000
ALL4 = {p: {"online": True} for p in ("pi01", "pi02", "pi03", "pi04")}


def d(cfg=ON, client=T + 46 * 60_000, server=T, gw=ALL4, inet=False, done=False, force=False):
    return timesync.decide(cfg, client, server, gw, inet, done, force)


def test_sets_when_late_and_all_connected():
    assert d() == (True, "set")


def test_not_set():
    assert d(cfg={}) == (False, "off")
    assert d(client=T + 1500) == (False, "ok")
    assert d(inet=True) == (False, "internet")
    assert d(done=True) == (False, "already_set")
    assert d(client=T - 60_000) == (False, "pi_ahead")
    assert d(client=1_700_000_000_000, server=1_600_000_000_000) == (False, "browser_clock")
    assert d(client=T + 500 * 86_400_000) == (False, "browser_clock")
    assert d(gw={**ALL4, "pi02": {"online": False}}) == (False, "waiting:pi02")


def test_button_ignores_once_per_boot_and_missing_pi():
    assert d(done=True, gw={}, force=True) == (True, "set")
    assert d(client=T - 60_000, force=True) == (True, "set")
    assert d(client=T + 500, force=True) == (False, "ok")
    assert d(inet=True, force=True) == (False, "internet")
    assert d(cfg={}, force=True) == (False, "off")
    assert d(client=1_700_000_000_000, force=True) == (False, "browser_clock")
