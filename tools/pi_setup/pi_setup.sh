#!/usr/bin/env bash
# RTLS PoC - Raspberry Pi 공통 세팅 스크립트
# 사용법:  sudo bash pi_setup.sh <번호 1~4>
#   예) Pi-01: sudo bash pi_setup.sh 1   (브로커 + 엔진 + 수집기 A0)
#       Pi-02: sudo bash pi_setup.sh 2   (수집기 A1) ...
# 환경변수로 바꿀 수 있는 값:
#   NET_PREFIX=192.168.50   IFACE=eth0
#   NET_MODE=dual  (기본: 공유기 DHCP 유지 + 고정IP 추가 -> 인터넷 되면서 고정IP도 생김)
#   NET_MODE=static GATEWAY=192.168.50.1 DNS=192.168.50.1  (완전 고정IP)
#   Wi-Fi만 쓸 때(유선 없음):
#     PI_IPS="192.168.45.121 192.168.45.188 192.168.45.100 192.168.45.137"  (pi01~04 순서, /etc/hosts용)
#     BROKER_IP=192.168.45.121  CHRONY_ALLOW=192.168.45.0/24
#     -> eth0 캐리어가 없으면 고정IP 단계는 자동으로 건너뜀
#   MQTT 비밀번호: stdin 첫 줄로 전달 (MQTT_PASS_STDIN=1). 화면/로그에 출력하지 않음.
set -euo pipefail

N="${1:-}"
[[ "$N" =~ ^[1-4]$ ]] || { echo "사용법: sudo bash $0 <1~4>"; exit 1; }
[[ $EUID -eq 0 ]] || { echo "sudo 로 실행하세요"; exit 1; }

NET_PREFIX="${NET_PREFIX:-192.168.50}"
IFACE="${IFACE:-eth0}"
NET_MODE="${NET_MODE:-dual}"
HOST="rtls-pi0${N}"
IP="${NET_PREFIX}.1${N}"
BROKER_IP="${BROKER_IP:-${NET_PREFIX}.11}"
CHRONY_ALLOW="${CHRONY_ALLOW:-${NET_PREFIX}.0/24}"
read -r -a PI_IP_ARR <<< "${PI_IPS:-${NET_PREFIX}.11 ${NET_PREFIX}.12 ${NET_PREFIX}.13 ${NET_PREFIX}.14}"
MQTT_PASS="CHANGE_ME"
if [[ "${MQTT_PASS_STDIN:-0}" == "1" ]]; then IFS= read -r MQTT_PASS; fi
ANCHOR_ID="A$((N-1))"
RUN_USER="${SUDO_USER:-pi}"
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"

echo "== $HOST / $IP / $ANCHOR_ID / user=$RUN_USER / net=$NET_MODE =="

# 1) 호스트명
hostnamectl set-hostname "$HOST"
sed -i "/127.0.1.1/d" /etc/hosts
sed -i "/[[:space:]]rtls-pi0[1-4]\$/d" /etc/hosts
echo "127.0.1.1 $HOST" >> /etc/hosts
# cloud-init(manage_etc_hosts: true)가 부팅 때 /etc/hosts를 템플릿으로 다시 만들므로 템플릿에도 넣는다
TMPL=/etc/cloud/templates/hosts.debian.tmpl
[[ -f "$TMPL" ]] && sed -i "/[[:space:]]rtls-pi0[1-4]\$/d" "$TMPL"
for i in 1 2 3 4; do
  [[ "$i" == "$N" ]] && continue
  echo "${PI_IP_ARR[$((i-1))]} rtls-pi0$i" >> /etc/hosts
  [[ -f "$TMPL" ]] && echo "${PI_IP_ARR[$((i-1))]} rtls-pi0$i" >> "$TMPL"
done

# 2) 패키지 (네트워크 바꾸기 전에 먼저 설치)
apt-get update
apt-get install -y python3-venv python3-pip mosquitto-clients chrony git sqlite3 minicom
if [[ "$N" == "1" ]]; then apt-get install -y mosquitto; fi

# 3) 시리얼 권한 + 파이썬 가상환경
usermod -aG dialout "$RUN_USER"
sudo -u "$RUN_USER" bash -c "python3 -m venv '$RUN_HOME/rtls-venv' && \
  '$RUN_HOME/rtls-venv/bin/pip' install -q --upgrade pip && \
  '$RUN_HOME/rtls-venv/bin/pip' install -q pyserial 'paho-mqtt>=2,<3' numpy"
sudo -u "$RUN_USER" mkdir -p "$RUN_HOME/rtls/logs"

# 4) 시간 동기화 (시계열 데이터라 Pi 간 시각이 맞아야 함)
#    Pi-01 = 로컬 NTP 서버 (인터넷 없어도 동작), Pi-02~04 = Pi-01 우선 참조
CHRONY_D=/etc/chrony/conf.d; mkdir -p "$CHRONY_D"
if [[ "$N" == "1" ]]; then
  printf "allow %s\nlocal stratum 10\n" "$CHRONY_ALLOW" > "$CHRONY_D/rtls.conf"
else
  printf "server %s iburst prefer\n" "$BROKER_IP" > "$CHRONY_D/rtls.conf"
fi
systemctl restart chrony || true

# 5) 환경파일 (비밀번호는 나중에 직접 입력)
mkdir -p /etc/rtls
if [[ ! -f /etc/rtls/rtls.env || "$MQTT_PASS" != "CHANGE_ME" ]]; then
OLD_UWB="$(grep -s '^UWB_PORT=' /etc/rtls/rtls.env | cut -d= -f2- || true)"
umask 027
cat > /etc/rtls/rtls.env <<ENV
ANCHOR_ID=$ANCHOR_ID
PI_NAME=$HOST
MQTT_HOST=$BROKER_IP
MQTT_PORT=1883
MQTT_USER=rtls
MQTT_PASS=$MQTT_PASS
UWB_PORT=${OLD_UWB:-/dev/serial/by-id/CHANGE_ME}
ENV
fi
chown root:"$RUN_USER" /etc/rtls/rtls.env; chmod 640 /etc/rtls/rtls.env

# 6) Pi-01 Mosquitto 브로커
if [[ "$N" == "1" ]]; then
  cat > /etc/mosquitto/conf.d/rtls.conf <<CONF
# RTLS PoC - 격리 LAN 전용 (평문 1883)
listener 1883 0.0.0.0
allow_anonymous false
password_file /etc/mosquitto/rtls.passwd
persistence true
CONF
  if [[ "$MQTT_PASS" != "CHANGE_ME" ]]; then
    mosquitto_passwd -c -b /etc/mosquitto/rtls.passwd rtls "$MQTT_PASS"
  elif [[ ! -f /etc/mosquitto/rtls.passwd ]]; then
    echo ">> MQTT 사용자 'rtls' 비밀번호를 입력하세요 (4대 공통으로 사용)"
    mosquitto_passwd -c /etc/mosquitto/rtls.passwd rtls
  fi
  chown root:mosquitto /etc/mosquitto/rtls.passwd; chmod 640 /etc/mosquitto/rtls.passwd
  systemctl enable mosquitto
  systemctl restart mosquitto
fi

# 7) 고정 IP (마지막에 적용 - SSH가 잠깐 끊길 수 있음)
if [[ "$(cat /sys/class/net/$IFACE/carrier 2>/dev/null || echo 0)" != "1" ]]; then
  echo ">> $IFACE 랜선 없음 -> 고정IP 단계 건너뜀 (Wi-Fi DHCP 사용)"
  echo "== 완료: $HOST (Wi-Fi). 재부팅 권장: sudo reboot =="
  exit 0
fi
CON="$(nmcli -t -f NAME,DEVICE con show | awk -F: -v d="$IFACE" '$2==d{print $1; exit}')"
[[ -n "$CON" ]] || CON="$(nmcli -t -f NAME,TYPE con show | awk -F: '$2 ~ /ethernet/{print $1; exit}')"
if [[ -z "$CON" ]]; then
  echo "!! $IFACE 유선 연결을 못 찾음. 랜선 연결 후 다시 실행하세요."; exit 1
fi
if [[ "$NET_MODE" == "static" ]]; then
  nmcli con mod "$CON" ipv4.method manual ipv4.addresses "$IP/24" \
    ipv4.gateway "${GATEWAY:-}" ipv4.dns "${DNS:-}"
else
  # DHCP 유지 + 고정 IP 추가
  nmcli con mod "$CON" ipv4.method auto ipv4.addresses "$IP/24"
fi
nmcli con mod "$CON" connection.autoconnect yes
echo ">> 네트워크 재적용 ($CON). SSH가 끊기면 ssh $RUN_USER@$IP 로 다시 접속하세요."
nmcli con up "$CON" || true

echo "== 완료: $HOST ($IP). 재부팅 권장: sudo reboot =="
