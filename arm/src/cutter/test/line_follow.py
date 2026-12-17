#!/usr/bin/env python3
"""UI에서 찍은 선을 공중에서 따라가기 (2026-12-14). DSR_ROBOT2 함수만, def/class 없음. 자르지 않는다(지그 윗면 H mm 위).
입력은 자재 좌표(원점 = 자재 왼쪽 위 모서리 material_point, 자재는 +X, -Y 쪽). 팀 HMI 화면 좌표 (sx, sy)는 (sx, -sy).
지그 좌표계 원점은 왼쪽 위 지그 중심(jig_custom, 2026-12-15), 자재 원점은 지그 좌표 (MAT_X0, MAT_Y0).
칼날 방향은 팀원 web/blade_direction.py와 같은 약속(화면 ↓ = 0도, 시계 +, 기준 = 관절 (0,0,90,0,90,0))을 DRL 값으로 계산한다 (2026-12-15 전환).
  공구 x축의 평면 방향 yaw = atan2(sa·cb·cc + ca·sc, ca·cb·cc − sa·sc)  (posx a,b,c = ZYZ, get_current_posx)
  기준 yaw는 fkin(기준 관절)로 구한다. 방향 = −wrap(yaw − 기준 yaw). 칼이 45도 넘게 누우면(−cos b < 0.7) 중단.
  팀원 계산과 비교: 무작위 자세 1188개 최대 차 2.3e-13도, TP 실측 2쌍 차 0.11·0.14도 (TP 표시 반올림)
  목표 방향 = atan2(dx, dy) [시계 +]  (기준 자세 = 지그 +Y(화면 ↑)로 긋는 자세에서 화살표 ↓ = 0)
  돌릴 양 rot = wrap(목표 - 지금 방향)  →  C_new = C + rot  (2026-12-14 공중 시험: C -30 → 반시계 30 = 시계 -30, J6 -30)
순서: 지그 좌표계 등록·검사 → 상승 → 시작점 위 → 공중 회전 → 방향 검사(1도) → H까지 하강 → 선 따라가기 → 상승
사용: python3 test/line_follow.py x1 y1 x2 y2 [H=5] [OVERRUN=positions.OVERRUN]
끝점 연장(2026-12-15): 끝점을 선 방향으로 OVERRUN mm 더 간다(칼날이 비스듬해 끝이 덜 잘리는 것 보정). 0~OVERRUN_MAX만 허용"""
import math, os, sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cutter", "logic"))
from positions import JIG_FRAME_X1, JIG_FRAME_X2, JIG_FRAME_X3, JIG1_ORIGIN, MATERIAL, OVERRUN, OVERRUN_MAX, MAT_X0, MAT_Y0, LEAD_IN
from materials import CURRENT, MATERIALS
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
OPT = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
MAT = MATERIALS.get(OPT.get("material", CURRENT))
if MAT is None:
    print(f"중단: 소재 '{OPT['material']}'가 materials.py에 없음"); sys.exit(1)
MAT_W, MAT_H = MAT.get("w", MATERIAL), MAT.get("h", MATERIAL)   # 자재 크기 (--material=이름, 없으면 CURRENT)
X1, Y1, X2, Y2 = (float(v) for v in ARGS[0:4])
H = float(ARGS[4]) if len(ARGS) > 4 else 5.0
OV = float(ARGS[5]) if len(ARGS) > 5 else OVERRUN   # 끝점 연장 mm (positions.OVERRUN)
AIR_Z = 140.0
MOVE_SPEED, OP_SPEED = 50, 35          # 이동 50%, 작업 35% (사용자 규칙)
MOVE_VEL, MOVE_ACC, DESC_VEL, LINE_VEL = 30, 60, 10, 30
J6_LIMIT = 350.0                       # M0609 6축 ±360 (미확인) 보다 10도 안쪽
HOME_J = [0.0, 0.0, 90.0, 0.0, 90.0, 0.0]   # 칼날 방향 0도 기준 관절 (팀원 blade_direction.py HOME_DEG와 같음)
MIN_DOWN = 0.7                         # 공구 z축 아래 성분 −cos(b) 최소 (팀원 MIN_DOWNWARD와 같음)
if not (all(0 <= v <= MAT_W for v in (X1, X2)) and all(-MAT_H <= v <= 0 for v in (Y1, Y2))) or (X1, Y1) == (X2, Y2) or H < 2:
    print("중단: 점이 자재 밖이거나 두 점이 같거나 높이 2mm 미만"); sys.exit(1)
if not 0 <= OV <= OVERRUN_MAX:
    print(f"중단: 끝점 연장 {OV:g}mm가 0~{OVERRUN_MAX:g} 밖"); sys.exit(1)
L = math.hypot(X2 - X1, Y2 - Y1)
XE, YE = X2 + OV * (X2 - X1) / L, Y2 + OV * (Y2 - Y1) / L   # 연장한 끝점 (자재 좌표, 선 방향으로 OV mm)
XS, YS = X1 - LEAD_IN * (X2 - X1) / L, Y1 - LEAD_IN * (Y2 - Y1) / L   # 처음 내리는 위치 (자재 좌표, 선 반대 방향으로 LEAD_IN mm)
rclpy.init()
node = rclpy.create_node("line_follow", namespace="dsr01"); DR_init.__dsr__node = node
from DSR_ROBOT2 import (get_tcp, get_current_posx, get_current_posj, set_user_cart_coord, coord_transform, fkin,
                        change_operation_speed, movel, wait, DR_BASE, DR_MV_MOD_REL)
from DR_common2 import posx, posj
import DSR_ROBOT2 as dr
import frame   # 자재 좌표 보정 fix/unfix (제안 17-1, 계산만)
for cli in (dr._ros2_get_current_tcp, dr._ros2_get_current_posx, dr._ros2_get_current_posj, dr._ros2_set_user_cart_coord2,
            dr._ros2_coord_transform, dr._ros2_fkin, dr._ros2_change_operation_speed, dr._ros2_movel):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
if get_tcp() != "knife_tmp":
    print("중단: TCP가 knife_tmp가 아님"); rclpy.shutdown(); sys.exit(1)
jig = set_user_cart_coord(x1=posx(JIG_FRAME_X1), x2=posx(JIG_FRAME_X2), x3=posx(JIG_FRAME_X3), pos=posx(JIG1_ORIGIN))
o = coord_transform(posx([0, 0, 0, 0, 0, 0]), jig, DR_BASE)
if jig < 101 or max(abs(o[i] - JIG1_ORIGIN[i]) for i in range(3)) > 1.0:
    print("중단: 지그 좌표계 등록 이상", jig, list(o[:3])); rclpy.shutdown(); sys.exit(1)
hk = fkin(posj(HOME_J), DR_BASE)
if isinstance(hk, int):
    print("중단: fkin 실패"); rclpy.shutdown(); sys.exit(1)
ha, hb, hc = (math.radians(v) for v in hk[3:6])
home_yaw = math.degrees(math.atan2(math.sin(ha) * math.cos(hb) * math.cos(hc) + math.cos(ha) * math.sin(hc), math.cos(ha) * math.cos(hb) * math.cos(hc) - math.sin(ha) * math.sin(hc)))
# 2026-12-15: 입력 (x, y)는 자재 원점 기준 → 지그 좌표 = (MAT_X0 + x, MAT_Y0 + y). 지그 원점 = 왼쪽 위 지그 중심
FS, FE = frame.fix(XS, YS), frame.fix(XE, YE)   # 보정 좌표 (보정 없으면 그대로)
b1 = coord_transform(posx([MAT_X0 + FS[0], MAT_Y0 + FS[1], H, 0, 0, 0]), jig, DR_BASE)   # 처음 내리는 위치 (시작점에서 LEAD_IN 앞)
b2 = coord_transform(posx([MAT_X0 + FE[0], MAT_Y0 + FE[1], H, 0, 0, 0]), jig, DR_BASE)   # 연장한 끝점으로 간다
phi = math.degrees(math.atan2(JIG_FRAME_X2[1] - JIG_FRAME_X1[1], JIG_FRAME_X2[0] - JIG_FRAME_X1[0]))   # 지그 X축이 베이스 X축에서 돈 각(반시계 +)
F1, F2 = frame.fix(X1, Y1), frame.fix(X2, Y2)
target = math.degrees(math.atan2(F2[0] - F1[0], F2[1] - F1[1])) - phi   # 보정한 두 점으로
print(f"STAGE 준비: 자재 ({X1:g},{Y1:g})→({X2:g},{Y2:g}) [지그 원점 기준 +({MAT_X0:.2f},{MAT_Y0:.2f})] 높이 {H:g}, 좌표계 ID {jig}, 목표 칼날 방향 {target:.1f}도(↓=0, 시계 +)")
print(f"  시작점 앞당김 {LEAD_IN:g}mm: 처음 내리는 위치 자재 ({XS:.2f},{YS:.2f}), 지그 ({MAT_X0 + FS[0]:.2f},{MAT_Y0 + FS[1]:.2f}), 베이스 {[round(v, 2) for v in b1[:3]]}")
print(f"  끝점 연장 {OV:g}mm: 선 길이 {L:.2f} → {L + OV:.2f}, 연장 끝점 자재 ({XE:.2f},{YE:.2f}), 베이스 {[round(v, 2) for v in b2[:3]]}")
change_operation_speed(MOVE_SPEED)
cur, _ = get_current_posx(DR_BASE)
r = movel(posx([0, 0, max(AIR_Z - cur[2], 0), 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
if r == 0:
    cur, _ = get_current_posx(DR_BASE)
    r = movel(posx([b1[0], b1[1], AIR_Z] + list(cur[3:])), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)   # 자세는 그대로 두고 시작점 위로
if r != 0:
    print("중단: 시작점 위 이동 실패", r); rclpy.shutdown(); sys.exit(1)
p, _ = get_current_posx(DR_BASE); j = get_current_posj()
pa, pb, pc = (math.radians(v) for v in p[3:6])
now = None if -math.cos(pb) < MIN_DOWN else -((math.degrees(math.atan2(math.sin(pa) * math.cos(pb) * math.cos(pc) + math.cos(pa) * math.sin(pc), math.cos(pa) * math.cos(pb) * math.cos(pc) - math.sin(pa) * math.sin(pc))) - home_yaw + 180.0) % 360.0 - 180.0)
if now is None:
    print("중단: 칼날 방향을 계산할 수 없음(칼이 누움)"); rclpy.shutdown(); sys.exit(1)
rot0 = (target - now + 180.0) % 360.0 - 180.0
# 돌릴 방향 고르기 (2026-12-15): rot0, rot0-360, rot0+360은 칼날이 같은 방향이 된다.
#   돌린 뒤 J6가 ±J6_LIMIT 안인 것만 남기고, 회전량이 작은 것 → (180도 근처처럼 거의 같으면) J6가 0에 가까워지는 것
#   (정반대 회전을 늘 -180으로 골라 J6가 한쪽으로 쌓여 한계를 넘던 문제, 12-15 로그 008~010)
cands = sorted((round(abs(c)), abs(j[5] + c), c) for c in (rot0, rot0 - 360.0, rot0 + 360.0) if abs(j[5] + c) <= J6_LIMIT)   # (회전량, |돌린 뒤 J6|, 후보) 순 정렬
if not cands:
    print(f"중단: 어느 방향으로 돌려도 6축 한계를 넘음 (J6 {j[5]:.1f}, 돌릴 양 {rot0:+.1f})"); rclpy.shutdown(); sys.exit(1)
rot = cands[0][2]
print(f"STAGE 회전: 지금 {now:.1f}도 → 목표 {target:.1f}도, 돌릴 양 {rot:+.1f}도 (C {p[5]:.2f} → {p[5] + rot:.2f}, J6 {j[5]:.1f} → {j[5] + rot:.1f})")
print("  방향 후보 " + ", ".join(f"{c:+.1f}(J6 {j[5] + c:.1f}{'' if abs(j[5] + c) <= J6_LIMIT else ' 한계 밖'})" for c in (rot0, rot0 - 360.0, rot0 + 360.0)) + f" → {rot:+.1f} 선택")
if abs(j[5] + rot) > J6_LIMIT:
    print("중단: 6축 한계를 넘음"); rclpy.shutdown(); sys.exit(1)
if abs(rot) >= 1.0:
    r = movel(posx(list(p[:5]) + [p[5] + rot]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
p, _ = get_current_posx(DR_BASE); j = get_current_posj()
pa, pb, pc = (math.radians(v) for v in p[3:6])
now = None if -math.cos(pb) < MIN_DOWN else -((math.degrees(math.atan2(math.sin(pa) * math.cos(pb) * math.cos(pc) + math.cos(pa) * math.sin(pc), math.cos(pa) * math.cos(pb) * math.cos(pc) - math.sin(pa) * math.sin(pc))) - home_yaw + 180.0) % 360.0 - 180.0)
err = None if now is None else (target - now + 180.0) % 360.0 - 180.0
print(f"  회전 movel {r}: 방향 {now if now is None else round(now, 2)}도, 목표와 차이 {err if err is None else round(err, 2)}도, J6 {j[5]:.1f}")
if r != 0 or err is None or abs(err) > 1.0:
    print("중단: 회전 뒤 방향이 목표와 1도 넘게 다름 → 내려가지 않음"); rclpy.shutdown(); sys.exit(1)
ori = list(p[3:])
r = movel(posx([b1[0], b1[1], b1[2] + 20.0] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
if r == 0:
    r = movel(posx([b1[0], b1[1], b1[2]] + ori), vel=DESC_VEL, acc=DESC_VEL * 4, ref=DR_BASE)
p, _ = get_current_posx(DR_BASE)
q = coord_transform(posx(list(p)), DR_BASE, jig)
q = list(frame.unfix(q[0] - MAT_X0, q[1] - MAT_Y0)) + [q[2]]   # 자재 좌표 (보정 되돌림)
print(f"STAGE 하강: movel {r}, 자재 {[round(q[0], 2), round(q[1], 2), round(q[2], 2)]}, 목표 내리는 위치 ({XS:.2f},{YS:.2f}), 차이 {math.hypot(q[0] - XS, q[1] - YS):.2f}mm, 원래 시작점까지 {((X1 - q[0]) * (X2 - X1) + (Y1 - q[1]) * (Y2 - Y1)) / L:.2f}mm(목표 {LEAD_IN:g})")
if r == 0:
    wait(1.0)
    change_operation_speed(OP_SPEED)
    r = movel(posx([b2[0], b2[1], b2[2]] + ori), vel=LINE_VEL, acc=LINE_VEL * 2, ref=DR_BASE)
    p, _ = get_current_posx(DR_BASE); j = get_current_posj()
    pa, pb, pc = (math.radians(v) for v in p[3:6])
    now = None if -math.cos(pb) < MIN_DOWN else -((math.degrees(math.atan2(math.sin(pa) * math.cos(pb) * math.cos(pc) + math.cos(pa) * math.sin(pc), math.cos(pa) * math.cos(pb) * math.cos(pc) - math.sin(pa) * math.sin(pc))) - home_yaw + 180.0) % 360.0 - 180.0)
    q = coord_transform(posx(list(p)), DR_BASE, jig)
    q = list(frame.unfix(q[0] - MAT_X0, q[1] - MAT_Y0)) + [q[2]]   # 자재 좌표로 (보정 되돌림)
    past = ((q[0] - X1) * (X2 - X1) + (q[1] - Y1) * (Y2 - Y1)) / L - L   # 원래 끝점을 선 방향으로 지나간 거리
    print(f"STAGE 따라가기: movel {r}, 도착 자재 {[round(v, 2) for v in q[:3]]}, 연장 끝점과 차이 {math.hypot(q[0] - XE, q[1] - YE):.2f}mm, 원래 끝점을 지나간 거리 {past:.2f}mm(목표 {OV:g}), 칼날 방향 {now if now is None else round(now, 2)}도")
    wait(1.0)
change_operation_speed(MOVE_SPEED)
p, _ = get_current_posx(DR_BASE)
r2 = movel(posx([0, 0, AIR_Z - p[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
print("끝" if r == 0 and r2 == 0 else f"중단 (movel {r}, 상승 {r2})")
rclpy.shutdown()
sys.exit(0 if r == 0 and r2 == 0 else 1)
