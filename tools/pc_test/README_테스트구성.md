# 첫 위치 테스트 구성 (PC 1대, Anchor 4, Tag 1)

목표: Tag 1개(R0)의 X, Y 좌표를 PC 화면에 실시간으로 띄운다. Alive(Gate 2)와 MQTT는 이 테스트 다음 단계에서 붙인다.

## 1. 준비물

| 장비 | 수량 | 용도 |
| --- | --- | --- |
| MaUWB Direct (SMA) | 4 | Anchor A0~A3 |
| MaUWB_ESP32S3 UWB module | 1 | Tag R0 (나머지 3개는 이후 다중 Tag 시험) |
| Windows PC | 1 | 설정, 수집, 위치 계산 |
| USB 데이터 케이블 | 5 | Anchor 4 + Tag 1. 먼저 COM 포트가 잡히는지 확인 |
| USB 허브 (유전원 권장) | 1 | Anchor 여러 개를 PC에 연결할 때 |
| USB 충전기 또는 보조배터리 | 1~4 | PC에 연결하지 않는 장치의 전원 |
| 줄자 | 1 | Anchor 좌표, 기준 거리 측정 |
| 거치대 (삼각대, 박스 등) | 4 | Anchor를 같은 높이(약 1 m)에 고정 |

## 2. 배치 (3 × 3 m)

```
 Y
 3 m  A2 ●───────────● A3
      │             │
      │    R0 ◆     │   R0를 사각형 안의 여러 지점에 놓고 측정
      │             │
 0 m  A0 ●───────────● A1
      0 m          3 m  X
```

- 좌표 원점은 A0. A0→A1 방향이 +X, A0→A2 방향이 +Y.
- 안테나 중심 기준으로 줄자로 재고, 실제 값을 `config.json`의 `anchors`에 적는다 (x, y, 높이 z, 단위 m).
- Anchor와 Tag 높이를 같게(예: 1.0 m) 맞추면 오차가 줄어든다. Tag 높이는 `tag_height`에 적는다.
- 금속 벽, 모니터, 사람 몸에서 30 cm 이상 떨어뜨린다. 안테나는 모두 같은 방향(위)으로.

## 3. PC 환경 설정 (한 번만)

```powershell
cd D:\project\crois\RTLS\rtls_test
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python rtls_locate.py --sim --plot     # 장비 없이 동작 확인 (원을 그리며 움직이는 점이 보이면 정상)
```

COM 포트 확인: `python -m serial.tools.list_ports -v`. 장치를 하나씩 꽂으면서 어떤 COM이 어느 장치인지 적어 둔다.

## 4. 장비 설정

설정 전에 각 장치에 `AT?`, `AT+GETCFG`를 보내 원래 설정과 FW 버전을 기록한다 (작업지시서 STEP 01).

**Anchor (MaUWB Direct)**: USB로 PC에 꽂고 하나씩 설정한다. 제조사 uwbtools.exe를 써도 되고 아래 도구를 써도 된다.

```powershell
python at_tool.py --port COM5 "AT?" "AT+GETCFG"     # 현재 상태 기록
python at_tool.py --port COM5 --anchor 0            # A0
python at_tool.py --port COM6 --anchor 1            # A1 (포트는 실제 값으로)
python at_tool.py --port COM7 --anchor 2            # A2
python at_tool.py --port COM8 --anchor 3            # A3
```

**Tag (MaUWB_ESP32S3)**: ESP32-S3가 STM32(UWB)에 AT 명령을 보내는 구조라서, 먼저 제조사 GitHub의 `serial_test` 예제(USB 시리얼 ↔ STM32 AT 중계)를 Arduino IDE로 올린다 (보드: ESP32S3 Dev Module). 그 다음 같은 방법으로 설정한다.

```powershell
python at_tool.py --port COM9 --tag 0
```

명령 인자는 작업지시서와 제조사 Wiki 기준이다 (`AT+SETCFG=id,role,rate,filter`, `AT+SETCAP=4,25,0`, `AT+SETRPT=1`). 응답이 `OK`가 아니면 그 FW의 AT 매뉴얼과 비교하고 멈춘다.

## 5. 시험 절차

**5-1. 거리 확인 (Gate 1)**: A0와 R0만 켜고 A0를 PC에 연결.

```powershell
python rtls_locate.py --port COM5
```

- `AT+RANGE=...` 줄이 나오고 R0를 1 m, 2 m 거리에 두었을 때 `A0=1.0x`, `A0=2.0x` 근처로 나오는지 본다.
- 거리 단위가 cm가 아니면 `rtls_parser.py`의 `RANGE_UNIT_TO_M`을 고친다.
- Tag 쪽도 연결해서 (`--port COM5 COM9`) **어느 장치가 AT+RANGE를 출력하는지** 확인한다.

**5-2. Anchor 4개 동시 (핵심 확인)**: A1~A3에 전원만 넣고 A0만 PC에 연결한 상태로 위 명령을 다시 실행.

- 한 줄에 `A0 A1 A2 A3` 거리가 모두 나오면 → **A0 하나만 연결하면 됨**. 바로 위치가 나온다.
- A0 거리만 나오면 → Anchor 4개를 허브로 모두 연결: `python rtls_locate.py --port COM5 COM6 COM7 COM8`

**5-3. 위치 표시**:

```powershell
python rtls_locate.py --port COM5 --plot
```

- R0를 정해진 지점 (예: (1,1), (1.5,1.5), (2,2), (0.5,2.5))에 놓고 각 30초 이상 기록한다. 각 지점의 실제 좌표와 시간을 메모한다.
- 화면에 `NO FIX (only 2 anchors)`가 나오면 일부 Anchor 거리가 안 들어오는 것이다. `residual too large`는 거리 값 하나가 크게 틀린 것이다 (가림, 반사, 좌표 입력 오류).

## 6. 결과물

`logs/` 폴더의 `raw_*.log`(원본 시리얼 줄)와 `pos_*.csv`(계산 좌표)를 주면 다음 단계(정확도 분석, 안테나 보정, MQTT 연동)를 진행한다. raw 로그는 `--replay`로 장비 없이 다시 돌려볼 수 있다.

```powershell
python rtls_locate.py --replay logs\raw_20261212_100000.log --plot
```

## 파일

| 파일 | 내용 |
| --- | --- |
| `rtls_locate.py` | 수집 + 위치 계산 + 로그 저장 + 실시간 2D 맵 (`--sim`, `--port`, `--replay`) |
| `rtls_parser.py` | AT+RANGE, AT+RDATA 파서 |
| `rtls_solver.py` | 거리 → X, Y 계산 (Huber 가중 최소제곱, numpy만 사용) |
| `at_tool.py` | AT 명령 전송, Anchor/Tag 설정 |
| `config.json` | Anchor 좌표, Tag 높이, 판정 기준 |
