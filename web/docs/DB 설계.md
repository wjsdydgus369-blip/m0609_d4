# DB 설계 초안 — 두 점 선 · 대기열 · 로봇 실행 기록

2026-12-14 · 웹·DB 담당 → 로봇팔 담당. **초안이고 실제 DB에는 아직 적용하지 않았다.** 확인을 받은 뒤 적용한다.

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
| HMI "작업 시작" | 묶음 1줄(타일 크기, 시각) + 선마다 화면 좌표·지그 좌표·순서 | `cut_batches`, `cut_lines` |
| 측정 입력 저장 | 잘린 정도, 깊이, 메모 | `cut_measurements` |
| 비상정지·중단 누름 | 누른 시각, 그때 진행 중이던 묶음·선 | `events` |

### ② 실행 하나가 끝날 때 한꺼번에 (로봇 스크립트가 보낸다)

| 시점 | 저장하는 값 | 테이블 |
|---|---|---|
| 선 하나 실행 끝 (성공·중단 모두) | 조건, 칼날 회전 값, 결과, 접촉 높이·힘, 시각 | `cut_runs` |
| 같은 요청 안에 | 그 실행 동안의 샘플 전부 → 서버가 20 Hz로 골라서 저장 (3-4) | `run_samples` |
| 같은 요청 안에 | 그 실행에서 생긴 정지·중단·좌표계 등록·칼 집기 | `events` |
| 같은 요청 안에 | 그 실행이 쓴 보정값 한 벌 → 직전과 같으면 그 줄을 다시 씀 | `calibrations` |
| 옮기기 한 번 끝 | 집기·놓기 위치, 접촉 높이·거리·힘, 기다린 시간, 결과 | `transfers` |

로봇팔 문서 6-1대로 **"실행이 끝난 뒤 한꺼번에"**를 기본으로 한다.

### ③ 생길 때 바로 (웹이 ROS에서 직접 받는다)

| 시점 | 저장하는 값 | 받는 곳 |
|---|---|---|
| 로봇 알람 | 등급, 그룹, 코드, 메시지 1~3 | `/dsr01/error` 토픽 |
| 로봇 연결 끊김 | 시각 | `/dsr01/robot_disconnection` 토픽 |
| 로봇 신호 끊김 / 다시 들어옴 | 시각 (관절 값이 1초 넘게 안 오면 끊김) | `/dsr01/joint_states` 수신 상태 |

### ④ 정해진 간격으로 따로 기록 — 하지 않는다

웹이 ROS로 읽는 위치·힘은 초당 5번이라 ②의 샘플(초당 약 100번)보다 거칠다. ②가 들어오면 필요 없어서 넣지 않는다(사용자 결정).

## 3. 테이블

"상태" 칸은 로봇팔 문서 기준: **있음** = 지금 실제로 나오는 값, **자리만** = 아직 안 나옴(열만 두고 NULL), **웹** = 웹이 만드는 값. "비움"이 **가능**이면 NULL을 허용한다.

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
| `message` | TEXT | 가능 | | 웹 |
| `created_at` | TEXT | 불가 | | 웹 |

### 3-3. `cut_runs` — 선 하나를 로봇이 한 번 실행한 것

| 열 | 타입 | 비움 | 뜻 | 상태 |
|---|---|---|---|---|
| `run_id` | INTEGER PK | 불가 | | 웹 |
| `line_id` | INTEGER → `cut_lines` | 불가 | 어느 선 | 있음 |
| `pass_no` | INTEGER | 불가 | 몇 번째 패스, 1부터 | 있음 |
| `mode` | TEXT | 불가 | `air_follow`, `cut_height`, `cut_force` | 있음 |
| `follow_height_mm` | REAL | 가능 | `air_follow`일 때 지그 윗면 위 높이 | 있음 |
| `target_force_n` | REAL | 가능 | `cut_force`일 때만 | 있음 |
| `speed_mm_s` | REAL | 가능 | 선을 따라가는 명령 속도 | 있음 |
| `op_speed_pct`, `move_speed_pct` | REAL | 가능 | 로봇 속도 비율 (작업 구간, 일반 이동) | 있음 |
| `contact_force_n` | REAL | 가능 | 하강 중 접촉으로 보는 힘 | 있음 |
| `side_limit_n`, `z_limit_n` | REAL | 가능 | 끄는 중 중단 한계 | 있음 |
| `max_descent_mm` | REAL | 가능 | 접촉을 찾는 최대 하강 거리 | 있음 |
| `tool_name`, `tcp_name` | TEXT | 가능 | 로봇에 선택된 공구·TCP | 있음 |
| `calibration_id` | INTEGER → `calibrations` | 가능 | 이 실행이 쓴 보정값 | 있음 |
| `blade_target_deg`, `blade_before_deg`, `blade_after_deg`, `blade_rot_deg`, `blade_err_deg` | REAL | 가능 | 칼날 회전 (화면 ↓ = 0°, 시계 +, `blade_direction.py` 약속) | 있음* |
| `c_before`, `c_after`, `j6_before`, `j6_after` | REAL | 가능 | 회전 전·후 자세 c, 6축 각도 | 있음* |
| `result` | TEXT | 가능 | 스크립트 문자열 그대로 (`ok`, `no_contact`, `side_force_limit`, …) | 있음 |
| `status` | TEXT | 불가 | `ok` → `completed`, 중단 이유 → `failed`, 사람·비상정지 → `aborted` | 웹 |
| `message` | TEXT | 가능 | 사람이 읽는 문장 (`air_follow` 중단 이유는 지금 여기에 한글 문장 그대로) | 있음 |
| `contact_z_mm` | REAL | 가능 | 접촉 순간 베이스 높이 | 있음 |
| `contact_fx` … `contact_mz` | REAL × 6 | 가능 | 접촉 순간 힘 6개 | 있음 |
| `started_at`, `ended_at` | TEXT | 가능 | 실행 시작·끝 (UTC). `run_samples.t_s` 0 = `started_at` | 자리만 |
| `received_at` | TEXT | 불가 | 서버가 이 기록을 받은 시각 | 웹 |

\* `air_follow` 스크립트 값, 로봇에서 아직 실행 전.

### 3-4. `run_samples` — 실행 중 한 순간의 위치와 힘

| 열 | 타입 | 비움 | 뜻 | 상태 |
|---|---|---|---|---|
| `run_id` | INTEGER → `cut_runs` | 불가 | 어느 실행 | 있음 |
| `t_s` | REAL | 불가 | 실행 시작부터 흐른 초 | 있음 |
| `phase` | TEXT | 불가 | `air`, `approach`, `press`, `cut`, `abort` | 있음 |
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
| `success` | INTEGER | 가능 | 서비스 응답 성공 1 / 실패 0 (정지 명령, 좌표계 등록, 칼 집기) | 있음 |
| `batch_id`, `line_id`, `run_id`, `transfer_id` | INTEGER | 가능 | 어느 작업 중이었는지 | 있음/웹 |
| `detail` | TEXT (JSON) | 가능 | 종류별 추가 값 (알람 등급·코드·메시지, 중단 순간 위치·힘, 좌표계 등록 검사 결과, 사용자 좌표계 번호) | 있음 |

`kind`: `stop_command`, `script_abort`, `coord_register`, `knife_grip` (로봇 스크립트) · `robot_alarm`, `robot_disconnected`, `signal_lost`, `signal_back` (ROS) · `estop_pressed`, `operator_abort` (웹).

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

- 측정 대상 = 실행 중 **`mode`가 `air_follow`가 아닌 실행이 하나라도 끝난 선**. 공중 따라가기만 한 선은 자르지 않았으므로 빠진다.
- 분석할 때는 그 선의 **마지막 절단 실행**(`air_follow` 아닌 것 중 `pass_no`가 가장 큰 것)과 나란히 본다.

## 4. 받는 주소 (로봇 스크립트 → 웹 서버, HTTP)

서버: `http://172.24.1.190:5000` (이 노트북의 Flask). 모두 JSON. 성공하면 `201`과 새 번호를 돌려준다.

### `POST /api/robot/runs` — 선 실행 하나가 끝났을 때

```json
{
  "line_id": "<cut_lines.line_id>",
  "pass_no": 1,
  "mode": "cut_height",
  "conditions": {
    "follow_height_mm": null, "target_force_n": null, "speed_mm_s": 5,
    "op_speed_pct": 35, "move_speed_pct": 50, "contact_force_n": 8,
    "side_limit_n": 40, "z_limit_n": 40, "max_descent_mm": 45,
    "tool_name": "Tool Weight", "tcp_name": "knife_tmp"
  },
  "blade": {
    "target_deg": null, "before_deg": null, "after_deg": null, "rot_deg": null, "err_deg": null,
    "c_before": null, "c_after": null, "j6_before": null, "j6_after": null
  },
  "result": "ok",
  "message": null,
  "contact": { "z_mm": null, "force": null },
  "started_at": null,
  "ended_at": null,
  "calibration": { "...": "4-6 값 한 벌" },
  "samples": {
    "columns": ["t_s", "phase", "x", "y", "z", "a", "b", "c", "fx", "fy", "fz", "mx", "my", "mz", "event"],
    "rows": ["<CSV 한 줄씩, columns 순서대로>"]
  },
  "events": [
    { "occurred_at": null, "kind": "stop_command", "reason": "contact", "success": true, "detail": {} }
  ]
}
```

`conditions`의 숫자는 로봇팔 문서 4-2의 "지금 쓰는 값"을 옮긴 것이고, `<…>`는 실제 값이 들어갈 자리다. 모르는 값은 `null`로 보낸다. 샘플은 CSV 내용을 줄 그대로 보내면 서버가 3-4 규칙으로 고른다(한 번에 약 8천 줄 ≈ 1 MB).

### `POST /api/robot/transfers` — 옮기기 한 번이 끝났을 때

3-5의 값을 같은 방식으로 보낸다 (`pick` / `place` 묶음 + `result` + `events`).

### 웹이 만드는 쪽 (참고)

- `POST /api/batches` — HMI "작업 시작". 대기열을 묶음 1개 + 선 N개로 저장하고 `line_id` 목록을 돌려준다.
- **선 넘기기는 웹 쪽에서 만든다**: 서버가 자를 선 목록(`line_id`, 순서, 지그 좌표)을 HTTP로 내주는 주소를 만들고, 로봇 스크립트는 그걸 가져가서 결과를 보낼 때 `line_id`를 같이 보낸다(로봇 스크립트 수정 필요). 주소 형식은 만들 때 이 문서에 추가한다.
- 로봇 스크립트(ms-08)에서 이 서버로 HTTP를 보낼 수 있다고 **가정**한다(아직 확인 안 함).

## 5. 로봇팔 문서와 다르게 한 부분

| 무엇 | 로봇팔 문서 | 이 초안 | 이유 |
|---|---|---|---|
| 묶음 | 선 작업 안의 "묶음" 값 | `cut_batches` 테이블을 따로 둠 | 타일 크기·시작 시각·묶음 전체 상태를 한 번만 저장하고, HMI 진행 단계(준비 → 재단 → 옮기기 → 완료)를 묶음 단위로 보여 주려고 |
| 타일 크기 | 선 작업에 | 묶음에 | 같은 묶음의 선은 같은 타일 |
| 샘플 줄이기 | "20 Hz로 맞춰도 됨, 평균 말고 골라서, event 행 필수" | 서버가 0.05초 구간마다 **힘이 가장 큰 줄** + event 행 + 단계 바뀐 첫 줄 | 구간 첫 줄만 고르면 짧은 힘 봉우리를 놓칠 수 있어서. 스크립트는 줄이지 않고 다 보내면 됨 |
| 보정값 번호 | 실행이 보정값 줄을 가리킴 | 같음. 단, 스크립트는 값만 보내고 서버가 같은 값이면 기존 줄을 씀 | 스크립트가 번호를 관리하지 않아도 되게 |
| 옮기기의 6개 위치 | 값 6개 | JSON 한 칸 (`pick_pose`, `place_pose`) | 분석에서 위치 하나하나로 거르지 않아서. 접촉 높이·힘은 따로 열로 둠 |
| `received_at` | 없음 | 실행·옮기기에 추가 | `started_at`이 아직 "자리만"이라, 그동안 대략의 시각을 알려고 |
| 실행 중 요약값(힘 최대·평균) | 그쪽 판단 | 저장하지 않음 | 샘플에서 `phase = 'cut'` 줄로 언제든 계산 가능 |

## 6. 로봇 쪽에 물어볼 것

1. **`started_at`, `ended_at`(UTC)을 먼저 내 줄 수 있는지.** "자리만" 값 중 가장 먼저 필요하다. 로봇 알람은 벽시계 시각으로 기록되는데, 실행 기록에 시각이 없으면 알람이 어느 선을 자르던 중에 났는지 맞출 수 없다.
2. **`air_follow` 중단 이유를 코드 값으로 바꾸는 시점.** 그 전까지는 `message`에 한글 문장 그대로 넣는다.

웹 쪽에서 정한 것 (로봇팔 문서 6절 항목):

- 값을 넘기는 방법: 실행이 끝나면 스크립트가 HTTP로 한 번에 보낸다(4절). 선 목록은 웹이 내주고 스크립트가 가져간다(4절).
- 옮기기: 선 하나마다 한 번(3-5).
- 옛 CSV 14개(12-11~13): **넣지 않는다**(사용자 결정). 옛 배치·옛 좌표라 지금 기록과 섞이면 비교가 틀어진다.

## 7. 적용 순서 (확인을 받은 뒤)

1. 지금 DB 백업 (`instance/backups/`). 지금 `cut_jobs`, `cut_measurements`는 0건.
2. `schema.sql`을 이 구조로 바꾸고 새 DB 생성.
3. HMI "작업 시작" → `POST /api/batches`, 사용 이력 페이지를 묶음·선 기준으로.
4. 선 목록을 내주는 주소, `POST /api/robot/runs`, `/api/robot/transfers` 받는 주소 + 샘플 고르기. 그 전에 ms-08에서 `curl -s http://172.24.1.190:5000/health`로 연결 확인.
5. ROS 이벤트(알람·연결 끊김·신호 끊김) 기록.
