# CROIS RTLS PoC

로봇의 2D 위치(X, Y)와 제어기 생존 상태(Alive)를 UWB로 수집하고, 분산 Raspberry Pi 4대에서 MQTT로 통합 관제하는 PoC.

```
Tag R0 (MaUWB ESP32-S3) ──UWB──► Anchor A0..A3 (MaUWB Direct, USB)
                                   │ USB serial (AT+RANGE / AT+RDATA)
                                   ▼
                     Pi01..Pi04  gateway/collector.py ──MQTT──► pi01: mosquitto
                                                                 ├─ engine/engine.py  (위치 계산, Alive 판정, SQLite/JSONL 저장)
                                                                 └─ web/app.py        (대시보드 :8000)
```

결과와 Gate 판정은 [docs/test_results.md](docs/test_results.md), 장비표는 [docs/equipment.md](docs/equipment.md), 용어는 [docs/glossary.md](docs/glossary.md).

## 폴더

| 폴더 | 내용 |
|---|---|
| `firmware/rtls_tag` | 태그 펌웨어 v2 (Heartbeat IO7, AT+DATA 상태 전송, CAP 4,10,1) — **아직 업로드 안 함** |
| `firmware/rtls_tag_v1` | 현재 R0에 올라간 펌웨어 v1 + 제조사 원본 대비 diff |
| `firmware/hb_generator` | ESP32-WROOM-32D Heartbeat 신호 발생기 (시험 지그) |
| `gateway` | `uwb_parser.py` (AT 응답 파서, 오류 분류), `collector.py` (USB → MQTT) |
| `engine` | `engine.py` (그룹핑, 위치, Alive, 저장, 상태 발행), `rtls_solver.py` (Gauss-Newton + Huber) |
| `web` | FastAPI + WebSocket 대시보드 |
| `config` | `engine.json` (앵커 좌표, 판정 임계값), `tag_map.json` (UWB tid → 로봇 ID) |
| `systemd` | 서비스 유닛 3개 |
| `tests` | 단위시험, T07 복구 시험, T09 리포트, `results/` |
| `tools` | 배포(`deploy.sh`), MQTT 지연 측정(`probe.py`), AT 조회(`at_query.py`, `raw_capture.py`), Pi 초기 세팅(`pi_setup/`), PC 단독 시험(`pc_test/`) |
| `docs` | 장비표, 시험 결과, 증거 파일(`evidence/`) |

## MQTT 토픽 (prefix `rtls/v1`)

| 토픽 | QoS / retain | 발행 | 내용 |
|---|---|---|---|
| `anchor/<A>/raw` | 0 | collector | `{anchor_id, pi, rx_ts_ms, raw}` 원문 한 줄 |
| `anchor/<A>/range` | 0 | collector | `{anchor_id, pi, tag_id, uwb_tid, range_m, range_seq, rx_ts_ms, mask, ranges_m{A0..}}` |
| `anchor/<A>/alive` | 1 | collector | `{anchor_id, pi, tag_id, alive, boot_id, status_seq, rx_ts_ms, raw_data}` (AT+RDATA) |
| `gateway/<pi0X>/status` | 1 / retain, LWT | collector | 5 s마다 `{online, serial_ok, last_uwb_rx_ms, counters_5s, counters_total}` |
| `robot/<R>/state` | 1 | engine | 5 Hz + 계산 시 `{x_m, y_m, pos_valid, pos_stale, alive_state, quality{grade,n_anchors,residual_m,reason}, last_comm_ms}` |
| `engine/stats` | 0 | engine | 60 s 통계 |

시각은 모두 UTC epoch ms. `alive_state`: `ALIVE` / `NOT_ALIVE` / `UNKNOWN`(상태 2 s 없음 또는 'U') / `OFFLINE`(거리·상태 모두 2 s 없음).

## 설치

### 1. Pi 공통 (최초 1회)
Raspberry Pi OS (Debian 13, 64-bit). SD 카드 작성과 초기 세팅은 `tools/pi_setup/README_Pi세팅.md`.

```bash
sudo apt install -y python3-venv mosquitto-clients sqlite3 chrony
python3 -m venv ~/rtls-venv
~/rtls-venv/bin/pip install pyserial==3.5 paho-mqtt==2.2.0 numpy==2.5.5
# pi01만
sudo apt install -y mosquitto
~/rtls-venv/bin/pip install fastapi==0.168.0 uvicorn==0.56.0 websockets==17.4
```

`/etc/rtls/rtls.env` (root:crois 640, **Git에 넣지 않음**):
```
ANCHOR_ID=A0            # pi01 A0, pi02 A1, pi03 A2, pi04 A3
PI_NAME=pi01
MQTT_HOST=192.168.50.3
MQTT_PORT=1883
MQTT_USER=rtls
MQTT_PASS=<실제 비밀번호>
UWB_PORT=/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0
```
Broker 계정: `sudo mosquitto_passwd -c /etc/mosquitto/rtls.passwd rtls`, `allow_anonymous false`.

### 2. 배포 (PC, Git Bash)
```bash
bash tools/deploy.sh all       # gateway -> 4대, engine + web + config -> pi01
bash tools/deploy.sh gateway   # collector만
```
SSH 키 로그인, 비밀번호 없는 sudo 필요. (이 PC는 `~/.ssh/config` 문제로 `ssh -F /dev/null` 사용)

### 3. 확인
```bash
systemctl status rtls-collector            # 각 Pi
systemctl status rtls-engine rtls-web      # pi01
mosquitto_sub -h 192.168.50.3 -u rtls -P '<비밀번호>' -t 'rtls/v1/#' -v
```
대시보드: http://192.168.50.3:8000 , 이력 API `/api/history?tag=R0&minutes=5`, 현재 상태 `/api/status`.

### 4. 펌웨어
arduino-cli 1.6.0, esp32:esp32 core, 라이브러리 Adafruit SSD1306 / GFX.
```bash
arduino-cli compile -b esp32:esp32:esp32s3:CDCOnBoot=cdc --output-dir build/rtls_tag firmware/rtls_tag
arduino-cli upload  -b esp32:esp32:esp32s3:CDCOnBoot=cdc -p COM5 --input-dir build/rtls_tag firmware/rtls_tag
arduino-cli compile -b esp32:esp32:esp32 --output-dir build/hb_generator firmware/hb_generator
```
태그별로 `TAG_ID`만 바꾼다(R1 → 1 ...). 업로드 포트는 RST 버튼 위 USB-C. 펌웨어는 AT+RESTORE를 쓰지 않고, 설정이 다를 때만 다시 쓴다.
앵커는 AT 명령으로만 설정했고 재플래시하지 않았다 (변경 전 백업 `docs/evidence/anchor_cfg_backup_20261213.txt`).

## 저장 데이터 (pi01 `/var/lib/rtls`)
- `rtls.sqlite` (WAL): `range(ts_ms, tag_id, anchor_id, src_anchor, seq, range_m)`, `pos(ts_ms, tag_id, seq, x_m, y_m, residual_m, n_anchors, pos_valid)`, `alive(...)`, `state_event(...)` — long format, 시계열 DB로 옮기기 쉬움
- `jsonl/<kind>_<YYYYMMDD>.jsonl`

## 시험 실행
```bash
python -m pytest -q tests                 # PC, paho 없이 스텁으로 실행
bash tests/t07_recovery.sh                # 장애 복구 (Pi 서비스 재시작, USB authorized, Wi-Fi 차단)
ssh crois@192.168.50.3 'python3 ~/rtls/t09_report.py --start-ms <ms>'
```

## 보안
- 비밀번호·Wi-Fi 키는 저장소에 없다. Pi의 `/etc/rtls/rtls.env`, `/etc/mosquitto/rtls.passwd`에만 있다.
- MQTT는 격리 LAN 전제의 평문 + 계정 인증. 외부 연결 시 TLS 필요.
- 로봇 제어기 24 V DO는 태그에 직결하지 않는다. 절연 DI를 거쳐 3.3 V로.

## 현장 앵커 위치 설정 (대시보드)
대시보드 오른쪽 위 **앵커 위치 설정** (또는 `http://<pi01>:8000/#layout`).
- **줄자 거리로 입력**: 앵커 사이 6개 거리(A0–A1, A0–A2, A1–A2, A0–A3, A1–A3, A2–A3, 안테나 중심 사이 직선거리)와 앵커 높이 z → 좌표 계산. A0 = 원점, A0→A1 = +X, A2는 +Y 쪽. A3 거리 3개 중 1개가 여분이라 측정 실수를 잡아낸다(입력값과 계산값 차이 3 cm 넘으면 빨간색).
- **좌표 직접 입력**: 도면 좌표(x, y, z).
- 태그 높이(R0~R3)도 같이 저장. 저장하면 `/var/lib/rtls/layout.json`에 쓰고 엔진이 2초 안에 다시 읽는다(재시작 불필요). 이전 값은 `/var/lib/rtls/layout_history/`에 남는다. `layout.json`이 `engine.json`의 anchors/tag_height보다 우선.
- 현장을 옮기면 거리 보정(`range_offset_m`, 현재 −0.6 m)도 현장에서 다시 확인할 것(T01 방식).

