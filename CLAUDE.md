# CROIS RTLS PoC: Claude Code 안내

**사용자에게는 한국어로 답한다.** 쉬운 말로, 결과부터 짧게.

로봇의 2D 위치(X, Y)와 제어기 생존 상태(Alive)를 UWB로 수집하고, Raspberry Pi 4대에서 MQTT로 통합 관제하는 PoC다. 모니터링용이며 안전 기능에는 쓰지 않는다.

먼저 읽을 것
- [docs/HANDOFF.md](docs/HANDOFF.md): 지금 상태, 다음 할 일, 새 PC 준비
- [README.md](README.md): 구조, 설치, MQTT 토픽
- [docs/TEST_HISTORY.md](docs/TEST_HISTORY.md): 날짜별 시험 수치와 배운 점
- [docs/test_results.md](docs/test_results.md): Gate 판정 (2026-12-14 기준)

## 꼭 지킬 것
1. **이 저장소는 공개다.** 비밀번호, 토큰, 키, 실제 `rtls.env`, 측정 원본 데이터를 커밋하지 않는다. 새 Wi-Fi 이름이나 주소도 적지 않는다. 커밋 전에 diff를 확인한다.
2. **사용자가 "배포해"라고 분명히 말하기 전에는 Pi에 배포하지 않는다.** 서비스 재시작과 Pi 파일 변경도 같다.
3. **`config/engine.json`은 pi01의 실제 설정보다 오래됐다.** 12-17 현장의 A3 보정 −1.4 m와 LOO 켜짐이 남아 있고, 이후 켠 필터는 꺼져 있거나 없다. `deploy.sh all`과 `central`은 이 파일로 pi01의 설정을 **덮어쓴다**. 배포 전에 실제 설정을 가져와 비교하고, 어느 값을 쓸지 사용자에게 확인한다:
   `ssh <사용자>@<pi01> cat /etc/rtls/engine.json`
4. 배포 전에 백업한다. `tools/deploy_central_safe.ps1`은 pi01의 `~/rtls_backup/<시각>/`에 백업한다.
5. 앵커에 `AT+RESTORE`를 쓰지 않는다. 앵커는 재플래시하지 않고 AT 명령으로만 설정한다.
6. 로봇 제어기의 24 V 출력을 태그에 직접 연결하지 않는다. 절연 DI를 거쳐 3.3 V로 넣는다.
7. 못 한 시험은 Blocked로 적는다. 재생(replay) 결과를 현장 실측처럼 쓰지 않는다.

## 구조
```
태그 R0~R3 ─UWB─ 앵커 A0~A3 ─USB─ 수집기(rtls-pi01~04) ─MQTT─ pi01: Mosquitto → engine → SQLite/JSONL
                                                                              └→ web 대시보드 :8000
```
| 경로 | 역할 |
|---|---|
| `gateway/` | 수집기 `collector.py`, AT 파서 `uwb_parser.py` |
| `engine/` | `engine.py`(묶음, 게이트, 필터, Alive, 저장), `rtls_solver.py`(최소제곱) |
| `web/` | `app.py`(FastAPI), `static/index.html`(화면 전체), `timesync.py`(pi01 시계 맞춤) |
| `config/` | `engine.json`, `tag_map.json`, `rtls.env.example` |
| `firmware/` | `rtls_tag`(태그 v2), `hb_generator`(Heartbeat 시험 지그) |
| `tests/` | 단위시험과 실기 시험 스크립트. `test_*.py`만 하드웨어 없이 돈다 |
| `tools/` | 배포, 시계, 백업, 정확도 시험, Pi 초기 세팅 |

MQTT (`rtls/v1/`): `anchor/<A>/raw`, `anchor/<A>/range`, `anchor/<A>/alive`, `gateway/<pi>/status`, `robot/<R>/state`, `engine/stats`. 필드는 README에 있다.

pi01의 파일: `/etc/rtls/rtls.env`(비밀), `/etc/rtls/engine.json`(설정), `/var/lib/rtls/layout.json`(앵커 좌표·태그 높이·기둥, `engine.json`보다 우선), `/var/lib/rtls/`(데이터).

## 하드웨어 없이 실행
```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q tests                                        # 코드를 바꾸면 항상 실행
python tools/pc_test/rtls_locate.py --sim --duration 5 --quiet   # 가상 태그 (간이 계산기, engine과 별개)
python tools/accuracy/accuracy.py still <캡처> --true 2.00,1.50   # 저장한 캡처 분석
```
`tools/accuracy/experiments/`의 재생 스크립트는 저장소에 없는 캡처 데이터가 필요하다.

새 엔진 기능은 `engine.json` 옵션으로 넣고, 설정이 없으면 꺼지게 한다. 테스트도 추가한다.

## 배포 (사용자 승인 후)
Pi 주소는 환경마다 다르다. 스크립트 기본값은 원래 시험망 주소다.
```powershell
powershell -ExecutionPolicy Bypass -File tools\deploy_central_safe.ps1 -Pi <pi01 주소>             # 백업 후 engine + web
powershell -ExecutionPolicy Bypass -File tools\deploy_central_safe.ps1 -Pi <pi01 주소> -Rollback   # 되돌리기
```
수집기까지: Git Bash에서 `RTLS_PI01=<주소> RTLS_PIS="<주소 4개>" bash tools/deploy.sh gateway`. 다른 스크립트는 `-Hosts`, `-Pi`, `--host` 옵션이나 파일 위쪽 주소를 확인한다. Pi 계정 이름은 스크립트와 systemd 유닛에 `crois`로 고정돼 있다.

## 현장 순서
1. 전원을 켜고 Pi 4대가 올라올 때까지 기다린다.
2. 4대에서 `vcgencmd get_throttled`가 `throttled=0x0`인지 본다. 저전압이면 거리가 튄다.
3. 대시보드 `http://<pi01>:8000`을 연다. `auto_time`이 켜져 있으면 브라우저 시각으로 pi01 시계를 맞춘다. 아니면 `tools/set_time.ps1`을 쓴다.
4. 앵커 위치, 태그 높이, 기둥을 입력하고 아는 지점에서 정지 오차를 잰다.

## 알아둘 것
- 앵커는 2~2.5 m 높이, 모서리에. 바닥에 두면 오차가 1 m를 넘었다.
- 모듈 거리는 약 0.6 m 길게 나와 공통 보정 −0.6 m를 쓴다. 현장이 바뀌면 다시 확인한다.
- 가림(NLOS)은 거리를 늘리기만 한다. 일정한 치우침은 필터로 못 고친다.
- 비대칭 Huber(`robust_weights`)와 기본 LOO를 같이 켜면 앵커가 계속 바뀌며 튄다.
- **2D에 집중한다.** Z는 앵커 안쪽에서만 믿을 수 있다. 요청 없이 Z를 조정하지 않는다.
- 데이터는 나중에 시계열 분석과 AI에 쓸 수 있게 둔다: UTC epoch ms, long format, 필터 전 값 보존, 필드는 추가만.

## 용어
태그 = 로봇에 붙는 장치(R0~R3), 앵커 = 고정 기준점(A0~A3), 수집기 = Pi에서 앵커 USB를 읽는 프로그램, pi01 = 중앙 Pi, Alive = 제어기 생존 상태, 잔차 = 위치와 거리의 어긋남(m), LOO = 앵커를 하나씩 빼고 다시 계산, Gate = 단계별 합격 기준.
