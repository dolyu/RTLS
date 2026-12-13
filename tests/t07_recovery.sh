#!/usr/bin/env bash
# T07 failure / recovery test (software-triggered). Run from the PC (Git Bash):  bash tests/t07_recovery.sh
# Needs: ssh keys to crois@Pis, passwordless sudo, tools/probe.py copied to ~/rtls/ on pi01.
# Output: tests/results/t07_recovery_<date>.csv  (scenario, action, measured, ms, note)
set -u
cd "$(dirname "$0")"
mkdir -p results
OUT=results/t07_recovery_$(date +%Y%m%d_%H%M%S).csv
SSH="ssh -F /dev/null -o ConnectTimeout=5"
PI01=crois@192.168.45.121; PI02=crois@192.168.45.188; PI03=crois@192.168.45.100; PI04=crois@192.168.45.137
PROBE='set -a; . <(sudo cat /etc/rtls/rtls.env); set +a; ~/rtls-venv/bin/python ~/rtls/probe.py'
echo "scenario,measured,elapsed_ms,result" > "$OUT"

ms() { $SSH $PI01 'date +%s%3N'; }
probe() {  # $1 scenario  $2 measured-label  $3 probe args
  local r; r=$($SSH $PI01 "$PROBE $3" 2>/dev/null)
  local e; e=$(echo "$r" | sed -n 's/.*"elapsed_ms": \([0-9]*\).*/\1/p')
  echo "$1,$2,${e:-},$r" | tee -a "$OUT"
}

# 1) collector process restart (pi02)
t0=$(ms); $SSH $PI02 'sudo systemctl restart rtls-collector'
probe collector_restart_pi02 "A1 range resumes" "--topic rtls/v1/anchor/A1/range --after-ms $t0 --timeout 30"
sleep 3

# 2) USB disconnect 5 s (pi03, sysfs authorized=0/1 = logical unplug)
t0=$(ms); $SSH $PI03 'echo 0 | sudo tee /sys/bus/usb/devices/1-1.1/authorized >/dev/null'
probe usb_unplug_pi03 "gateway reports serial_ok=false" "--topic rtls/v1/gateway/pi03/status --field serial_ok --value False --after-ms $t0 --timeout 15"
sleep 2
t1=$(ms); $SSH $PI03 'echo 1 | sudo tee /sys/bus/usb/devices/1-1.1/authorized >/dev/null'
probe usb_replug_pi03 "A2 range resumes after replug" "--topic rtls/v1/anchor/A2/range --after-ms $t1 --timeout 30"
sleep 3

# 3) engine restart (pi01)
t0=$(ms); $SSH $PI01 'sudo systemctl restart rtls-engine'
probe engine_restart "robot/R0/state resumes" "--topic rtls/v1/robot/R0/state --after-ms $t0 --timeout 30"
sleep 3

# 4) broker restart (pi01) - single point of failure
t0=$(ms); $SSH $PI01 'sudo systemctl restart mosquitto'
probe broker_restart "A3 range via broker resumes" "--topic rtls/v1/anchor/A3/range --after-ms $t0 --timeout 60"
probe broker_restart "robot/R0/state resumes" "--topic rtls/v1/robot/R0/state --after-ms $t0 --timeout 60"
sleep 3

# 5) network loss 40 s on pi04 (Wi-Fi radio off, restored automatically by a transient unit)
t0=$(ms); $SSH $PI04 'sudo systemd-run --unit=t07-netcut --collect bash -c "nmcli radio wifi off; sleep 40; nmcli radio wifi on"' >/dev/null
probe lan_cut_pi04 "LWT offline published" "--topic rtls/v1/gateway/pi04/status --field online --value False --after-ms $t0 --timeout 60"
t1=$((t0 + 40000))
probe lan_cut_pi04 "A3 range resumes (from radio on)" "--topic rtls/v1/anchor/A3/range --after-ms $t1 --timeout 120"
probe lan_cut_pi04 "gateway online again (from radio on)" "--topic rtls/v1/gateway/pi04/status --field online --value True --after-ms $t1 --timeout 120"

echo "saved $OUT"
