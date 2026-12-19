# 통신 형식

## WebSocket

주소: `ws://<상부 Jetson IP>:3000/ws`

접속하면 먼저 역할을 보냅니다.

```json
{ "type": "hello", "role": "ui", "name": "pc" }
```

role은 `ui`(웹), `amr`(하부), `arm`(상부) 중 하나입니다. 서버는 `welcome`으로 응답합니다.

### 위치 / 물품

| 키 | 이름 |
|---|---|
| inlet | 투입구 |
| conveyor1 | 컨베이어 1 |
| conveyor2 | 컨베이어 2 |
| inspection | 검사대 |
| storage | 적재구역 |
| charging | 충전소 (홈) |

물품: `can`(캔), `box`(박스)

### 웹 -> 서버

| type | 필드 | 설명 |
|---|---|---|
| transport_item | item, destination | 작업 요청 (이동, 작업, 복귀) |
| move_to | destination | 이동만 |
| emergency_stop | | 긴급정지 |
| resume | | 정지 해제 |
| cancel_task | | 작업 취소 후 복귀 |

### 서버 -> 웹

| type | 설명 |
|---|---|
| robot_status | 상태, 현재/목표 위치, 처리 개수, 불량 개수, 로봇 연결 여부 |
| robot_update | `finish: true`면 작업 완료. 이걸 받고 대기열 다음 주문 전송 |
| arrival_notification | 목적지 도착 |
| robot_pose | AMR 위치 (x, y, theta) |
| camera_frame | 카메라 영상 (base64 jpeg) |
| ack / error | 명령 접수 / 거부 (`busy`, `estop` 등) |
| alert, log | 알림, 서버 로그 |

### 서버 <-> AMR

| 방향 | type | 필드 |
|---|---|---|
| 서버 -> AMR | move_request | destination, item |
| 서버 -> AMR | emergency_stop, resume | |
| AMR -> 서버 | move_finish | destination, ok |
| AMR -> 서버 | robot_pose | x, y, theta |

### 서버 <-> 로봇팔

| 방향 | type | 필드 |
|---|---|---|
| 서버 -> 로봇팔 | work_request | destination, item |
| 서버 -> 로봇팔 | move_finish | destination (로봇팔이 요청한 이동 완료) |
| 서버 -> 로봇팔 | work_cancel, emergency_stop, resume | |
| 로봇팔 -> 서버 | work_finish | destination, ok |
| 로봇팔 -> 서버 | move_request | destination (랙이 가득 찼을 때 등) |
| 로봇팔 -> 서버 | inspection_result | result, score, stage |
| 로봇팔 -> 서버 | intervention_request | reason |
| 로봇팔 -> 서버 | camera_frame | data |

### 예전 화면 (legacy.html)

예전 화면은 hello 없이 `ws://<IP>:3000` 으로 접속하고 `{action: 'move_to_room', room: N}`을 보냅니다.
방 번호는 0 충전소(Home), 1 컨베이어 1, 2 컨베이어 2, 3 검사대, 4 적재구역으로 연결했습니다.
서버는 `initial_state`, `robot_update {status, position}`, `move_response`, `arrival_notification` 형식으로 응답합니다.

## 작업 상태

```
IDLE -> MOVING -> WORKING -> RETURNING -> IDLE
                     |  ^
         로봇팔 이동요청  |  도착
                     v  |
                  WORK_MOVING

긴급정지: 어느 상태든 E_STOP, 해제하면 이전 상태로 (이동 중이었으면 move_request 다시 전송)
```

- 완료 메시지가 와야 다음 단계로 넘어갑니다.
- 도착 실패(`ok: false`)면 한 번 더 이동시키고, 또 실패하면 작업 실패로 처리합니다.
- 단계마다 120초 안에 응답이 없으면 소프트웨어 정지 상태로 전환합니다 (`STEP_TIMEOUT_MS`).

## ROS2 토픽

| 토픽 | 타입 | 방향 |
|---|---|---|
| /move_request | String | amr_client -> 주행 패키지 |
| /move_finish | String | 주행 패키지 -> amr_client |
| /work_request | String | arm_bridge -> 로봇팔 노드 |
| /work_finish | String | 로봇팔 노드 -> arm_bridge |
| /arm_move_request | String | 로봇팔 노드 -> arm_bridge |
| /arm_move_finish | String | arm_bridge -> 로봇팔 노드 |
| /work_cancel | Empty | arm_bridge -> 로봇팔 노드 |
| /emergency_stop | Bool | 브리지 -> 상부, 하부 |
| /vision/inspect_request | String | 로봇팔 노드 -> 검사 노드 |
| /vision/inspection_result | String (JSON) | 검사 노드 -> 로봇팔 노드, arm_bridge |
| /work_video | CompressedImage | 상부 카메라 -> arm_bridge |
| /amcl_pose 또는 /odom | | Nav2 -> amr_client |

String 형식: `"conveyor1,can"`, 실패면 `"conveyor1,can,FAIL"`

- 검사 결과는 normal / defect / unknown 중 하나입니다. unknown은 정상 처리 수에 포함하지 않습니다.
- 로봇 연결이 끊기면 작업 진행 상태를 정지로 전환합니다. 하드웨어 정지의 확인은 별도 안전 시스템이 필요합니다.
