# 이어받기 (2026-12-20 기준)

Claude Code 규칙은 [CLAUDE.md](../CLAUDE.md), 시험 수치는 [TEST_HISTORY.md](TEST_HISTORY.md)에 있다.

## 새 PC에서 시작하기

### 1. 코드만 볼 때 (하드웨어 불필요)
Git, Python(3.12에서 확인함), [Claude Code](https://code.claude.com/docs)가 필요하다.
```bash
git clone https://github.com/dolyu/RTLS.git
cd RTLS
python -m venv .venv
source .venv/Scripts/activate      # Windows Git Bash. Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q tests          # 22 passed
claude
```
첫 질문 예: "docs/HANDOFF.md 읽고 다음에 할 일을 정리해줘"

### 2. Pi에 접속할 때
- 이 저장소에는 비밀번호와 SSH 키가 없다. 기존 장비라면 관리자에게 접근 권한을 받는다.
- SSH 공개키를 Pi에 등록한다. Pi 계정에 비밀번호 없는 sudo가 필요하다.
- 새 Pi는 [Pi 세팅 안내](../tools/pi_setup/)와 README의 설치 절차를 따른다.
- `config/rtls.env.example`을 각 Pi의 `/etc/rtls/rtls.env`로 복사하고 값을 채운다. 실제 파일은 커밋하지 않는다.
- 배포 스크립트는 Windows와 Git Bash 기준이다. Pi 주소를 자기 환경에 맞게 지정한다.

### 3. 펌웨어를 올릴 때
arduino-cli, esp32:esp32 core, Adafruit SSD1306/GFX가 필요하다. 명령은 README의 "펌웨어"에 있다. 태그마다 `TAG_ID`를 바꾼다. 펌웨어는 Wi-Fi를 쓰지 않아 `secrets.h`가 필요 없다.

## 지금 상태

| 항목 | 상태 |
|---|---|
| 태그 R0~R3 | 펌웨어 v2, CAP 4,10,1. Heartbeat 입력은 미연결 |
| 앵커 A0~A3 | CAP 4,10,1, PAN 0000. Pi 1대에 1개씩 |
| 마지막 현장 | 2026-12-20, 9.0 × 6.8 m, 앵커 2.0~2.2 m. 정지 오차 5~11 cm |
| 저장소 코드 | 단위시험 22개 통과 |
| pi01 배포본 | **확인 필요.** 이 문서를 쓸 때 Pi에 접속할 수 없었다 |

### pi01과 저장소의 차이
- `config/engine.json`은 pi01의 실제 설정보다 오래됐다. 확인된 마지막 실제 설정(2026-12-18 21:50)과 다른 점:

| 설정 | 저장소 | pi01 (12-18 21:50) |
|---|---|---|
| `range_offset_m_by_anchor` | A3 −1.4 | 없음 |
| `outlier_leave_one_out.enabled` | true | false |
| `robust_weights.enabled` | false | true |
| `output_median` | 꺼짐 | 켜짐, `filtered`, 1초 |

- 12-18 밤 이후 추가된 옵션(`kalman.adaptive`, `outside_speed_limit`, `obstacle_drop`, `auto_time`, 방향성 LOO)은 저장소 설정 파일에 없다. 코드에는 있고, 설정에 없으면 꺼진다.
- `tools/deploy.sh`가 `web/timesync.py`를 빠뜨리던 문제를 이 문서와 함께 고쳤다. 고친 스크립트로 실제 배포는 아직 해 보지 않았다.

Pi에 접속되면 먼저 비교한다 (읽기만 함):
```bash
ssh <사용자>@<pi01> cat /etc/rtls/engine.json | diff config/engine.json -
ssh <사용자>@<pi01> 'cd ~/rtls && sha256sum engine/*.py web/*.py web/static/index.html'
sha256sum engine/*.py web/*.py web/static/index.html
```

## 다음 할 일

1. **`engine.json` 맞추기**: pi01의 실제 설정을 가져와 저장소에 반영한다. 다른 배포보다 먼저 한다.
2. **Alive (Gate 2, T05/T06)**: 신호 발생기로 Heartbeat 시험. R2 상태 패킷이 깨지는 문제도 확인 ([test_results.md](test_results.md) 이슈 10).
3. **로봇 장착**: 태그 안테나 높이를 재서 `tag_height`에 넣고, 속도 제한을 사람 시험용 1.5 m/s에서 로봇용 1.0 m/s로 바꿀지 정한다.
4. **A2 기둥 가림**: 앵커를 옮긴 뒤 정지 오차를 다시 잰다.
5. **이동 정확도 (T03, Gate 5 이동)**: 줄자로 잰 경로와 비교한다.
6. **SQLite 정리**: `tools/retention`이 하루치를 한 번에 지운다. 데이터가 많으므로 나눠 지우는 방식을 검토한다.
7. **R0 위치 치우침**: 원인을 아직 모른다. 재현부터 한다.

## 저장소에 없는 것
- 비밀번호, SSH 키, 실제 `rtls.env`
- 원본 측정 데이터(Pi 로그, 현장·집 시험 캡처). 원래 개발 PC에만 있다. 재생 실험에 필요하면 소유자에게 요청한다.
- 작업지시서 원문, 태그의 제조사 펌웨어 백업

태그 펌웨어는 Makerfabs 예제를 바탕으로 했다. 제조사 저장소와 이 저장소 모두 라이선스 표시가 없으므로 재사용 조건은 확인이 필요하다.
