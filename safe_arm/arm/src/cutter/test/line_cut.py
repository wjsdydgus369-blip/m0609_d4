#!/usr/bin/env python3
"""UI 선 실제 재단 (2026-12-15. 로봇 실행 확인: 1패스 16:12·16:34, 3패스 HMI 16:52(끌기 35%)·16:58(80%). 끌기 100%는 로봇 미실행). DSR_ROBOT2 함수만, def/class/lambda 없음. raw는 승인된 move_stop만.
line_follow.py(경로·칼날 회전)와 cut_force_dsr.py --no-force(접촉 하강·힘 감시)를 합친 것.
  준비·회전: line_follow와 같다 (자재 좌표 입력, 지그 좌표 = (MAT_X0 + x, MAT_Y0 + y), LEAD_IN 앞에서 내림, OVERRUN 연장, 공중 회전)
  하강: 지그 좌표 z APPROACH_H 까지 내려온 뒤 amovel로 천천히 내리며 |Fz| >= CONTACT_N 이면 move_stop → 그 높이가 접촉 높이
        (TCP Z·JIG_Z가 틀려도 실제 자재 윗면에서 멈춘다). MAX_DESCENT 안에 닿지 않으면 중단·상승
  재단: 접촉 높이 그대로 amovel로 연장 끝점까지. 수평 또는 Z 힘이 SIDE_LIMIT / Z_LIMIT 이상이면 move_stop·상승
  힘 제어(set_desired_force)는 쓰지 않는다: 12-11 시험에서 목표 힘이 반영되지 않음(작업기록, 미해결)
  기록: logs/linecut_*.csv (단계, 시간, 위치, 힘), 단계별 걸린 시간 출력
사용: python3 test/line_cut.py x1 y1 x2 y2 [패스 수 = 3] [앞당김·연장 mm = positions.OVERRUN]
  3패스(2026-12-15): 접촉으로 매트 높이 zc를 한 번 찾고, 같은 방향으로 zc + 5·2/3 → zc + 5/3 → zc 깊이로 세 번 끈다
  가장자리→가장자리 재단(2026-12-15 사용자 지시): 칼을 자재 밖(LEAD_IN 앞)에서 매트까지 내린 뒤 옆에서 밀고 들어간다.
  닿으면 그 높이 그대로 끈다(cut_force와 같음). 12-15 실측: 매트 지그 z 약 2.3, 폼 윗면 약 7.3"""
import math, os, sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cutter", "logic"))
import csv
from datetime import datetime
from positions import JIG_FRAME_X1, JIG_FRAME_X2, JIG_FRAME_X3, JIG1_ORIGIN, MATERIAL, OVERRUN, OVERRUN_MAX, MAT_X0, MAT_Y0
X1, Y1, X2, Y2 = (float(v) for v in sys.argv[1:5])
PASSES = int(sys.argv[5]) if len(sys.argv) > 5 else 3          # 패스 수 (2026-12-15 3패스 도입)
OV = float(sys.argv[6]) if len(sys.argv) > 6 else OVERRUN   # 끝점 연장 = 시작점 앞당김 mm (positions: LEAD_IN = OVERRUN)
THICK = 5.0                            # 자재(폼보드) 두께 mm. 패스 깊이 = THICK / PASSES
LIFT = 5.0                             # 패스 사이 자재 윗면 위로 올리는 높이 mm
LEAD_IN = OV
H = 0.0                                # 지그 좌표 z 0 = 지그 윗면(JIG_Z) = 자재 윗면(가정). 하강 전 계산용
APPROACH_H = 25.0                      # 이 높이(지그 좌표 z)까지는 빠르게, 그 아래는 접촉을 찾으며 천천히
MAX_DESCENT = 33.0                     # APPROACH_H에서 최대 이만큼 내려간다 = 지그 z -8 (매트 약 -5.45보다 2.5mm 아래)
APPROACH_VEL = 10                      # 접촉 찾기 속도 mm/s (작업 속도 비율 35% 곱해짐, cut_force와 같음)
CONTACT_N = 8.0                        # |Fz| 이상이면 접촉 (cut_force와 같음)
CUT_VEL = 5                            # 재단 속도 mm/s (cut_force --speed 기본, 실제 재단 성공 값)
SIDE_LIMIT, Z_LIMIT = 40.0, 40.0       # 재단 중 힘 한계 N (cut_force와 같음)
DR_QSTOP = 1                           # MoveStop stop_mode: Quick stop
AIR_Z = 140.0
MOVE_SPEED, OP_SPEED = 50, 35          # 이동 50%, 작업 35% (사용자 규칙). OP_SPEED는 접촉 하강에만
CUT_OP_SPEED = 100                     # 패스 끌기 속도 비율 % (2026-12-15 사용자 지시 35 → 80 → 100, 3패스 잘 잘림 확인 뒤)
MOVE_VEL, MOVE_ACC = 30, 60
J6_LIMIT = 350.0                       # M0609 6축 ±360 (미확인) 보다 10도 안쪽
HOME_J = [0.0, 0.0, 90.0, 0.0, 90.0, 0.0]   # 칼날 방향 0도 기준 관절 (팀원 blade_direction.py HOME_DEG와 같음)
MIN_DOWN = 0.7                         # 공구 z축 아래 성분 −cos(b) 최소 (팀원 MIN_DOWNWARD와 같음)
if not (all(0 <= v <= MATERIAL for v in (X1, X2)) and all(-MATERIAL <= v <= 0 for v in (Y1, Y2))) or (X1, Y1) == (X2, Y2):
    print("중단: 점이 자재 밖이거나 두 점이 같음"); sys.exit(1)
if not 1 <= PASSES <= 5:
    print(f"중단: 패스 수 {PASSES}가 1~5 밖"); sys.exit(1)
if not 0 <= OV <= OVERRUN_MAX:
    print(f"중단: 앞당김·연장 {OV:g}mm가 0~{OVERRUN_MAX:g} 밖"); sys.exit(1)
L = math.hypot(X2 - X1, Y2 - Y1)
XE, YE = X2 + OV * (X2 - X1) / L, Y2 + OV * (Y2 - Y1) / L   # 연장한 끝점 (자재 좌표, 선 방향으로 OV mm)
XS, YS = X1 - LEAD_IN * (X2 - X1) / L, Y1 - LEAD_IN * (Y2 - Y1) / L   # 처음 내리는 위치 (자재 좌표, 선 반대 방향으로 LEAD_IN mm)
T0 = time.monotonic()
rclpy.init()
node = rclpy.create_node("line_cut", namespace="dsr01"); DR_init.__dsr__node = node
from DSR_ROBOT2 import (get_tcp, get_current_posx, get_current_posj, set_user_cart_coord, coord_transform, fkin,
                        change_operation_speed, movel, amovel, check_motion, check_force_condition, get_tool_force, wait,
                        DR_BASE, DR_AXIS_X, DR_AXIS_Y, DR_AXIS_Z, DR_MV_MOD_REL)
from DR_common2 import posx, posj
from dsr_msgs2.srv import MoveStop
import DSR_ROBOT2 as dr
stop_cli = node.create_client(MoveStop, "dsr_controller2/motion/move_stop")   # DRL 함수 없음 (승인됨)
for cli in (dr._ros2_get_current_tcp, dr._ros2_get_current_posx, dr._ros2_get_current_posj, dr._ros2_set_user_cart_coord2,
            dr._ros2_coord_transform, dr._ros2_fkin, dr._ros2_change_operation_speed, dr._ros2_movel,
            dr._ros2_check_motion, dr._ros2_check_force_condition, dr._ros2_get_tool_force, stop_cli):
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
b1 = coord_transform(posx([MAT_X0 + XS, MAT_Y0 + YS, H, 0, 0, 0]), jig, DR_BASE)   # 처음 내리는 위치 (시작점에서 LEAD_IN 앞)
b2 = coord_transform(posx([MAT_X0 + XE, MAT_Y0 + YE, H, 0, 0, 0]), jig, DR_BASE)   # 연장한 끝점으로 간다
phi = math.degrees(math.atan2(JIG_FRAME_X2[1] - JIG_FRAME_X1[1], JIG_FRAME_X2[0] - JIG_FRAME_X1[0]))   # 지그 X축이 베이스 X축에서 돈 각(반시계 +)
target = math.degrees(math.atan2(X2 - X1, Y2 - Y1)) - phi
print(f"STAGE 준비: 자재 ({X1:g},{Y1:g})→({X2:g},{Y2:g}) [지그 원점 기준 +({MAT_X0:.2f},{MAT_Y0:.2f})] 접촉 하강(z {APPROACH_H:g}에서 최대 {MAX_DESCENT:g}mm, {CONTACT_N:g}N), 좌표계 ID {jig}, 목표 칼날 방향 {target:.1f}도(↓=0, 시계 +)")
print(f"  시작점 앞당김 {LEAD_IN:g}mm: 처음 내리는 위치 자재 ({XS:.2f},{YS:.2f}), 지그 ({MAT_X0 + XS:.2f},{MAT_Y0 + YS:.2f}), 베이스 {[round(v, 2) for v in b1[:3]]}")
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
print(f"  준비·이동·회전 {time.monotonic() - T0:.1f}초")
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "logs", f"linecut_{datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}.csv")
f = open(out, "w", newline=""); w = csv.writer(f)
w.writerow(["phase", "t", "x", "y", "z", "a", "b", "c", "fx", "fy", "fz", "mx", "my", "mz", "f_along", "f_side", "event", "pass"])
result = "ok"
fmax = [0.0, 0.0, 0.0]
# 1) 접촉 찾기 위 높이까지 (위치 제어)
ba = coord_transform(posx([MAT_X0 + XS, MAT_Y0 + YS, APPROACH_H, 0, 0, 0]), jig, DR_BASE)
r = movel(posx([ba[0], ba[1], ba[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
if r != 0:
    result = f"approach_move_{r}"
# 2) 접촉 하강: amovel + |Fz| >= CONTACT_N 이면 move_stop (cut_force_dsr 접근 단계와 같음)
t1 = time.monotonic()
if result == "ok":
    change_operation_speed(OP_SPEED)
    amovel(posx([0, 0, -MAX_DESCENT, 0, 0, 0]), vel=APPROACH_VEL, acc=APPROACH_VEL * 4, ref=DR_BASE, mod=DR_MV_MOD_REL)
    wait(0.05)
    touched = False
    while check_motion() != 0:
        p, _ = get_current_posx(DR_BASE)
        w.writerow(["approach", round(time.monotonic() - T0, 4), *p, *get_tool_force(DR_BASE), "", "", "", ""])
        if check_force_condition(DR_AXIS_Z, min=CONTACT_N, ref=DR_BASE) == 0:
            fut = stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP)); rclpy.spin_until_future_complete(node, fut)
            touched = True
            break
    while check_motion() != 0:
        wait(0.01)
    p, _ = get_current_posx(DR_BASE)
    w.writerow(["approach", round(time.monotonic() - T0, 4), *p, *get_tool_force(DR_BASE), "", "", "contact" if touched else "no_contact", ""])
    q = coord_transform(posx(list(p)), DR_BASE, jig)
    zc = q[2]
    print(f"STAGE 하강: {'접촉' if touched else '접촉 없음'}, 지그 z {zc:.2f} (12-15 실측 매트 약 2.3, 폼 윗면 약 7.3), 자재 ({q[0] - MAT_X0:.2f},{q[1] - MAT_Y0:.2f}), 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}, {time.monotonic() - t1:.1f}초")
    if not touched:
        result = "no_contact"   # cut_force와 같다: 닿으면 그 높이에서 바로 끈다(높이 판정 없음, 12-15 사용자 지시)
# 3) 재단: PASSES번, 같은 방향, 매번 THICK / PASSES씩 더 깊게 (2026-12-15 사용자 지시 3패스). 마지막 패스 = 접촉(매트) 높이
#    접촉은 처음 한 번만 찾는다(내리는 위치는 자재 밖 매트 위). 패스 사이: 끝점에서 자재 윗면 + LIFT로 올림 → 공중으로 내리는 위치 위 → 다음 깊이로 내림
#    한 패스 끌기 = cut_force_dsr --no-force 끌기 단계와 같다 (amovel + 힘 감시, 한계면 move_stop)
t2 = time.monotonic()
zt = zc + THICK if result == "ok" else 0.0   # 자재 윗면 = 매트 접촉 높이 + 두께
bu = coord_transform(posx([MAT_X0 + XS, MAT_Y0 + YS, zt + LIFT, 0, 0, 0]), jig, DR_BASE)   # 내리는 위치 위 (공중)
be = coord_transform(posx([MAT_X0 + XE, MAT_Y0 + YE, zt + LIFT, 0, 0, 0]), jig, DR_BASE)   # 연장 끝점 위 (공중)
for k in range(1, PASSES + 1):
    if result != "ok":
        break
    zk = zc + THICK * (PASSES - k) / PASSES
    tk = time.monotonic()
    bs = coord_transform(posx([MAT_X0 + XS, MAT_Y0 + YS, zk, 0, 0, 0]), jig, DR_BASE)   # 이번 패스 시작 (내리는 위치, 깊이 zk)
    bc = coord_transform(posx([MAT_X0 + XE, MAT_Y0 + YE, zk, 0, 0, 0]), jig, DR_BASE)   # 이번 패스 끝 (연장 끝점, 깊이 zk)
    change_operation_speed(MOVE_SPEED)
    r = 0
    if k > 1:
        r = movel(posx([bu[0], bu[1], bu[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)   # 공중으로 돌아옴 (칼날 회전 없음)
    if r == 0:
        r = movel(posx([bs[0], bs[1], bs[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)   # 자재 밖에서 이번 깊이로
    if r != 0:
        result = f"pass{k}_move_{r}"
        break
    change_operation_speed(CUT_OP_SPEED)
    pc0, _ = get_current_posx(DR_BASE)
    ux, uy = bc[0] - pc0[0], bc[1] - pc0[1]
    un = math.hypot(ux, uy); ux, uy = ux / un, uy / un   # 베이스 기준 진행 방향 단위벡터 (힘 나누기용)
    fal = []
    fmax = [0.0, 0.0, 0.0]
    amovel(posx([bc[0], bc[1], bc[2]] + ori), vel=CUT_VEL, acc=CUT_VEL * 4, ref=DR_BASE)
    wait(0.05)
    while check_motion() != 0:
        p, _ = get_current_posx(DR_BASE)
        fo = get_tool_force(DR_BASE)
        fa, fs = fo[0] * ux + fo[1] * uy, -fo[0] * uy + fo[1] * ux   # 진행 방향 성분(+ = 진행 방향), 옆 성분
        fal.append(fa)
        w.writerow(["cut", round(time.monotonic() - T0, 4), *p, *fo, round(fa, 3), round(fs, 3), "", k])
        fmax = [max(fmax[0], abs(fa)), max(fmax[1], abs(fs)), max(fmax[2], abs(fo[2]))]
        if math.hypot(fo[0], fo[1]) >= SIDE_LIMIT:   # 수평 힘 크기 (대각선이면 축별 검사는 약 56N까지 못 잡음)
            result = "side_force_limit"
        elif check_force_condition(DR_AXIS_Z, min=Z_LIMIT, ref=DR_BASE) == 0:
            result = "z_force_limit"
        if result != "ok":
            fut = stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP)); rclpy.spin_until_future_complete(node, fut)
            break
    while check_motion() != 0:
        wait(0.01)
    p, _ = get_current_posx(DR_BASE)
    w.writerow(["cut", round(time.monotonic() - T0, 4), *p, *get_tool_force(DR_BASE), "", "", "cut_end" if result == "ok" else result, k])
    q = coord_transform(posx(list(p)), DR_BASE, jig)
    q = [q[0] - MAT_X0, q[1] - MAT_Y0, q[2]]
    print(f"STAGE 패스 {k}/{PASSES}: {result}, 지그 z {zk:.2f} (윗면에서 {zt - zk:.2f}mm), 끈 거리 {math.dist(pc0[:3], p[:3]):.2f}mm (목표 {L + LEAD_IN + OV:.2f}), 도착 자재 {[round(v, 2) for v in q]}, 연장 끝점과 차이 {math.hypot(q[0] - XE, q[1] - YE):.2f}mm, 진행 방향 힘 평균 {(sum(fal) / len(fal) if fal else 0):.1f} 최대 |{fmax[0]:.1f}|, 옆 최대 |{fmax[1]:.1f}|, |fz| 최대 {fmax[2]:.1f} N, {time.monotonic() - tk:.1f}초")
    if result == "ok" and k < PASSES:
        change_operation_speed(MOVE_SPEED)
        r = movel(posx([be[0], be[1], be[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)   # 끝점에서 바로 위로
        if r != 0:
            result = f"pass{k}_lift_{r}"
if zt:
    print(f"  재단 전체 {time.monotonic() - t2:.1f}초 ({PASSES}패스)")
f.close()
# 4) 상승 (중단이어도 항상)
change_operation_speed(MOVE_SPEED)
p, _ = get_current_posx(DR_BASE)
r2 = movel(posx([0, 0, max(AIR_Z - p[2], 0), 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
print(f"기록 {os.path.normpath(out)}")
print(f"전체 {time.monotonic() - T0:.1f}초, " + ("끝" if result == "ok" and r2 == 0 else f"중단 ({result}, 상승 {r2})"))
rclpy.shutdown()
