# 5000 서버에 로봇 명령 연결하기 (safe_arm 연동)

- 작성: 2026-12-15, 로봇팔(그리퍼) 담당
- 기준 코드: dev/web 8bf8989 ("통신 명세서")
- 받는 사람: 웹·HMI 담당

## 한 줄 요약
5000 서버는 지금 로봇을 읽기만 한다. 아래 3곳을 넣으면 HMI 대기열의 선을 로봇이 따라가게 된다. **기존 API, DB, 화면, 모니터 노드, 포트, IP 설정은 바꾸지 않는다.**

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
    - 받는 값: `{x1, y1, x2, y2}` (HMI 대기열과 같은 형식, mm, 0~150)
    - 하는 일: safe_arm의 `arm/src/cutter/test/line_follow.py`를 별도 프로세스로 실행한다.
  - `GET /api/robot/follow-line`
    - 돌려주는 값: `{state: idle|running|done|failed, line, lines}`. `lines`는 로그 마지막 12줄이다.
- 오류 응답:
  - 400: 숫자가 아님 / 점이 0~150 밖 / 두 점이 같음
  - 409: 이미 실행 중
  - 503: safe_arm 스크립트가 없음
- 좌표 변환: HMI 화면(Y 아래)을 safe_arm 자재 좌표(Y 위)로 바꿔 `(x, −y)`로 넘긴다.
- 로그: `safe_arm/arm/src/cutter/logs/line_follow_<서버PID>_<번호>.log`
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
- **바꾸지 않은 것:** 대기열 형식, 다른 함수, `/api/robot/connect`(지금도 503), `robotConnected` 표시
- **왜:** 화면 버튼과 대기열 설계는 그대로 두고, 비워 둔 연결 지점만 채우기 위해서다.

## 5000 노트북에 필요한 준비 (코드 밖)
1. safe_arm 받기: m0609_d4의 `dev/arm` 브랜치에서 `safe_arm/` 폴더
2. 두산 드라이버 워크스페이스 `ws_dsr` 빌드 (safe_arm/README.md 2장)
3. `./safe_arm.sh setup`: ROS 경로, ws_dsr, 도메인 80, rmw_fastrtps_cpp, 디스커버리 서버 172.24.0.149:11811, 웹 폴더, 포트 5000
4. 서버 실행 환경에 두 가지가 있어야 한다.
   - ROS + ws_dsr을 source한 환경
   - `SAFE_ARM_DIR=<safe_arm 경로>`
   - systemd로 띄운다면 서비스 파일의 ExecStart에 `source <ws_dsr>/install/setup.bash`와 `export SAFE_ARM_DIR=…`를 추가한다. 또는 `./safe_arm.sh web <웹 폴더> 5000`으로 띄운다.
5. TP에서 공구와 TCP `knife_tmp` 선택

## 지금 동작 범위와 주의
- **자르지 않는다.** 지그 윗면 위 5mm 공중에서 칼날을 선 방향으로 돌리고, 선을 따라간다.
  - 시작점 10mm 앞에서 내려가고(LEAD_IN), 끝점보다 10mm 더 간다(OVERRUN).
- 정지는 물리 비상정지 버튼이다. 화면의 비상정지는 아직 로봇에 연결하지 않았다.
- 12-15 시험(5055)에서 확인한 것:
  - 도착 오차 0.1mm 안, 칼날 방향 오차 0.03° 안
  - 400·409 응답 확인
