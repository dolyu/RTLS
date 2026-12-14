# 시험 결과 / Gate 판정 (2026-12-14 기준)

판정 규칙: 작업지시서 기준. 실패를 우회 구현으로 합격 처리하지 않았다. 장비/조건이 없어 못 한 시험은 **Blocked**.
시험 공간은 1.5 m 정사각형(앵커 4개, 높이 1.0 m), 태그 R0 1대, Pi 4대는 Wi-Fi.

## Gate 판정표

| Gate | 내용 | 판정 | 근거 (증거 파일) |
|---|---|---|---|
| Gate 1 | UWB 거리/위치 데이터 획득 | **Pass** (조건부) | `docs/evidence/gate1/gate1_*_raw_*.log`, `docs/evidence/range_sample_*_4anchor_20261213.txt`. 원시 거리 +0.6 m 편향 → 공통 보정 −0.6 m 적용 후 P95 0.07 m |
| Gate 2 | Alive (Heartbeat) 전달 | **Blocked** (전송 경로는 확인) | 태그 v2 업로드 후 `AT+DATA` → 4개 앵커 모두 `AT+RDATA=Tag,0,<local_time>,12,0\|3C82\|00580` 수신, `anchor/<A>/alive` 발행, 엔진 dedup(앵커 4개 × 5 Hz → 상태 5 Hz) 확인. Heartbeat 입력 미연결이라 NOT_ALIVE로 정상 표시. 신호 발생기 연결 시험(T05/T06)은 담당자 요청으로 보류 |
| Gate 3 | 분산 Pi 4대 MQTT 통합 | **Pass** | 4대 collector가 `rtls/v1/anchor/A0~A3/*`, `gateway/pi01~04/status` 발행 확인, T07 결과 |
| Gate 4 | 토픽 규격 / 파싱 오류 처리 | **Pass** | `gateway/uwb_parser.py`, `tests/test_pipeline.py` (11 passed), mosquitto_sub 확인. 잘못된 mask·0 거리·파싱 실패를 경고 + 카운터(`counters_total`)로 집계 |
| Gate 5 | 품질 저하 시 오판 방지 | **Pass** (정지 태그) / 이동 중 **Blocked** | 1대: `tests/results/gate5_anchor_block_20261214.txt`, `gate5_two_anchors_blocked_api_status.json` — 앵커 1개 차단 → degraded, 2개 차단 → invalid + stale, 잘못된 위치를 유효로 발행하지 않음. 4대: `gate5_4tags_anchor_block_20261214.txt` — 앵커 1개 차단 시 4대 모두 degraded(3앵커), 로봇별 독립 판정. 2앵커 차단 무효 판정은 4대 조건에서 1행만 관찰(차단 명령 지연, 파일에 기록). 이동 태그 시험 미실시 |

## 시험별 결과

### T01 거리 정확도 (Gate 1)
| 실제 거리 | 표본 | 원시 평균 오차 | 원시 P95 \|오차\| | −0.6 m 보정 후 P95 |
|---|---|---|---|---|
| 1.0 m | 47 | +0.586 m | 0.65 m | 0.07 m |
| 2.0 m (바닥) | 47 | +0.623 m | 0.67 m | 0.07 m |

판정: 보정 후 기준 충족. 다만 보정값을 같은 데이터에서 구했으므로 다른 거리·환경에서 재검증 필요 → **Pass (조건부)**.
원인 추정: 안테나 지연(AT+SETANT 기본 16336) 미보정. 운영 전 앵커별 안테나 지연 보정 권장.

### T02 정지 위치 정확도 (공통 보정 −0.6 m, 4앵커)
| 지점 (참값) | 표본 | 평균 위치 | RMSE | 표준편차 x / y |
|---|---|---|---|---|
| 중앙 (0.75, 0.75) | 23 | 0.660, 0.722 | 0.097 m | 0.014 / 0.018 |
| P1 (0.4, 0.4) | 52 | 0.362, 0.303 | 0.114 m | 0.033 / 0.031 |
| P2 (1.1, 0.4) | 57 | 1.120, 0.436 | 0.050 m | 0.018 / 0.021 |
| P3 (0.2, 1.3) | 23 | 0.074, 1.319 | 0.129 m | 0.021 / 0.006 |
| **전체** | 155 | | **0.095 m** | |

증거: `docs/evidence/center_1p5m_pi01_20261213.txt`, `points12_range_A0src_20261213.csv`, `pt_0p4_1p1_pi01_20261213.txt`.
한계: 1.5 m 공간, 4개 지점. 작업지시서 규모(10 m 급) 공간에서 재측정 필요.

### T03 이동 추적 — **Blocked**
이동 경로 참값(줄자/레일) 시험 미실시. 담당자가 태그를 들고 이동하는 시험 필요.

### T04 갱신율 / 다중 태그 — **Pass**
- CAP 64,10,1에서는 태그당 1.56 Hz로 목표(≥ 5 Hz) 미달 (`tests/results/t09_run1_aborted_20261214.json`).
- 2026-12-14 08:30 KST 태그 v2(각 Pi USB에서 esptool로 업로드)와 앵커 4대를 `CAP 4,10,1`로 변경 (`docs/evidence/anchor_cap_change_20261214.txt`).
- R0 단독 10분: 25.0 Hz, 5 Hz 슬롯 유효율 100 % (`tests/results/t04_rate_R0_10min_20261214.json`).
- **R0~R3 4대 동시 10분 (08:53:35~09:03:35)**: 24.96~25.00 Hz, 5 Hz 슬롯 유효율 4대 모두 100 %, 계산 대비 유효 99.93~100 % (`tests/results/t04_rate_4tags_10min_20261214.json`).
- 발견·수정: 4대 동시(엔진 입력 약 960 msg/s)에서 pi01 엔진 CPU 100 % → 위치 계산 정지(too_old 7156/분). numpy 소형 배열 Gauss-Newton(16 ms/회)을 순수 Python 2×2 정규방정식으로 교체, raw 저장을 각 collector로 이전, range 행은 보고 앵커 자기 거리만 저장 → 엔진 CPU 약 85 %로 따라잡음. T04 측정은 수정 후 구간.
- 태그 4대 모두 Pi USB에 꽂혀 정지 상태(태그 위치 고정)에서 측정.

### 단일 거리 튐 대책 (R3) — 적용
- 증상: R3가 가끔 15~38 cm 튐. 원인: 4개 거리 중 1개만 순간적으로 틀림(예 A3 2.25→3.12 m, A1 2.11→1.22 m). 잔차 약 0.35 m로 기존 허용치 0.5 m를 통과.
- 대책 (`config/engine.json`에서 켜고 끔): `range_gate`(직전 대비 0.15 m + 2 m/s × dt 초과 거리 버림), `outlier_leave_one_out`(잔차 > 0.3 m이면 앵커 1개씩 빼고 재계산, 잔차 절반 이하면 채택), `position_filter`(최근 5개 중앙값, 약 0.2 s, 지연 약 80 ms). 필터 전 위치는 `pos.x_raw_m / y_raw_m`에 저장.
- 처음 leave-one-out 기준 0.2 m는 정상 데이터(잔차 중앙값 0.19~0.20 m)에서 R0·R1 앵커를 자주 버려서 0.3 m로 올림.

| R3 | 표본 | 표준편차 x / y | 중앙값에서 15 cm 초과 | 최대 이탈 |
|---|---|---|---|---|
| 적용 전 (08:53~08:59, 원시) | 8111 | 2.0 / 2.7 cm | 15 (0.18 %) | 38 cm |
| 적용 후 원시 (`x_raw_m`) | 14988 | 1.7 / 2.2 cm | 4 (0.03 %) | 17 cm |
| 적용 후 필터 (`x_m`, 표시값) | 14988 | 0.9 / 1.2 cm | 0 | 5 cm |

증거: `tests/results/r3_jump_before_20261214.txt`, `r3_jump_after_20261214.txt`. 주의: 적용 전 10분 구간 후반에 R3 위치가 (0.08, 0.59) → (−0.09, 0.85)로 바뀌어(태그가 옮겨짐) before 파일의 R3 전체 통계는 이동이 섞여 있다. 위 표의 '적용 전'은 이동 전 구간 값. 위치가 바뀌어 다중경로 조건도 달라졌으므로 원시값 개선 일부는 위치 영향일 수 있다.

### T05 / T06 Alive 판정·상태 차단 — **Blocked**
담당자 요청으로 보류. 준비 완료 항목: 태그 v2 (IO7 Heartbeat, 2 s 타임아웃, 부팅 2 s 'U', 0.2 s마다 `AT+DATA` "alive|boot|seq", FLASH 버튼으로 상태 전송 차단), WROOM 신호 발생기, 엔진 판정(ALIVE / NOT_ALIVE / UNKNOWN / OFFLINE, boot_id+seq 중복 제거) 단위시험.

### T07 장애 복구 (소프트웨어 유발) — **Pass**
`tests/results/t07_recovery_20261213_222650.csv`, 스크립트 `tests/t07_recovery.sh`

| 장애 | 측정 항목 | 시간 |
|---|---|---|
| collector 재시작 (pi02) | A1 range 재개 | 3.5 s |
| USB 논리 분리 (pi03, sysfs authorized=0) | gateway status serial_ok=false | 4.8 s |
| USB 재연결 | A2 range 재개 | 2.5 s |
| engine 재시작 | robot/R0/state 재개 | 1.8 s |
| broker 재시작 | A3 range / R0 state 재개 | 2.3 s / 3.0 s |
| pi04 Wi-Fi 40 s 차단 (keepalive 15 s) | LWT offline 발행 | 23.5 s |
| 〃 (keepalive 5 s로 수정 후 재시험) | LWT offline 발행 | **8.0 s** |
| 〃 | 망 복구 후 A3 range 재개 | 6.8–7.3 s |

물리적 USB 탈착·전원 차단은 미실시(소프트웨어 대체). 실제 케이블 탈착 시험은 추가 권장.

### T08 시간 동기 / 데이터 정합 — **Pass** (부분)
- chrony: 4대 모두 NTP 대비 1 ms 이내(2026-12-14 확인, `docs/equipment.md`).
- 모든 메시지 `rx_ts_ms`(UTC epoch ms), SQLite `range`/`pos`/`alive`/`state_event` 테이블 long format, ts 인덱스.
- 같은 UWB 주기는 `range_seq`로 묶어서 계산(Pi 간 시각 차이에 의존하지 않음).

### T09 연속 운영 (8 h) — **진행 중 (4차, 4태그)**
- 1차 07:50 시작, CAP 변경으로 중단(1.56 Hz, `t09_run1_aborted_20261214.json`). 2차 08:35 시작, R1~R3 추가로 중단. 3차 09:20:03 시작, 09:36:00 엔진 CPU 개선 작업으로 중단.
- **4차: `T09_RUN4_START_MS=1797208857549`** (`tests/results/t09_run4_start.txt`), R0~R3 25 Hz, 아래 성능 개선 적용 후.
- 종료 8 h 후 자동 기록: `tests/results/t09_run4_report_20261214.json`, `t09_run4_end_services.txt` (`tests/t09_all.sh`).
- 디스크: pi01 여유 23 GB, 8 h 예상 사용 약 5 GB. 운영 시 보존 기간/로테이션 필요.

### 성능 개선 (브라우저 버벅임, 엔진 CPU) — 2026-12-14 09:33~09:40

| 항목 | 전 | 후 |
|---|---|---|
| 웹소켓 메시지 (브라우저 1개) | 60.8 msg/s, 22 KB/s (state 45, anchor 15) | **5 msg/s** (5 Hz 묶음 tick), 18 KB/s |
| 웹 서버(uvicorn) CPU | 33 % (range 400건/s JSON 파싱) | 9~20 % (range는 도착 시각만 기록) |
| 브라우저 렌더 | 지도 매 프레임(60 fps), 패널·차트 4회/s, 궤적·차트 25 Hz 점 | 지도 변경 시만 최대 10 fps, 패널 2회/s(DOM 변경 시만), 차트 1회/s, 점 5 Hz |
| 초기 이력 `/api/history` (5분, 태그당) | 730 KB | 132 KB (`step_ms=200`) |
| 엔진 CPU (30 s 평균) | 약 85 % (top) | 61 % → **40 %** |
| 위치 갱신 | 4대 × 25 Hz | 4대 × 24.5~25.7 Hz (유지) |

엔진 변경: `robot/<R>/state`를 위치 계산마다(100/s, QoS1) 대신 5 Hz로만 발행하고 `pos_hz`를 포함(`publish_state_on_solve`로 되돌릴 수 있음), 기하 판정 캐시, 날짜 문자열 캐시, 수렴 기준 0.1 mm, **`range_sources: [A0, A1]`** — 4개 앵커의 range 줄은 한 주기 전체 거리를 똑같이 담고 있어서(198주기 비교, 100 % 동일) 2개 앵커만 읽어도 정보 손실이 없다. 앵커 2개가 동시에 죽으면 어차피 2개만 남아 위치 계산 불가. A0 collector 정지 중에도 4대 × 26 Hz, 4앵커 위치 확인.

## 남은 이슈 / 개선안

1. ~~갱신율 1.5 Hz~~ → CAP 4,10,1 적용, 4대 동시 25 Hz 확인. 태그를 더 늘리면 태그 수 × 10 ms 주기로 줄어든다(8대 12.5 Hz).
2. **거리 편향 +0.6 m** → 앵커/태그 안테나 지연(AT+SETANT) 보정, 방향 의존성 확인. 현재는 엔진 공통 보정.
3. **Alive 실기 검증** → RDATA 형식 확인·파서 동작 확인 완료. 남은 것은 Heartbeat 신호 발생기 연결 T05/T06. 실제 제어기 연결은 절연 DI(24 V → 3.3 V) 필수.
4. **네트워크** → 작업지시서는 유선 LAN. 현재 Wi-Fi + DHCP. 운영 전 유선 + 고정 IP/DHCP 예약.
5. **Broker 단일 장애점** (pi01) → 재시작 시 3 s 단절. 운영 시 이중화 또는 영속 세션/QoS1 큐 검토.
6. **MQTT 평문** (격리 LAN 전제) → 외부 연결 시 TLS.
7. ~~R1~R3 태그~~ 완료. 남은 것: 이동 중 시험(T03, Gate 5 이동), 태그를 실제 로봇 높이·위치에 두고 재측정.
8. **AT 명령 신뢰성**: 앵커가 25 Hz × 4태그로 출력 중일 때 AT 조회/설정 응답이 가끔 유실됨(Gate 5 중 SETPAN 미적용). 설정 도구는 응답 확인 + 재시도 필요.
9. ~~엔진 CPU 85 %~~ → 40 %. 태그를 더 늘리면 collector 묶음 발행 또는 엔진 다중 프로세스 검토.
10. **4태그 × 25 Hz에서 상태(Alive) 패킷 유실**: 태그는 0.2 s마다 AT+DATA를 보내지만 OK 응답이 일부만 오고(R0 2 s에 3개), 앵커 수신은 R0·R2 10 s 동안 0건, R3 3.4 Hz. 그래서 R0·R2가 UNKNOWN으로 자주 바뀐다. Alive 시험(보류) 때 상태 주기/슬롯(CAP slot 늘리기, AT+DATA 재전송) 조정 필요.
8. 시험 공간이 1.5 m로 작음 → 실제 작업 공간 크기에서 T02/T03 재측정.
