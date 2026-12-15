# DB 설계 — 두 점 선 · 대기열 · 주문서 · 로봇 실행 기록

2026-12-14 초안 · **2026-12-15 실제 DB에 적용** (`web/schema.sql`). 웹·DB 담당 ↔ 로봇팔 담당.

12-15 바뀐 점 (로봇팔 검토 「DB 설계 초안 검토: 빼거나 줄일 것」 1~2절 + 사용자 결정):

- 뺌: `cut_runs.mode`의 `air_follow`·`cut_force`, `follow_height_mm`, `target_force_n`, 칼날 회전 9개 열, `contact_fx`~`contact_mz`, `run_samples.phase`의 `press`, `events.kind`의 `coord_register`·`knife_grip`.
- **공중 따라가기(HMI "작업 시작"이 지금 하는 일)는 `cut_runs`에 넣지 않는다.** 선의 결과(완료·실패·중단)와 시각은 `cut_lines`에 남는다(사용자 결정).
- 추가: 주문서 `orders`, `order_items` (사용자 결정). `cut_lines`에 `started_at`, `ended_at`.
- 옛 표 `cut_jobs`와 옛 `cut_measurements`(작업 기준)는 백업 뒤 없앴다(사용자 결정, 둘 다 0건이었음).
- 로봇 → 서버로 결과를 받는 주소(`POST /api/robot/runs` 등)는 **아직 만들지 않았다.** 넘기는 방식 (가) HTTP / (나) 파일 읽기를 로봇팔 쪽과 정한 뒤 만든다(4절).

근거: 로봇팔 담당 문서 「로봇팔 쪽에서 DB에 남기려는 값」(2026-12-14, `dev/web` 8bf8989 기준)과 지금 `web/schema.sql`, `web/README.md`, `web/docs/통신 명세서.html`.

## 1. 목적과 원칙

DB는 아래 세 질문에 답할 수 있어야 한다 (로봇팔 문서 1절).

1. **왜 멈췄나** — 정상 절차(접촉을 찾아 멈춤)인지, 한계 초과(칼 걸림·판에 박힘)인지, 사람이 멈췄는지.
2. **같은 조건이면 같은 결과가 나오나** — 선마다 조건, 로봇이 실제로 겪은 것, 사람이 잰 결과를 나란히.
3. **그때 로봇은 무엇을 기준으로 움직였나** — 그 당시 보정값.

지키는 것 (로봇팔 문서 2절 그대로):

- **있는 값만 넣는다.** 아직 안 나오는 값은 NULL. 예시·시험용 가짜 행은 실제 DB에 넣지 않는다(시험은 임시 DB).
- **받은 값을 바꾸지 않는다.** 부호, 절댓값, 좌표계를 바꿔 저장하지 않는다. 받은 숫자 그대로 넣는다.
- **로봇 `ok`(끝까지 동작함) ≠ 잘렸다.** 잘렸는지는 사람이 잰 결과(`cut_measurements`)만 안다.
- **여기 없는 값은 만들지 않고 묻는다.**

공통 약속: 길이 mm, 각도 도, 힘 N, 모멘트 N·m, 속도 mm/s, 상대 시간 초. 벽시계 시각은 UTC 문자열 `2026-12-14T09:17:05.123Z`(기존 `created_at`과 같음). 좌표는 열 이름으로 구분한다: 화면 좌표 `x1_mm`…, 지그 좌표 `jig_x1_mm`…, 베이스 좌표는 위치·힘 열 전부.

## 2. 언제 받나

### ① 사람이 누를 때 (웹이 만든다)

| 시점 | 저장하는 값 | 테이블 |
|---|---|---|
| 주문서 "확인" | 주문 1줄(주문번호, 시각, 전체 장수) + 모양마다 개수·그때 tile.json의 선 | `orders`, `order_items` |
| HMI "작업 시작" | 묶음 1줄(타일 크기, 시각) + 선마다 화면 좌표·지그 좌표·순서 | `cut_batches`, `cut_lines` |
| 선 하나 시작·끝 (웹이 로봇 스크립트를 돌릴 때) | 선 상태 running → completed / failed / aborted, 시작·끝 시각, 실패면 로그 마지막 줄 | `cut_lines`, `cut_batches` |
| 측정 입력 저장 | 잘린 정도, 깊이, 메모 | `cut_measurements` |
| 화면 비상정지 누름 | 누른 시각, 그때 진행 중이던 묶음·선, 정지 신호 성공 여부 | `events` (`estop_pressed`) |

### ② 실행 하나가 끝날 때 한꺼번에 (로봇 쪽이 넘긴다 — 방식 미정, 아직 안 만듦)

| 시점 | 저장하는 값 | 테이블 |
|---|---|---|
| 선 하나 **재단** 실행 끝 (성공·중단 모두) | 조건, 결과, 접촉 높이, 시각 | `cut_runs` |
| 같은 요청 안에 | 그 실행 동안의 샘플 전부 → 서버가 20 Hz로 골라서 저장 (3-4) | `run_samples` |
| 같은 요청 안에 | 그 실행에서 생긴 정지 명령·스크립트 중단 | `events` |
| 같은 요청 안에 | 그 실행이 쓴 보정값 한 벌 → 직전과 같으면 그 줄을 다시 씀 | `calibrations` |
| 옮기기 한 번 끝 | 집기·놓기 위치, 접촉 높이·거리·힘, 기다린 시간, 결과 | `transfers` |

로봇팔 문서 6-1대로 **"실행이 끝난 뒤 한꺼번에"**를 기본으로 한다.

### ③ 생길 때 바로 (웹이 ROS에서 직접 받는다 — 아직 안 만듦)

| 시점 | 저장하는 값 | 받는 곳 |
|---|---|---|
| 로봇 알람 | 등급, 그룹, 코드, 메시지 1~3 | `/dsr01/error` 토픽 |
| 로봇 연결 끊김 | 시각 | `/dsr01/robot_disconnection` 토픽 |
| 로봇 신호 끊김 / 다시 들어옴 | 시각 (관절 값이 1초 넘게 안 오면 끊김) | `/dsr01/joint_states` 수신 상태 |

### ④ 정해진 간격으로 따로 기록 — 하지 않는다

웹이 ROS로 읽는 위치·힘은 초당 5번이라 ②의 샘플(초당 약 100번)보다 거칠다. ②가 들어오면 필요 없어서 넣지 않는다(사용자 결정).

## 3. 테이블

"상태" 칸은 로봇팔 문서 기준: **있음** = 지금 실제로 나오는 값, **자리만** = 아직 안 나옴(열만 두고 NULL), **웹** = 웹이 만드는 값. "비움"이 **가능**이면 NULL을 허용한다.

### 3-0. `orders`, `order_items` — 주문서 (12-15 추가)

`orders`: 주문서 "확인" 한 번.

| 열 | 타입 | 비움 | 뜻 |
|---|---|---|---|
| `order_id` | INTEGER PK | 불가 | 주문번호 (화면의 #번호) |
| `created_at` | TEXT | 불가 | "확인"을 누른 시각 (UTC) |
| `total_tiles` | INTEGER | 불가 | 전체 장수 2~8 |
| `status` | TEXT | 불가 | `received` 접수 / `running` / `completed` (기계 작업 연결 전이라 지금은 `received`만) |
| `message` | TEXT | 가능 | |

`order_items`: 주문의 모양 한 줄 (개수 0인 모양은 넣지 않음). 키 = (`order_id`, `tile_type`).

| 열 | 타입 | 비움 | 뜻 |
|---|---|---|---|
| `order_id` | INTEGER → `orders` | 불가 | |
| `tile_type` | TEXT | 불가 | `A`~`G` |
| `count` | INTEGER | 불가 | 1~5 |
| `cuts_json` | TEXT (JSON) | 불가 | 그때 `tile.json`의 자를 선 그대로 (나중에 tile.json이 바뀌어도 주문 당시 모양을 알 수 있게) |

주문과 실제 재단(`cut_batches`)은 아직 잇지 않았다. 주문서 ③ 기계 작업을 실제 실행과 연결할 때 정한다.

### 3-1. `cut_batches` — "작업 시작" 한 번 (새로 추가)

| 열 | 타입 | 비움 | 뜻 | 상태 |
|---|---|---|---|---|
| `batch_id` | INTEGER PK | 불가 | 묶음 번호 | 웹 |
| `created_at` | TEXT | 불가 | "작업 시작"을 누른 시각 (UTC) | 웹 |
| `board_width_mm`, `board_height_mm` | REAL | 불가 | 지시 당시 타일 크기 (지금 150 × 150) | 웹 |
| `status` | TEXT | 불가 | `queued`, `running`, `completed`, `failed`, `aborted` | 웹 |
| `message` | TEXT | 가능 | 사람이 읽는 설명 | 웹 |

### 3-2. `cut_lines` — 대기열의 선 하나 (지금 `cut_jobs`를 대신함)

| 열 | 타입 | 비움 | 뜻 | 상태 |
|---|---|---|---|---|
| `line_id` | INTEGER PK | 불가 | 선 번호. 로봇 스크립트가 결과를 보낼 때 이 번호를 같이 보낸다 | 웹 |
| `batch_id` | INTEGER → `cut_batches` | 불가 | 어느 묶음 | 웹 |
| `seq` | INTEGER | 불가 | 묶음 안 순서, 1부터. (`batch_id`, `seq`) 중복 불가 | 웹 |
| `x1_mm`, `y1_mm`, `x2_mm`, `y2_mm` | REAL | 불가 | 화면 좌표 점 1 → 점 2 (긋는 방향), 0~150 | 웹 |
| `jig_x1_mm`, `jig_y1_mm`, `jig_x2_mm`, `jig_y2_mm` | REAL | 불가 | 로봇 스크립트에 넘긴 지그 좌표 그대로. 지금 규칙 (x, −y) | 웹 |
| `status` | TEXT | 불가 | `waiting`, `running`, `completed`, `failed`, `aborted` (HMI 대기열 상태 칸과 같은 뜻) | 웹 |
| `message` | TEXT | 가능 | 실패면 "종료 코드 N: 로그 마지막 줄", 비상정지면 "화면 비상정지로 멈춤" | 웹 |
| `created_at` | TEXT | 불가 | | 웹 |
| `started_at`, `ended_at` | TEXT | 가능 | 웹이 로봇 스크립트를 시작한 시각, 스크립트가 끝난 시각 (12-15 추가) | 웹 |

묶음 상태: 첫 선이 시작되면 `running`, 선 하나라도 실패·중단이면 묶음도 같은 상태, 모든 선이 완료면 `completed`. 서버가 켜질 때 `running`으로 남아 있던 선·묶음은 결과를 알 수 없어서 `failed`("서버 재시작으로 결과 모름")로 바꾼다(사용자 결정).

### 3-3. `cut_runs` — 선 하나를 로봇이 한 번 **재단**한 것

공중 따라가기는 넣지 않는다(시험 동작, 로봇팔 검토 1절 + 사용자 결정).

| 열 | 타입 | 비움 | 뜻 | 상태 |
|---|---|---|---|---|
| `run_id` | INTEGER PK | 불가 | | 웹 |
| `line_id` | INTEGER → `cut_lines` | 불가 | 어느 선 | 있음 |
| `pass_no` | INTEGER | 불가 | 몇 번째 패스, 1부터 | 있음 |
| `mode` | TEXT | 불가 | 지금은 `cut_height`만. 나중에 방식이 늘어날 자리 | 있음 |
| `speed_mm_s` | REAL | 가능 | 선을 따라가는 명령 속도 | 있음 |
| `op_speed_pct`, `move_speed_pct` | REAL | 가능 | 로봇 속도 비율 (작업 구간, 일반 이동) | 있음 |
| `contact_force_n` | REAL | 가능 | 하강 중 접촉으로 보는 힘 | 있음 |
| `side_limit_n`, `z_limit_n` | REAL | 가능 | 끄는 중 중단 한계 | 있음 |
| `max_descent_mm` | REAL | 가능 | 접촉을 찾는 최대 하강 거리 | 있음 |
| `tool_name`, `tcp_name` | TEXT | 가능 | 로봇에 선택된 공구·TCP | 있음 |
| `calibration_id` | INTEGER → `calibrations` | 가능 | 이 실행이 쓴 보정값 | 있음 |
| `result` | TEXT | 가능 | 스크립트 문자열 그대로 (`ok`, `no_contact`, `side_force_limit`, …) | 있음 |
| `status` | TEXT | 불가 | `ok` → `completed`, 중단 이유 → `failed`, 사람·비상정지 → `aborted` | 웹 |
| `message` | TEXT | 가능 | 사람이 읽는 문장 | 있음 |
| `contact_z_mm` | REAL | 가능 | 접촉 순간 베이스 높이 (접촉 순간 힘은 `run_samples`의 `event = 'contact'` 줄) | 있음 |
| `started_at`, `ended_at` | TEXT | 가능 | 실행 시작·끝 (UTC). 로봇 쪽이 먼저 내 주기로 함. `run_samples.t_s` 0 = `started_at` | 로봇 쪽 예정 |
| `received_at` | TEXT | 불가 | 서버가 이 기록을 받은 시각 | 웹 |

### 3-4. `run_samples` — 실행 중 한 순간의 위치와 힘

| 열 | 타입 | 비움 | 뜻 | 상태 |
|---|---|---|---|---|
| `run_id` | INTEGER → `cut_runs` | 불가 | 어느 실행 | 있음 |
| `t_s` | REAL | 불가 | 실행 시작부터 흐른 초 | 있음 |
| `phase` | TEXT | 불가 | `air`, `approach`, `cut`, `abort` | 있음 |
| `x`, `y`, `z`, `a`, `b`, `c` | REAL | 불가 | 칼끝 위치·자세 (베이스, a·b·c는 ZYZ 오일러각) | 있음 |
| `fx`, `fy`, `fz`, `mx`, `my`, `mz` | REAL | 불가 | 외력 (베이스, 받은 부호 그대로) | 있음 |
| `event` | TEXT | 가능 | `contact`, `cut_end`, 중단 이유 등 | 있음 |

**서버가 고르는 규칙 (사용자 결정: 20 Hz)** — 스크립트는 CSV 내용을 그대로 보내고, 서버가 아래 줄만 남긴다. 평균은 내지 않는다(실제 줄을 고른다).

1. `event`가 있는 줄은 전부.
2. `phase`가 바뀐 첫 줄 (`air`, `abort`처럼 1줄짜리 단계 포함).
3. `t_s`를 0.05초 구간으로 나눠, 구간마다 힘 크기 √(fx² + fy² + fz²)가 가장 큰 줄 하나 → 칼이 걸린 순간의 힘 봉우리가 사라지지 않는다.

용량: 선 하나 약 60초 기준 1,200줄 ≈ 0.18 MB, 선 1,000개 ≈ 180 MB (받은 그대로 100 Hz면 약 900 MB).

### 3-5. `transfers` — 흡착판으로 자재를 한 번 옮긴 것

| 열 | 타입 | 비움 | 뜻 | 상태 |
|---|---|---|---|---|
| `transfer_id` | INTEGER PK | 불가 | | 웹 |
| `line_id` | INTEGER → `cut_lines` | 가능 | 어느 선을 자른 뒤 옮겼는지. 옮기기는 **선 하나마다** 한 번 (HMI 흐름: 대기열만큼 재단 → 옮기기 반복) | 자리만 |
| `pick_pose` | TEXT (JSON 6개) | 가능 | 집는 위치 `[x, y, z, a, b, c]` 베이스 | 자리만 |
| `place_pose` | TEXT (JSON 6개) | 가능 | 놓는 위치 | 있음 |
| `contact_force_n` | REAL | 가능 | 접촉으로 보는 힘 | 있음 |
| `pick_contact_z_mm`, `pick_descent_mm`, `pick_fx`, `pick_fy`, `pick_fz` | REAL | 가능 | 집기: 접촉 높이, 내려간 거리, 접촉 순간 힘 | 있음 |
| `place_contact_z_mm`, `place_descent_mm`, `place_fx`, `place_fy`, `place_fz` | REAL | 가능 | 놓기: 같은 값 | 있음 |
| `wait_s` | REAL | 가능 | 놓는 자리에서 기다린 시간 | 있음 |
| `result` | TEXT | 가능 | `ok` 또는 중단 이유 그대로 | 있음 |
| `message` | TEXT | 가능 | | 있음 |
| `started_at`, `ended_at` | TEXT | 가능 | | 자리만 |
| `received_at` | TEXT | 불가 | | 웹 |

### 3-6. `events` — 일어난 일 하나

| 열 | 타입 | 비움 | 뜻 | 상태 |
|---|---|---|---|---|
| `event_id` | INTEGER PK | 불가 | | 웹 |
| `occurred_at` | TEXT | 불가 | 일어난 시각 (UTC). 스크립트가 시각을 안 주면 서버가 받은 시각 | 있음/웹 |
| `source` | TEXT | 불가 | `web`, `robot_script`, `ros` | 웹 |
| `kind` | TEXT | 불가 | 아래 목록 | 있음/웹 |
| `reason` | TEXT | 가능 | 정지 이유: `contact`(정상 절차), `side_force_limit`, `z_force_limit`, `operator` 등 | 있음 |
| `success` | INTEGER | 가능 | 성공 1 / 실패 0 (정지 명령의 서비스 응답, 화면 비상정지의 정지 신호) | 있음 |
| `batch_id`, `line_id`, `run_id`, `transfer_id` | INTEGER | 가능 | 어느 작업 중이었는지 | 있음/웹 |
| `detail` | TEXT (JSON) | 가능 | 종류별 추가 값 (알람 등급·코드·메시지, 중단 순간 위치·힘, 사용자 좌표계 번호, 화면 비상정지면 `script_stopped`·`error`) | 있음 |

`kind`: `stop_command`, `script_abort` (로봇 스크립트) · `robot_alarm`, `robot_disconnected`, `signal_lost`, `signal_back` (ROS) · `estop_pressed`, `operator_abort` (웹). 지금 실제로 남는 것은 `estop_pressed`뿐이다(12-15).

- **접촉에 의한 정지(`reason = contact`)는 오류가 아니다.** 분석 화면은 `reason`으로 정상 절차와 이상 정지를 나눠 센다.
- 사용자 좌표계 번호(101, 102, …)는 `detail`에만 남기고 식별자로 쓰지 않는다.

### 3-7. `calibrations` — 어느 시점의 보정값 한 벌

| 열 | 타입 | 비움 | 뜻 |
|---|---|---|---|
| `calibration_id` | INTEGER PK | 불가 | |
| `created_at` | TEXT | 불가 | 이 값이 처음 들어온 시각 |
| `values_json` | TEXT (JSON) | 불가 | 아래 값 한 벌 통째로, 받은 그대로 |
| `memo` | TEXT | 가능 | 무엇을 왜 다시 쟀는지 |

`values_json`에 들어갈 값 (로봇팔 문서 4-6): 매트 윗면 높이, 지그 윗면 높이, 좌표축 세 점, 지그1 원점, 지그2 원점, 자재 한 변, 놓는 위치, 칼 집는 자세(관절 6개), TCP 이름.

스크립트는 실행 결과를 보낼 때마다 그때 쓴 보정값을 같이 보낸다. 서버는 **직전 줄과 내용이 같으면 그 줄 번호를 쓰고, 다르면 새 줄을 추가**한다. 스크립트가 번호를 관리할 필요가 없다.

### 3-8. `cut_measurements` — 사람이 잰 결과 (선 하나에 붙임)

| 열 | 타입 | 비움 | 뜻 |
|---|---|---|---|
| `line_id` | INTEGER PK → `cut_lines` | 불가 | 어느 선 (사용자 결정: 작업이 아니라 선 하나에) |
| `cut_result` | TEXT | 불가 | `full` 완전 분리 / `partial` 일부 잘림 / `none` 안 잘림 |
| `depth_mm` | REAL | 불가 | 0 이상 |
| `memo` | TEXT | 가능 | 500자 |
| `measured_at`, `updated_at` | TEXT | 불가 | 처음 측정, 마지막 수정 |

- 측정 대상 = **`cut_runs`에 실행이 하나라도 있는 선** (= 실제로 자른 선). 공중 따라가기만 한 선은 빠진다. 지금은 재단 결과를 받는 주소가 없어서 측정할 수 있는 선이 없다.
- 분석할 때는 그 선의 **마지막 실행**(`pass_no`가 가장 큰 것)과 나란히 본다.

## 4. 주소

### 만든 것 (웹, 12-15)

| 주소 | 하는 일 |
|---|---|
| `POST /api/orders` | 주문서 "확인". `{counts: {A: 2, G: 1, …}}` (모양마다 0~5, 전체 2~8) → `orders` 1줄 + `order_items`. 주문번호를 돌려준다 |
| `GET /api/orders/<order_id>` | 주문 한 건과 모양별 개수 |
| `POST /api/batches` | HMI "작업 시작". `{lines: [{x1, y1, x2, y2}, …]}` (화면 좌표 mm, 0~150, 1~100개) → 묶음 1개 + 선 N개. `{batch_id, lines: [{line_id, seq}]}`를 돌려준다. 지그 좌표는 지금 규칙 (x, −y)로 같이 저장 |
| `POST /api/robot/follow-line` | (기존) 선 하나를 로봇 스크립트로 넘김. `line_id`를 같이 보내면 그 선의 상태·시각을 기록한다. 저장된 좌표와 다르거나 이미 실행한 선이면 거절 |
| `GET /api/lines` | 사용 이력 페이지: 선 기록 최신순 (`status`, `line_id`로 거름) |
| `GET /api/lines/<line_id>` | 선 한 개 + 측정값 + 측정 가능 여부 |
| `PUT /api/lines/<line_id>/measurement` | 사람이 잰 결과 저장 (재단한 선만, 아니면 409) |
| `POST /api/logs/reset` | 작업 기록 전체 삭제(백업 먼저). 주문서·보정값은 남김. 로봇이 움직이는 중이면 409 |
| `POST /api/estop` | (기존) 화면 비상정지 + `events`에 `estop_pressed` |

없앤 것: `/api/jobs`, `/api/jobs/<id>`, `/api/jobs/<id>/measurement`, `/api/jobs/reset`, `/api/analysis/jobs` (옛 `cut_jobs` 기준).

### 아직 안 만든 것 — 로봇 → 웹 (재단 결과·샘플·옮기기)

로봇 스크립트는 지금 CSV와 실행 로그(.log)만 남긴다. 넘기는 방식은 로봇팔 쪽과 같이 정한다(로봇팔 검토 4절):

- (가) 스크립트가 HTTP로 직접 보낸다 (초안의 `POST /api/robot/runs`, `/api/robot/transfers`)
- (나) 스크립트는 파일만 남기고, 웹 서버가 그 파일을 읽어 넣는다 — 로봇팔 쪽 선호. 웹 서버와 같은 PC이거나 파일을 공유해야 한다.

정해지기 전에는 받는 주소를 만들지 않는다. 받는 내용은 3-3~3-7 열 그대로다.

사실 확인 (로봇팔 검토 4절): 로봇 스크립트는 ms-08이 아니라 **로봇팔 담당 노트북**에서 Wi-Fi로 드라이버 PC(디스커버리 서버 PC, 로봇과 유선)에 붙어 돈다. (가)로 가면 `/health` 연결 확인은 그 노트북에서 한다. 한편 HMI "작업 시작"은 웹 서버(이 노트북)가 safe_arm 스크립트를 직접 돌린다.

## 5. 로봇팔 문서와 다르게 한 부분

| 무엇 | 로봇팔 문서 | 이 설계 | 이유 |
|---|---|---|---|
| 묶음 | 선 작업 안의 "묶음" 값 | `cut_batches` 테이블을 따로 둠 | 타일 크기·시작 시각·묶음 전체 상태를 한 번만 저장하고, HMI 진행 단계(준비 → 재단 → 옮기기 → 완료)를 묶음 단위로 보여 주려고 |
| 타일 크기 | 선 작업에 | 묶음에 | 같은 묶음의 선은 같은 타일 |
| 샘플 줄이기 | "20 Hz로 맞춰도 됨, 평균 말고 골라서, event 행 필수" | 서버가 0.05초 구간마다 **힘이 가장 큰 줄** + event 행 + 단계 바뀐 첫 줄 | 구간 첫 줄만 고르면 짧은 힘 봉우리를 놓칠 수 있어서. 스크립트는 줄이지 않고 다 보내면 됨 |
| 보정값 번호 | 실행이 보정값 줄을 가리킴 | 같음. 단, 스크립트는 값만 보내고 서버가 같은 값이면 기존 줄을 씀 | 스크립트가 번호를 관리하지 않아도 되게 |
| 옮기기의 6개 위치 | 값 6개 | JSON 한 칸 (`pick_pose`, `place_pose`) | 분석에서 위치 하나하나로 거르지 않아서. 접촉 높이·힘은 따로 열로 둠 |
| `received_at` | 없음 | 실행·옮기기에 추가 | 서버가 받은 시각을 따로 알려고 |
| 실행 중 요약값(힘 최대·평균) | 그쪽 판단 | 저장하지 않음 | 샘플에서 `phase = 'cut'` 줄로 언제든 계산 가능 |

## 6. 정한 것 · 남은 것

정한 것:

- 옮기기: 선 하나마다 한 번(3-5).
- 옛 CSV 14개(12-11~13): **넣지 않는다**(사용자 결정).
- `started_at`, `ended_at`: 로봇 쪽이 먼저 내 주기로 함(로봇팔 검토 2절).
- 공중 따라가기: `cut_runs`에 넣지 않음, 선 상태로만 (12-15 사용자 결정).

남은 것:

1. 로봇 → 웹 넘기는 방식 (가)/(나) — 로봇팔 쪽과 같이 정함.
2. 주문서와 실제 재단(묶음) 잇기 — 주문서 ③ 기계 작업을 실행과 연결할 때.
3. 안전 정지를 제어기 안(`drl_script_run`)으로, 샘플을 드라이버 토픽으로 옮기는 안(로봇팔 검토 5절) — 시험 결과에 따라 `cut_runs`에 "누가 멈췄나" 열이 생길 수 있음.
4. ROS 이벤트(알람·연결 끊김·신호 끊김) 기록 — 아직 안 만듦.

## 7. 나중에 다시 넣을 것 (로봇팔 검토 3절)

| 언제 | 넣을 것 |
|---|---|
| 대각선·임의 방향 재단을 실제 작업에 넣을 때 | `cut_runs`에 `blade_target_deg`, `blade_err_deg` 두 개만 |
| 지그 근처에서 칼을 기울여 들어갈 때 | 기울인 각도 |
| 힘 제어 재단이 성공할 때 | `cut_force` 모드, `target_force_n`, `press` 구간 |
