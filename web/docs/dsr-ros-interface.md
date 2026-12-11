# 두산 ROS2 (DSR) 신호 정리 — 데이터 수집용

웹 서버(Flask + ROS 노드)가 로봇 데이터를 DB에 기록하려고 할 때 쓸 수 있는 토픽·서비스·액션과 주기를 정리한다.

> **근거와 한계**
> - 2026-12-11 기준. 이 노트북에 설치된 `doosan-robot2` 소스(`~/rokey_ws/ws_cobot_pjt/ws_dsr/src/doosan-robot2`, 커밋 날짜 2026-08-15)의 **코드와 설정 파일을 읽어서** 정리했다.
> - **실제 로봇에서 측정한 값이 아니다.** 같은 날 로봇 유선 연결(제어기 `192.168.1.100`)은 확인했지만 드라이버가 켜져 있지 않아 토픽이 하나도 없었다.
> - 아래 표의 "확인" 칸: **소스** = 코드·설정에서 확인, **미측정** = 드라이버를 켠 뒤 실제로 재야 함.

## 1. 이름 규칙

`dsr_bringup2` 실행 시 기본 네임스페이스는 `name:=dsr01`, 컨트롤러 노드 이름은 `dsr_controller2`다.

| 종류 | 실제 이름 형태 | 예 |
|---|---|---|
| 서비스·액션 | `/<name>/dsr_controller2/<분류>/<이름>` | `/dsr01/dsr_controller2/system/get_robot_state` |
| 기본 토픽 | `/<name>/<이름>` | `/dsr01/error`, `/dsr01/joint_states` |
| 실시간 토픽 | `/rt_topic/<항목>` (**네임스페이스 없음**) | `/rt_topic/external_tcp_force` |

※ 이름 규칙도 소스 기준이다. 드라이버를 켠 뒤 `ros2 topic list`로 최종 확인해야 한다.

## 2. 토픽 (로봇 → 우리, 구독)

### 2-1. 기본으로 켜져 있는 토픽

| 토픽 | 타입 | 내용 | 주기 | 확인 |
|---|---|---|---|---|
| `/dsr01/joint_states` | `sensor_msgs/JointState` | 관절 6개 각도(rad)·속도 | **100 Hz** (`controller_manager` `update_rate: 100`) | 소스 / 실제 주기 미측정 |
| `/dsr01/error` | `dsr_msgs2/RobotError` | 알람: `level`(1 INFO, 2 WARN, 3 ERROR), `group`(1 시스템, 2 모션, 3 TP, 4 인버터, 5 안전 컨트롤러), `code`, `msg1~3` | **이벤트** (알람이 생길 때만) | 소스 |
| `/dsr01/robot_disconnection` | `dsr_msgs2/RobotDisconnection` | 로봇 연결 끊김 (내용 없는 신호) | **이벤트** | 소스 |

### 2-2. 기본은 꺼져 있는 실시간 토픽 (`/rt_topic/*`)

- 켜는 법: `dsr_controller2/config/dsr_controller2.yaml`
  ```yaml
  use_rt_topic_pub: false   # ← true로 바꿔야 나옴 (현재 false)
  rt_timer_ms: 10           # 10ms = 100 Hz
  rt_topic_keys:            # 내보낼 항목 (현재 actual_joint_position 하나)
    - actual_joint_position
  ```
- 타입은 모두 `std_msgs/Float64MultiArray`(숫자 배열). 항목마다 토픽이 하나씩 생긴다.
- 주기: 설정상 **100 Hz** (`rt_timer_ms: 10`). 확인: 소스 / 실제 주기 미측정.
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

모두 `/dsr01/dsr_controller2/` 아래. **값을 읽기만 하는 서비스(`get_*` 등)는 로봇을 움직이지 않는다.** 응답 속도(초당 몇 번 물을 수 있는지)는 **미측정**이라, 고속 기록에는 2-2 실시간 토픽이 낫다. 팀 세션 참조 노트에도 "서비스 응답 속도 미확인"으로 되어 있다.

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
| `/dsr01/dsr_controller2/motion/movej_h2r` | `dsr_msgs2/action/MovejH2r` | 관절 이동 (진행 피드백 있음) |
| `/dsr01/dsr_controller2/motion/movel_h2r` | `dsr_msgs2/action/MovelH2r` | 직선 이동 (진행 피드백 있음) |

`JogH2r.action`은 메시지 정의만 있다. 둘 다 **로봇을 움직이는 명령**이라 데이터 수집용이 아니다.

## 5. "100 Hz가 맞나?" 정리

| 무엇 | 주기 | 근거 |
|---|---|---|
| 제어기 ↔ 드라이버 실시간 스트림 | 1 ms (**1 kHz**) | `dsr_hw_interface2.cpp`, real 모드 |
| `controller_manager` 갱신 → `/dsr01/joint_states` | **100 Hz** | `dsr_controller2.yaml` `update_rate: 100` |
| `/rt_topic/*` | **100 Hz** (켰을 때) | `rt_timer_ms: 10` |
| `/dsr01/error`, `robot_disconnection` | 이벤트 | 일정 주기 없음 |
| `get_*` 서비스 | **미측정** | 응답 시간을 재 봐야 함 |

→ **설정값은 100 Hz가 맞다.** 다만 Wi-Fi·discovery server를 거쳐 이 노트북까지 실제로 100 Hz로 오는지는 재 봐야 한다.

## 6. 드라이버를 켤 때 주의 (소스에서 발견)

- 기본값이 실습 환경과 다르다: `mode` 기본 `virtual`, `model` 기본 `m1013`, `host` 기본 `127.0.0.1`. 실제 로봇은 `mode:=real model:=m0609 host:=192.168.1.100`처럼 지정해야 한다.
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
ros2 param get /dsr01/dsr_controller2 use_rt_topic_pub
ros2 param get /dsr01/dsr_controller2 rt_topic_keys
ros2 topic hz /dsr01/joint_states                    # 100 Hz 확인
ros2 topic hz /rt_topic/external_tcp_force           # 실시간 토픽을 켰다면
ros2 topic echo --once /dsr01/joint_states
time ros2 service call /dsr01/dsr_controller2/aux_control/get_tool_force dsr_msgs2/srv/GetToolForce "{ref: 0}"
```

결과는 이 문서의 "미측정" 칸을 채우고 `proceed.md`에 남긴다.
