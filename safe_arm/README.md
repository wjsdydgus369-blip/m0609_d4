# safe_arm — 폼보드 재단 로봇

Doosan M0609 + OnRobot RG2(칼 쥠)로 소재를 자르는 로봇팔(그리퍼) 제어 코드. UI(웹 HMI)는 팀 dev/web에 있고, 웹이 cutter/logic/line_cut.py를 실행한다.
모든 실행은 통합 실행 파일 **`safe_arm.sh`** 하나로 하고, PC마다 다른 값은 **`config.env`** 에만 둔다.

---

## 1. 폴더 구조

```
~/ws_cobot_pjt/
├── safe_arm/                    ← 이 프로젝트
│   ├── safe_arm.sh              통합 실행 파일
│   ├── config.env               환경 설정 (PC마다 고치는 곳)
│   ├── README.md
│   ├── arm/                     로봇팔 (ROS2 워크스페이스)
│   │   └── src/
│   │       ├── cutter/cutter/logic/       재단 실행 코드: line_cut.py(실행부, 웹 HMI가 실행) + 모듈 safety·frame·blade·contact·cut_pass·record·mat_state·db_log(재단 기록 DB), 값 params·materials·positions. order.py = 여러 선의 재단 순서·방향 계산(로봇 안 움직임). home.py = 홈 후퇴(./safe_arm.sh home)
│   │       ├── cutter/test/               시험 코드: cut_force_dsr.py(힘 측정), place_pad.py, line_follow.py(공중 선 따라가기), jig_tour.py(공중 위치 확인), order_check.py(재단 순서 계산 확인), pick_place.py(집어 옮기기), auto_process.py(자동 공정: 자재 놓기 → 절단 → 공구 바꾸기 → 조각 옮기기), material_grip.py(자재 집기 → 기울여 지그에 놓기 → 홈)
│   │       └── cutter/logs/               재단 기록 CSV, 재단 기록 DB(cut_log.db), 웹 실행 로그, mat_state.json, jig_frame.json
└── ws_dsr/                      두산 드라이버 워크스페이스 (별도 설치, 2장)
```

---

## 2. 새 PC 환경 설정 (최초 1회)

검증된 환경: **Ubuntu 24.04 · ROS2 Jazzy · Python 3.12** (이 교육장 PC). 다른 버전은 확인 안 됨.

### 2-1. ROS2 Jazzy
공식 안내대로 설치: https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html (`ros-jazzy-desktop`).

### 2-2. 두산 드라이버 (ws_dsr)
`ws_dsr/src/README.md` 의 절차 요약:
```bash
sudo apt update && sudo apt install libpoco-dev \
  ros-jazzy-joint-state-publisher-gui ros-jazzy-xacro \
  ros-jazzy-hardware-interface ros-jazzy-ros2-control ros-jazzy-ros2-controllers
pip3 install pymodbus==3.6.9

mkdir -p ~/ws_cobot_pjt/ws_dsr/src && cd ~/ws_cobot_pjt/ws_dsr/src
git clone https://github.com/ahnisinc/cobot_rg2
cd ~/ws_cobot_pjt/ws_dsr
rosdep install -r --from-paths src --ignore-src --rosdistro jazzy -y
source /opt/ros/jazzy/setup.bash && colcon build
```
- 실제 로봇: 로봇 제어기 `192.168.1.100`, PC 유선 랜을 같은 대역으로.
  `sudo sysctl -w net.ipv4.ip_unprivileged_port_start=0` (재부팅 유지는 ws_dsr README 참고)
- 가상 로봇(에뮬레이터, 선택): Docker 설치 → `sudo usermod -aG docker $USER` →
  `cd ws_dsr/src/doosan-robot2 && sudo ./install_emulator.sh`
  가상 로봇은 사용자 좌표계가 깨진다(좌표 변환이 0) → `--frame` 시험은 실제 로봇에서만.

### 2-3. safe_arm 가져오기
```bash
git clone https://github.com/MID4512/rokey_project.git ~/ws_cobot_pjt/safe_arm   # 다른 경로여도 됨, 실행 파일이 자기 위치를 찾는다
cd ~/ws_cobot_pjt/safe_arm
nano config.env            # WS_DSR, ROBOT_IP, ROS_DOMAIN_ID 등 확인
chmod +x safe_arm.sh
./safe_arm.sh setup        # ROS2·드라이버 점검, 기록 폴더 생성
```

### 2-4. config.env 항목
| 항목 | 기본값 | 뜻 |
|---|---|---|
| `WS_DSR` | `~/ws_cobot_pjt/ws_dsr` | 두산 드라이버 워크스페이스 (빌드 끝난 곳) |
| `ROS_SETUP` | `/opt/ros/jazzy/setup.bash` | ROS2 |
| `ROBOT_IP` / `ROBOT_PORT` / `ROBOT_MODEL` | `192.168.1.100` / `12345` / `m0609` | 실제 로봇 |
| `ROS_DOMAIN_ID` | `80` | 같은 망의 다른 조와 다르게 |
| `RMW_IMPLEMENTATION` | `rmw_fastrtps_cpp` | |
| `DISCOVERY_SERVER` | 비어 있음 | 디스커버리 서버 `IP:포트` (예: `172.24.0.149:11811`). 비우면 쓰지 않음 |

> 디스커버리 서버: 드라이버와 모든 스크립트가 **같은 방식**이어야 서로 보인다(한쪽만 서버를 쓰면 안 보임).
> - `DISCOVERY_SERVER`가 비어 있으면 `safe_arm.sh`는 `~/.bashrc`의 `ROS_DISCOVERY_SERVER`를 지운다. 직접 `ros2` 명령을 칠 때도 먼저 `unset ROS_DISCOVERY_SERVER ROS_SUPER_CLIENT`.
> - 값을 넣으면 `safe_arm.sh`가 그 서버를 쓴다(`ROS_SUPER_CLIENT=TRUE` 포함). 서버 PC에서 서버가 켜져 있어야 한다. 직접 `ros2` 명령을 칠 때는 `--no-daemon --spin-time 5`를 붙이고, 설정을 바꾼 뒤에는 `ros2 daemon stop`.

---

## 3. 실행 (터미널을 나눠서)

| 순서 | 명령 | 하는 일 |
|---|---|---|
| ① | `./safe_arm.sh driver real` | 두산 드라이버 (가상: `driver virtual`) — 이 터미널은 켜 둔다 |
| ② | TP에서 공구 `Tool Weight`, TCP `knife_tmp` 선택 (이름은 `cutter/logic/params.py`의 `TCP_NAME`) | 드라이버를 다시 켜면 풀린다. 스크립트가 다르면 움직이지 않고 끝낸다 |
| ③ | `./safe_arm.sh check` | 드라이버·로봇 응답·공구·TCP·현재 위치 (움직이지 않음) |
| ④ | 아래 작업 명령 | 로봇이 움직인다 |

작업 명령 (기록은 `arm/src/cutter/logs/` 에 쌓인다):
```bash
./safe_arm.sh tour 1 5                                 # 지그1 좌표계 등록 + 자재 네 모서리 지그 윗면 5mm 위 확인
./safe_arm.sh cut --frame --no-force --dx 0 --dy 150    # 지그 기준 y+ 150mm 절단
./safe_arm.sh cut --frame --air --offsets 0,50,100      # 여러 줄 공중 예행
./safe_arm.sh pad                                       # 흡착판 집기·옮기기 (15초 대기)
./safe_arm.sh stop                                      # 정지: move_stop만 보낸다
./safe_arm.sh home                                      # 홈 후퇴: z를 140까지 천천히 든 뒤 홈 자세(positions.HOME_POSJ)로 천천히. 홈 값이 없으면 움직이지 않음(종료 1)
```

### 3-1. 로그 보기 (디스커버리 서버, 12-18)

로봇이 도는 동안 **다른 터미널이나 다른 PC**에서 드라이버 로그와 safe_arm 스크립트 출력을 한곳에서 본다. 같은 `config.env`(도메인·디스커버리 서버)만 맞으면 어느 PC든 된다.
```bash
./safe_arm.sh logs                    # 전부: 드라이버 /rosout + 스크립트 출력(safe_arm.*) + 로봇 알람(/dsr01/error)
./safe_arm.sh logs --guard            # "요청이 안 옴" 볼 때: DSR_GUARD·다시 보냄·재연결·중단 + 드라이버 경고만
./safe_arm.sh logs --level=warn       # 경고·오류만
./safe_arm.sh logs --alive            # 10초마다 관절 신호 Hz (서비스 답이 없을 때 드라이버가 살아 있는지 구분)
./safe_arm.sh logs --nodes            # 지금 보이는 노드(드라이버·스크립트)만 보고 끝냄
./safe_arm.sh logs --server=172.24.0.149:11811   # config.env와 다른 서버로
./safe_arm.sh logs --node=dsr_controller2 --grep="timeout|fail"
```
- 보는 쪽은 **구독만** 한다. 드라이버에 서비스 요청을 하나도 보내지 않으므로 로봇 요청 줄에 끼어들지 않는다. `--alive`의 관절 신호도 BEST_EFFORT·depth 1이라 드라이버가 기다리지 않는다(기본은 안 받음).
- 스크립트 쪽(`cutter/logic/log_relay.py`): `dsr_guard.install`이 불리는 모든 스크립트(cut, home, auto_process, jig_tour 등. 웹이 실행한 것도)가 터미널 출력은 그대로 두고 같은 줄을 `/rosout`에 이름 `safe_arm.<노드>`로 낸다. print는 큐에 넣기만 하고 발행은 따로 도는 스레드가 해서 끌기 루프가 늦어지지 않는다. 큐가 차면 줄을 버린다. 끄기: `LOG_RELAY=0`.
- 수준은 글로 정한다: `중단`·`GUARD_STOP`·`Traceback` 등 = ERROR, `답 없음`·`다시 보냄`·`재연결`·`ANOMALY`·`실패` 등 = WARN, 나머지 INFO. 끝 요약 `DSR_GUARD 요청 N번, 다시 보냄 M번…`은 다시 보냄·재연결이 0이면 INFO.
- 본 줄은 `arm/src/cutter/logs/rosout_YYYYMMDD.log`에 덧붙인다(`--no-save`로 끔). 노드가 사라지면(드라이버가 죽으면) 한 줄 알린다. Ctrl+C로 끝내면 이름별 줄 수와 다시 보냄·재연결·중단 횟수를 요약한다.
- ROS 명령으로도 볼 수 있다: `ros2 topic echo /rosout --no-daemon` (디스커버리 서버를 쓰면 `ROS_SUPER_CLIENT=TRUE`).
- 못 받는 것: 스크립트가 dsr_guard를 걸기 전에 찍은 처음 몇 줄(소재·인자 확인), 이미 끝난 스크립트의 줄(→ 웹 로그 파일이나 `rosout_*.log`). 드라이버 로그는 드라이버가 `/rosout`에 내는 만큼만 보인다.

---

## 4. 안전
- 사람 충돌 보호는 로봇 자체 기능과 PLC 비상정지가 맡는다. 코드는 작업 이상(판에 박힘 Z 40 N, 접촉 못 찾음)만 멈춘다.
- **정지**: ① `./safe_arm.sh stop` 을 단독으로 → ② 작업 터미널에서 Ctrl+C → ③ `check` 로 멈춘 위치 확인.
  `move_stop` 은 현재 동작만 멈추므로 ②를 하지 않으면 스크립트가 다음 동작을 보낸다.
- **킥백 감지(보조 안전 기능)**: 끄는 중 수평 힘이 갑자기 바뀌거나(300 N/s 이상) 칼이 뒤로 1 mm 넘게 밀리면 멈추고 올린다(이유 `kickback`). 그 뒤에는 칼·자재·고정을 확인하고 `./safe_arm.sh kick-ack` 를 해야 다시 실행된다. 기준값은 `params.py`의 `KICK_*`, 방식은 `KICKBACK`(stop / log / off). 실제 킥백으로 확인한 값은 아니다.
- 처음 쓰는 위치·좌표계는 `tour` 나 `cut --air` 로 공중에서 먼저 확인한다.
- 속도: 이동 50 %, 작업(접근·끌기) 35 %.

## 5. 자주 나는 문제
| 증상 | 원인 · 조치 |
|---|---|
| 서비스가 안 보이거나 스크립트가 첫 줄에서 멈춤 | 드라이버와 스크립트의 디스커버리 서버 설정이 다름 → 둘 다 `./safe_arm.sh`로 켜거나, 서버가 켜져 있는지 확인 |
| `ros2 service call` 이 응답 없음 | 그 명령만의 문제일 수 있음 → `./safe_arm.sh check` 로 확인 |
| "공구/TCP가 … 아님 -> 종료" | 드라이버 재시작으로 TP 선택이 풀림 → TP에서 다시 선택 |
| TP "heartbeat packet 5초" | 드라이버와 제어기 연결 끊김 → 드라이버 다시 켜기 |
| 순응제어 중 하강이 0 mm | 순응 중엔 이동 명령이 안 먹음 → 접촉·정지 후에 켠다 (place_pad.py) |

자세한 기록: `~/rokey_ws/협동-1/기획/project_code` (HANDOFF.md, 작업기록.md, 트러블슈팅.md)
