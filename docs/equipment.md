# 장비표 (FW / ID / IP / 설치 좌표)

기준일 2026-12-13. 비밀번호는 이 저장소에 넣지 않는다 (Pi의 `/etc/rtls/rtls.env`, 권한 640).

## Raspberry Pi (Gateway)

| Pi | IP (DHCP, Wi-Fi) | wlan0 MAC | eth0 MAC | 모델 | Anchor | USB 포트 (by-id) | 서비스 |
|---|---|---|---|---|---|---|---|
| rtls-pi01 | 192.168.45.121 | dc:a6:32:9e:87:33 | dc:a6:32:9e:87:32 | Pi 4B Rev 1.2 | A0 | usb-1a86_USB_Serial-if00-port0 (ttyUSB0) | collector, mosquitto, engine, web |
| rtls-pi02 | 192.168.45.188 | dc:a6:32:fe:13:b6 | dc:a6:32:fe:13:b5 | Pi 4B Rev 1.4 | A1 | 같음 | collector |
| rtls-pi03 | 192.168.45.100 | dc:a6:32:fe:13:5e | dc:a6:32:fe:13:5c | Pi 4B Rev 1.4 | A2 | 같음 | collector |
| rtls-pi04 | 192.168.45.137 | dc:a6:32:fe:13:83 | dc:a6:32:fe:13:82 | Pi 4B Rev 1.4 | A3 | 같음 | collector |

- OS: Raspberry Pi OS (Debian 13 trixie), kernel 6.18.65+rpt-rpi-v8, 사용자 `crois` (dialout, 비밀번호 없는 sudo)
- Python 3.13.5 venv `~/rtls-venv`: paho-mqtt 2.2.0, pyserial 3.5, numpy 2.5.5 (+ pi01: fastapi 0.168.0, uvicorn 0.56.0)
- Broker: mosquitto 2.0.21 (pi01, 1883 평문, 인증 필수, 격리 LAN 전용)
- 시간 동기: chrony, 4대 모두 NTP 대비 1 ms 이내 (2026-12-13 확인)
- **2026-12-14 22:56 Wi-Fi 변경** (23:09 PC도 8456_5G, 192.168.50.2): SK_1AC0_5G(192.168.45.x, ch36) → **8456_5G (192.168.50.x, ch149, 다른 공유기)**. 사전 시험 접속에서 받은 주소: pi01 192.168.50.3, pi02 .4, pi03 .5, pi04 .6 (공유기 ipTIME A604SR에서 MAC 기준 DHCP 예약 완료, 2026-12-14 23:22. 5 GHz 채널은 이미 149 고정·80 MHz. 이 공유기의 WAN은 SK 공유기 아래 192.168.45.243 — 이중 NAT). 신호 48~59 %(이전 75~87 %).
  - pi02~04 collector는 `MQTT_HOST=rtls-broker`, chrony는 `server rtls-broker`. `/etc/hosts`의 rtls-broker는 `rtls-find-broker.timer`가 1분마다 pi01 Wi-Fi MAC(dc:a6:32:9e:87:33)으로 찾아 갱신(DHCP 주소가 바뀌어도 동작). pi01 collector는 127.0.0.1.
  - 이전 망 프로필은 지우지 않고 자동 연결만 끔. 되돌리기: `sudo nmcli con modify netplan-wlan0-SK_1AC0_5G connection.autoconnect yes && sudo nmcli con up netplan-wlan0-SK_1AC0_5G`, 설정 백업 `*.bak-20261214w`. 스크립트 `tools/wifi/`, 로그 `/var/log/rtls-wifi-switch.log`.
  - Wi-Fi 비밀번호는 각 Pi의 NetworkManager 설정에만 있고 저장소·문서에는 없음.
  - 전환 직후 pi01 엔진·웹이 이전 broker 주소(192.168.45.121)에 붙어 있어 22:57~23:09 약 12분 위치 계산 중단 → 23:09 재시작으로 복구(4대 24 Hz). 스크립트에 재시작 추가. PC 도구(deploy, pc_backup, export_day, compare_sources, t07, t09_all)는 192.168.50.x로 변경.
- **작업지시서와 다른 점**: 유선 LAN이 아니라 Wi-Fi(2.4/5 GHz 공유기) 사용, IP는 DHCP. 운영 전 유선 LAN + DHCP 예약/고정 IP 권장.
- CH340K는 시리얼 번호가 없어 by-id 경로가 4대 모두 같다 (Pi당 1개만 꽂으므로 문제 없음). 2개 이상 꽂으면 by-path 사용.

## UWB Anchor (MaUWB Direct, CH340K, 115200 8N1)

| Anchor | Pi | UWB FW / HW | CFG (id,role,rate,filter) | CAP | PAN | RPT | 설치 좌표 x, y, z (m) |
|---|---|---|---|---|---|---|---|
| A0 | pi01 | v01_01_006 / v01_03_000 | 0,1,1,0 | 4,10,1 | 0000 | 1 | 0.0, 0.0, 1.0 |
| A1 | pi02 | v01_01_006 / v01_03_000 | 1,1,1,0 | 4,10,1 | 0000 | 1 | 1.5, 0.0, 1.0 |
| A2 | pi03 | v01_01_006 / v01_03_000 | 2,1,1,0 | 4,10,1 | 0000 | 1 | 0.0, 1.5, 1.0 |
| A3 | pi04 | v01_01_006 / v01_03_000 | 3,1,1,0 | 4,10,1 | 0000 | 1 | 1.5, 1.5, 1.0 |

- 시험 공간: 1.5 m 정사각형 (작업지시서 예시 10 × 10 m보다 작음). z = 안테나 중심 높이.
- 변경 전 설정 백업: `docs/evidence/anchor_cfg_backup_20261213.txt` (공장 기본값 3대 + 예전 A0 1대).
- CAP 이력: 64,10,1 (약 1.5 Hz) → **4,10,1** (2026-12-14 08:30 KST, 앵커 4대 + 태그, `docs/evidence/anchor_cap_change_20261214.txt`).

## UWB Tag / Robot Node (MaUWB ESP32-S3, "ESP32-S3 AT UWB Pro with Display v1.0")

| Robot | UWB tag id | ESP32-S3 MAC | UWB FW | 펌웨어 | Heartbeat 입력 |
|---|---|---|---|---|---|
| R0 | 0 | 28:84:85:21:6c:ec | v01_01_006 | `firmware/rtls_tag` v2 (TAG_ID 0), 2026-12-14 업로드 | IO7 (3.3 V, 미연결) |

- 업로드 포트: RST 버튼 위 USB-C (ESP32-S3 native USB, PC에서 COM5, pi01에서 /dev/ttyACM0). 현재 pi01 USB에 꽂혀 전원 공급 중. 다른 USB-C는 CH340K → UWB AT 중계.
- 원래 들어 있던 제조사 예제(Tag ID 3, 부팅 때마다 AT+RESTORE) 플래시 백업: `fw_backup/R0_esp32s3_first4MB_20261213.bin` (저장소 밖, 4 MB).
- 제조사 저장소: Makerfabs/MaUWB_ESP32S3-with-STM32-AT-Command commit `34da49feb94065527f1053906816d27216b1d500`.
- Arduino: arduino-cli 1.6.0, esp32:esp32 core (Espressif 공식 index), Adafruit SSD1306 / GFX.

## 시험 지그

| 장치 | 용도 | 펌웨어 |
|---|---|---|
| ESP32-WROOM-32D DevKit | Heartbeat 신호 발생기 (500 ms 토글 / 고정 HIGH / 고정 LOW) | `firmware/hb_generator` (GPIO25 출력) |

절연 DI가 없으므로 3.3 V 시험 신호만 사용했다. 로봇 제어기 24 V DO 직결 금지.
