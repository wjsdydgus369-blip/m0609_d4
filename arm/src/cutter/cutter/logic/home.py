"""홈 후퇴 (./safe_arm.sh home). 2026-12-17 웹 요청 '작업 재개 ① 홈 후퇴'. 로봇 동작은 DSR_ROBOT2 함수로만 한다.

순서 (사용자 12-17: z로 천천히 든 뒤 홈으로도 천천히)
  1. 드라이버 서비스를 HOME_SRV_WAIT_S초만 기다린다(안 보이면 움직이지 않고 끝냄 → 드라이버를 켠 순간 움직이는 일 없음)
  2. 확인: 홈 자세(positions.HOME_POSJ)가 정해져 있는지, 로봇이 대기 상태(1)인지, TCP가 커터칼(knife_tmp)·흡착 그리퍼(GripperDA_v2)인지
     (TCP가 비어 있으면 공구 끝 높이를 모름 → 움직이지 않음. 비상정지 뒤 TCP가 비면 TP에서 고른 뒤 다시)
  3. 지금 자세 그대로 베이스 z를 AIR_Z까지 HOME_LIFT_VEL로 든다(이미 높으면 건너뜀). 칼이 판에 꽂혀 있어도 곧게 위로 뺀다
  4. HOME_J_VEL로 관절 이동해 홈 자세로 → 관절마다 HOME_J_TOL 안인지 확인
종료 코드: 0 = 홈 도착, 1 = 움직이기 전 중단(홈 미정·연결·상태·TCP), 2 = 이동 실패(들기·홈 이동·도착 확인)
마지막 줄 = 결과 한 줄(웹이 메시지로 보여 줌). 킥백 잠금(logs/kickback_lock.json)이 있어도 홈 후퇴는 한다(잠금은 그대로 둔다).
SIGTERM 처리 없음: 비상정지로 이 스크립트가 끝나면 그 자리에 멈춘다(웹이 move_stop을 먼저 보냄)."""
import os, sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # 같은 logic 폴더의 모듈
from positions import HOME_POSJ
from params import (TCP_NAME, PAD_TCP_NAME, AIR_Z, MOVE_SPEED, HOME_LIFT_VEL, HOME_LIFT_ACC, HOME_J_VEL, HOME_J_ACC, HOME_J_TOL,
                    HOME_SRV_WAIT_S, FIRST_CALL_WAIT_S, FIRST_CALL_TIMEOUT_S, FIRST_CALL_TRIES)

if HOME_POSJ is None or len(HOME_POSJ) != 6:
    print("중단: 홈 자세가 정해지지 않음(positions.HOME_POSJ) → 움직이지 않음"); sys.exit(1)

rclpy.init()
node = rclpy.create_node("home", namespace="dsr01"); DR_init.__dsr__node = node
import DSR_ROBOT2 as dr
from dsr_msgs2.srv import GetRobotState
from DSR_ROBOT2 import (get_robot_state, get_tcp, get_current_posx, get_current_posj, change_operation_speed, movel, movej, wait,
                        DR_BASE, DR_MV_MOD_REL)
from DR_common2 import posx, posj
import safety
safety.attach(node)   # 12-18: 요청 시간 제한(dsr_guard)·Ctrl+C/SIGTERM이면 정지

T0 = time.monotonic()
for cli in (dr._ros2_get_robot_state, dr._ros2_get_current_tcp, dr._ros2_get_current_posx, dr._ros2_get_current_posj,
            dr._ros2_change_operation_speed, dr._ros2_movel, dr._ros2_movej):
    if not cli.wait_for_service(timeout_sec=max(0.1, HOME_SRV_WAIT_S - (time.monotonic() - T0))):
        print(f"중단: 드라이버 서비스가 {HOME_SRV_WAIT_S:g}초 안에 안 보임({cli.srv_name}) → 드라이버를 확인한 뒤 다시. 움직이지 않음")
        rclpy.shutdown(); sys.exit(1)
wait(FIRST_CALL_WAIT_S)   # 새 프로그램의 첫 요청 답이 가끔 안 오는 것 줄이기(safety.connect와 같은 이유)

# 12-18 사용자 승인: 첫 요청은 서비스를 직접 불러 시간 제한을 둔다(safety.connect와 같은 방식). 답이 없으면 다시 보내고, 끝내 없으면 움직이지 않고 끝냄
for _k in range(FIRST_CALL_TRIES):
    _fut = dr._ros2_get_robot_state.call_async(GetRobotState.Request())
    rclpy.spin_until_future_complete(node, _fut, timeout_sec=FIRST_CALL_TIMEOUT_S)
    if _fut.done() and _fut.result() is not None:
        break
    print(f"  첫 요청(로봇 상태 읽기) 답 없음 {_k + 1}/{FIRST_CALL_TRIES} ({FIRST_CALL_TIMEOUT_S:g}초) → 다시 보냄", flush=True)
else:
    print("중단: 드라이버가 답하지 않음 → 움직이지 않음. 다시 실행하거나 드라이버를 확인"); rclpy.shutdown(); sys.exit(1)
st, tcp = get_robot_state(), get_tcp()
p0, _ = get_current_posx(DR_BASE)
j0 = get_current_posj()
print(f"홈 후퇴 시작: 상태 {st}, TCP {tcp!r}, 위치 {[round(v, 2) for v in p0[:3]]}, 관절 {[round(v, 2) for v in j0]}")
print(f"  홈 자세 관절 {HOME_POSJ}" + (" (킥백 잠금 있음 — 홈 후퇴는 하고 잠금은 그대로 둠)"
                                     if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "kickback_lock.json")) else ""))
if st != 1:
    print(f"중단: 로봇이 대기 상태(1)가 아님(지금 {st}) → TP에서 상태를 푼 뒤 다시. 움직이지 않음"); rclpy.shutdown(); sys.exit(1)
if tcp not in (TCP_NAME, PAD_TCP_NAME):
    print(f"중단: TCP {tcp!r}로는 공구 끝 높이를 모름({TCP_NAME} 또는 {PAD_TCP_NAME}이어야 함) → TP에서 TCP를 고른 뒤 다시. 움직이지 않음")
    rclpy.shutdown(); sys.exit(1)

change_operation_speed(MOVE_SPEED)   # 속도 비율을 100%로(앞 실행이 접촉 찾기 35%로 남겼을 수 있음) → 아래 속도 값이 그대로
dz = max(AIR_Z - p0[2], 0.0)
if dz > 0.0:
    r = movel(posx([0, 0, dz, 0, 0, 0]), vel=HOME_LIFT_VEL, acc=HOME_LIFT_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
    p, _ = get_current_posx(DR_BASE)
    print(f"  들기: z {p0[2]:.2f} → {p[2]:.2f} (목표 {AIR_Z:g}, {HOME_LIFT_VEL[0]:g}mm/s), movel {r}")
    if r != 0:
        print(f"중단: z를 드는 이동 실패(movel {r}) → 그 자리에 멈춤"); rclpy.shutdown(); sys.exit(2)
else:
    print(f"  들기: 이미 z {p0[2]:.2f} ≥ {AIR_Z:g} → 건너뜀")
r = movej(posj(HOME_POSJ), vel=HOME_J_VEL, acc=HOME_J_ACC)
j = get_current_posj()
diff = max(abs(a - b) for a, b in zip(j, HOME_POSJ))
print(f"  홈 이동: movej {r} ({HOME_J_VEL:g}deg/s), 관절 {[round(v, 2) for v in j]}, 홈과 최대 차이 {diff:.2f}도")
if r != 0:
    print(f"중단: 홈으로 가는 관절 이동 실패(movej {r})"); rclpy.shutdown(); sys.exit(2)
if diff > HOME_J_TOL:
    print(f"중단: 홈 자세와 {diff:.2f}도 다름(허용 {HOME_J_TOL:g}도)"); rclpy.shutdown(); sys.exit(2)
print(f"홈 도착 ({time.monotonic() - T0:.1f}초)")
rclpy.shutdown()
sys.exit(0)
