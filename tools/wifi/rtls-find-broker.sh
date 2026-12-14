#!/bin/bash
# pi02~04: keep "rtls-broker" in /etc/hosts pointing at pi01, found by pi01's Wi-Fi MAC (DHCP address may change).
# Run every minute by rtls-find-broker.timer. Collectors use MQTT_HOST=rtls-broker, chrony uses "server rtls-broker".
MAC=${BROKER_MAC:-dc:a6:32:9e:87:33}
cur=$(awk '$2=="rtls-broker"{print $1; exit}' /etc/hosts)
if [ -n "$cur" ] && ping -c1 -W1 "$cur" >/dev/null 2>&1 && ip neigh show "$cur" | grep -qi "$MAC"; then exit 0; fi
net=$(ip -4 -o addr show wlan0 | awk '{print $4}' | cut -d/ -f1 | cut -d. -f1-3)
[ -n "$net" ] || exit 0
for i in $(seq 1 254); do ping -c1 -W1 "$net.$i" >/dev/null 2>&1 & done; wait
new=$(ip neigh | grep -i "$MAC" | awk '{print $1}' | grep "^$net\." | head -1)
if [ -n "$new" ] && [ "$new" != "$cur" ]; then
  sed -i '/[[:space:]]rtls-broker$/d' /etc/hosts
  echo "$new rtls-broker" >> /etc/hosts
  logger -t rtls-find-broker "rtls-broker -> $new (was ${cur:-none})"
  systemctl restart chrony
fi
