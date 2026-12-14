#!/usr/bin/env bash
# Deploy from this repo (Git Bash on the PC): gateway -> all Pis, engine + web -> pi01.
# Usage: tools/deploy.sh [all|gateway|central]
set -e
cd "$(dirname "$0")/.."
WHAT=${1:-all}
PI01=192.168.45.121
PIS="192.168.45.121 192.168.45.188 192.168.45.100 192.168.45.137"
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
  $SCP web/app.py crois@$PI01:rtls/web/
  $SCP web/static/index.html crois@$PI01:rtls/web/static/
  $SCP config/engine.json systemd/rtls-engine.service systemd/rtls-web.service crois@$PI01:/tmp/
  $SSH crois@$PI01 'sudo install -m644 /tmp/engine.json /etc/rtls/engine.json && sudo install -d -o crois -g crois /var/lib/rtls && sudo install -m644 /tmp/rtls-engine.service /tmp/rtls-web.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable -q rtls-engine rtls-web && sudo systemctl restart rtls-engine rtls-web && echo "$(hostname) engine $(systemctl is-active rtls-engine) web $(systemctl is-active rtls-web)"'
fi
