#!/usr/bin/env python3
"""공중 회전 시험 (2026-12-14, 사용자 승인). DSR_ROBOT2 함수만, def/class 없음.
지그1 원점 위 CHECK_Z mm(지그 좌표)로 가서 자세 C만 DC도 바꾼 뒤, 날 방향 식 h = A - C + 90 이 +DC만큼 바뀌는지 본다.
(B가 180 근처일 때 툴 +Y축의 위에서 본 각도. 날 = 툴 Y축 가정, 미확인) 3초 멈춘 뒤 원래 C로 되돌린다.
사용: python3 test/rz_turn_test.py [DC, 기본 -30] [CHECK_Z, 기본 30]"""
import os, sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cutter", "logic"))
from positions import JIG1_ORIGIN
DC = float(sys.argv[1]) if len(sys.argv) > 1 else -30.0
CHECK_Z = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0
AIR_Z = 140.0
MOVE_VEL, MOVE_ACC = 30, 60
rclpy.init()
node = rclpy.create_node("rz_turn_test", namespace="dsr01"); DR_init.__dsr__node = node
from DSR_ROBOT2 import wait, get_tcp, get_current_posx, get_current_posj, change_operation_speed, movel, DR_BASE, DR_MV_MOD_REL
from DR_common2 import posx
import DSR_ROBOT2 as dr
import os as _os, sys as _sys   # 12-18 통합: 드라이버 요청 시간 제한·종료 시 멈춤(dsr_guard) — 답 하나가 사라져도 끝없이 멈추지 않게
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "cutter", "logic"))
import safety as _safety
_safety.attach(node)
for cli in (dr._ros2_get_current_tcp, dr._ros2_get_current_posx, dr._ros2_get_current_posj, dr._ros2_change_operation_speed, dr._ros2_movel):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
print("TCP:", get_tcp())
if get_tcp() != "knife_tmp" or abs(DC) > 90 or CHECK_Z < 20:
    print("중단: TCP가 knife_tmp가 아니거나 |DC| > 90 또는 높이 < 20"); rclpy.shutdown(); sys.exit(1)
change_operation_speed(50)
O = JIG1_ORIGIN
cur, _ = get_current_posx(DR_BASE)
r = movel(posx([0, 0, max(AIR_Z - cur[2], 0), 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
if r == 0:
    r = movel(posx([O[0], O[1], AIR_Z] + O[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
if r == 0:
    r = movel(posx([O[0], O[1], O[2] + CHECK_Z] + O[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
p0, _ = get_current_posx(DR_BASE); j0 = get_current_posj()
h0 = p0[3] - p0[5] + 90
print(f"시작 movel {r}: posx {[round(v, 2) for v in p0]}, J6 {j0[5]:.2f}, h = A-C+90 = {h0:.2f}")
if r != 0:
    print("중단: 이동 실패"); rclpy.shutdown(); sys.exit(1)
wait(2.0)
r = movel(posx(list(p0[:5]) + [p0[5] + DC]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
p1, _ = get_current_posx(DR_BASE); j1 = get_current_posj()
h1 = p1[3] - p1[5] + 90
print(f"C {DC:+.0f} 회전 movel {r}: posx {[round(v, 2) for v in p1]}, J6 {j1[5]:.2f} (변화 {j1[5] - j0[5]:+.2f})")
print(f"  h = {h1:.2f} (변화 {(h1 - h0 + 180) % 360 - 180:+.2f}, 식대로면 {-DC:+.0f}), 칼끝 위치 이동 {[round(p1[i] - p0[i], 2) for i in range(3)]}")
print("  → 지금 위에서 볼 때 날이 반시계로 돌았으면 식의 부호가 맞음")
wait(3.0)
r = movel(posx(list(p0)), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
p2, _ = get_current_posx(DR_BASE)
print(f"원래 자세로 복귀 movel {r}: posx {[round(v, 2) for v in p2]}")
rclpy.shutdown()
