#!/usr/bin/env python3
"""커팅매트 사용자 좌표계 다시 따기 (2026-12-14). DSR_ROBOT2 함수만 사용, def/class 없음.
TP에서 찍은 세 점(공중, z 약 132)을 point2 → point1 → point3 순서로 직선 이동하며 도착 위치를 읽고,
z만 매트 높이(MAT_Z, 그리퍼를 닫고 내려 바닥에 닿은 값)로 바꿔 set_user_cart_coord로 등록한다.
좌표계: 원점 point1, +X = point3 쪽(베이스 +X), +Y 쪽 = point2(베이스 +Y). 4차 측정(12-11)과 같은 규칙.
2차(2026-12-14 사용자 지시): 각 점에서 실제로 매트 높이까지 내려가 찍는다. 목표 z = MAT_Z, point2는 지그가 있어 MAT_Z + 8.
  점 위 공중(사진 z)으로 이동 → amovel로 목표 z까지 수직 하강, 힘이 TOUCH_STOP_N을 넘으면 move_stop(승인된 raw) → 2초 → 도착 위치 기록 → 다시 공중으로.
  등록은 도착 x,y + z는 세 점 모두 MAT_Z (point2만 +8을 넣으면 좌표계 평면이 약 1.7도 기울기 때문)
사용: python3 mat_frame.py [속도 비율 %, 기본 60]"""
import sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
# TP 사진(2026-12-14 16:02~16:09, 표시 좌표계 BASE) 값. P = 태스크 좌표, J = 같은 화면의 관절 각도
P1, J1 = [227.81, -213.20, 131.84, 3.11, -178.94, 3.47], [-41.92, -6.90, 109.20, -0.77, 78.45, -41.26]    # point1 (원점)
P2, J2 = [225.68, 55.24, 131.99, 23.42, -179.32, 23.63], [14.84, -17.24, 117.06, -0.08, 80.85, 15.20]     # point2 (베이스 +Y 쪽)
P3, J3 = [647.51, -212.67, 132.37, 26.98, -179.27, 26.91], [-17.54, 51.67, 26.56, -0.69, 102.29, -17.68]  # point3 (베이스 +X 쪽)
P2_UP = 8.0                   # 2026-12-14 사용자 지시: point2는 사진 위치보다 z 8mm 위로 이동
P2_GO = [P2[0], P2[1], P2[2] + P2_UP, P2[3], P2[4], P2[5]]
MAT_Z = 31.47                 # height 사진: 그리퍼 닫고 내려 매트에 닿았을 때 z
MOVE_VEL, MOVE_ACC = 30, 60   # cut_force_dsr.py와 같음 (속도 비율이 곱해짐)
SPEED = int(sys.argv[1]) if len(sys.argv) > 1 else 60   # 2026-12-14 사용자 지정 60%
TOUCH_Z = {"point1": 31.47, "point2": 31.47 + 8.0, "point3": 31.47}   # 내려가 찍는 높이 (height.jpg z, point2는 지그 때문에 +8)
DESC_VEL = 10.0               # 하강 속도 mm/s (속도 비율이 곱해짐)
TOUCH_STOP_N = 15.0           # 하강 중 이 힘을 넘으면 즉시 정지 (예상보다 먼저 닿음)
HOLD = 2.0                    # 각 점에서 눈으로 확인할 시간 s
rclpy.init()
node = rclpy.create_node("mat_frame", namespace="dsr01"); DR_init.__dsr__node = node
from DSR_ROBOT2 import (wait, get_tcp, get_tool, get_robot_state, get_current_posx, get_tool_force, fkin, set_user_cart_coord, coord_transform,
                        change_operation_speed, movel, amovel, check_motion, check_force_condition,
                        DR_BASE, DR_AXIS_Z, DR_MV_MOD_REL, DR_QSTOP)
from dsr_msgs2.srv import MoveStop
from DR_common2 import posx, posj
import DSR_ROBOT2 as dr
import os as _os, sys as _sys   # 12-18 통합: 드라이버 요청 시간 제한·종료 시 멈춤(dsr_guard) — 답 하나가 사라져도 끝없이 멈추지 않게
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "cutter", "logic"))
import safety as _safety
_safety.attach(node)
stop_cli = node.create_client(MoveStop, "dsr_controller2/motion/move_stop")   # DRL 함수 없음 (승인됨)
# 서비스 연결 대기 (연결 전에 보낸 요청은 유실되어 영원히 멈춘다)
for cli in (dr._ros2_get_current_tool, dr._ros2_get_current_tcp, dr._ros2_get_robot_state, dr._ros2_get_current_posx,
            dr._ros2_fkin, dr._ros2_set_user_cart_coord2, dr._ros2_coord_transform, dr._ros2_change_operation_speed, dr._ros2_movel,
            dr._ros2_check_motion, dr._ros2_check_force_condition, dr._ros2_get_tool_force, stop_cli):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
print("로봇 서비스 연결 완료")
print("tool/tcp:", get_tool(), get_tcp(), "state:", get_robot_state())
# 안전 확인: 지금 선택된 TCP가 사진을 찍을 때의 TCP와 같은지. 사진의 관절 각도를 fkin에 넣어 사진의 좌표와 비교한다.
# TCP가 다르면 같은 좌표로 가도 그리퍼 끝이 다른 곳(더 낮은 곳)으로 가므로 움직이지 않고 끝낸다.
ok = True
for nm, pt, jt in (("point1", P1, J1), ("point2", P2, J2), ("point3", P3, J3)):
    f = fkin(posj(jt), DR_BASE)
    d = [round(f[i] - pt[i], 2) for i in range(3)]
    print(f"{nm} fkin {[round(v, 2) for v in f[:3]]} - 사진 {pt[:3]} = {d}")
    if max(abs(v) for v in d) > 2.0:
        ok = False
if not ok:
    print("중단: 지금 TCP로 계산한 위치가 사진과 2mm 넘게 다름 → TP에서 사진 찍을 때의 TCP를 선택"); rclpy.shutdown(); sys.exit(1)
cur, _ = get_current_posx(DR_BASE)
print("현재 base:", [round(v, 2) for v in cur])
r = change_operation_speed(SPEED)
print(f"change_operation_speed({SPEED}) = {r}")
if r != 0:
    print("중단: 속도 비율 설정 실패"); rclpy.shutdown(); sys.exit(1)
if cur[2] < P2_GO[2]:   # 세 점 높이보다 낮으면(예: 매트에 닿은 상태) 먼저 수직으로 올린다
    r = movel(posx([0, 0, P2_GO[2] - cur[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
    p, _ = get_current_posx(DR_BASE)
    print(f"수직 상승 → z {P2_GO[2]}: movel {r}, 도착 {[round(v, 2) for v in p[:3]]}")
    if r != 0 or abs(p[2] - P2_GO[2]) > 1.0:
        print("중단: 상승 실패"); rclpy.shutdown(); sys.exit(1)
got = {}
for nm, pt in (("point2", P2_GO), ("point1", P1), ("point3", P3)):   # 사용자 지정 순서 2 → 1 → 3
    r = movel(posx(pt), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    p, _ = get_current_posx(DR_BASE)
    print(f"{nm} 목표 {pt[:3]} → movel {r}, 도착 {[round(v, 2) for v in p]}")
    if r != 0 or max(abs(p[i] - pt[i]) for i in range(3)) > 1.0:   # 정지(move_stop)로 중간에 멈춘 경우도 여기서 끝낸다
        print("중단: 도착 위치가 목표와 1mm 넘게 다름"); rclpy.shutdown(); sys.exit(1)
    # 수직 하강: 목표 z까지 amovel, 힘이 크면 정지
    amovel(posx([0, 0, TOUCH_Z[nm] - p[2], 0, 0, 0]), vel=DESC_VEL, acc=DESC_VEL * 4, ref=DR_BASE, mod=DR_MV_MOD_REL)
    hit = False
    while check_motion() != 0:
        if check_force_condition(DR_AXIS_Z, min=TOUCH_STOP_N, ref=DR_BASE) == 0:
            fut = stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP)); rclpy.spin_until_future_complete(node, fut)
            hit = True
            break
    while check_motion() != 0:
        wait(0.01)
    wait(HOLD)
    q, _ = get_current_posx(DR_BASE)
    print(f"   하강 목표 z {TOUCH_Z[nm]:.2f} → 도착 {[round(v, 2) for v in q[:3]]}, 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}{'  ← 힘 초과로 정지' if hit else ''}")
    got[nm] = [q[0], q[1], MAT_Z, q[3], q[4], q[5]]   # 내려간 위치의 x,y, z는 매트 높이
    r = movel(posx([0, 0, pt[2] - q[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
    print(f"   상승 → z {pt[2]:.2f}: movel {r}")
    if hit or r != 0 or abs(q[2] - TOUCH_Z[nm]) > 1.0:
        print("중단: 예상보다 먼저 닿았거나 목표 높이에 못 감 / 상승 실패"); rclpy.shutdown(); sys.exit(1)
uf = set_user_cart_coord(x1=posx(got["point1"]), x2=posx(got["point3"]), x3=posx(got["point2"]), pos=posx(got["point1"]))
print("set_user_cart_coord =", uf)
if uf < 101:
    print("중단: 사용자 좌표계 등록 실패"); rclpy.shutdown(); sys.exit(1)
for nm in ("point1", "point3", "point2"):
    print(f"  {nm} 사용자 좌표 = {[round(v, 2) for v in coord_transform(posx(got[nm]), DR_BASE, uf)]}")
p, _ = get_current_posx(DR_BASE)
print(f"  현재 위치(공중) 사용자 좌표 = {[round(v, 2) for v in coord_transform(posx(list(p)), DR_BASE, uf)]}  ← z가 +100쯤이어야 정상")
print("cut_force_dsr.py에 넣을 값:")
print("FRAME_X1 =", [round(v, 2) for v in got["point1"]], "  # point1 (원점)")
print("FRAME_X2 =", [round(v, 2) for v in got["point3"]], "  # point3 (베이스 +X 쪽)")
print("FRAME_X3 =", [round(v, 2) for v in got["point2"]], "  # point2 (베이스 +Y 쪽)")
rclpy.shutdown()
