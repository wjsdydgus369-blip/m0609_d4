#!/usr/bin/env python3
"""집어 옮기기 기능 시험 (2026-12-17). 흡착 그리퍼(지금은 젠가로 묘사)를 쥔 채로 시작한다.
DSR_ROBOT2 함수만 사용, def/class 없음. raw 서비스는 승인된 move_stop만(safety.quick_stop).

사용: python3 pick_place.py x y [--hmi] [--place=bx,by]
  x y     : 집을 자리, 자재 좌표 mm (x 0~w, y -h~0). --hmi면 화면 좌표(y 아래 +)로 받아 부호를 바꾼다
  --place : 놓을 자리 BASE x,y (기본 positions.PAD_PLACE_XY)
순서
  0. 공구 무게를 params.TOOL_NAME으로 늘 불러오고(12-17 사용자), TCP를 params.PAD_TCP_NAME으로 바꾼다. 로봇이 대기 상태일 때만. set_tcp는 자동 모드에서 −1이라(12-17 로봇에서 확인) 수동 모드로 바꿔 설정하고 자동 모드로 되돌린다
     (ws_dsr/src/rokey1/rokey1/move.py와 같은 순서). 안 바뀌면 움직이지 않는다. 끝나도 되돌리지 않는다(쥔 공구가 그대로라서)
  1. 집기: AIR_Z로 올림 → 집을 자리 위 → PAD_SEARCH_Z까지 내림 → 접촉 찾기 → PAD_HOLD_S 기다림(흡착 켬 자리) → AIR_Z
  2. 놓기: 놓을 자리 위 → PAD_SEARCH_Z까지 내림 → 접촉 찾기 → PAD_RELEASE_S 기다림(흡착 끔 자리) → AIR_Z
접촉 찾기: 내리기 직전 공중 힘을 기준으로, PAD_CHUNK mm씩 amovel로 내리며 힘을 본다. fz가 기준보다 PAD_CONTACT_DN 오르면 move_stop.
  한 번에 PAD_CHUNK만 명령하므로 통신이 멈춰도 그 이상 내려가지 않는다. 베이스 z PAD_MIN_Z까지 안 닿으면 중단하고 올린다.
흡착 켬·끔: 지금은 기다리기만 한다(젠가 묘사). 그리퍼 DO1·DO2는 건드리지 않는다(열면 젠가가 떨어짐).
종료 코드: 0 끝 / 1 움직이기 전 중단 / 2 움직이는 중 중단(올린 뒤 끝) / 4 정지 실패(움직이지 않고 끝)
"""
import math
import os
import sys
import time

import rclpy
import DR_init

DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cutter", "logic"))
from params import (AIR_Z, MOVE_VEL, MOVE_ACC, TOOL_NAME, PAD_TCP_NAME, PAD_SEARCH_Z, PAD_MIN_Z, PAD_CHUNK, PAD_DOWN_VEL,
                    PAD_CONTACT_DN, PAD_FORCE_MAX, PAD_SIDE_MAX, PAD_HOLD_S, PAD_RELEASE_S)
from positions import PAD_PLACE_XY, MATERIAL
import materials

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--")}
if len(ARGS) != 2:
    print(__doc__); sys.exit(1)
X, Y = float(ARGS[0]), float(ARGS[1])
if "hmi" in OPT:
    Y = -Y
MAT = materials.MATERIALS.get(materials.CURRENT, {})
MAT_W, MAT_H = MAT.get("w", MATERIAL), MAT.get("h", MATERIAL)
if not (0 <= X <= MAT_W and -MAT_H <= Y <= 0):
    print(f"중단: 집을 자리가 자재({MAT_W:g}x{MAT_H:g}) 밖"); sys.exit(1)
PLACE = [float(v) for v in OPT["place"].split(",")] if OPT.get("place") else list(PAD_PLACE_XY)
if len(PLACE) != 2:
    print("중단: --place=bx,by 로 준다"); sys.exit(1)
if not PAD_MIN_Z < PAD_SEARCH_Z < AIR_Z:
    print("중단: params의 PAD_MIN_Z < PAD_SEARCH_Z < AIR_Z 가 아님"); sys.exit(1)

T0 = time.monotonic()
rclpy.init()
node = rclpy.create_node("pick_place", namespace="dsr01")
DR_init.__dsr__node = node
import DSR_ROBOT2 as dr
from DSR_ROBOT2 import (wait, get_tcp, set_tcp, get_tool, set_tool, get_robot_state, get_current_posx, get_tool_force, movel, amovel, check_motion, DR_BASE,
                        set_robot_mode, get_robot_mode, ROBOT_MODE_MANUAL, ROBOT_MODE_AUTONOMOUS)
from DR_common2 import posx
import safety
import frame

safety.connect(node)
for cli in (dr._ros2_set_current_tcp, dr._ros2_set_robot_mode, dr._ros2_get_robot_mode, dr._ros2_get_current_tool,
            dr._ros2_set_current_tool, dr._ros2_get_robot_state):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)

# 0) TCP: 흡착 그리퍼(젠가) TCP로 바꾼다. 안 바뀌면 움직이지 않는다
TCP0, TOOL0, ST0 = get_tcp(), get_tool(), get_robot_state()
if ST0 != 1:
    print(f"중단: 로봇이 대기 상태가 아님 (robot_state {ST0})"); rclpy.shutdown(); sys.exit(1)
set_robot_mode(ROBOT_MODE_MANUAL)       # 공구·TCP 설정은 수동 모드에서
wait(0.5)
rt = set_tool(TOOL_NAME)                # 공구 무게는 늘 불러온다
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
ORI = list(p[3:])   # 시작할 때 자세를 끝까지 그대로 쓴다
jig = frame.register_jig()   # 이상이면 이유를 출력하고 None
if jig is None:
    rclpy.shutdown(); sys.exit(1)
bp = frame.mat_to_base(jig, X, Y, 0.0)
print(f"STAGE 준비: 공구 {get_tool()!r}, TCP {get_tcp()!r}, 집을 자리 자재 ({X:g},{Y:g}) = 베이스 ({bp[0]:.2f},{bp[1]:.2f}), "
      f"놓을 자리 베이스 ({PLACE[0]:g},{PLACE[1]:g}), 시작 위치 {[round(v, 2) for v in p[:3]]}, 좌표계 ID {jig}")

# 1) 집기 → 2) 놓기: 같은 동작을 자리만 바꿔 두 번
result, CONTACT_Z = "ok", {}
for NAME, bx, by, hold in (("집기", bp[0], bp[1], PAD_HOLD_S), ("놓기", PLACE[0], PLACE[1], PAD_RELEASE_S)):
    ts = time.monotonic()
    r = safety.lift_to_air()
    if r == 0:
        r = movel(posx([bx, by, AIR_Z] + ORI), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0:
        r = movel(posx([bx, by, PAD_SEARCH_Z] + ORI), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r != 0:
        result = f"{NAME}_move_{r}"; break
    wait(0.3)
    base = [0.0, 0.0, 0.0]   # 공중 힘 평균 (기준)
    for _ in range(5):
        f = get_tool_force(DR_BASE)
        base = [base[i] + f[i] / 5 for i in range(3)]
        wait(0.02)
    touched, z = "none", PAD_SEARCH_Z
    while touched == "none" and z > PAD_MIN_Z + 0.01:
        z = max(z - PAD_CHUNK, PAD_MIN_Z)
        amovel(posx([bx, by, z] + ORI), vel=PAD_DOWN_VEL, acc=PAD_DOWN_VEL * 4, ref=DR_BASE)
        wait(0.05)
        while check_motion() != 0:
            f = get_tool_force(DR_BASE)
            dz, side = f[2] - base[2], math.hypot(f[0] - base[0], f[1] - base[1])
            if dz >= PAD_CONTACT_DN:
                touched = "touched"
            elif abs(dz) >= PAD_FORCE_MAX or side >= PAD_SIDE_MAX:
                touched = "force_limit"
            if touched != "none":
                if not safety.quick_stop():
                    touched = "stop_failed"
                break
        if touched == "stop_failed":
            break
        while check_motion() != 0:
            wait(0.01)
    if touched == "stop_failed":
        result = "stop_failed"; break
    q, _ = get_current_posx(DR_BASE)
    f = get_tool_force(DR_BASE)
    print(f"STAGE {NAME}: {'접촉' if touched == 'touched' else '중단 ' + touched if touched != 'none' else '안 닿음'}, 베이스 z {q[2]:.2f} "
          f"({PAD_SEARCH_Z:g}에서 {PAD_SEARCH_Z - q[2]:.1f}mm 내려감), 힘 {[round(v, 1) for v in f[:3]]}, 공중 기준 {[round(v, 1) for v in base]}, "
          f"{time.monotonic() - ts:.1f}초")
    if touched != "touched":
        result = f"{NAME}_{'no_contact' if touched == 'none' else touched}"; break
    CONTACT_Z[NAME] = q[2]
    wait(hold)
    print(f"  {NAME}: {hold:g}초 기다림 ({'흡착 켬' if NAME == '집기' else '흡착 끔'} 자리, 지금은 동작 없음)")

# 3) 상승 (중단이어도 올린다. 정지가 실패했으면 움직이지 않는다)
r2 = None if result == "stop_failed" else safety.lift_to_air()
if result == "ok" and r2 != 0:
    result = "lift_failed"
CODE = 0 if result == "ok" else 4 if result == "stop_failed" else 2
print(f"닿은 높이(베이스 z): {', '.join(f'{k} {v:.2f}' for k, v in CONTACT_Z.items()) or '없음'}. TCP는 {get_tcp()!r} 그대로 둠")
print(f"전체 {time.monotonic() - T0:.1f}초, " + ("끝" if result == "ok" else f"중단 ({result}, 상승 {r2})"))
rclpy.shutdown()
sys.exit(CODE)
