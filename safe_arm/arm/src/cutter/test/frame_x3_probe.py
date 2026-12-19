#!/usr/bin/env python3
"""point2(FRAME_X3) 높이를 접촉으로 재고 사용자 좌표계를 다시 등록한 뒤 공중 확인 (2026-12-14). DSR_ROBOT2 함수만, def/class 없음. raw는 승인된 move_stop만.
1) point2 위 공중 → 매트+18mm까지 내려옴 → amovel로 천천히 하강, |Fz| >= CONTACT_N 이면 move_stop (순응 켠 채 amovel은 안 움직여서 접근은 위치 제어)
2) 멈춘 상태에서 task_compliance_ctrl → 1초 → z 읽기 → release_compliance_ctrl → 상승
3) 잰 z가 매트 높이와 ±Z_TOL 안이면 FRAME_X3 z로 쓰고 set_user_cart_coord 등록. 밖이면 (지그 위 등) 등록하지 않고 끝냄
4) 확인: 사용자 좌표 (0,0)/(X끝)/(Y끝) 의 TEST_Z mm 위로 2 → 1 → 3 순서 이동, 도착 위치를 사용자 좌표로 출력
사용: python3 frame_x3_probe.py            (접촉으로 재고 등록)
      python3 frame_x3_probe.py 36.97      (재지 않고 FRAME_X3 z를 이 값으로 등록, 2026-12-14 사용자 지시: 지그를 일부러 매트+5.5mm로 세팅)"""
import sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
from dsr_msgs2.srv import MoveStop
# 2026-12-14 mat_frame.py 2차 결과 (각 점에서 매트까지 내려가 찍은 위치, z는 매트 31.47)
X1 = [227.76, -213.15, 31.47, 2.74, -178.93, 3.1]       # point1 (원점)
X2 = [647.45, -212.66, 31.47, 26.31, -179.26, 26.25]    # point3 (베이스 +X 쪽)
X3 = [225.63, 55.23, 31.47, 23.35, -179.31, 23.56]      # point2 (베이스 +Y 쪽) → z를 접촉으로 잼
MAT_Z = 31.47
AIR_Z = 140.0          # 점 사이 이동 높이
PRE_Z = MAT_Z + 18.0   # 빠르게 내려올 높이 (지그 위 8mm보다 10mm 더 위)
MAX_DESCENT = 22.0     # PRE_Z에서 더 내려갈 수 있는 최대 거리 (매트보다 4mm 아래까지, 그 전에 힘으로 멈춰야 함)
CONTACT_N = 8.0        # 접촉 판정 힘 (cut_force_dsr.py와 같음)
Z_TOL = 3.0            # 잰 z가 매트 높이와 이보다 많이 다르면 등록하지 않음
STX = [3000, 3000, 500, 200, 200, 200]   # 순응 강성 (place_pad.py와 같음)
MOVE_SPEED, OP_SPEED = 60, 35            # 이동 60% (사용자 지시), 접촉 찾기 35% (작업 속도 규칙)
MOVE_VEL, MOVE_ACC, DESC_VEL = 30, 60, 10
Z3_GIVEN = float(sys.argv[1]) if len(sys.argv) > 1 else None
TEST_Z = float(sys.argv[2]) if len(sys.argv) > 2 else 20.0   # 2번째 인자로 바꿈 (2026-12-14 사용자: 2mm)
TEST_Z_OLD = 20.0          # 확인 이동 높이 (사용자 좌표 z, 지그 8mm보다 위)
rclpy.init()
node = rclpy.create_node("frame_x3_probe", namespace="dsr01"); DR_init.__dsr__node = node
from DSR_ROBOT2 import (wait, get_tool, get_tcp, get_current_posx, get_tool_force, set_user_cart_coord, coord_transform, change_operation_speed,
                        movel, amovel, check_motion, check_force_condition, task_compliance_ctrl, release_compliance_ctrl,
                        DR_BASE, DR_AXIS_Z, DR_MV_MOD_REL, DR_QSTOP)
from DR_common2 import posx
import DSR_ROBOT2 as dr
import os as _os, sys as _sys   # 12-18 통합: 드라이버 요청 시간 제한·종료 시 멈춤(dsr_guard) — 답 하나가 사라져도 끝없이 멈추지 않게
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "cutter", "logic"))
import safety as _safety
_safety.attach(node)
stop_cli = node.create_client(MoveStop, "dsr_controller2/motion/move_stop")   # DRL 함수 없음 (승인됨)
for cli in (dr._ros2_get_current_tool, dr._ros2_get_current_tcp, dr._ros2_get_current_posx, dr._ros2_get_tool_force,
            dr._ros2_set_user_cart_coord2, dr._ros2_coord_transform, dr._ros2_change_operation_speed, dr._ros2_movel,
            dr._ros2_check_motion, dr._ros2_check_force_condition, dr._ros2_task_compliance_ctrl, dr._ros2_release_compliance_ctrl, stop_cli):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
print("로봇 서비스 연결 완료, tool/tcp:", get_tool(), get_tcp())
if get_tcp() != "knife_tmp":
    print("중단: TCP가 knife_tmp가 아님 (세 점을 찍은 TCP)"); rclpy.shutdown(); sys.exit(1)
change_operation_speed(MOVE_SPEED)
if Z3_GIVEN is None:
    cur, _ = get_current_posx(DR_BASE)
    r1 = movel(posx([0, 0, max(AIR_Z - cur[2], 0), 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
    r2 = movel(posx([X3[0], X3[1], AIR_Z] + X3[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    r3 = movel(posx([X3[0], X3[1], PRE_Z] + X3[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    p, _ = get_current_posx(DR_BASE)
    print(f"point2 위 z {PRE_Z:.2f}: movel {r1},{r2},{r3}, 도착 {[round(v, 2) for v in p[:3]]}")
    if r1 != 0 or r2 != 0 or r3 != 0 or abs(p[2] - PRE_Z) > 1.0:
        print("중단: 접근 이동 실패"); rclpy.shutdown(); sys.exit(1)
    # 1) 접촉 찾기 (위치 제어 하강 + 힘 정지)
    change_operation_speed(OP_SPEED)
    amovel(posx([0, 0, -MAX_DESCENT, 0, 0, 0]), vel=DESC_VEL, acc=DESC_VEL * 4, ref=DR_BASE, mod=DR_MV_MOD_REL)
    touched = False
    while check_motion() != 0:
        if check_force_condition(DR_AXIS_Z, min=CONTACT_N, ref=DR_BASE) == 0:
            fut = stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP)); rclpy.spin_until_future_complete(node, fut)
            touched = True
            break
    while check_motion() != 0:
        wait(0.01)
    p, _ = get_current_posx(DR_BASE)
    print(f"접촉 {'됨' if touched else '없음'}: z {p[2]:.2f}, 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}")
    z_meas = None
    if touched:
        # 2) 멈춘 상태에서 순응 → 눌린 힘이 풀리며 표면에 맞춰 앉음 → z 읽기
        rc = task_compliance_ctrl(stx=STX, time=0)
        wait(1.0)
        q, _ = get_current_posx(DR_BASE)
        f = get_tool_force(DR_BASE)
        rr = release_compliance_ctrl()
        z_meas = q[2]
        print(f"순응 task_compliance_ctrl {rc} → 1초 뒤 z {q[2]:.2f}, 힘 {[round(v, 1) for v in f[:3]]}, release {rr}")
    change_operation_speed(MOVE_SPEED)
    p, _ = get_current_posx(DR_BASE)
    r = movel(posx([0, 0, AIR_Z - p[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
    print(f"상승 → z {AIR_Z}: movel {r}")
    if z_meas is None or abs(z_meas - MAT_Z) > Z_TOL or r != 0:
        print(f"중단: 접촉 없음 또는 잰 z가 매트 {MAT_Z}와 {Z_TOL}mm 넘게 다름 → 등록하지 않음"); rclpy.shutdown(); sys.exit(1)
else:
    z_meas = Z3_GIVEN
    print(f"FRAME_X3 z를 재지 않고 {z_meas} 사용 (매트 {MAT_Z} + {z_meas - MAT_Z:.2f})")
# 3) 등록
X3m = [X3[0], X3[1], round(z_meas, 2)] + X3[3:]
uf = set_user_cart_coord(x1=posx(X1), x2=posx(X2), x3=posx(X3m), pos=posx(X1))
print("set_user_cart_coord =", uf, " FRAME_X3 z =", X3m[2])
if uf < 101:
    print("중단: 등록 실패"); rclpy.shutdown(); sys.exit(1)
for nm, pt in (("point1", X1), ("point3", X2), ("point2", X3m)):
    print(f"  {nm} 사용자 좌표 = {[round(v, 2) for v in coord_transform(posx(pt), DR_BASE, uf)]}")
# 4) 확인 이동: 사용자 좌표 각 점의 TEST_Z 위 (2 → 1 → 3)
u2 = coord_transform(posx(X3m), DR_BASE, uf); u3 = coord_transform(posx(X2), DR_BASE, uf)
for nm, (ux, uy), ori in (("point2", (u2[0], u2[1]), X3[3:]), ("point1", (0.0, 0.0), X1[3:]), ("point3", (u3[0], u3[1]), X2[3:])):
    b = coord_transform(posx([ux, uy, TEST_Z, 0, 0, 0]), uf, DR_BASE)
    r = movel(posx([b[0], b[1], AIR_Z] + list(ori)), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    r2 = movel(posx([b[0], b[1], b[2] + 20.0] + list(ori)), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)       # 20mm 위까지는 이동 속도
    if r2 == 0:
        r2 = movel(posx([b[0], b[1], b[2]] + list(ori)), vel=DESC_VEL, acc=DESC_VEL * 4, ref=DR_BASE)  # 마지막 20mm는 천천히
    p, _ = get_current_posx(DR_BASE)
    pu = coord_transform(posx(list(p)), DR_BASE, uf)
    print(f"확인 {nm}: 사용자 ({ux:.2f}, {uy:.2f}, {TEST_Z}) → movel {r},{r2}, 도착 사용자 {[round(v, 2) for v in pu[:3]]}, base z {p[2]:.2f}")
    wait(2.0)
    r3 = movel(posx([0, 0, AIR_Z - p[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
    if r != 0 or r2 != 0 or r3 != 0:
        print("중단: 확인 이동 실패"); break
print("FRAME_X1 =", X1); print("FRAME_X2 =", X2); print("FRAME_X3 =", X3m)
rclpy.shutdown()
