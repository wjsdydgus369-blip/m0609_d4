# m0609_d4 웹 서버 (Flask)

작업자용 HMI 화면(`/hmi`, 갤럭시 탭 S7+ 가로)과 사용 이력(`/hmi/logs`), 로봇 상태(`/hmi/robot`), 작업 기록 API를 제공한다. 유지보수용 데이터 분석 화면(`/analysis`, 노트북)은 지금 **작업 분석**만 있고, 로봇팔 분석은 로봇 데이터 연결 후 추가한다.

로봇은 ROS 2 Jazzy로 제어하며, 이 서버와 ROS의 연결은 토픽이 정해진 뒤 붙인다. 두산 드라이버가 주는 토픽·서비스·주기는 [`docs/dsr-ros-interface.md`](docs/dsr-ros-interface.md)에 정리했다. 장치(태블릿·이 노트북·드라이버 노트북·컨트롤러·로봇팔) 사이의 통신 전체는 [`docs/ros-communication-spec.html`](docs/ros-communication-spec.html)(브라우저로 열기)에 정리했다. 작업 지시 한 건이 SQLite `cut_jobs` 한 줄로 저장된다.

## 서버 실행

저장소의 `web` 폴더에서 실행한다.

```bash
cd web
.venv/bin/python -m flask --app app run
```

다른 PC에서 처음 설정한다면 해당 PC에 Python 3.10 이상과 가상환경 도구를 준비한 뒤, 서버 실행 전에 아래 두 줄을 실행한다.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

기본 주소는 `http://127.0.0.1:5000`이다. 서버가 시작될 때 `instance/cutting.db`와 테이블이 없으면 자동으로 생성된다. 다른 DB를 쓰려면 시작할 때 `CUTTING_DB_PATH`에 경로를 지정한다.

다른 조원 PC에서 조회해야 하면 서버 PC의 Wi-Fi IPv4 주소를 확인하고 Flask의 `--host <서버_PC_IP>`로 그 주소에 바인딩한다. 조원은 `http://<서버_PC_IP>:5000`으로 접속한다. 이 방식은 인증을 추가하지 않은 실습용이므로 신뢰하는 실습망에서만 사용한다.

## 데이터 분석 (유지보수 화면, `/analysis`)

로봇팔 오류·작업 실패의 원인을 찾기 위한 노트북용 화면이다. 위쪽 탭으로 **작업 분석**과 **로봇팔 분석(준비 중)**을 나눈다. DB(`cut_jobs`)에 실제로 있는 값만 보여 준다.

- 기간: 오늘 / 7일(기본) / 30일 / 전체. 날짜는 한국 시간 기준이며 30초마다 자동 갱신.
- 요약: 전체·성공·실패·중단·미전송 개수, 성공률 = 성공 ÷ (성공 + 실패 + 중단). 끝난 작업이 없으면 "—".
- 날짜별 작업 결과: 결과별로 쌓은 막대그래프 (아래부터 성공 → 실패 → 중단 → 미전송). 막대에 마우스를 올리면 개수가 나오고, "표로 보기"로 같은 값을 표로 볼 수 있다.
- 실패·중단 작업 목록(최근 200건): 입력 내용과 원인 메시지. 누르면 오른쪽 작업 상세에 작업 시간, 입력값, 실제 선 개수·간격, 작업 당시 재료 크기, 원인, 선 위치 그림이 나온다. "번호로 찾기"로 아무 작업이나 볼 수 있다.
- **절단 결과 측정** (사람이 재서 입력): 작업 상세에서 잘린 정도(완전 분리 / 일부 잘림 / 안 잘림), 깊이(mm, 0 이상), 메모(선택, 500자)를 저장한다. 작업 한 건에 측정값 하나이며 그 작업 전체 결과로 본다. 로봇이 실제로 움직인 작업(성공·실패·중단)만 입력할 수 있고, 나중에 고칠 수 있다(처음 측정 시각·마지막 수정 시각 기록). 측정 안 한 작업은 왼쪽 "측정 안 한 작업" 목록에 모인다. 저장 위치는 `cut_measurements` 테이블.
- 분석 목표: 칼 각도·가하는 힘·소재에 따라 얼마나 잘리는지. 힘·각도는 방식이 정해지면(다른 파트), 소재는 태블릿 선택 기능을 만든 뒤 기록에 붙인다.
- 몇 번째 선에서 멈췄는지, 선별 힘 그래프, 로봇 알람은 ROS 연결 후 상세 아래 "로봇 데이터" 자리에 붙인다.

## HMI (작업자 화면, `/hmi`)

갤럭시 탭 S7+ 가로 화면 기준. 가로(═, 위→아래)·세로(║, 왼쪽→오른쪽) 절단을 입력하면 타일 위에 빨간 점선으로 절단선을 보여준다. 모드는 두 가지다.

- **간격 기준**: 방향별 자를 횟수와 간격(mm)을 입력.
- **등분 기준**: 방향별 등분 수 N(최솟값·시작값 1)을 입력. 타일 안쪽에 선 N-1개를 `길이 / N` 간격으로 긋는다(끝선 없음). 1이면 그 방향은 안 자르고, 가로·세로 중 하나는 2 이상이어야 한다. 항상 타일 안에 맞으므로 초과 경고가 없다.

- 시작점은 지그 원점(화면에서 타일 왼쪽 위 모서리)이고, 첫 선은 시작점에서 간격 1개만큼 떨어진 곳이다 (선 위치: 간격 × 1, × 2, …).
- 항상 가로를 먼저 자르고 세로를 자른다. 횟수는 0이어도 된다(그 방향은 건너뜀).
- `횟수 × 간격`이 작업 공간 길이(가로 컷은 타일 세로, 세로 컷은 타일 가로)를 넘으면 경고를 띄우고 신호를 보내지 않는다. 마지막 선이 타일 끝에 딱 맞는 것은 허용한다(모서리 다듬기).
- 재료는 **15cm 정사각형 바닥 타일**이다(2026-12-14 시나리오 변경). 크기는 `app.py`의 `BOARD_WIDTH_MM`, `BOARD_HEIGHT_MM` = **150 × 150 mm** (변수 이름은 DB 열과 맞추려고 그대로 둠). 이전 작업 기록은 당시 크기(300 × 200)를 그대로 갖고 있다.
- 진행 단계는 **준비 → 재단 → 옮기기(흡착판으로 옮겨 누르기) → 완료**, 그리고 중단.
- 왼쪽 위 "로그 페이지" 버튼 아래에 **로봇 연결 / 로봇 연결 해제** 버튼이 있다. 연결돼 있으면 "로봇 연결 해제", 아니면 "로봇 연결"이 보인다. 작업 중(재단·옮기기 단계)에 해제하면 확인창 후 작업을 중단하고 해당 작업을 실패(`failed`)로 기록한다.
- **ROS 2 연결 전**이라 로봇 연결은 503("준비 전")을 돌려주고, 작업 시작은 입력값만 `cut_jobs` 테이블에 기록(`status = not_sent`)하고, 비상정지는 503을 돌려준다. 태블릿 비상정지는 보조용이며 물리 비상정지가 따로 있다.

### 사용 이력 페이지 (`/hmi/logs`)

HMI 왼쪽 위 주황색 "로그 페이지" 버튼으로 이동하고, 같은 자리의 "작업 페이지" 버튼으로 돌아온다. 번호·결과·기준·작업 내용(입력한 그대로)·작업 시간(한국 시간 `12/11 14:05`)을 최신순으로 보여주며, 스크롤하면 50건씩 이어서 불러온다. 오른쪽에 터치로 끄는 스크롤바가 있다(안드로이드 크롬은 기본 스크롤바를 숨기므로 직접 구현).

- **로그 조회**: 번호 입력(정확히 일치) + [전체/성공/실패/중단/미전송] 버튼. 둘 다 쓰면 두 조건을 모두 만족하는 기록만 나온다.
- **로그 초기화**: 확인창 → DB 전체를 `instance/backups/cutting-<날짜-시각>.db`로 백업 → 작업 기록(`cut_jobs`) 전체 삭제, 번호는 1번부터 다시 시작.
 결과는 성공(`completed`), 실패(`failed`, 로봇 에러), 중단(`aborted`, 비상정지·사람이 멈춤), 진행 중(`running`), 미전송(`not_sent`, 로봇 미연결). HMI 입력값은 탭의 sessionStorage에 기억해 로그 페이지에 다녀와도 남는다.

### 로봇 상태 페이지 (`/hmi/robot`)

HMI 왼쪽 위 "로봇 상태" 버튼(로봇 연결 버튼 아래)으로 이동하고 "작업 페이지" 버튼으로 돌아온다. **읽기 전용**이라 로봇에 명령을 보내지 않는다. 0.2초마다 새로 읽는다.

- **관절 각도 J1~J6(도)**: 토픽 `/dsr01/joint_states`(라디안 → 도 변환). 같은 토픽에 발행자가 2개라 주기가 약 110 Hz로 보일 수 있다.
- **칼끝(TCP) 위치 X·Y·Z(mm), A·B·C(도), 자세 번호**: 위치 토픽이 없어서(실시간 토픽 꺼짐) 읽기 서비스 `/dsr01/dsr_controller2/aux_control/get_current_posx`(베이스 기준)를 5 Hz로 부른다. 지금 선택된 TCP 기준이며 티칭패드 BASE 값과 같다.
- 1초 넘게 새 값이 없으면 숫자가 흐려지고 "끊김"으로 바뀐다. 아래 표에 받는 곳별 상태·주기·마지막 수신, ROS_DOMAIN_ID와 discovery server 주소를 보여 준다.
- 구현: `robot_monitor.py` — Flask 프로세스 안에서 ROS 2 노드(`hmi_robot_monitor`)를 백그라운드 스레드로 돌린다. 처음 `/api/robot/pose`를 부를 때 시작한다.

**ROS 환경**: 로봇 드라이버는 다른 기기(discovery server `172.24.0.149:11811`, 로봇과 유선 연결)에서 돌고, 이 서버는 discovery server를 통해 토픽을 받는다. 서버를 띄울 때 ROS 환경이 있어야 한다.

```bash
source /opt/ros/jazzy/setup.bash
source ~/rokey_ws/ws_cobot_pjt/ws_dsr/install/setup.bash      # dsr_msgs2
export PYTHONPATH=$PYTHONPATH:/usr/lib/python3/dist-packages   # ROS가 쓰는 시스템 yaml·numpy (venv에는 없음)
export ROS_DOMAIN_ID=80 RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_DISCOVERY_SERVER=172.24.0.149:11811
.venv/bin/python -m flask --app app run --host <서버_PC_IP>
```

이 노트북의 systemd 서비스(`~/.config/systemd/user/hyopdong-flask.service`, 저장소 밖)에 같은 설정을 넣어 두었다. ROS 환경 없이 띄우면 페이지에 "ROS 2 환경을 불러오지 못했어요"가 뜨고 다른 화면은 그대로 동작한다.

| API | 역할 |
|---|---|
| `GET /health` | 서버와 DB 응답 확인 |
| `GET /api/hmi/config` | 재료(타일) 크기 |
| `GET /api/status` | 로봇 연결 여부, 진행 단계(`ready`, `cutting`, `moving`, `done`, `aborted`) |
| `GET /api/robot/pose` | 로봇 관절 6개(도), 칼끝 위치(베이스 기준), 받는 곳별 수신 상태 (읽기 전용) |
| `POST /api/jobs` | 작업 지시 검사·기록. 간격 기준 `{mode: "spacing", h_count, h_spacing_mm, v_count, v_spacing_mm}`, 등분 기준 `{mode: "equal", h_divisions, v_divisions}`. 등분도 DB에는 실제 선 개수(`*_count`)와 계산된 간격(`*_spacing_mm`)으로 저장 |
| `GET /api/jobs?limit=50&offset=0&status=&job_id=` | 작업 기록 최신순 목록과 (조건에 맞는) 전체 개수 |
| `GET /api/jobs/<job_id>` | 작업 기록 한 건 전체 (원인 메시지, 재료 크기 포함) + `measurable`(측정 가능 여부), `measurement`(측정값 또는 null). 없으면 404 |
| `PUT /api/jobs/<job_id>/measurement` | 측정값 저장·수정 `{cut_result: "full"\|"partial"\|"none", depth_mm, memo}`. 미전송·진행 중 작업은 409 |
| `GET /api/analysis/jobs?period=7d` | 분석용 집계. `period`는 `today`, `7d`, `30d`, `all`. 결과별 개수(`summary`), 날짜별 개수(`daily`, 빈 날은 0), 실패·중단 목록(`problems`), 측정 안 한 작업(`unmeasured`, 각 최근 200건), 잘린 정도별 측정 개수(`cut_results`) |
| `POST /api/jobs/reset` | `{confirm: true}` — 백업 후 작업 기록과 측정값 전체 삭제 |
| `POST /api/robot/connect` | 로봇 연결 (ROS 연결 전이라 503) |
| `POST /api/robot/disconnect` | 로봇 연결 해제. 진행 중(`running`) 작업은 실패로 기록 (로봇 정지 신호는 ROS 연결 후 추가) |
| `POST /api/estop` | 비상정지 (로봇 미연결 시 503) |
