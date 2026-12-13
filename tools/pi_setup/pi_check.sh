#!/usr/bin/env bash
# 세팅 후 점검: bash pi_check.sh   (MQTT_PASS 는 /etc/rtls/rtls.env 에서 읽음)
set -a; source /etc/rtls/rtls.env; set +a
echo "== $(hostname) =="; ip -4 -br addr show
echo "-- 시간동기"; chronyc tracking | grep -E "Reference|System time" || true
echo "-- 다른 Pi ping"; for i in 1 2 3 4; do ping -c1 -W1 rtls-pi0$i >/dev/null && echo "rtls-pi0$i OK" || echo "rtls-pi0$i FAIL"; done
echo "-- USB 시리얼"; ls -l /dev/serial/by-id/ 2>/dev/null || echo "(연결된 시리얼 없음)"
echo "-- MQTT publish -> $MQTT_HOST"
mosquitto_pub -h "$MQTT_HOST" -u "$MQTT_USER" -P "$MQTT_PASS" -t "rtls/v1/test/$PI_NAME" -m "hello from $PI_NAME $(date +%T)" -q 1 \
  && echo "publish OK" || echo "publish FAIL"
