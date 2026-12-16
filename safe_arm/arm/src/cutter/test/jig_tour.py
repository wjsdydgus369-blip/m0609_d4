#!/usr/bin/env python3
"""재단 지그 좌표계 등록 + 자재 네 모서리 공중 확인 (2026-12-14 다시 씀). DSR_ROBOT2 함수만, def/class 없음.
좌표계: positions.py의 FRAME_X1~3 축 + 원점 JIG1_ORIGIN 또는 JIG2_ORIGIN → set_user_cart_coord(x1, x2, x3, pos)
1) 등록 뒤 움직이기 전에 검사: 지그 좌표 (0,0,0)을 베이스로 바꿨을 때 원점 값과 1mm 안이어야 함. 아니면 움직이지 않고 끝냄
2) 위로 AIR_Z까지 올라간 뒤 원점 → (W,0) → (W,-H) → (0,-H) → 원점 순서로, 각 점 지그 좌표 z = 확인 높이로 내려가 2초 멈춤
test 폴더로 옮김(2026-12-14 사용자: 위치 확인용 테스트 코드는 test로, 단위 기능 테스트에 씀)
사용: python3 test/jig_tour.py [지그 1|2, 기본 1] [확인 높이 mm(지그 윗면 기준), 기본 30]"""
import sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, __import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)), '..', 'cutter', 'logic'))   # positions.py 위치
from positions import JIG_FRAME_X1 as FRAME_X1, JIG_FRAME_X2 as FRAME_X2, JIG_FRAME_X3 as FRAME_X3, JIG1_ORIGIN, JIG2_ORIGIN, MATERIAL, MAT_X0, MAT_Y0
JIG_NO = int(sys.argv[1]) if len(sys.argv) > 1 else 1
CHECK_Z = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0
ORIGIN = JIG1_ORIGIN if JIG_NO == 1 else JIG2_ORIGIN
W = H = MATERIAL
MX, MY = (MAT_X0, MAT_Y0) if JIG_NO == 1 else (0.0, 0.0)   # 자재 원점의 지그 좌표 (지그1: 지그 중심 원점 기준, 2026-12-15). 지그2는 미정
AIR_Z = 140.0                  # 점 사이 이동 높이 (base z)
MOVE_SPEED = 50                # 이동 속도 비율 % (사용자 규칙)
MOVE_VEL, MOVE_ACC, DESC_VEL = 30, 60, 10
rclpy.init()
node = rclpy.create_node("jig_tour", namespace="dsr01"); DR_init.__dsr__node = node
from DSR_ROBOT2 import (wait, get_tcp, get_tool, get_current_posx, set_user_cart_coord, coord_transform,
                        change_operation_speed, movel, DR_BASE, DR_MV_MOD_REL)
from DR_common2 import posx
import DSR_ROBOT2 as dr
for cli in (dr._ros2_get_current_tool, dr._ros2_get_current_tcp, dr._ros2_get_current_posx, dr._ros2_set_user_cart_coord2,
            dr._ros2_coord_transform, dr._ros2_change_operation_speed, dr._ros2_movel):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
print("로봇 서비스 연결 완료, tool/tcp:", get_tool(), get_tcp())
if get_tcp() != "knife_tmp_legacy" or CHECK_Z < 0.0:
    print("중단: TCP가 knife_tmp가 아니거나 확인 높이가 0 미만(지그 아래)"); rclpy.shutdown(); sys.exit(1)
jig = set_user_cart_coord(x1=posx(FRAME_X1), x2=posx(FRAME_X2), x3=posx(FRAME_X3), pos=posx(ORIGIN))
o = coord_transform(posx([0, 0, 0, 0, 0, 0]), jig, DR_BASE)
print(f"지그{JIG_NO} 좌표계 ID {jig}, 원점 → base {[round(v, 2) for v in o[:3]]} (기대 {ORIGIN[:3]})")
for nm, pt in (("X1", FRAME_X1), ("X2", FRAME_X2), ("X3", FRAME_X3)):
    print(f"  {nm} 지그 좌표 = {[round(v, 2) for v in coord_transform(posx(pt), DR_BASE, jig)[:3]]}")
corner_z = [round(coord_transform(posx([x, y, 0, 0, 0, 0]), jig, DR_BASE)[2], 2) for x, y in ((MX, MY), (MX + W, MY), (MX + W, MY - H), (MX, MY - H))]
print(f"  네 모서리 지그 z 0 → base z {corner_z} (기대 모두 {ORIGIN[2]})")
if jig < 101 or max(abs(o[i] - ORIGIN[i]) for i in range(3)) > 1.0 or max(abs(z - ORIGIN[2]) for z in corner_z) > 0.5:
    print("중단: 원점 또는 모서리 높이가 기대값과 다름 → 움직이지 않음"); rclpy.shutdown(); sys.exit(1)
change_operation_speed(MOVE_SPEED)
cur, _ = get_current_posx(DR_BASE)
r = movel(posx([0, 0, max(AIR_Z - cur[2], 0), 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
print(f"상승 z {AIR_Z}: movel {r}")
for nm, (x, y) in (("지그 중심(지그 원점)", (0, 0)), ("자재 원점", (MX, MY)), ("X끝", (MX + W, MY)), ("대각", (MX + W, MY - H)), ("Y끝", (MX, MY - H)), ("자재 원점", (MX, MY))):
    if r != 0:
        break
    b = coord_transform(posx([x, y, CHECK_Z, 0, 0, 0]), jig, DR_BASE)
    ori = ORIGIN[3:]   # 지그 사진의 자세
    r = movel(posx([b[0], b[1], AIR_Z] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0:
        r = movel(posx([b[0], b[1], b[2] + 20.0] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0:
        r = movel(posx([b[0], b[1], b[2]] + ori), vel=DESC_VEL, acc=DESC_VEL * 4, ref=DR_BASE)   # 마지막 20mm 천천히
    p, _ = get_current_posx(DR_BASE)
    u = coord_transform(posx(list(p)), DR_BASE, jig)
    print(f"{nm} 지그({x:.0f},{y:.0f},{CHECK_Z:.0f}) → movel {r}, 도착 지그 {[round(v, 2) for v in u[:3]]}, base {[round(v, 2) for v in p[:3]]}")
    wait(2.0)
    r2 = movel(posx([0, 0, AIR_Z - p[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
    r = r or r2
print("끝" if r == 0 else f"중단 (movel {r})")
rclpy.shutdown()
