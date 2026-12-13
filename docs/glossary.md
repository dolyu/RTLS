# RTLS PoC 용어 정리 (2026-12-13, 작업지시서 v1.0 기준)

## 장치

| 용어 | 실물 | 위치/연결 | 이름 규칙 | 비고 |
|---|---|---|---|---|
| **Pi (Gateway)** | Raspberry Pi 4 ×4 | LAN/Wi-Fi | rtls-pi01~04 | 앵커 USB 수집 → MQTT 발행 |
| **Pi-01 (중앙)** | rtls-pi01 | 192.168.45.121 | — | 위 역할 + MQTT 브로커 + 위치 Engine + 대시보드 |
| **Anchor (앵커)** | MaUWB Direct (CH340K USB) ×4 | 고정 설치, 각 Pi에 USB 1개 | A0~A3 = UWB ID 0~3, role 1 | 좌표를 아는 고정 기준점. 거리 보고를 USB로 Pi에 전달 |
| **Tag / Node (태그)** | MaUWB ESP32-S3 | 로봇에 부착, 이동형 | R0~R3 = UWB tag ID 0~3, role 0 | 로봇 제어기 Heartbeat를 GPIO로 받아 UWB로 전송 |
| **Engine (엔진)** | Pi-01 위 소프트웨어 | — | — | 4개 앵커 거리를 모아 X,Y 계산 + Alive 통합 |

※ ESP32-S3 보드는 작업지시서 기준 **Tag(Node)**이다. "수집기(USB Collector)"는 작업지시서에서 **Pi에서 앵커 USB를 읽어 MQTT로 올리는 프로그램**을 뜻한다.

## 데이터

| 용어 | 뜻 |
|---|---|
| Range (거리) | 앵커↔태그 거리. AT+RANGE 줄, 단위 cm → MQTT에서는 m |
| Alive | 로봇 제어기 생존 상태. ALIVE / NOT_ALIVE / UNKNOWN |
| Heartbeat | 제어기 DO가 500 ms마다 토글하는 신호. 2초 안에 edge가 있으면 Alive |
| PAN ID | UWB 네트워크 번호. 앵커와 태그가 같아야 통신 (현재 0000) |
| CAP | 태그 수용량, 슬롯 시간(ms), ExtMode (현재 64,10,1) |
| CFG | id, role(0 태그/1 앵커), rate(1=6.8M), filter |

## 현재 실물 상태 (2026-12-13)

| Pi | 앵커 UWB ID | 맞아야 할 ID | 상태 |
|---|---|---|---|
| rtls-pi01 | 0 (공장 기본값, PAN 1111) | A0 = 0 | 미설정 |
| rtls-pi02 | 1 | A1 = 1 | OK |
| rtls-pi03 | 2 | A2 = 2 | OK |
| rtls-pi04 | 0 (예전 A0 앵커) | A3 = 3 | ID 불일치 |
| 태그 R0 | **3** (ESP32 스케치가 부팅 때마다 3으로 강제) | R0 = 0 | 작업지시서와 불일치 |
