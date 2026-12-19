#!/usr/bin/env python3
"""서 있는 자재를 그리퍼로 집어 지그 위로 옮기는 시험 (2026-12-17 사용자: 흡착 그리퍼 없이 그리퍼(RG2)로 집는다, 집을 자리보다 z 50mm 위에서 다가가 내려온다).
DSR_ROBOT2 함수만 사용, def/class 없음. raw 서비스는 승인된 move_stop만(safety.quick_stop).
실제 로봇에서는 아직 안 돌려 봄(2026-12-17 사용자 "실제 로봇 말고 가상에서만") — 모의 로봇·가상 로봇(에뮬레이터)에서만 확인.

사용: python3 material_grip.py [--pick-only] [--hover] [--held] [--check]
  --pick-only : 집어서 MATERIAL_LIFT_ABOVE(80)mm 위까지만 올리고 그 자리에 둔다(지그로 가지 않음)
  --hover     : 집을 자리 위(집을 z + MATERIAL_APPROACH_ABOVE)까지 가서 그리퍼를 연 채 멈춘다(내리지 않음). 판이 손가락 사이에 오는지 눈으로 볼 때 (12-18 사용자)
  --held      : 이미 자재를 쥐고 있음(그리퍼 닫힘) → 집기를 건너뛰고 5번(기울여 지그에 놓기)부터 (12-18)
  --check     : 로봇에 연결하지 않고 쓰는 좌표·높이만 출력
시작 조건: 로봇 대기 상태, 빈 손(그리퍼 출력이 '닫기만 켜짐'이 아님 = 자동 공정과 같은 판단), 공구가 아래를 봄. TCP는 params.PAD_TCP_NAME(GripperDA_v2)로 바꾼다(수동 모드에서)
순서
  1. 지금 자세 그대로 집을 자리 위 높이(집을 z + MATERIAL_APPROACH_ABOVE 30)까지 올림 → 6축 범위 확인(넘으면 공중에서 6축만 먼저 돌림, auto_process.py와 같은 식)
  2. 그 높이 그대로 집을 자리의 x − 쪽 거치는 점(positions.MATERIAL_PICK_SIDE)으로 → x + 방향으로 집을 자리 위(positions.MATERIAL_PICK_TOP의 x, y, 자세)에 들어옴 → 그리퍼 열기
     (2026-12-17 사용자: x − 방향에서 오게, z로 올라간 뒤에 가게)
  3. 힘을 보며 집을 높이까지 곧게 내림(PAD_CHUNK mm씩). 닿으면 = 손가락이 자재 윗변·고정판에 얹힌 것 → 멈추고 올린 뒤 끝(종료 2)
  4. 그리퍼 닫기 → 곧게 MATERIAL_LIFT_ABOVE(80)mm 올림(자재가 고정판에서 빠져나와 거치대 기둥 위로). --pick-only면 여기서 끝
  5. 자재 아랫변이 AIR_Z에 오는 높이까지 곧게 올림 → 공중에서 툴 좌표 Ry MATERIAL_TILT_RY(−45)도 기울임 (12-18 사용자)
     → 판이 눕혀졌을 때 가운데가 지그 정중앙에 오도록 계산한 점 위로 → 가장 낮은 변이 지그 윗면 + MATERIAL_RELEASE_GAP에 오게 곧게 내림
     → 그리퍼 열기 → MATERIAL_RELEASE_WAIT_S(3초) 대기 → 곧게 MATERIAL_AFTER_LIFT 올림 → 홈(positions.HOME_POSJ)
     판 위치: 쥔 자리 = 윗변 왼쪽에서 MATERIAL_GRIP_FROM_LEFT, 아랫변에서 MATERIAL_GRIP_FROM_BOTTOM (positions, 사용자 측정). 판이 기운 쪽으로 넘어져 눕는다고 봄(미확인)
자재 아랫변: 집은 점(TCP)에서 MATERIAL_GRIP_FROM_BOTTOM 아래 (12-18 사용자 측정. 전에는 바닥 두 점 z로 계산)
쥔 뒤에 중단되면 움직이지 않고 자재를 쥔 채 그대로 둔다. 종료 코드: 0 끝 / 1 움직이기 전 중단 / 2 움직이는 중 중단 / 4 정지 실패(움직이지 않고 끝)
"""
import math
import os
import sys
import time

import rclpy
import DR_init

DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cutter", "logic"))
import grip_memory   # 12-18: 그리퍼 마지막 명령 기억
from params import (MATERIAL_CONTACT_DN, AIR_Z, MOVE_SPEED, MOVE_VEL, MOVE_ACC, TOOL_NAME, PAD_TCP_NAME, MATERIAL_APPROACH_ABOVE, MATERIAL_LIFT_ABOVE, TOOL_VEL, TOOL_ACC, TOOL_SETTLE_S,
                    DO_CLOSE, DO_OPEN, GRIP_PULSE_S, PAD_CHUNK, PAD_DOWN_VEL, PAD_CONTACT_DN, PAD_FORCE_MAX, PAD_SIDE_MAX,
                    PAD_STOP_SETTLE_S, PAD_STOP_FZ_MAX, J6_LIMIT, J6_TURN_VEL, J6_TURN_ACC,
                    MATERIAL_TILT_RY, MATERIAL_RELEASE_GAP, MATERIAL_RELEASE_WAIT_S, MATERIAL_AFTER_LIFT, HOME_J_VEL, HOME_J_ACC)
from positions import MATERIAL_GRIP_FROM_LEFT, MATERIAL_GRIP_FROM_BOTTOM, MATERIAL_PICK_TOP, MATERIAL_PICK_SIDE, MATERIAL, HOME_POSJ
import materials

# 1) 값 계산·검사 (로봇 연결 전)
OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--")}
HOVER = "hover" in OPT   # 집을 자리 위에서 멈추기만 (12-18)
PICK_ONLY = "pick-only" in OPT or HOVER
HELD = "held" in OPT   # 이미 쥐고 있음 → 기울여 놓기부터 (12-18)
if HELD and PICK_ONLY:
    print("중단: --held는 --pick-only·--hover와 같이 못 씀"); sys.exit(1)
MAT = materials.MATERIALS.get(materials.CURRENT, {})
MAT_W, MAT_H = MAT.get("w", MATERIAL), MAT.get("h", MATERIAL)
PICK, ORI = list(MATERIAL_PICK_TOP), list(MATERIAL_PICK_TOP[3:])
HANG = MATERIAL_GRIP_FROM_BOTTOM         # 집은 점에서 자재 아랫변까지 mm (12-18 사용자 측정, 전: PICK z − 바닥 z)
CENTER_U = MATERIAL_GRIP_FROM_LEFT - MAT_W / 2.0   # 쥔 점에서 판 가운데까지 판 가로 방향 mm (왼쪽 = 베이스 x − 쪽)
ABOVE_Z = PICK[2] + MATERIAL_APPROACH_ABOVE   # 집을 자리 위 (12-18 사용자: 30mm 위에서 내려온다)
LIFT_Z = PICK[2] + MATERIAL_LIFT_ABOVE         # 쥔 뒤 들어 올릴 높이 (12-18 사용자: 거치대 기둥에 걸리지 않게 80mm)
CARRY_Z = AIR_Z + HANG                   # 옮길 때 TCP 높이: 자재 아랫변이 AIR_Z
VIA = [PICK[0] + MATERIAL_PICK_SIDE[0], PICK[1] + MATERIAL_PICK_SIDE[1]]   # 집을 자리 위로 들어오기 전에 거치는 점 (x − 쪽)
print(f"자재 집기 시험{'(위에서 멈추기만)' if HOVER else '(집기만)' if PICK_ONLY else ''}: 집을 자리 베이스 ({PICK[0]:.2f},{PICK[1]:.2f}) z {PICK[2]:.2f}, 자세 {ORI}")
print(f"  거치는 점 베이스 ({VIA[0]:.2f},{VIA[1]:.2f}) → 집을 자리 위로 x {0.0 - MATERIAL_PICK_SIDE[0]:+g} y {0.0 - MATERIAL_PICK_SIDE[1]:+g} 들어옴" if any(MATERIAL_PICK_SIDE) else "  거치는 점 없음: 집을 자리 위로 바로 가서 곧게 내림")
print(f"  위에서 다가가는 높이 z {ABOVE_Z:.2f} (집을 z + {MATERIAL_APPROACH_ABOVE:g}), 쥔 뒤 들어 올림 z {LIFT_Z:.2f}(+{MATERIAL_LIFT_ABOVE:g}), 자재 아랫변은 집은 점 아래 {HANG:.2f}mm")
if not PICK_ONLY:
    print(f"  지그에 놓기: 옮기는 높이 z {CARRY_Z:.2f}(아랫변 {AIR_Z:g}) → 툴 Ry {MATERIAL_TILT_RY:+g}도 기울임 → 가장 낮은 변이 지그 윗면 + {MATERIAL_RELEASE_GAP:g}mm에서 그리퍼 열기 → "
          f"{MATERIAL_RELEASE_WAIT_S:g}초 → {MATERIAL_AFTER_LIFT:g}mm 올림 → 홈 {HOME_POSJ}")
if not 0.0 < HANG < 300.0 or abs(abs(ORI[1]) - 180.0) > 5.0:
    print("중단: 자재 좌표가 이상함(아랫변까지 거리 또는 자세)"); sys.exit(1)
if "check" in OPT:
    sys.exit(0)

# 2) 로봇 연결·시작 조건
T0 = time.monotonic()
rclpy.init()
node = rclpy.create_node("material_grip", namespace="dsr01")
DR_init.__dsr__node = node
import DSR_ROBOT2 as dr
from DSR_ROBOT2 import (wait, get_tcp, set_tcp, get_tool, set_tool, get_robot_state, get_robot_mode, set_robot_mode, get_current_posx, get_current_posj,
                        get_tool_force, movel, movej, amovel, check_motion, change_operation_speed, set_digital_output, get_digital_output,
                        DR_BASE, DR_TOOL, DR_MV_MOD_REL, ON, OFF, ROBOT_MODE_MANUAL, ROBOT_MODE_AUTONOMOUS)
from DR_common2 import posx, posj
import safety
import frame

safety.connect(node)
for cli in (dr._ros2_set_current_tcp, dr._ros2_get_current_tool, dr._ros2_set_current_tool, dr._ros2_get_robot_state,
            dr._ros2_get_robot_mode, dr._ros2_set_robot_mode, dr._ros2_set_digital_output, dr._ros2_get_digital_output, dr._ros2_movej):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
ST0 = get_robot_state()
if ST0 != 1:
    print(f"중단: 로봇이 대기 상태가 아님 (robot_state {ST0})"); rclpy.shutdown(); sys.exit(1)
TCP0, TOOL0 = get_tcp(), get_tool()
DO_C, DO_O = get_digital_output(DO_CLOSE), get_digital_output(DO_OPEN)
if HELD:
    if not (DO_C == 1 and DO_O == 0):
        print(f"중단: --held인데 그리퍼가 닫힘이 아님(닫기 {DO_C}/열기 {DO_O})"); rclpy.shutdown(); sys.exit(1)
    if TCP0 != PAD_TCP_NAME:
        print(f"중단: --held인데 TCP가 {TCP0!r} (쥘 때 쓴 {PAD_TCP_NAME}여야 함)"); rclpy.shutdown(); sys.exit(1)
else:   # auto_process.py와 같은 판단(12-18 통합본 수정: 출력 0/0이면 마지막 그리퍼 명령 기록으로, grip_memory.decide)
    GRIP, GRIP_WHY = grip_memory.decide(DO_C, DO_O)
    print(f"그리퍼 판단: {GRIP_WHY}", flush=True)
    if GRIP == "close":   # 공구를 쥠 → 열면 떨어지므로 움직이지 않는다
        print(f"중단: 그리퍼가 닫힘(공구를 쥠, TCP {TCP0!r}) → 쥔 공구를 제자리에 놓은 뒤 다시 (auto_process.py --put-tool)"); rclpy.shutdown(); sys.exit(1)
    if GRIP != "open":   # 모름 → 열지 않는다
        print(f"중단: 쥔 것이 있는지 모름({GRIP_WHY}) → 화면이나 TP에서 그리퍼를 한 번 열거나 닫은 뒤 다시"); rclpy.shutdown(); sys.exit(1)
set_robot_mode(ROBOT_MODE_MANUAL)       # 공구·TCP 설정은 수동 모드에서
wait(0.5)
rt = set_tool(TOOL_NAME)
r = set_tcp(PAD_TCP_NAME) if TCP0 != PAD_TCP_NAME else 0
set_robot_mode(ROBOT_MODE_AUTONOMOUS)   # 이동은 자동 모드에서
wait(0.5)
print(f"공구 {TOOL0!r} → set_tool({TOOL_NAME!r}) 결과 {rt}, 지금 {get_tool()!r} / TCP {TCP0!r} → set_tcp 결과 {r}, 지금 {get_tcp()!r}, robot_mode {get_robot_mode()}")
if get_tool() != TOOL_NAME:
    print(f"중단: 공구 무게를 {TOOL_NAME}로 불러오지 못함"); rclpy.shutdown(); sys.exit(1)
if get_tcp() != PAD_TCP_NAME:
    print(f"중단: TCP를 {PAD_TCP_NAME}로 바꾸지 못함 → TP에서 {PAD_TCP_NAME}를 고른 뒤 다시 시작"); rclpy.shutdown(); sys.exit(1)
if get_robot_mode() != ROBOT_MODE_AUTONOMOUS:
    print("중단: 로봇이 자동 모드가 아님"); rclpy.shutdown(); sys.exit(1)
p, _ = get_current_posx(DR_BASE)
if abs(abs(p[4]) - 180.0) > 5.0:
    print(f"중단: 공구가 아래를 보고 있지 않음 (B {p[4]:.1f}도)"); rclpy.shutdown(); sys.exit(1)
jig = None if PICK_ONLY else frame.register_jig()   # 이상이면 이유를 출력하고 None
if not PICK_ONLY and jig is None:
    rclpy.shutdown(); sys.exit(1)
cp = None if PICK_ONLY else frame.mat_to_base(jig, MAT_W / 2.0, -MAT_H / 2.0, 0.0)   # 지그 정중앙(자재 좌표 가운데), z = 지그 윗면
print(f"STAGE 준비: {'자재를 쥔 채 시작' if HELD else '빈 손'}(그리퍼 출력 닫기 {DO_C}/열기 {DO_O}), TCP {get_tcp()!r}, 시작 위치 {[round(v, 2) for v in p[:3]]}"
      + ("" if PICK_ONLY else f", 지그 정중앙 베이스 ({cp[0]:.2f},{cp[1]:.2f}) 윗면 z {cp[2]:.2f}, 좌표계 ID {jig}"), flush=True)

# 3) 움직임 (한 번만 돈다. 중간에 그만둘 때 break)
result, GRIPPED = "ok", HELD
while True:
    if not HELD:   # --held면 집기(3-1~3-4)를 건너뛴다
        # 3-1) 지금 자세 그대로 집을 자리 위 높이까지 올림
        change_operation_speed(MOVE_SPEED)
        r = movel(posx([0, 0, max(ABOVE_Z - p[2], 0), 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
        if r != 0:
            result = f"lift_{r}"; break
        # 6축 범위(auto_process.py와 같은 식): 공구가 아래를 볼 때 J1 − J6 ≈ A − C, J1 ≈ atan2(y, x). 집을 자리·지그 정중앙에서 J6가 얼마가 될지 먼저 본다
        p, _ = get_current_posx(DR_BASE)
        j = get_current_posj()
        d_ori = ((ORI[0] - ORI[2]) - (p[3] - p[5]) + 180.0) % 360.0 - 180.0
        PTS = [VIA, PICK[:2]] + ([] if PICK_ONLY else [list(cp[:2])])
        J6S = [j[5] + (math.degrees(math.atan2(ty, tx) - math.atan2(p[1], p[0])) + 180.0) % 360.0 - 180.0 - d_ori for tx, ty in PTS]
        j6 = max(J6S, key=abs)
        print(f"  6축: 지금 J6 {j[5]:.1f}, 자세 차이 {d_ori:+.1f}도 → 거치는 점·집을 자리{'' if PICK_ONLY else '·지그'}에서 J6 약 {', '.join(f'{v:.1f}' for v in J6S)}", flush=True)
        if abs(j6) > J6_LIMIT:
            turn = -d_ori - (360.0 if j6 > 0 else -360.0)   # 가까운 쪽 대신 반대쪽으로 돈다
            print(f"  6축 범위 ±{J6_LIMIT:g} 밖 → 공중에서 6축 {turn:+.1f}도 먼저 돌림", flush=True)
            r = movej(posj(j[:5] + [j[5] + turn]), vel=J6_TURN_VEL, acc=J6_TURN_ACC)
            jn = get_current_posj()
            if r != 0 or abs(jn[5] - (j[5] + turn)) > 1.0:
                print(f"  6축 돌리기 실패 {r}: J6 {jn[5]:.1f} (목표 {j[5] + turn:.1f})")
                result = f"j6turn_{r}"; break
        # 3-2) 올라간 높이 그대로 x − 쪽 거치는 점 → x + 방향으로 집을 자리 위 → 그리퍼 열기
        print(f"STAGE 자재 집기: z {ABOVE_Z:.2f}에서 거치는 점 ({VIA[0]:.2f},{VIA[1]:.2f}) → 집을 자리 위 ({PICK[0]:.2f},{PICK[1]:.2f})", flush=True)
        r = movel(posx(VIA + [ABOVE_Z] + ORI), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if r == 0:
            r = movel(posx(PICK[:2] + [ABOVE_Z] + ORI), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
        if r != 0:
            result = f"above_{r}"; break
        o1, o2 = set_digital_output(DO_CLOSE, OFF), set_digital_output(DO_OPEN, ON)
        grip_memory.save("open", "material_grip 집기 전 열기")
        wait(GRIP_PULSE_S)
        g1, g2 = get_digital_output(DO_CLOSE), get_digital_output(DO_OPEN)
        print(f"  그리퍼 열기: 출력 {DO_CLOSE}번 OFF {o1}, {DO_OPEN}번 ON {o2} → 읽은 값 {g1}/{g2}")
        if g1 != 0 or g2 != 1:
            result = "open_output"; break
        if HOVER:   # 내리지 않고 여기서 멈춤 (그리퍼 열린 채)
            print(f"  위에서 멈춤: 집을 자리 위 z {ABOVE_Z:.2f}, 그리퍼 열림 → 판이 손가락 두 개 사이에 오는지 보기", flush=True)
            break
        # 3-3) 힘을 보며 집을 높이까지 내림 (pick_place.py·auto_process.py의 접촉 찾기와 같은 방식. 여기서는 닿으면 안 된다)
        ts = time.monotonic()
        wait(0.3)
        base = [0.0, 0.0, 0.0]   # 공중 힘 평균 (기준)
        for _ in range(5):
            f = get_tool_force(DR_BASE)
            base = [base[i] + f[i] / 5 for i in range(3)]
            wait(0.02)
        # 12-18 11:5x 사용자 "끊어서 내리게 만들지 말고": 집을 높이까지 한 번에(amovel) 내리며 힘을 계속 본다 (전: PAD_CHUNK 3mm씩 끊어 내림 → 3mm마다 섰다 감)
        touched = "none"
        amovel(posx(PICK[:2] + [PICK[2]] + ORI), vel=PAD_DOWN_VEL, acc=PAD_DOWN_VEL * 4, ref=DR_BASE)
        wait(0.05)
        while check_motion() != 0:
            f = get_tool_force(DR_BASE)
            dz, side = f[2] - base[2], math.hypot(f[0] - base[0], f[1] - base[1])
            if dz >= MATERIAL_CONTACT_DN:
                touched = "touched"
            elif abs(dz) >= PAD_FORCE_MAX or side >= PAD_SIDE_MAX:
                touched = "force_limit"
            if touched != "none":
                if not safety.quick_stop():
                    print(f"  move_stop 응답 없음: 힘 변화 수직 {dz:.1f}N 수평 {side:.1f}N")
                    touched = "stop_failed"
                break
        while check_motion() != 0:
            wait(0.01)
        q, _ = get_current_posx(DR_BASE)
        f = get_tool_force(DR_BASE)
        print(f"  내림: {'안 닿고 집을 높이까지 옴' if touched == 'none' else '닿음(자재 윗변·고정판에 얹힘)' if touched == 'touched' else '중단 ' + touched}, 베이스 z {q[2]:.2f} (집을 z {PICK[2]:.2f}), "
              f"힘 변화 수직 {f[2] - base[2]:.1f}N 수평 {math.hypot(f[0] - base[0], f[1] - base[1]):.1f}N, {time.monotonic() - ts:.1f}초", flush=True)
        if touched != "none":
            result = "stop_failed" if touched == "stop_failed" else f"down_{touched}_z{q[2]:.2f}"; break
        if abs(q[2] - PICK[2]) > 1.0:
            result = f"down_short_z{q[2]:.2f}"; break
        # 3-4) 닫기 → 곧게 50mm 올림 (출력은 켠 채로 둔다 → 다음 실행이 열림·닫힘을 읽는다)
        r1, r2 = set_digital_output(DO_OPEN, OFF), set_digital_output(DO_CLOSE, ON)
        grip_memory.save("close", "material_grip 자재 집기")
        wait(GRIP_PULSE_S)
        wait(TOOL_SETTLE_S)
        g1, g2 = get_digital_output(DO_CLOSE), get_digital_output(DO_OPEN)
        print(f"  그리퍼 닫기: 출력 {DO_OPEN}번 OFF {r1}, {DO_CLOSE}번 ON {r2} → 읽은 값 {g1}/{g2}")
        if g1 != 1 or g2 != 0:
            result = "close_output"; break
        GRIPPED = True
        r = movel(posx(PICK[:2] + [LIFT_Z] + ORI), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
        f = get_tool_force(DR_BASE)
        print(f"  {MATERIAL_LIFT_ABOVE:g}mm 올림 {r}: 힘 변화 수직 {f[2] - base[2]:.1f}N 수평 {math.hypot(f[0] - base[0], f[1] - base[1]):.1f}N (자재 무게·걸림 확인용)", flush=True)
        if r != 0:
            result = f"pull_{r}"; break
    if PICK_ONLY:
        break
    # 3-5) 기울여 지그에 놓기 (12-18 사용자: Ry −45로 기울인 뒤 지그 위에 놓이게, 간섭 직전에서 그리퍼 열고 3초 → 홈)
    p, _ = get_current_posx(DR_BASE)
    print(f"STAGE 지그에 놓기: 곧게 z {CARRY_Z:.2f}(아랫변 {AIR_Z:g}) → 툴 Ry {MATERIAL_TILT_RY:+g}도 기울임", flush=True)
    r = movel(posx(p[:2] + [max(CARRY_Z, p[2])] + p[3:]), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
    if r == 0:
        r = movel(posx([0, 0, 0, 0, MATERIAL_TILT_RY, 0]), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_TOOL, mod=DR_MV_MOD_REL)
    if r != 0:
        result = f"tilt_{r}"; break
    q, _ = get_current_posx(DR_BASE)
    j = get_current_posj()
    # 기운 자세의 회전(ZYZ) → 툴 y(판 가로), 툴 z(판 아래쪽) 방향을 베이스로
    cA, sA = math.cos(math.radians(q[3])), math.sin(math.radians(q[3]))
    cB, sB = math.cos(math.radians(q[4])), math.sin(math.radians(q[4]))
    cC, sC = math.cos(math.radians(q[5])), math.sin(math.radians(q[5]))
    TY = [-cA * cB * sC - sA * cC, -sA * cB * sC + cA * cC, sB * sC]
    TZ = [cA * sB, sA * sB, cB]
    D = [HANG * v for v in TZ]                                   # 쥔 점 → 아랫변(가운데 줄) 벡터
    SU = CENTER_U if TY[0] < 0 else -CENTER_U                    # 판 가운데는 베이스 x − 쪽 (툴 y 부호 맞춤)
    CU = [SU * v for v in TY]                                    # 쥔 점 → 판 가로 가운데
    DH = math.hypot(D[0], D[1])
    if DH < 1.0:
        print(f"중단: 기운 뒤 판이 거의 수직(아래 방향 {D})"); result = "tilt_geom"; break
    DX, DY = D[0] / DH, D[1] / DH                                # 아랫변이 나간 수평 방향 → 판은 반대쪽(윗변 쪽)으로 넘어져 눕는다고 봄
    TX = cp[0] - D[0] - CU[0] + (MAT_H / 2.0) * DX               # 누운 판 가운데 = 아랫변 가운데 − (판 높이/2)·(DX, DY) = 지그 정중앙
    TYY = cp[1] - D[1] - CU[1] + (MAT_H / 2.0) * DY
    LOW = min(D[2] + CU[2] - MAT_W / 2.0 * abs(TY[2]), D[2])     # 쥔 점에서 가장 낮은 점까지 z (판 가로가 조금 기울어도)
    REL_Z = cp[2] + MATERIAL_RELEASE_GAP - LOW
    print(f"  기운 자세 {[round(v, 2) for v in q[3:]]}, J6 {j[5]:.1f}; 아랫변 벡터 {[round(v, 1) for v in D]}, 판 가운데 벡터 {[round(v, 1) for v in CU]}", flush=True)
    print(f"  지그 정중앙 ({cp[0]:.2f},{cp[1]:.2f}) 윗면 z {cp[2]:.2f} → 놓을 점 베이스 ({TX:.2f},{TYY:.2f}), 놓을 높이 z {REL_Z:.2f} "
          f"(가장 낮은 변이 지그 윗면 + {MATERIAL_RELEASE_GAP:g})", flush=True)
    r = movel(posx([TX, TYY, q[2]] + q[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r != 0:
        result = f"place_{r}"; break
    # 12-18 12:3x: 지그 높이까지 한 번에(amovel) 내리며 힘을 본다 → 닿으면 그 자리에서 멈추고 그대로 놓는다 (실기 place45.py와 같은 방식)
    fb = [0.0, 0.0, 0.0]
    for _ in range(5):
        f = get_tool_force(DR_BASE)
        fb = [fb[i] + f[i] / 5 for i in range(3)]
        wait(0.02)
    hit = None
    amovel(posx([TX, TYY, REL_Z] + q[3:]), vel=PAD_DOWN_VEL, acc=PAD_DOWN_VEL * 4, ref=DR_BASE)
    wait(0.05)
    while check_motion() != 0:
        f = get_tool_force(DR_BASE)
        dz, side = f[2] - fb[2], math.hypot(f[0] - fb[0], f[1] - fb[1])
        if dz >= MATERIAL_CONTACT_DN or abs(dz) >= PAD_FORCE_MAX or side >= PAD_SIDE_MAX:
            hit = (round(dz, 1), round(side, 1))
            if not safety.quick_stop():
                hit = "stop_failed"
            break
    while check_motion() != 0:
        wait(0.01)
    p, _ = get_current_posx(DR_BASE)
    f = get_tool_force(DR_BASE)
    print(f"  지그로 내림: z {p[2]:.2f} (목표 {REL_Z:.2f}), {'닿아서 멈춤 ' + str(hit) if hit else '안 닿음'}, 힘 변화 수직 {f[2] - fb[2]:.1f}N 수평 {math.hypot(f[0] - fb[0], f[1] - fb[1]):.1f}N", flush=True)
    if hit == "stop_failed":
        result = "stop_failed"; break
    o1, o2 = set_digital_output(DO_CLOSE, OFF), set_digital_output(DO_OPEN, ON)
    grip_memory.save("open", "material_grip 자재 놓기")
    wait(GRIP_PULSE_S)
    GRIPPED = False
    print(f"  그리퍼 열기(놓음): 출력 {DO_CLOSE}번 OFF {o1}, {DO_OPEN}번 ON {o2} → 읽은 값 {get_digital_output(DO_CLOSE)}/{get_digital_output(DO_OPEN)}, {MATERIAL_RELEASE_WAIT_S:g}초 대기", flush=True)
    wait(MATERIAL_RELEASE_WAIT_S)
    r = movel(posx([0, 0, MATERIAL_AFTER_LIFT, 0, 0, 0]), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
    if r == 0:
        print(f"STAGE 홈으로: {HOME_POSJ}", flush=True)
        r = movej(posj(HOME_POSJ), vel=HOME_J_VEL, acc=HOME_J_ACC)
    if r != 0:
        result = f"home_{r}"; break
    break

# 4) 끝: 내리다 닿아 멈춘 경우(손은 열림)만 집을 자리 위로 올린다. 쥔 뒤의 중단·정지 실패는 움직이지 않는다
r2 = movel(posx(PICK[:2] + [ABOVE_Z] + ORI), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE) if result.startswith("down_") else None
q, _ = get_current_posx(DR_BASE)
j = get_current_posj()
CODE = 0 if result == "ok" else 4 if result == "stop_failed" else 2
print(f"끝난 자리 베이스 {[round(v, 2) for v in q]}, J6 {j[5]:.1f}, 그리퍼 {'닫힘 — 자재를 쥔 채 멈춰 둠' if GRIPPED else '자재를 쥐지 않음'}, TCP {get_tcp()!r}")
print(f"전체 {time.monotonic() - T0:.1f}초, " + ("끝" if result == "ok" else f"중단 ({result}" + (f", 올림 {r2}" if r2 is not None else "") + ")"))
rclpy.shutdown()
sys.exit(CODE)
