# 라즈베리파이 4대 세팅 가이드 (RTLS PoC)

| Pi | 호스트명 | 고정 IP | 앵커 | 역할 |
|----|----------|---------|------|------|
| 1 | rtls-pi01 | 192.168.50.11 | A0 | 수집기 + MQTT 브로커 + 위치엔진 + 웹 |
| 2 | rtls-pi02 | 192.168.50.12 | A1 | 수집기 |
| 3 | rtls-pi03 | 192.168.50.13 | A2 | 수집기 |
| 4 | rtls-pi04 | 192.168.50.14 | A3 | 수집기 |

라즈베리파이 몸체와 SD카드에 1~4 번호 스티커를 붙여두세요.

## 1단계. SD카드 굽기 (PC, 4장 반복)
1. Raspberry Pi Imager 설치 → 장치: Raspberry Pi 4 / OS: **Raspberry Pi OS Lite (64-bit)** / 저장소: SD카드
2. "OS 커스터마이징(설정 편집)"에서
   - 호스트명: `rtls-pi01` (카드마다 01~04)
   - 사용자: `pi` / 비밀번호: 4대 동일하게
   - 지역: Asia/Seoul, 키보드 us
   - 서비스 탭: **SSH 사용** (비밀번호 인증)
   - Wi-Fi는 비워둠 (유선 LAN 사용)
3. 쓰기 → 완료 후 SD카드를 해당 번호 Pi에 꽂기

## 2단계. 연결 및 첫 접속
- 4대 모두 랜선으로 **같은 스위치/공유기**에 연결, 전원은 정품급 5V 3A USB-C
- PC도 같은 공유기에 연결 → PowerShell에서 `ssh pi@rtls-pi01.local`
  (안 되면 공유기 관리페이지의 DHCP 목록에서 IP 확인 후 `ssh pi@<IP>`)

## 3단계. 세팅 스크립트 실행 (각 Pi에서)
PC에서 스크립트를 복사:
```
scp D:\project\crois\RTLS\pi_setup\pi_setup.sh D:\project\crois\RTLS\pi_setup\pi_check.sh pi@rtls-pi01.local:~
```
Pi에 접속해서 (번호만 바꿔서):
```
sudo bash pi_setup.sh 1      # Pi-02면 2, Pi-03이면 3 ...
sudo reboot
```
- **Pi-01을 제일 먼저** 하세요 (브로커 비밀번호를 여기서 정함. 4대 공통).
- 스크립트가 하는 일: 호스트명·/etc/hosts, 패키지(python venv, pyserial, paho-mqtt v2, numpy, chrony), dialout 권한, 시간동기(Pi-01이 NTP 서버), /etc/rtls/rtls.env, Pi-01에 Mosquitto(인증 필수), 고정 IP.
- 기본 네트워크 모드 = **공유기 DHCP 유지 + 192.168.50.1x 고정 IP 추가**. 인터넷(apt)도 되고 Pi끼리는 고정 IP로 통신. 완전 격리 LAN이면:
  `sudo NET_MODE=static GATEWAY= DNS= bash pi_setup.sh 2`

## 4단계. 비밀번호·포트 입력 (각 Pi)
```
sudo nano /etc/rtls/rtls.env
```
- `MQTT_PASS=` Pi-01에서 정한 비밀번호
- `UWB_PORT=` 앵커 USB를 꽂고 `ls -l /dev/serial/by-id/` 로 나온 경로

## 5단계. 점검 (Gate 3)
Pi-01에서 구독 창 열기:
```
source /etc/rtls/rtls.env; mosquitto_sub -h 192.168.50.11 -u rtls -P "$MQTT_PASS" -t "rtls/v1/#" -v
```
각 Pi에서 `bash pi_check.sh` → Pi-01 창에 `hello from rtls-pi0x`가 4줄 뜨면 성공. 그 결과 화면을 보내주세요.

## 참고: 시계열 데이터 저장 방향
- 모든 메시지에 Pi 수신시각(`rx_ts_ms`, UTC epoch ms)을 붙이고 chrony로 4대 시각을 맞춤 → 나중에 AI 학습용 시계열로 바로 사용 가능
- PoC 단계: Pi-01에 원본 JSONL(일자별 파일) + SQLite(`ts, tag_id, x, y, alive, quality` 인덱스) 저장
- 플랫폼 단계: 같은 스키마 그대로 TimescaleDB/InfluxDB 등으로 이관
