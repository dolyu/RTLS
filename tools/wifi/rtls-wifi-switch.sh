#!/bin/bash
# One-shot switch of this Pi from SK_1AC0_5G to 8456_5G (owner request 2026-12-14 22:43 KST).
# If 8456_5G cannot be joined, go back to SK_1AC0_5G and keep the old settings.
# Backups: /etc/rtls/rtls.env.bak-20261214w, /etc/chrony/conf.d/rtls.conf.bak-20261214w
L=/var/log/rtls-wifi-switch.log; exec >>"$L" 2>&1
NEW=rtls-8456_5G; OLD=netplan-wlan0-SK_1AC0_5G; HOST=$(hostname)
echo "== start $(date '+%F %T') on $HOST"
nmcli con modify "$NEW" connection.autoconnect yes connection.autoconnect-priority 10
ok=0
for t in 1 2 3 4 5 6; do
  nmcli dev wifi rescan ssid 8456_5G 2>/dev/null; sleep 6
  if nmcli -w 45 con up "$NEW"; then ok=1; break; fi
  echo "try $t failed"
done
if [ $ok != 1 ]; then
  echo "FAILED to join 8456_5G -> back to $OLD"
  nmcli con modify "$NEW" connection.autoconnect no
  nmcli -w 45 con up "$OLD"; exit 1
fi
nmcli con modify "$OLD" connection.autoconnect no
echo "joined: $(ip -4 -o addr show wlan0 | awk '{print $4}')"
cp -n /etc/rtls/rtls.env /etc/rtls/rtls.env.bak-20261214w
cp -n /etc/chrony/conf.d/rtls.conf /etc/chrony/conf.d/rtls.conf.bak-20261214w
if [ "$HOST" = rtls-pi01 ]; then
  sed -i 's/^MQTT_HOST=.*/MQTT_HOST=127.0.0.1/' /etc/rtls/rtls.env
  # keep "local stratum 10": without it pi01 serves no time on a site without internet (lost here on 2026-12-14, found 2026-12-17)
  printf 'allow 192.168.50.0/24\nallow 192.168.45.0/24\nlocal stratum 10\n' > /etc/chrony/conf.d/rtls.conf
else
  /usr/local/sbin/rtls-find-broker.sh
  echo "broker: $(awk '$2=="rtls-broker"' /etc/hosts)"
  sed -i 's/^MQTT_HOST=.*/MQTT_HOST=rtls-broker/' /etc/rtls/rtls.env
  echo 'server rtls-broker iburst prefer' > /etc/chrony/conf.d/rtls.conf
  systemctl enable --now rtls-find-broker.timer
fi
systemctl restart chrony rtls-collector
[ "$HOST" = rtls-pi01 ] && systemctl restart rtls-engine rtls-web  # (added after the 2026-12-14 switch: engine/web kept the old broker IP for 12 min)
sleep 20
echo "collector: $(systemctl is-active rtls-collector); mqtt conns: $(ss -tn state established '( dport = :1883 or sport = :1883 )' | tail -n +2 | wc -l)"
echo "== done $(date '+%F %T')"
