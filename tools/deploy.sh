#!/usr/bin/env bash
# Deploy from this repo (Git Bash on the PC): gateway -> all Pis, engine + web -> pi01.
# Usage: tools/deploy.sh [all|gateway|central]
# Other addresses: RTLS_PI01=<ip> RTLS_PIS="<ip1> <ip2> <ip3> <ip4>" tools/deploy.sh ...
# WARNING: central replaces pi01 /etc/rtls/engine.json with config/engine.json (compare them first, see CLAUDE.md).
set -e
cd "$(dirname "$0")/.."
WHAT=${1:-all}
PI01=${RTLS_PI01:-192.168.50.3}
PIS=${RTLS_PIS:-"192.168.50.3 192.168.50.4 192.168.50.5 192.168.50.6"}
SSH="ssh -F /dev/null -o ConnectTimeout=5"; SCP="scp -F /dev/null -q"
if [[ $WHAT == all || $WHAT == gateway ]]; then
  for ip in $PIS; do
    $SSH crois@$ip 'mkdir -p ~/rtls/gateway && sudo install -d -o crois -g crois /var/lib/rtls /var/lib/rtls/raw'
    $SCP gateway/collector.py gateway/uwb_parser.py crois@$ip:rtls/gateway/
    $SCP config/tag_map.json systemd/rtls-collector.service crois@$ip:/tmp/
    $SSH crois@$ip 'sudo install -m644 /tmp/tag_map.json /etc/rtls/tag_map.json && sudo install -m644 /tmp/rtls-collector.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable -q rtls-collector && sudo systemctl restart rtls-collector && echo "$(hostname) collector $(systemctl is-active rtls-collector)"'
  done
fi
if [[ $WHAT == all || $WHAT == central ]]; then
  $SSH crois@$PI01 'mkdir -p ~/rtls/engine ~/rtls/web/static'
  $SCP engine/engine.py engine/rtls_solver.py crois@$PI01:rtls/engine/
  $SCP web/app.py web/timesync.py crois@$PI01:rtls/web/
  $SCP web/static/index.html crois@$PI01:rtls/web/static/
  $SCP config/engine.json systemd/rtls-engine.service systemd/rtls-web.service crois@$PI01:/tmp/
  $SSH crois@$PI01 'sudo install -m644 /tmp/engine.json /etc/rtls/engine.json && sudo install -d -o crois -g crois /var/lib/rtls && sudo install -m644 /tmp/rtls-engine.service /tmp/rtls-web.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable -q rtls-engine rtls-web && sudo systemctl restart rtls-engine rtls-web && echo "$(hostname) engine $(systemctl is-active rtls-engine) web $(systemctl is-active rtls-web)"'
fi
