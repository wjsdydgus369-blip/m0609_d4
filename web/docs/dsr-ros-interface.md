# 두산 ROS2 (DSR) 신호 정리 — 데이터 수집용

웹 서버(Flask + ROS 노드)가 로봇 데이터를 DB에 기록하려고 할 때 쓸 수 있는 토픽·서비스·액션과 주기를 정리한다.

> **근거와 한계**
> - 2026-12-11 기준. 이 노트북에 설치된 `doosan-robot2` 소스(`~/rokey_ws/ws_cobot_pjt/ws_dsr/src/doosan-robot2`, 커밋 날짜 2026-08-15)의 **코드와 설정 파일을 읽어서** 정리했다.
> - 같은 날 **실제 로봇으로 측정**했다: 이 노트북에 로봇을 유선 연결(이 노트북 `192.168.1.10` ↔ 제어기 `192.168.1.100`)하고 팀 실행 명령 `sodreal`(= `ros2 launch m0609_rg2_bringup bringup.launch.py mode:=real host:=192.168.1.100 port:=12345`)로 드라이버를 이 노트북에서 띄운 뒤, 이 노트북에서 읽기 전용 명령으로 쟀다. 즉 **드라이버와 같은 PC에서 잰 값**이다(Wi-Fi를 거치지 않음).
> - 아래 표의 "확인" 칸: **실측** = 실제 로봇에서 확인, **소스** = 코드·설정에서만 확인.

## 1. 이름 규칙

`dsr_bringup2` 실행 시 기본 네임스페이스는 `name:=dsr01`, 컨트롤러 노드 이름은 `dsr_controller2`다.

| 종류 | 실제 이름 형태 | 예 |
|---|---|---|
| 서비스 | `/<name>/dsr_controller2/<분류>/<이름>` | `/dsr01/dsr_controller2/system/get_robot_state` |
| 액션 | `/<name>/motion/<이름>` (**`dsr_controller2` 없음**) | `/dsr01/motion/movel_h2r` |
| 기본 토픽 | `/<name>/<이름>` | `/dsr01/error`, `/dsr01/joint_states` |
| 실시간 토픽 | `/rt_topic/<항목>` (**네임스페이스 없음**) | `/rt_topic/external_tcp_force` |

※ 실측으로 확인함 (서비스 145개, 액션 2개).

## 2. 토픽 (로봇 → 우리, 구독)

### 2-1. 기본으로 켜져 있는 토픽

| 토픽 | 타입 | 내용 | 주기 | 확인 |
|---|---|---|---|---|
| `/dsr01/joint_states` | `sensor_msgs/JointState` | 관절 각도(rad)·속도 | **약 110 Hz** = 100 Hz + 10 Hz 섞임 (아래 주의) | 실측 |
| `/dsr01/dynamic_joint_states` | `control_msgs/DynamicJointState` | 관절 상태 (ros2_control) | **100.0 Hz** (편차 0.2ms) | 실측 |
| `/dsr01/gripper_joint_states` | `sensor_msgs/JointState` | RG2 손가락 관절 | **50 Hz** | 실측 |
| `/onrobot_joint_states` | `sensor_msgs/JointState` | RG2 드라이버 원본 | **50 Hz** | 실측 |
| `/tf` | `tf2_msgs/TFMessage` | 좌표 변환 | **20 Hz** | 실측 |
| `/dsr01/error` | `dsr_msgs2/RobotError` | 알람: `level`(1 INFO, 2 WARN, 3 ERROR), `group`(1 시스템, 2 모션, 3 TP, 4 인버터, 5 안전 컨트롤러), `code`, `msg1~3` | **이벤트** (알람이 생길 때만) | 토픽 존재 실측 / 알람 수신은 미확인 |
| `/dsr01/robot_disconnection` | `dsr_msgs2/RobotDisconnection` | 로봇 연결 끊김 (내용 없는 신호) | **이벤트** | 토픽 존재 실측 |

> ⚠️ **`/dsr01/joint_states`에는 발행자가 둘이다.** `joint_state_broadcaster`(로봇 관절, 100 Hz)와 팀 실행 파일의 `joint_state_publisher`(로봇 + 그리퍼를 합친 메시지, `rate: 10` → 10 Hz)가 같은 토픽에 낸다. 그래서 110 Hz로 재지고, 메시지마다 관절 목록이 다를 수 있다. **기록할 때는 `/dsr01/dynamic_joint_states`(깔끔한 100 Hz)를 쓰거나, `joint_states`에서 관절 이름으로 걸러야 한다.**

### 2-2. 기본은 꺼져 있는 실시간 토픽 (`/rt_topic/*`)

- 켜는 법: `dsr_controller2/config/dsr_controller2.yaml`
  ```yaml
  use_rt_topic_pub: false   # ← true로 바꿔야 나옴 (현재 false)
  rt_timer_ms: 10           # 10ms = 100 Hz
  rt_topic_keys:            # 내보낼 항목 (현재 actual_joint_position 하나)
    - actual_joint_position
  ```
- 타입은 모두 `std_msgs/Float64MultiArray`(숫자 배열). 항목마다 토픽이 하나씩 생긴다.
- 주기: 설정상 **100 Hz** (`rt_timer_ms: 10`).
- **실측 (팀 실행 `sodreal` 기준)**: `use_rt_topic_pub = False`, `rt_topic_keys = ['actual_joint_position']`, `rt_timer_ms = 10`. → **지금은 `/rt_topic/*`이 하나도 안 나온다.** 켜면 실제로 100 Hz가 나오는지는 켠 뒤 재야 한다.
- 값 출처: 로봇 제어기의 실시간 데이터 스트림(`read_data_rt`). 드라이버(`dsr_hardware2`)가 **real 모드**에서 이 스트림을 **1 ms(1 kHz) 주기**로 연다(`set_rt_control_output(..., 0.001, ...)`). 토픽은 그중 10 ms마다 한 번씩 꺼내 보내는 것이다.
- **virtual(에뮬레이터) 모드는 실시간 스트림을 지원하지 않는다** (소스 주석). 에뮬레이터에서는 이 토픽들을 시험할 수 없다.

데이터 분석에 쓸 만한 항목 (전체 목록은 `dsr_controller2.cpp`의 `extract_field()`):

| 항목 (`rt_topic_keys`) | 내용 | 분석에서 쓰임 |
|---|---|---|
| `external_tcp_force` | 칼끝(TCP)에 걸린 외력 6축 | **절단 힘** (작업 분석: 힘별 잘린 정도) |
| `raw_force_torque` | 힘/토크 센서 원시값 6축 | 절단 힘 (보정 전) |
| `actual_tcp_position` | 칼끝 위치·자세 6개 | 칼 각도, 위치 오차 |
| `actual_tcp_velocity` | 칼끝 속도 | 절단 속도 |
| `actual_joint_position`, `actual_joint_velocity` | 관절 각도·속도 | 로봇팔 분석 |
| `actual_joint_torque`, `external_joint_torque` | 관절 토크, 외부 관절 토크 | 충돌·과부하 원인 |
| `actual_motor_torque` | 모터 토크 | 과부하 원인 |
| `joint_temperature` | 관절 온도 | 발열 원인 |
| `target_tcp_position`, `target_joint_position` | 목표 위치 | 목표 대비 오차 |
| `robot_state`, `robot_mode`, `control_mode` | 로봇 상태·모드 숫자 | 보호 정지·비상정지 시점 |
| `operation_speed_rate` | 속도 비율 | 조건 기록 |
| `singularity` | 특이점 정보 | 이상 동작 원인 |
| `time_stamp` | 제어기 시각 | 다른 값과 시간 맞추기 |

> `dsr_msgs2/RobotState.msg`(로봇 상태 전체를 담은 메시지)는 **정의만 있고 이 버전 드라이버에는 발행하는 코드가 없다.** 상태는 위 `robot_state` 실시간 토픽이나 서비스로 받아야 한다.

## 3. 서비스 (우리가 물어보면 답이 옴)

모두 `/dsr01/dsr_controller2/` 아래. **값을 읽기만 하는 서비스(`get_*` 등)는 로봇을 움직이지 않는다.**

**실측 응답 속도** (같은 PC에서 100번 연속 호출):

| 서비스 | 평균 | 중앙값 | 최대 | 초당 약 | 받은 값 예 |
|---|---|---|---|---|---|
| `system/get_robot_state` | 3.5 ms | 0.4 ms | 310 ms | 290회 | `robot_state=1` (대기) |
| `aux_control/get_tool_force` | 1.3 ms | 0.4 ms | 92 ms | 800회 | 힘 6축, 정지 상태에서 약 ±1 N |
| `aux_control/get_current_posx` | 3.0 ms | 2.0 ms | 98 ms | 330회 | x, y, z(mm), 회전 3개(도) |
| `system/get_last_alarm` | 1.3 ms | 0.4 ms | 94 ms | 750회 | 알람 없음(전부 0) |

- 평균은 빠르지만 **가끔 90~310 ms씩 늦는 응답**이 있다. 일정한 간격의 기록(예: 정확히 100 Hz)에는 실시간 토픽이 더 낫다.
- 응답이 빠르다고 값이 그만큼 자주 새로 바뀌는지는 별개다(드라이버가 저장해 둔 값을 돌려줄 수 있음). 확인 안 함.
- 실제 로봇에서는 `get_tool_force`가 숫자를 돌려준다(가상 모드처럼 비어 있지 않음).

### 3-1. 데이터 수집에 쓸 읽기 전용 서비스

| 분류 | 서비스 | 내용 |
|---|---|---|
| `system/` | `get_robot_state` | 로봇 상태 (대기, 이동 중, 안전 정지, 비상정지 등) |
| | `get_last_alarm` | 마지막 알람 |
| | `get_robot_mode`, `get_robot_system`, `get_robot_speed_mode`, `get_current_pose` | 모드·시스템·속도 모드·현재 자세 |
| `aux_control/` | `get_tool_force` | 칼끝 힘 6축 |
| | `get_external_torque`, `get_joint_torque` | 외부 토크, 관절 토크 |
| | `get_current_posx`, `get_current_posj`, `get_current_tool_flange_posx`, `get_current_rotm` | 현재 위치·자세 |
| | `get_current_velx`, `get_current_velj` | 현재 속도 |
| | `get_desired_posx/posj/velx/velj` | 목표 위치·속도 |
| | `get_control_mode`, `get_control_space`, `get_orientation_error`, `get_robot_link_info`, `get_solution_space`, `get_current_solution_space` | 기타 상태 |
| `tool/`, `tcp/` | `get_current_tool`, `get_current_tcp` | 등록된 툴·TCP (칼끝 TCP 등록 확인용) |
| `force/` | `get_workpiece_weight`, `get_user_cart_coord` | 작업물 무게, 사용자 좌표계 |
| `io/` | `get_ctrl_box_digital_input/output`, `get_ctrl_box_analog_input`, `get_tool_digital_input/output` | 입출력 |
| `drl/` | `get_drl_state` | DRL 프로그램 상태 |
| `realtime/` | `read_data_rt` | 실시간 데이터 한 번 읽기 |

> 가상 모드에서는 힘 관련 서비스가 값 없이 `true`만 돌려준다 (팀 세션 참조 노트). 힘 값은 실제 로봇에서만 의미가 있다.

### 3-2. 로봇을 움직이거나 설정을 바꾸는 서비스 (웹에서 호출 금지, 백엔드 담당 영역)

`motion/`(move_line, move_joint, move_stop, move_pause 등), `force/`(task_compliance_ctrl, set_desired_force, release_force 등), `system/`(set_robot_mode, servo_off, set_safety_mode 등), `tool/`·`tcp/`의 `set_*`·`config_*`, `io/`·`plc/`의 `set_*`, `drl/`의 start·stop, `realtime/`의 start·stop·write. 이름만 기록해 두고, 데이터 수집 노드에서는 부르지 않는다.

## 4. 액션

| 액션 | 타입 | 내용 |
|---|---|---|
| `/dsr01/motion/movej_h2r` | `dsr_msgs2/action/MovejH2r` | 관절 이동 (진행 피드백 있음) |
| `/dsr01/motion/movel_h2r` | `dsr_msgs2/action/MovelH2r` | 직선 이동 (진행 피드백 있음) |

실측 때 `/rg6_controller`(`control_msgs/action/GripperCommand`) 액션도 한 번 보였는데, 우리 실행 파일에는 없는 것이라 같은 ROS 망의 다른 장치에서 온 것으로 보인다(확인 안 함).

`JogH2r.action`은 메시지 정의만 있다. 둘 다 **로봇을 움직이는 명령**이라 데이터 수집용이 아니다.

## 5. "100 Hz가 맞나?" 정리

| 무엇 | 주기 | 근거 |
|---|---|---|
| 제어기 ↔ 드라이버 실시간 스트림 | 1 ms (**1 kHz**) | `dsr_hw_interface2.cpp`, real 모드 |
| `controller_manager` 갱신 | **100 Hz** | 설정 `update_rate: 100`, 실측 파라미터 100 |
| `/dsr01/dynamic_joint_states` | **100.0 Hz** | 실측 |
| `/dsr01/joint_states` | **약 110 Hz** (100 + 10 섞임) | 실측 |
| 그리퍼 상태 | **50 Hz** | 실측 |
| `/rt_topic/*` | 100 Hz 설정, **현재 꺼짐** | 실측 파라미터 |
| `/dsr01/error`, `robot_disconnection` | 이벤트 | 일정 주기 없음 |
| `get_*` 서비스 | 평균 1~4 ms, 가끔 ~300 ms | 실측 |

→ **로봇 관절 상태는 실제로 100 Hz가 맞다.** 드라이버가 이 노트북에서 돌아서 Wi-Fi를 거치지 않는다. 다른 PC에서 받으면 다시 재야 한다.

## 6. 드라이버를 켤 때 주의 (소스에서 발견)

- **팀 실행 명령은 `sodreal`** (`~/.bashrc` 단축어). 새 터미널에서 두산 워크스페이스를 `source` 하지 않고 `ros2 launch`를 치면 패키지를 못 찾는다(`sod`로 먼저 불러오기).
- 팀 실행 파일(`m0609_rg2_bringup`)은 모델 m0609, 100 Hz, RG2 그리퍼 드라이버(`192.168.1.1`), RViz까지 같이 띄운다. `rt_host`는 비어 있는데 이 로봇에서는 문제없이 떴다.
- 두산 기본 실행 파일(`dsr_bringup2`)의 기본값은 실습 환경과 다르다: `mode` 기본 `virtual`, `model` 기본 `m1013`, `host` 기본 `127.0.0.1`. 실제 로봇은 `mode:=real model:=m0609 host:=192.168.1.100`처럼 지정해야 한다.
- **`rt_host` 기본값이 `192.168.137.50`이다.** 제어기 버전이 3.0 이상이면 실시간 스트림을 이 주소로 연결한다. 실제 제어기 주소와 다르면 실시간 연결에 실패해 드라이버가 안 뜰 수 있으니 `rt_host:=`도 확인할 것.
- **드라이버는 시작할 때 제어 권한을 강제로 가져오고(`ManageAccessControl(MANAGE_ACCESS_CONTROL_FORCE_REQUEST)`), 대기 상태가 아니면 서보를 켠다(`set_robot_control(CONTROL_SERVO_ON)`)** (`dsr_hw_interface2.cpp`, real 모드). 누가 티칭 펜던트로 수동 조작 중이면 권한을 뺏게 되므로, **수동 조작이 끝나고 알린 뒤에** 켠다. 데이터 확인만 할 때도 마찬가지다.
- 드라이버는 시작할 때 제어기의 "5분 뒤 자동 서보 오프"를 끈다 (`set_auto_servo_off(0, 5.0)`).
- 한 제어기에 여러 PC가 동시에 드라이버를 켜지 않도록 팀과 맞출 것.

## 7. 드라이버를 켠 뒤 확인할 명령 (모두 읽기 전용)

```bash
source /opt/ros/jazzy/setup.bash
source ~/rokey_ws/ws_cobot_pjt/ws_dsr/install/setup.bash
ros2 daemon stop
ros2 topic list -t                                   # 1절 이름 규칙 확인
ros2 service list | grep dsr01 | wc -l               # 서비스 개수
ros2 action list
ros2 param get /dsr01/dsr_controller2 use_rt_topic_pub --no-daemon
ros2 param get /dsr01/dsr_controller2 rt_topic_keys
ros2 topic hz /dsr01/joint_states                    # 100 Hz 확인
ros2 topic hz /rt_topic/external_tcp_force           # 실시간 토픽을 켰다면
ros2 topic echo --once /dsr01/joint_states
time ros2 service call /dsr01/dsr_controller2/aux_control/get_tool_force dsr_msgs2/srv/GetToolForce "{ref: 0}"
```

- `ros2 topic hz`를 파이프(`| grep`)로 넘기면 출력이 안 보일 수 있다 → `PYTHONUNBUFFERED=1`을 붙이거나 파일로 저장한 뒤 본다.
- `ros2 node list`·`topic list`가 비어 나오면 discovery server에서 목록을 받기 전에 끝난 것이다 → `--no-daemon --spin-time 5`를 붙인다.
