# Offline filter experiments (2026-12-18 home test)

Data: `hometest_20261218/` on the original PC, not in this repo (captures from `accuracy.py capture --ranges`, plus the pi01
engine.json they were taken with). Run from the repo root (`crois-rtls`), data dir as argument.

- `walk_jumps.py FILE` - frame jumps of the published position and which anchor's range moved at each jump.
- `replay_om.py FILE TAG_HEIGHT [LINE_Y]` - replays a capture through engine.py: kalman 5 Hz / 1 Hz vs output_median raw/filtered.
- `ekf_compare.py DATA_DIR` - range-domain EKF (CV model, per-anchor NIS gate) vs the engine with 1 s median.
- `ekf_bias.py DATA_DIR` - same EKF with a common range-bias state.

Result (see the project thread 2026-12-18): the range EKF is no better than the engine + 1 s median
(walking side wobble 18.7 -> 16.5 cm max, but bias at (2.8, 4.0) 25.5 -> 41.7 cm). Remaining error is per-position NLOS bias, not jumps.
