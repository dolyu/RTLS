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
| Gate 5 | 품질 저하 시 오판 방지 | **Pass** (부분) / 다중 로봇 Blocked | `tests/results/gate5_anchor_block_20261214.txt`, `gate5_two_anchors_blocked_api_status.json`. 앵커 1개 차단 → degraded, 2개 차단 → invalid + stale, 잘못된 위치를 유효로 발행하지 않음. 이동 태그·4대 동시는 태그 1대뿐이라 미실시 |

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

### T04 갱신율 / 다중 태그 — 갱신율 재측정 중, 다중 태그 **Blocked**
- CAP 64,10,1에서는 태그당 1.56 Hz로 목표(≥ 5 Hz) 미달 (`tests/results/t09_run1_aborted_20261214.json`).
- 2026-12-14 08:30 KST 태그 v2(pi01 USB에서 esptool로 업로드)와 앵커 4대를 `CAP 4,10,1`로 변경 (`docs/evidence/anchor_cap_change_20261214.txt`). 변경 직후 10 s 동안 4앵커 유효 위치 273개 = **약 27 Hz**.
- 10분 측정 결과: `tests/results/t04_rate_R0_10min_20261214.json` (자동 기록).
- R1~R3 태그 없음(담당자 요청으로 연기) → 4대 동시 조건은 Blocked.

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

### T09 연속 운영 (8 h) — **진행 중 (2차)**
- 1차: 07:50:29 시작, 0.65 h 뒤 설정 변경(CAP)으로 중단. 유효 1.56 Hz, 5 Hz 기준 유효율 31.2 % (`tests/results/t09_run1_aborted_20261214.json`) — 설정 문제로 중단, 판정 대상 아님.
- 2차: 2026-12-14 08:35:31 KST 시작 (`T09_RUN2_START_MS=1797204931369`, `tests/results/t09_run2_start.txt`), CAP 4,10,1, 태그는 pi01 USB 전원.
- 종료(16:35 KST) 후 자동 기록: `tests/results/t09_run2_report_20261214.json`, `t09_run2_end_services.txt`.

## 남은 이슈 / 개선안

1. ~~갱신율 1.5 Hz~~ → CAP 4,10,1 적용 완료(약 27 Hz). 태그 4대가 되면 태그당 25 Hz 한계, 4대 동시 재측정 필요.
2. **거리 편향 +0.6 m** → 앵커/태그 안테나 지연(AT+SETANT) 보정, 방향 의존성 확인. 현재는 엔진 공통 보정.
3. **Alive 실기 검증** → RDATA 형식 확인·파서 동작 확인 완료. 남은 것은 Heartbeat 신호 발생기 연결 T05/T06. 실제 제어기 연결은 절연 DI(24 V → 3.3 V) 필수.
4. **네트워크** → 작업지시서는 유선 LAN. 현재 Wi-Fi + DHCP. 운영 전 유선 + 고정 IP/DHCP 예약.
5. **Broker 단일 장애점** (pi01) → 재시작 시 3 s 단절. 운영 시 이중화 또는 영속 세션/QoS1 큐 검토.
6. **MQTT 평문** (격리 LAN 전제) → 외부 연결 시 TLS.
7. **R1~R3 태그** 추가 후 T04, Gate 5 다중 로봇 시험.
8. 시험 공간이 1.5 m로 작음 → 실제 작업 공간 크기에서 T02/T03 재측정.
