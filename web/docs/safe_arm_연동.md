# 5000 서버에 로봇 명령 연결하기 (safe_arm 연동)

- 작성: 2026-12-15, 로봇팔(그리퍼) 담당
- 커밋: dev/web 26866e6 (부모 8a1433f) · 로봇 스크립트는 dev/arm 2e8cce1 이후 `safe_arm/`
- 고침: 2026-12-15 웹 담당 — 실제 코드에 맞춰 고치고, 화면 비상정지 추가 내용을 넣음 (아래 "바뀐 점")
- 받는 사람: 웹·HMI 담당

## 한 줄 요약
HMI "작업 시작"을 누르면 대기열의 선을 하나씩 safe_arm 로봇 스크립트로 넘겨 로봇이 따라가게 한다(웹 → 로봇 명령은 이 길 하나, 2026-12-15 사용자 결정). 선마다 결과(완료·실패·비상정지 중단)와 시각을 DB `cut_lines`에 남긴다(12-15 오후 추가).

## 역할 나눔 (2026-12-15 결정)

| 서버 | 위치 | 용도 |
|---|---|---|
| 5000 | 웹 담당 노트북 172.24.1.190 | 통합 검증·시연 |
| 5055 | 로봇팔 담당 PC | 시험용 (코드 고친 뒤 바로 확인) |

- 두 서버는 서로 실행 중인지 모른다. 그래서 **명령은 한 곳에서만 보낸다.** 409 차단은 서버 하나 안에서만 동작한다.
- 어느 쪽을 쓰든 드라이버 PC(디스커버리 서버 172.24.0.149:11811, 두산 드라이버)는 켜져 있어야 한다.

## 보내는 파일과 변경 내용

| 파일 | 변경 | 줄 수 | 성격 |
|---|---|---|---|
| `web/safe_arm_link.py` | 새 파일 | 약 60 | 추가만 |
| `web/app.py` | `create_app()` 안에 2줄 | +2 | 추가만 |
| `web/static/hmi.js` | `startJobs()` 본문 | +29 / −4 | TODO(ROS) 자리 채움 |
| `web/docs/safe_arm_연동.md` | 이 문서 | — | 추가만 |

### 1. `web/safe_arm_link.py` (새 파일)

**무엇을 하나**
- Flask Blueprint 하나에 API 2개가 있다.
  - `POST /api/robot/follow-line`
    - 받는 값: `{x1, y1, x2, y2, line_id}` (HMI 대기열과 같은 형식, mm, 0~150). `line_id`는 HMI가 작업 시작 때 `POST /api/batches`로 받은 선 번호(없어도 동작, 그때는 DB 기록 안 함)
    - 하는 일: safe_arm의 `arm/src/cutter/cutter/logic/line_cut.py`(실제 재단, 12-16부터)를 별도 프로세스로 실행한다: `python3 -u line_cut.py x1 y1 x2 y2 --hmi --batch=<묶음 번호>`. 12-15까지는 `test/line_follow.py`(공중 따라가기)였다.
  - `GET /api/robot/follow-line`
    - 돌려주는 값: `{state: idle|running|done|failed|stopped, line, line_id, lines, stage, exit_code}`. `lines`는 로그 마지막 12줄, `stage`는 마지막 `STAGE` 줄로 본 지금 단계(준비·회전·하강·패스 k/P). `stopped` = 화면 비상정지로 끝냄.
  - `GET /api/robot/last-run` (12-16): 마지막 실행의 로그 200줄 + 뽑은 값(소재 설정, MAT_Z, 패스 줄, CSV 경로, 마지막 결과 줄). 개발자 페이지 "재단".
  - `GET /api/cutting/config` (12-16): `materials.py`·`params.py`·`positions.py`(OVERRUN) 값, 읽기 전용.
- 오류 응답:
  - 400: 숫자가 아님 / 점이 0~150 밖 / 두 점이 같음
  - 409: 이미 실행 중 / 이미 실행한 선
  - 404·400: `line_id`가 DB에 없음 / 좌표가 저장된 값과 다름
  - 503: safe_arm 스크립트가 없음
- 좌표: HMI 화면 좌표를 그대로 넘기고 `--hmi`로 스크립트가 y 부호를 바꾼다(12-16). `--batch`는 그 선의 묶음 번호(같은 묶음이면 스크립트가 앞 선 매트 높이를 다시 씀).
- 종료 코드: 0 → `completed`, 1(움직이기 전 중단)·2(재단 중 중단)·3(밖에서 멈춤)·4(정지 신호 실패) → `failed`, 화면 비상정지로 끝냄 → `aborted`. 이상 감지(anomalies)는 2·4만.
- 팀원 12-16 추가 출력(dev/arm 8fc6e1b, 아직 GitHub에 없음): `DIR_ERR <도>` → `strokes.dir_err_deg`, `THROUGH <0|1> (설명)` → `strokes.through_auto`, 상승만 실패 → 마지막 줄 `중단 (lift_failed, 상승 r)` → result `lift_failed`. 줄이 없으면(옛 스크립트) 빈칸.
- 결과 기록(12-16 재단셀 DB): 스크립트가 끝나면 `cutcell.record_run`이 로그(`소재`·`MAT_Z`·`STAGE 패스`·`기록`·`전체` 줄)와 힘 CSV(`logs/linecut_날짜_pid.csv`, 비상정지로 끝나 `기록` 줄이 없으면 같은 pid 이름)를 읽어 `strokes` 실제 열 · `stroke_passes` · `force_samples` · `anomalies`(종료 코드 2만) · `sheets.actual_total_s`를 채운다. 주문서에서 시작한 선은 `--material=주문 소재`도 넘긴다.
- 화면 비상정지는 스크립트를 끝내므로 상승하지 않는다(칼이 그 자리에 남음).
- 로그: `safe_arm/arm/src/cutter/logs/line_cut_web_<서버PID>_<번호>.log`
- safe_arm 위치: 환경 변수 `SAFE_ARM_DIR`. 없으면 `~/ws_cobot_pjt/safe_arm`을 쓴다.

**왜 이렇게 했나**
- 로봇 동작은 모두 DRL(DSR_ROBOT2) 함수로 해야 한다는 팀 규칙이 있다. 그래서 웹 서버는 ROS를 직접 부르지 않고, 검증된 로봇 스크립트를 실행만 한다.
- 스크립트를 실행 중에 `Ctrl+C` 하거나 서버가 죽어도, 로봇 쪽 안전 검사는 스크립트 안에 그대로 있다.
  - 검사 항목: 범위, TCP 이름, 좌표계 원점, 회전 뒤 방향, J6 한계
- 기존 파일을 고치지 않고 새 파일 하나에 모아서, 빼고 싶으면 이 파일과 `app.py` 2줄만 지우면 된다.

### 2. `web/app.py` (+2줄)
```python
    from safe_arm_link import bp as safe_arm_bp
    app.register_blueprint(safe_arm_bp)
```
**왜:** 위 API를 서버에 등록하는 최소한의 줄이다. 기존 라우트, DB 경로, 설정은 그대로다.

### 3. `web/static/hmi.js`의 `startJobs()`
- **원래:** 주석 `TODO(ROS): 로봇 연동 후 대기열을 서버로 보내고, 서버가 알려 주는 진행에 따라 각 작업 status를 running → done으로 바꾼다.`와 함께 "로봇이 연결되지 않아…" 메시지만 띄웠다.
- **바뀐 뒤:** 그 TODO를 그대로 구현했다.
  1. 대기열의 선을 하나씩 `POST /api/robot/follow-line`으로 보낸다.
  2. 1초마다 `GET`으로 상태를 확인하고, 작업 status를 `running` → `done`으로 바꾼다.
  3. 실패하면 그 작업을 `waiting`으로 되돌리고, 로그 마지막 줄을 메시지로 띄운 뒤 멈춘다.
- **바꾸지 않은 것:** 대기열 형식, 다른 함수, `robotConnected` 표시(관절값 신호로 자동, 연결 버튼과 `/api/robot/connect`는 12-15에 지움)
- 화면 비상정지로 멈추면 `stopped` → "비상정지로 작업을 멈췄어요" 안내 후 그 작업을 `waiting`으로 되돌리고 멈춘다.
- **왜:** 화면 버튼과 대기열 설계는 그대로 두고, 비워 둔 연결 지점만 채우기 위해서다.

## 5000 노트북에 필요한 준비 (코드 밖)
1. safe_arm 받기: m0609_d4의 `dev/arm` 브랜치에서 `safe_arm/` 폴더
2. 두산 드라이버 워크스페이스 `ws_dsr` 빌드 (safe_arm/README.md 2장)
3. `./safe_arm.sh setup`: ROS_SETUP, WS_DSR, ROS_DOMAIN_ID, RMW_IMPLEMENTATION, DISCOVERY_SERVER, ROBOT_IP, WEB_DIR, WEB_PORT를 물어보고 확인한 뒤 config.env에 저장 (dev/arm 2e8cce1)
4. 서버 실행 환경에 두 가지가 있어야 한다.
   - ROS + ws_dsr을 source한 환경
   - `SAFE_ARM_DIR=<safe_arm 경로>`
   - 5000 노트북은 systemd 서비스(`hyopdong-flask`)로 띄우고 이미 ws_dsr을 source한다. `SAFE_ARM_DIR`만 서비스 파일에 더하면 된다(아직 안 함 — safe_arm 폴더가 이 노트북에 없음).
   - `./safe_arm.sh web <웹 폴더> [포트]`도 있다(기본 포트 5055, `0.0.0.0`으로 띄움). 5000 노트북에서는 systemd 서비스와 포트가 겹치지 않게 주의.
5. TP에서 공구와 TCP `knife_tmp` 선택

## 지금 동작 범위와 주의
- **자르지 않는다.** 지그 윗면 위 5mm 공중에서 칼날을 선 방향으로 돌리고, 선을 따라간다.
  - 시작점 10mm 앞에서 내려가고(LEAD_IN), 끝점보다 10mm 더 간다(OVERRUN).
- **정지**: 물리 비상정지 버튼이 기본이다. 화면 비상정지(`POST /api/estop`, 웹 담당 12-15 추가)도 동작한다:
  1. 로봇에 `motion/move_stop` (stop_mode 1 = Quick stop, `safe_arm.sh stop`과 같은 값)
  2. 실행 중인 로봇 스크립트를 끝냄(terminate, 2초 안에 안 끝나면 kill) — 다음 동작 명령을 못 보내게
  3. 스크립트를 끝냈으면 `move_stop`을 한 번 더 (그 사이에 나간 명령까지 멈추게)
  - 정지 서비스가 안 보이면 503 + "물리 비상정지 버튼을 누르세요". 스크립트는 그래도 끝낸다.
  - 정지 신호는 `robot_monitor.py`의 ROS 노드(`hmi_robot_monitor`)가 보낸다. 웹이 로봇에 직접 보내는 명령은 이것 하나다.
- 12-15 시험(5055, 로봇팔 담당 보고)에서 확인한 것:
  - 도착 오차 0.1mm 안, 칼날 방향 오차 0.03° 안
  - 400·409 응답 확인

## 바뀐 점 (2026-12-15, 웹 담당)
- 규칙 변경(사용자 결정): 전에는 "웹은 로봇을 읽기만"이었지만, 이제 웹 → safe_arm 로봇 스크립트 실행으로 로봇 명령을 보낸다.
- 화면 비상정지 구현(위 "정지"), `follow-line` 상태에 `stopped` 추가.
- 고친 설명: `/api/robot/connect`는 지금 없음(로봇 연결은 관절값 신호로 자동). `safe_arm.sh setup`·`web`은 dev/arm 2e8cce1에 있음. `LEAD_IN`(= OVERRUN 10 mm)은 dev/arm 2e8cce1의 `positions.py`·`line_follow.py`에 있음.
- 12-15 오후: 이 노트북(5000)에 safe_arm 폴더(dev/arm 30df4ce)와 `SAFE_ARM_DIR` 설정 완료(systemd 서비스).
- 12-15 오후: DB 기록 추가 — 작업 시작 → 묶음·선 저장, `follow-line`에 `line_id`, 스크립트가 끝나면 서버가 선 상태를 기록(종료 코드 0 → completed, 화면 비상정지 → aborted, 그 밖 → failed + 로그 마지막 줄). 공중 따라가기는 재단 기록(`cut_runs`)에 넣지 않는다. 자세한 것: `docs/DB_표_목록.md`.
- 아직: 실제 로봇으로 "작업 시작"·화면 비상정지 시험.
- 12-16: 실제 재단으로 교체(사용자 결정) — 팀원 12-16 모듈화 문서·dev/arm `76beed0`의 `line_cut.py`. 단계 표시(작업 페이지 대기열·주문서 ③), 패스 결과 `cut_runs` 저장, 개발자 페이지 "재단" 메뉴(설정값·마지막 실행). 모듈화 문서 2-10의 "중단돼도 종료 코드 0" 문제는 코드(76beed0)에서 이미 2로 고쳐져 있음.
- 12-16 오후: DB를 팀원 재단셀 설계안 구조로 바꿈(`docs/DB 설계.md`). `line_id` = `strokes.stroke_pk`. 주문 소재를 `--material`로 넘김.
- 12-17: safe_arm을 dev/arm `94bbda5`로 교체. TCP 이름 `knife_tmp`, 폼보드 3패스, 홈 후퇴 `home.py`(홈 자세 미정), 지그 간섭 검사(웹도 시작 전에 같은 검사), 그리퍼 출력은 켠 채로 둠.
- 12-17: 선을 차례로 보내는 일을 화면에서 서버로 옮김(`POST /api/robot/run`). `follow-line` · `robot/home` API는 없앰. 스크립트 실행 방법과 종료 코드는 그대로.
- 12-17: 주문서 ③ 타일은 `test/auto_process.py --lines="x1,y1,x2,y2,선번호;..." --batch= --material=`로 실행. `STAGE` · `LINE_START` · `LINE_RESULT` 줄 형식과 `logs/auto_line_{PID}_{선번호}.log` 이름을 웹이 읽으니 바꾸면 알려 줄 것. 비상정지는 이 스크립트와 그 안에서 켠 `line_cut.py`를 함께 끝냄.
- 12-18: 로봇 코드 safe_arm 9cd9c4d. auto_process.py는 실패한 단계를 `SKIP 단계: 결과 → ...` 줄로 건너뛰고 이어간다(종료 코드 2). 웹은 이 줄을 읽어 건너뛴 단계를 알린다.
- 12-18: 로봇 코드 main 4f75705. 작업 페이지 "이어 자르기"는 `line_cut.py --resume-pass=k --mat-z=z`로 실행(k = 로그의 마지막 끝난 패스 + 1, z = 로그의 `MAT_Z`). `--resume-at`은 아직 안 씀.
- 12-18: 재단 로그의 `RLS 패스 n: 힘 …N, 깊이 …mm, 이번 k …, 추정 k … (기준 …, 차이 …%[, 다른 소재일 수 있음])` 줄을 웹이 읽어 `rls_estimates`에 저장한다. 줄 형식을 바꾸면 알려 줄 것.
- 12-18: 끌기 속도 옵션 `--cut-vel=mm/s`(line_cut.py · auto_process.py, dev/arm에서 웹 담당이 추가, 범위 `params.CUT_VEL_RANGE`). 개발자 페이지 조건 튜닝에서 적용한 소재만 웹이 넘기고, 되돌리면 안 넘김(= materials.py cut_vel).
- 12-18: 자동 공정 모듈화(dev/arm-modular, 아직 설치 전). 본체 `cutter/logic/auto_process.py` + `auto_plan.py`(인자·단계 목록) · `auto_pieces.py`(조각) · `auto_steps.py`(단계 실행) · `auto_faults.py`(예외 규칙·종료 코드). `test/auto_process.py`는 같은 인자로 본체를 부르는 입구만. 웹은 `logic/auto_process.py`가 있으면 그것을, 없으면 `test/auto_process.py`를 실행한다. 종료 코드 5(드라이버가 끝내 답하지 않음, 팀원 `safety.watch`)를 따로 알린다. 출력 줄 형식은 그대로.
- 12-18: 조각 옮기기 기록. 서버가 자동 공정 로그의 `STAGE 옮기기 k/N 집기|놓기…: 베이스 (x,y)` · `  접촉, 베이스 z …, 힘 변화 …N` · `SKIP 옮기기 k/N …: 이유` 줄을 읽어 조각마다 `transfers`(새 열 batch_id · piece_no · piece_total)에 남긴다. 결과 done · skipped · failed · aborted. HMI는 끝날 때 옮기지 못한 조각을 알리고, 사람 손 안내는 조각 놓기(와 옛 순서의 지그 위 판 놓기)에서만 띄운다.
