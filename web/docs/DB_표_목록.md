# DB 표 목록 (검토 반영본)

2026-12-15 · 웹·DB 담당 → 로봇팔 담당.
「DB 설계 초안 검토: 빼거나 줄일 것」 6절 1번 부탁에 대한 답이다. 1절의 항목을 뺀 표와 열 목록이다.

**실제 DB에 이미 적용했다** (`web/schema.sql`, `dev/web` 2a92f3c·e562863). 웹 쪽 일정 때문에 먼저 적용했다. 고칠 곳이 있으면 알려 달라. 표를 바꾸는 것은 지금 쉽다(로봇 쪽 기록은 아직 0건).

## 0. 요약

- **1절대로 뺐다:**
  - `cut_runs`: `mode`의 `air_follow`·`cut_force`, `follow_height_mm`, `target_force_n`, 칼날 회전 9개 열, `contact_fx`~`contact_mz`
  - `run_samples.phase`: `press`
  - `events.kind`: `coord_register`, `knife_grip`
- **`mode` 열은 남겼다.** 값은 지금 `cut_height` 하나다.
- **공중 따라가기는 `cut_runs`에 넣지 않는다.**
  - 지금 HMI "작업 시작"이 safe_arm `test/line_follow.py`를 돌리는데, 이게 공중 따라가기다.
  - 이 결과(완료·실패·비상정지 중단)와 시작·끝 시각은 선 표(`cut_lines`)에만 남긴다.
- **웹 쪽에서 새로 넣은 것:**
  - 주문서 표 `orders`, `order_items`
  - `cut_lines`의 `started_at`, `ended_at`
- **로봇 → 웹으로 결과를 받는 주소는 만들지 않았다.**
  - 4절의 (가) HTTP / (나) 파일 읽기를 같이 정한 뒤에 만든다.
  - 그래서 `cut_runs`, `run_samples`, `transfers`, `calibrations`는 지금 열만 있다.

공통:
- 시각은 UTC 문자열(`2026-12-15T03:13:16.167Z`)로 저장한다.
- 단위는 길이 mm, 힘 N, 모멘트 N·m, 속도 mm/s, 상대 시간 초다.
- 받은 값은 바꾸지 않고 그대로 넣는다.

## 1. 웹이 채우는 표

### `orders` — 주문서 "확인" 한 번 (새로 추가)

| 열 | 비고 |
|---|---|
| `order_id` | 주문번호 |
| `created_at` | |
| `total_tiles` | 전체 장수 2~8 |
| `status` | `received` / `running` / `completed`. 기계 작업과 아직 안 이어서 지금은 `received`만 생긴다 |
| `message` | |

### `order_items` — 주문의 모양 한 줄 (새로 추가)

| 열 | 비고 |
|---|---|
| `order_id`, `tile_type` | 둘이 합쳐 키. `tile_type`은 `A`~`G` |
| `count` | 1~5 |
| `cuts_json` | 주문 당시 `tile.json`의 자를 선 그대로 |

### `cut_batches` — HMI "작업 시작" 한 번

| 열 | 비고 |
|---|---|
| `batch_id` | |
| `created_at` | |
| `board_width_mm`, `board_height_mm` | 지금 150 × 150 |
| `status` | `queued` / `running` / `completed` / `failed` / `aborted` |
| `message` | |

### `cut_lines` — 대기열의 선 하나

| 열 | 비고 |
|---|---|
| `line_id` | 로봇 쪽이 결과를 넘길 때 같이 보낼 번호 |
| `batch_id`, `seq` | 어느 묶음의 몇 번째 |
| `x1_mm`, `y1_mm`, `x2_mm`, `y2_mm` | 화면 좌표. 왼쪽 위 원점, Y ↓ |
| `jig_x1_mm`, `jig_y1_mm`, `jig_x2_mm`, `jig_y2_mm` | 스크립트에 넘긴 좌표 그대로. 지금 규칙은 (x, −y) |
| `status` | `waiting` / `running` / `completed` / `failed` / `aborted` |
| `message` | 실패면 "종료 코드 N: 로그 마지막 줄", 비상정지면 "화면 비상정지로 멈춤" |
| `created_at`, `started_at`, `ended_at` | 웹이 스크립트를 시작한 시각과 스크립트가 끝난 시각 |

상태를 정하는 방법:
- `line_follow.py` 종료 코드가 0이면 `completed`다.
- 화면 비상정지로 끝냈으면 `aborted`다.
- 그 밖의 경우는 `failed`다.
- 서버가 재시작되면 그때 `running`이던 선·묶음은 `failed`("서버 재시작으로 결과 모름")로 바꾼다.

### `cut_measurements` — 사람이 잰 결과 (선 하나에 하나)

| 열 | 비고 |
|---|---|
| `line_id` | |
| `cut_result` | `full` / `partial` / `none` |
| `depth_mm` | |
| `memo` | |
| `measured_at`, `updated_at` | |

측정은 `cut_runs`에 실행이 있는 선(= 실제로 자른 선)만 받는다.

## 2. 로봇팔 쪽 값이 들어갈 표 (열만 있음, 넘기는 방식이 정해지면 채움)

### `cut_runs` — 선 하나를 로봇이 한 번 재단한 것

검토 문서 2절 목록과 같다.

| 열 | 비고 |
|---|---|
| `run_id`, `line_id`, `pass_no` | |
| `mode` | 지금은 `cut_height`만 |
| `speed_mm_s`, `op_speed_pct`, `move_speed_pct` | |
| `contact_force_n`, `side_limit_n`, `z_limit_n`, `max_descent_mm` | |
| `tool_name`, `tcp_name` | |
| `calibration_id` | `calibrations`를 가리킴 |
| `result` | 스크립트 문자열 그대로 (`ok`, `no_contact`, …) |
| `status` | `ok` → `completed`, 중단 이유 → `failed`, 사람·비상정지 → `aborted` |
| `message` | |
| `contact_z_mm` | |
| `started_at`, `ended_at` | 로봇 쪽이 먼저 내 주기로 함 |
| `received_at` | 서버가 받은 시각 |

### `run_samples` — 실행 중 한 순간 (서버가 20 Hz로 고름)

| 열 | 비고 |
|---|---|
| `run_id`, `t_s` | |
| `phase` | `air` / `approach` / `cut` / `abort` (`press` 뺌) |
| `x`, `y`, `z`, `a`, `b`, `c` | |
| `fx`, `fy`, `fz`, `mx`, `my`, `mz` | |
| `event` | `contact`, `cut_end`, 중단 이유 |

고르는 규칙은 그대로다:
1. `event`가 있는 행은 전부 남긴다.
2. `phase`가 바뀐 첫 행을 남긴다.
3. 0.05초 구간마다 힘 크기가 가장 큰 행을 하나 남긴다.

### `transfers` — 흡착판으로 한 번 옮긴 것 (그대로)

| 열 | 비고 |
|---|---|
| `transfer_id`, `line_id` | |
| `pick_pose`, `place_pose` | JSON `[x, y, z, a, b, c]` |
| `contact_force_n` | |
| `pick_contact_z_mm`, `pick_descent_mm`, `pick_fx`, `pick_fy`, `pick_fz` | |
| `place_contact_z_mm`, `place_descent_mm`, `place_fx`, `place_fy`, `place_fz` | |
| `wait_s` | |
| `result`, `message` | |
| `started_at`, `ended_at`, `received_at` | |

### `calibrations` — 보정값 한 벌 (그대로)

| 열 | 비고 |
|---|---|
| `calibration_id` | |
| `created_at` | |
| `values_json` | 받은 그대로 |
| `memo` | |

직전 행과 내용이 같으면 새로 넣지 않고 그 행 번호를 다시 쓴다.

### `events` — 일어난 일 하나

| 열 | 비고 |
|---|---|
| `event_id` | |
| `occurred_at` | |
| `source` | `web` / `robot_script` / `ros` |
| `kind` | `stop_command`, `script_abort` (로봇 스크립트) · `robot_alarm`, `robot_disconnected`, `signal_lost`, `signal_back` (ROS) · `estop_pressed`, `operator_abort` (웹) |
| `reason` | `contact`(정상 절차), `side_force_limit`, `z_force_limit`, `operator` 등 |
| `success` | 1 / 0 |
| `batch_id`, `line_id`, `run_id`, `transfer_id` | |
| `detail` | JSON |

지금 실제로 남는 것은 웹의 `estop_pressed`뿐이다. 진행 중이던 묶음·선 번호와 정지 신호 성공 여부가 같이 남는다.

## 3. 같이 정할 것

1. **결과 넘기는 방식:** (가) 스크립트가 HTTP로 보낸다 / (나) 스크립트는 파일만 남기고 웹 서버가 읽는다.
   - 웹 서버는 이 노트북(172.24.1.190)에서 돈다.
   - HMI "작업 시작"일 때는 safe_arm 스크립트도 이 노트북에서 웹 서버가 직접 돌린다. 그래서 그 경우 스크립트가 남기는 파일도 이 노트북에 생긴다.
   - 로봇팔 노트북에서 따로 돌리는 실행까지 받으려면 파일 공유 방법이 필요하다.
2. 5절(제어기 안 정지, 드라이버 토픽 샘플) 시험 결과가 나오면 알려 달라. `cut_runs`에 "누가 멈췄나" 열을 넣을지 그때 정한다.
