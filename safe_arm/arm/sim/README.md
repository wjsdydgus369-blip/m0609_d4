# 가짜 로봇 (sim) — 2026-12-18

실제 로봇·ROS 없이 `safe_arm` 스크립트(line_cut, auto_process, home 등)를 그대로 돌려 흐름을 확인합니다.
`PYTHONPATH`에 이 폴더를 넣으면 `rclpy`·`DSR_ROBOT2`·`DR_init`·`DR_common2`·`dsr_msgs2`가 가짜로 바뀝니다.

```bash
bash safe_arm/arm/sim/run_tests.sh          # 시험 15가지 (2분 정도)
# 하나만:
cd safe_arm/arm/src/cutter/cutter/logic
PYTHONPATH=../../../../sim SIM_SPEED=20 python3 line_cut.py 60 0 60 150 --hmi --batch=t1
```

**통과 = 흐름이 맞다는 뜻입니다. 실기 확인이 아닙니다.** 역기구학·충돌·실제 힘 잡음·칼날 휨·자재 밀림은 흉내 내지 않습니다.

## 흉내 내는 것
- 위치(이동 시간 동안 이어짐, `SIM_SPEED`배 빠르게), 6축(C 변화만큼), 사용자 좌표계(수평 지그), TCP·공구 이름·모드(자동 모드면 set_tool 거절), 그리퍼 출력, move_stop
- 힘: 공중 Fz 4N, 매트(지그 z `SIM_MAT_Z`=4.0, 25N/mm), 자재(두께 `SIM_THICK`=5, 판 150×150 안), 자재 안에서 끌면 저항 F = `SIM_K`·깊이^`SIM_A` (기본 2.0·0.29 = 12-17 폼보드)
- 흡착 그리퍼 TCP면 PAD_SURFACE_Z 평면에 닿음
- 실제 DSR_ROBOT2처럼 함수마다 `call_async` → 시간 제한 없는 `spin_until_future_complete` → `dsr_guard`가 실제와 같은 길로 시험됨
- 상태는 `SIM_STATE`(기본 /tmp/m0609_sim_state.json)에 남아 auto_process → line_cut으로 이어짐

## 환경 변수
| 이름 | 기본 | 뜻 |
|---|---|---|
| `SIM_SPEED` | 20 | 시간을 몇 배 빠르게 |
| `SIM_DROP` | 0 | 모든 요청을 이 확률로 잃음 (예 0.02) |
| `SIM_DROP_KIND` | mix | request(요청이 안 감) / reply(처리는 됐는데 답만 사라짐) / mix(반반) |
| `SIM_DROP_FIRST` | | `move_line:3,get_robot_state:1` = 그 서비스 처음 N번 잃음 |
| `SIM_HANG` | | `get_tool_force` = 그 서비스는 늘 답 없음 |
| `SIM_HANG_S` | 30 | 시간 제한 없는 요청이 이만큼 답을 못 받으면 "영원히 멈춤"으로 보고 종료 99 (DSR_GUARD=0 비교용) |
| `SIM_DO1`, `SIM_DO2` | 1, 0 | 처음 그리퍼 출력 (1/0 = 커터칼 쥠) |
| `SIM_TCP` | knife_tmp | 처음 TCP |
| `SIM_NO_MATERIAL` | | 1 = 판 없음(판 들림 흉내) |
| `SIM_K`, `SIM_A`, `SIM_MAT_Z`, `SIM_THICK` | 2.0, 0.29, 4.0, 5.0 | 힘 모델 |

응답 잃음 시험은 `SIM_SPEED`를 4~8로: 기다리는 0.15초가 가짜 시간으로는 몇 배 늘어나 칼이 실제보다 멀리 가기 때문입니다.
