# CROIS RTLS PoC

로봇의 2D 위치(X, Y)와 제어기 생존 상태(Alive)를 UWB로 수집하고, 분산 Raspberry Pi 4대에서 MQTT로 통합 관제하는 PoC.

> **모니터링용이다.** 충돌 방지, 비상 정지 같은 안전 기능에 쓰지 않는다. 가림(NLOS)이 있으면 위치가 틀리거나 잠시 끊길 수 있다.

## 바로 이어서 작업하기

```bash
git clone https://github.com/dolyu/RTLS.git
cd RTLS
claude
```
Claude Code가 [CLAUDE.md](CLAUDE.md)를 자동으로 읽는다. 테스트 환경과 Pi 접속 준비는 [docs/HANDOFF.md](docs/HANDOFF.md)에 있다.

## 문서

| 문서 | 내용 |
|---|---|
| [docs/HANDOFF.md](docs/HANDOFF.md) | 현재 상태, 다음 할 일, 새 PC 준비 |
| [docs/TEST_HISTORY.md](docs/TEST_HISTORY.md) | 날짜순 시험 이력, 배운 점, 다음 시험 전 점검표 |
| [docs/test_results.md](docs/test_results.md) | Gate 판정과 T01~T09 상세 결과 (2026-12-14 기준) |
| [docs/pipeline.html](docs/pipeline.html) | 거리 한 줄이 화면의 점이 되기까지 (2026-12-18 배포 설정 기준) |
| [docs/equipment.md](docs/equipment.md) | 장비표 (펌웨어, ID, 설정) |
| [docs/plan_z_axis.md](docs/plan_z_axis.md) | Z축(높이) 검토. 현재는 참고용 |
| [docs/glossary.md](docs/glossary.md) | 용어 정리 (2026-12-13 기준) |

## 현재 상태 (2026-12-20)

| Gate | 내용 | 판정 |
|---|---|---|
| 1 | UWB 거리·위치 획득 | 조건부 Pass (공통 거리 보정 −0.6 m 적용) |
| 2 | Alive(Heartbeat) 전달 | **Blocked** (전송 경로만 확인, Heartbeat 입력 시험은 보류) |
| 3 | Pi 4대 MQTT 통합 | Pass |
| 4 | 토픽 규격·파싱 오류 처리 | Pass |
| 5 | 품질 저하 시 오판 방지 | 부분 Pass (정지 태그만, 이동 중 판정은 안 함) |

- 4태그 동시 약 25 Hz, 8시간 연속 운영 통과 (2026-12-14, 1.5 m 시험 공간).
- 가장 최근 현장 시험(2026-12-20, 9.0 × 6.8 m, 앵커 높이 2.0~2.2 m): 정지 오차 5~11 cm, 80초 보행에서 50 cm 넘는 튐 0회.
- 2D(X, Y)에 집중한다. Z/3D 계산과 3D 화면은 남아 있지만 앵커 안쪽에서만 믿을 수 있어 참고용이다.

### 남은 일
1. **Alive 실기 시험 (Gate 2, T05/T06)**: Heartbeat 신호 발생기 연결, 이후 절연 DI를 거쳐 실제 제어기 연결. R2 상태 패킷 깨짐도 이때 확인.
2. **로봇 장착 높이**: 태그를 실제 로봇에 달고 안테나 높이를 재서 `tag_height`에 입력. 2D 계산은 이 값이 틀리면 X, Y도 틀어진다.
3. **기둥에 가리는 A2**: 앵커를 옮기거나, 대시보드 기둥 설정으로 가려진 앵커를 빼고 계산.
4. **이동 정확도 (T03, Gate 5 이동)**: 줄자로 잰 경로를 따라가며 참값과 비교.
5. **운영 전**: 유선 LAN + 고정 주소, 정격 Pi 전원, pi01 단일 장애점 대책.

## 하드웨어

| 장치 | 수량 | 역할 |
|---|---|---|
| 태그 R0~R3: MaUWB ESP32-S3 | 4 | 로봇에 부착. 펌웨어 v2 (Heartbeat 입력 IO7, 상태 전송, CAP 4,10,1) |
| 앵커 A0~A3: MaUWB Direct | 4 | 좌표를 아는 고정 기준점. USB로 Pi에 1개씩 연결 |
| Raspberry Pi 4B: rtls-pi01~04 | 4 | 앵커 USB 수집 → MQTT 발행. pi01은 중앙(broker, 엔진, 대시보드) 겸용 |
| ESP32-WROOM-32D | 1 | Heartbeat 신호 발생기 (시험 지그) |

## 구조

```mermaid
flowchart LR
  T["태그 R0~R3"] -- UWB --> A["앵커 A0~A3"]
  A -- "USB 시리얼" --> C["collector<br/>(pi01~04 각각)"]
  C -- MQTT --> M["Mosquitto<br/>(pi01)"]
  M --> E["engine (pi01)<br/>위치 계산, Alive 판정"]
  E --> D[("SQLite / JSONL")]
  E -- "robot state" --> M
  M --> W["FastAPI + WebSocket<br/>대시보드 :8000 (pi01)"]
```

각 Pi는 앵커가 보낸 원문도 `/var/lib/rtls/raw`에 따로 저장한다. 한 주기의 거리 4개는 모든 앵커 출력에 똑같이 들어 있어서 엔진은 A0, A1 두 줄만 읽는다.

## 폴더

| 폴더 | 내용 |
|---|---|
| `firmware/rtls_tag` | 태그 펌웨어 v2 (Heartbeat IO7, AT+DATA 상태 전송, CAP 4,10,1). 2026-12-14부터 4대에 사용 중 |
| `firmware/rtls_tag_v1` | 이전 펌웨어 v1 + 제조사 원본 대비 diff |
| `firmware/hb_generator` | ESP32-WROOM-32D Heartbeat 신호 발생기 (시험 지그) |
| `gateway` | `uwb_parser.py` (AT 응답 파서, 오류 분류), `collector.py` (USB → MQTT) |
| `engine` | `engine.py` (그룹핑, 위치, Alive, 저장, 상태 발행), `rtls_solver.py` (Gauss-Newton + Huber) |
| `web` | FastAPI + WebSocket 대시보드, 브라우저로 pi01 시계 맞춤(`timesync.py`) |
| `config` | `engine.json` (앵커 좌표, 판정 임계값), `tag_map.json` (UWB tid → 로봇 ID) |
| `systemd` | 서비스 유닛 3개 |
| `tests` | 단위시험, T07 복구 시험, T09 리포트, `results/` |
| `tools` | 배포(`deploy.sh`), MQTT 지연 측정(`probe.py`), AT 조회(`at_query.py`, `raw_capture.py`), 시계(`set_time.ps1`, `clock/`), 정확도 시험(`accuracy/`), PC 백업(`pc_backup.sh`), Pi 초기 세팅(`pi_setup/`), PC 단독 시험(`pc_test/`) |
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

`/etc/rtls/rtls.env` (root:crois 640, **Git에 넣지 않음**, 틀은 `config/rtls.env.example`):
```
ANCHOR_ID=A0            # pi01 A0, pi02 A1, pi03 A2, pi04 A3
PI_NAME=pi01
MQTT_HOST=<pi01 주소>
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
SSH 키 로그인, 비밀번호 없는 sudo 필요. Pi 주소는 스크립트 위쪽 `PI01`, `PIS`에서 현장에 맞게 바꾼다. (개발 PC는 `~/.ssh/config` 문제로 `ssh -F /dev/null` 사용)

pi01만 배포할 때는 먼저 백업하는 스크립트를 쓴다.
```powershell
powershell -ExecutionPolicy Bypass -File tools\deploy_central_safe.ps1            # 백업 후 engine + web 배포
powershell -ExecutionPolicy Bypass -File tools\deploy_central_safe.ps1 -Rollback  # 직전 백업으로 되돌리기
```

> **주의: 배포하면 pi01의 `/etc/rtls/engine.json`이 저장소의 `config/engine.json`으로 덮어써진다.** 저장소 파일에는 2026-12-17 현장 값(A3 보정 −1.4 m, leave-one-out 켬)이 남아 있고, 12-18 이후 현장에서 켠 옵션(`robust_weights`, `output_median` 등)은 꺼져 있거나 없다. 배포 전에 pi01의 파일과 비교할 것. 앵커 좌표와 기둥(`/var/lib/rtls/layout.json`)은 덮어쓰지 않는다.

### 시계 맞추기
Pi에는 RTC가 없어서 인터넷이 없는 현장에서는 전원을 켤 때마다 시계를 맞춰야 한다. pi02~04는 chrony로 pi01을 따라간다.
- 대시보드: `engine.json`에 `"auto_time": {"enabled": true}`가 있으면 부팅마다 한 번 브라우저 시각으로 pi01을 맞춘다. 버튼으로 직접 맞출 수도 있다.
- PC: `powershell -ExecutionPolicy Bypass -File tools\set_time.ps1` (`-CheckOnly`는 확인만)

### 3. 확인
```bash
systemctl status rtls-collector            # 각 Pi
systemctl status rtls-engine rtls-web      # pi01
mosquitto_sub -h <pi01> -u rtls -P '<비밀번호>' -t 'rtls/v1/#' -v
```
대시보드: `http://<pi01>:8000` , 이력 API `/api/history?tag=R0&minutes=5`, 현재 상태 `/api/status`.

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
python -m pytest -q tests                 # PC, pytest와 numpy 필요 (paho는 스텁)
bash tests/t07_recovery.sh                # 장애 복구 (Pi 서비스 재시작, USB authorized, Wi-Fi 차단)
ssh <사용자>@<pi01> 'python3 ~/rtls/t09_report.py --start-ms <ms>'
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
- **기둥 설정** 버튼: 기둥을 상자(위치, 크기)로 입력하면 지도에 그림자로 표시된다. `engine.json`의 `obstacle_drop.enabled`를 켜면 기둥에 가린 앵커를 계산에서 뺀다.
- 앵커 설치 요령과 시험 전 점검표는 [docs/TEST_HISTORY.md](docs/TEST_HISTORY.md#배운-점)에 있다.

## 용어

| 용어 | 뜻 |
|---|---|
| 앵커 / 태그 | 좌표를 아는 고정 UWB 장치 / 로봇에 붙는 UWB 장치 |
| Alive | 로봇 제어기가 살아 있는지. 제어기가 500 ms마다 토글하는 Heartbeat로 판단 |
| 잔차(residual) | 계산한 위치와 측정 거리들이 어긋난 정도(RMS, m). 클수록 믿기 어렵다 |
| 유효율(valid) | 위치를 유효하다고 판정한 비율. 정확도와는 다르다 |
| NLOS | 앵커와 태그 사이가 사람·기둥 등에 가린 상태. 거리가 실제보다 길게 나온다 |
| LOO (leave-one-out) | 잔차가 크면 앵커를 하나씩 빼고 다시 계산하는 방법 |
| CAP | 태그 수용량, 슬롯 시간(ms), ExtMode. 현재 4,10,1 |
| Gate | 작업지시서의 단계별 합격 기준 |
