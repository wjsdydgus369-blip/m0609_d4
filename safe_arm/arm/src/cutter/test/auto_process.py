#!/usr/bin/env python3
"""자동 공정 — 타일 한 장 (2026-12-17 사용자): 공급소에서 자재 집어 지그 정중앙에 놓기 → 커터칼로 → 절단 → 흡착 그리퍼로 → 조각을 쓸/버릴 자리로.
--no-supply면 자재 놓기를 빼고(사람이 지그에 올림) 절단부터. 끝날 때 쥐는 공구 = params.END_TOOL(기본 pad → 다음 타일 자재를 바로 집음).
DSR_ROBOT2 함수만 사용, def/class 없음. raw 서비스는 승인된 move_stop만(safety.quick_stop).

사용: python3 auto_process.py --lines="x1,y1,x2,y2[,line_id];..." [--material=이름] [--batch=묶음] [--check]
      [--no-supply]                        자재를 사람이 올려 둠(공급소 집기·지그 놓기 뺌)
      python3 auto_process.py --change     공구 바꾸기만: 지금 TCP로 쥔 공구를 알고 그 자리에 놓은 뒤 다른 공구를 집는다(TCP도 바뀜)
  --lines : 자를 선(안 주면 positions.AUTO_LINES 고정 선), 화면 좌표(HMI·tile.json과 같음: 왼쪽 위 원점, y 아래 +). line_id가 있으면 결과 줄(LINE_RESULT)에 붙인다(웹 기록용)
  --check : 로봇에 연결하지 않고 조각 나누기·순서·빠진 좌표만 출력
조각: 선으로 판(MAT_W×MAT_H)을 1mm 칸으로 나눠(선에서 PIECE_GAP 안은 칼 자국) 이어진 칸끼리 조각 1개.
      집는 점 = 조각 안에서 가장자리·칼 자국에서 가장 먼 칸(흡착판이 조각 밖으로 덜 나가게). PIECE_MIN_AREA보다 작으면 집지 않음.
      버릴 부분 지정은 나중에 → 지금은 모든 조각 = 쓸 부분(KEEP_PLACE_XY에 쌓음, 놓는 높이는 접촉으로 찾음)
순서: (흡착 그리퍼를 쥐고 있으면 먼저 커터칼로) → 선마다 line_cut.py → 커터칼 보관·흡착 그리퍼 집기 → 조각마다 집기·놓기 → END_TOOL이 knife면 커터칼로 되돌림
툴 체인지(사용자 12-17): 지금 TCP로 쥔 공구를 안다(knife_tmp = 커터칼, GripperDA_v2 = 흡착 그리퍼). 보관 자리는 그 자리 공구의 TCP로 찍은 좌표 →
  쥔 공구 TCP 그대로 그 공구 자리 위 TOOL_ABOVE → 곧게 내림 → 그리퍼 열기(DO2) 1초 → 올림 → TCP를 다른 공구 것으로 → 다른 공구 자리 → 내림 → 닫기(DO1) → 올림
  → 바꾼 공구의 TCP가 그대로 남는다 (TCP·공구 설정은 수동 모드에서)
종료 코드: 0 끝 / 1 움직이기 전 중단(좌표 없음 포함) / 2 움직이는 중 중단(올린 뒤) / 4 정지 실패 / 그 밖 = line_cut 종료 코드
"""
import collections
import json
import math
import os
import subprocess
import sys
import time

import rclpy
import DR_init

DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
HERE = os.path.dirname(os.path.abspath(__file__))
LOGIC = os.path.join(HERE, "..", "cutter", "logic")
LOGS = os.path.join(HERE, "..", "logs")
sys.path.insert(0, LOGIC)
from params import (AIR_Z, MOVE_VEL, MOVE_ACC, TOOL_NAME, TCP_NAME, PAD_TCP_NAME, PAD_SEARCH_Z, PAD_MIN_Z, PAD_CHUNK,
                    PAD_DOWN_VEL, PAD_CONTACT_DN, PAD_FORCE_MAX, PAD_SIDE_MAX, PAD_HOLD_S, PAD_RELEASE_S,
                    DO_CLOSE, DO_OPEN, GRIP_PULSE_S, TOOL_ABOVE, TOOL_VEL, TOOL_ACC, TOOL_SETTLE_S,
                    PIECE_GAP, PIECE_MIN_AREA, PAD_RADIUS, END_TOOL, SUPPLY_ABOVE, APPROACH_ABOVE, PAD_SURFACE_Z)
from positions import TOOL_KNIFE_STORE, TOOL_PAD_STORE, KEEP_PLACE_XY, DISCARD_PLACE_XY, SUPPLY_PICK, AUTO_LINES, MATERIAL
import materials

# 1) 인자 읽기·검사 (로봇 연결 전)
OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--")}
MAT_NAME = OPT.get("material", materials.CURRENT)
if MAT_NAME not in materials.MATERIALS:
    print(f"중단: 소재 '{MAT_NAME}'가 materials.py에 없음"); sys.exit(1)
MAT_W, MAT_H = materials.MATERIALS[MAT_NAME].get("w", MATERIAL), materials.MATERIALS[MAT_NAME].get("h", MATERIAL)
try:
    LINES = [[float(v) for v in s.split(",")] for s in OPT.get("lines", "").split(";") if s.strip()]
except ValueError:
    print(__doc__); sys.exit(1)
CHANGE_ONLY = "change" in OPT
if not LINES and not CHANGE_ONLY:   # 선을 안 주면 고정 선(positions.AUTO_LINES, 사용자 12-17)
    LINES = [list(map(float, l)) for l in AUTO_LINES]
SUPPLY = not CHANGE_ONLY and "no-supply" not in OPT
if (not LINES and not CHANGE_ONLY) or any(len(l) not in (4, 5) for l in LINES):
    print("중단: --lines는 선마다 x1,y1,x2,y2[,line_id]"); sys.exit(1)
if any(not (0 <= v <= W) for l in LINES for v, W in zip(l[:4], (MAT_W, MAT_H, MAT_W, MAT_H))):
    print(f"중단: 선 좌표가 자재({MAT_W:g}x{MAT_H:g}) 밖"); sys.exit(1)

# 2) 조각 나누기 (화면 좌표, 1mm 칸). 선에서 PIECE_GAP 안 = 칼 자국
NX, NY = (0, 0) if CHANGE_ONLY else (int(MAT_W), int(MAT_H))
CUT = [[False] * NY for _ in range(NX)]
for x1, y1, x2, y2 in (l[:4] for l in LINES):
    dx, dy = x2 - x1, y2 - y1
    LL = dx * dx + dy * dy
    for i in range(NX):
        for j in range(NY):
            cx, cy = i + 0.5, j + 0.5
            t = max(0.0, min(1.0, ((cx - x1) * dx + (cy - y1) * dy) / LL)) if LL > 0 else 0.0
            if math.hypot(cx - x1 - t * dx, cy - y1 - t * dy) <= PIECE_GAP:
                CUT[i][j] = True
# 가장자리·칼 자국까지 거리(두 번 훑는 근사 거리 변환, 대각 1.414)
D = [[0.0 if CUT[i][j] else min(i + 0.5, NX - i - 0.5, j + 0.5, NY - j - 0.5) for j in range(NY)] for i in range(NX)]
for i in range(NX):
    for j in range(NY):
        for di, dj, w in ((-1, 0, 1.0), (0, -1, 1.0), (-1, -1, 1.414), (-1, 1, 1.414)):
            if 0 <= i + di < NX and 0 <= j + dj < NY and D[i + di][j + dj] + w < D[i][j]:
                D[i][j] = D[i + di][j + dj] + w
for i in range(NX - 1, -1, -1):
    for j in range(NY - 1, -1, -1):
        for di, dj, w in ((1, 0, 1.0), (0, 1, 1.0), (1, 1, 1.414), (1, -1, 1.414)):
            if 0 <= i + di < NX and 0 <= j + dj < NY and D[i + di][j + dj] + w < D[i][j]:
                D[i][j] = D[i + di][j + dj] + w
LABEL = [[0] * NY for _ in range(NX)]
PIECES = []   # [집는 x, 집는 y, 종류, 넓이 mm², 집는 점 여유 mm]
for i0 in range(NX):
    for j0 in range(NY):
        if CUT[i0][j0] or LABEL[i0][j0]:
            continue
        LABEL[i0][j0] = len(PIECES) + 1
        q, cells = collections.deque([(i0, j0)]), []
        while q:
            i, j = q.popleft()
            cells.append((i, j))
            for ni, nj in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if 0 <= ni < NX and 0 <= nj < NY and not CUT[ni][nj] and not LABEL[ni][nj]:
                    LABEL[ni][nj] = LABEL[i0][j0]
                    q.append((ni, nj))
        area = float(len(cells))
        gx, gy = sum(c[0] + 0.5 for c in cells) / area, sum(c[1] + 0.5 for c in cells) / area
        best = None   # 가장자리에서 가장 먼 칸, 같으면 무게중심에 가까운 칸
        for c in cells:
            score = (round(D[c[0]][c[1]], 1), -math.hypot(c[0] + 0.5 - gx, c[1] + 0.5 - gy))
            if best is None or score > best[0]:
                best = (score, c)
        bi, bj = best[1]
        PIECES.append([bi + 0.5, bj + 0.5, "keep", area, D[bi][bj]])
        if area < PIECE_MIN_AREA:
            PIECES[-1][2] = "skip"
KEEP = [p for p in PIECES if p[2] != "skip"]
print("공구 바꾸기만" if CHANGE_ONLY else f"자동 공정: 소재 {MAT_NAME}, 선 {len(LINES)}개 → 조각 {len(PIECES)}개 (집을 것 {len(KEEP)}, 부스러기 {len(PIECES) - len(KEEP)})")
for k, (px, py, kind, area, clr) in enumerate(PIECES):
    print(f"  조각 {k + 1}: 넓이 {area:.0f}mm², 집는 점 화면 ({px:g},{py:g}), 가장자리까지 {clr:.1f}mm"
          + (" → 부스러기, 안 집음" if kind == "skip" else (f" (흡착판 반지름 {PAD_RADIUS:g}mm보다 좁음 — 놓칠 수 있음)" if clr < PAD_RADIUS else "")))
MISSING = [n for n, v in (("TOOL_KNIFE_STORE(커터칼 보관)", TOOL_KNIFE_STORE), ("TOOL_PAD_STORE(흡착 그리퍼 보관)", TOOL_PAD_STORE),
                          ("KEEP_PLACE_XY(쓸 부분 자리)", KEEP_PLACE_XY), ("SUPPLY_PICK(공급소 집기)", SUPPLY_PICK))
           if v is None and not (CHANGE_ONLY and ("KEEP" in n or "SUPPLY" in n)) and not (not SUPPLY and "SUPPLY" in n)]
print(f"  빠진 좌표: {MISSING or '없음'}")
if "check" in OPT:
    sys.exit(0)
if MISSING:
    print(f"중단: 좌표 없음 {MISSING} → positions.py에 넣은 뒤 다시 (움직이지 않음)"); sys.exit(1)

# 3) 로봇 연결
T0 = time.monotonic()
rclpy.init()
node = rclpy.create_node("auto_process", namespace="dsr01")
DR_init.__dsr__node = node
import DSR_ROBOT2 as dr
from DSR_ROBOT2 import (wait, get_tcp, set_tcp, get_tool, set_tool, get_robot_state, get_robot_mode, set_robot_mode,
                        get_current_posx, get_tool_force, movel, amovel, check_motion, set_digital_output,
                        DR_BASE, ON, OFF, ROBOT_MODE_MANUAL, ROBOT_MODE_AUTONOMOUS)
from DR_common2 import posx
import safety
import frame

safety.connect(node)
for cli in (dr._ros2_set_current_tcp, dr._ros2_get_current_tool, dr._ros2_set_current_tool, dr._ros2_get_robot_state,
            dr._ros2_get_robot_mode, dr._ros2_set_robot_mode, dr._ros2_set_digital_output):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
if get_robot_state() != 1:
    print(f"중단: 로봇이 대기 상태가 아님 (robot_state {get_robot_state()})"); rclpy.shutdown(); sys.exit(1)
TCP0 = get_tcp()   # 지금 쥔 공구 = 지금 TCP로 판단 (사용자 12-17: knife_tmp = 커터칼, GripperDA_v2 = 흡착 그리퍼)
if SUPPLY and TCP0 != PAD_TCP_NAME:
    # 사용자 12-17: 자동 공정은 자재 옮기기부터 → 흡착 그리퍼를 쥐고 시작한다고 보고 TCP를 GripperDA_v2로 자동 설정 (수동 모드에서만 됨)
    set_robot_mode(ROBOT_MODE_MANUAL); wait(0.5)
    set_tool(TOOL_NAME); r = set_tcp(PAD_TCP_NAME)
    set_robot_mode(ROBOT_MODE_AUTONOMOUS); wait(0.5)
    print(f"  시작 TCP {TCP0!r} → set_tcp({PAD_TCP_NAME!r}) {r}, 지금 TCP {get_tcp()!r}, 공구 {get_tool()!r}, robot_mode {get_robot_mode()}")
    TCP0 = get_tcp()
    if TCP0 != PAD_TCP_NAME or get_robot_mode() != ROBOT_MODE_AUTONOMOUS:
        print(f"중단: 시작 TCP를 {PAD_TCP_NAME}로 못 바꿈"); rclpy.shutdown(); sys.exit(1)
if TCP0 not in (TCP_NAME, PAD_TCP_NAME):
    print(f"중단: 지금 TCP {TCP0!r}로는 쥔 공구를 모름 → TP에서 {TCP_NAME}(커터칼) 또는 {PAD_TCP_NAME}(흡착 그리퍼)를 고른 뒤 다시"); rclpy.shutdown(); sys.exit(1)
HOLD = "pad" if TCP0 == PAD_TCP_NAME else "knife"
jig = frame.register_jig()
if jig is None:
    rclpy.shutdown(); sys.exit(1)

# 4) 순서 만들기: (종류, 이름, 값...)
STEPS = []
CHANGE = {"knife": [("tcp", "커터칼 TCP", TCP_NAME), ("tool", "커터칼 보관", TOOL_KNIFE_STORE, DO_OPEN),
                    ("tcp", "흡착 그리퍼 TCP", PAD_TCP_NAME), ("tool", "흡착 그리퍼 집기", TOOL_PAD_STORE, DO_CLOSE)],
          "pad": [("tcp", "흡착 그리퍼 TCP", PAD_TCP_NAME), ("tool", "흡착 그리퍼 보관", TOOL_PAD_STORE, DO_OPEN),
                  ("tcp", "커터칼 TCP", TCP_NAME), ("tool", "커터칼 집기", TOOL_KNIFE_STORE, DO_CLOSE)]}
# 쥔 공구 → 다른 공구. 보관 자리는 그 자리 공구의 TCP로 찍은 좌표라 그 TCP로 바꾼 뒤 간다(빈 그리퍼로 집으러 갈 때도 같은 플랜지 위치)
if CHANGE_ONLY:
    STEPS += CHANGE[HOLD]
if SUPPLY:   # 공급소에서 자재를 집어 지그 정중앙(자재 좌표 가운데)에 놓는다. 찍은 자세 그대로(공급소 판이 지그와 같은 방향이라고 봄, 미확인)
    if HOLD == "knife":
        STEPS += CHANGE["knife"]
    cp = frame.mat_to_base(jig, MAT_W / 2.0, -MAT_H / 2.0, 0.0)
    STEPS += [("touch", "자재 집기(공급소)", SUPPLY_PICK[0], SUPPLY_PICK[1], PAD_HOLD_S, list(SUPPLY_PICK[3:]), SUPPLY_PICK[2], SUPPLY_ABOVE),
              ("touch", "자재 놓기(지그 정중앙)", cp[0], cp[1], PAD_RELEASE_S, list(SUPPLY_PICK[3:]), PAD_SURFACE_Z, SUPPLY_ABOVE)]
    STEPS += CHANGE["pad"]
elif HOLD == "pad" and not CHANGE_ONLY:
    STEPS += CHANGE["pad"]
STEPS += [] if CHANGE_ONLY else [("cut", f"절단 {k + 1}/{len(LINES)}", l) for k, l in enumerate(LINES)]
if KEEP and not CHANGE_ONLY:
    STEPS += CHANGE["knife"]
    for k, (px, py, kind, area, clr) in enumerate(KEEP):
        bp = frame.mat_to_base(jig, px, -py, 0.0)   # 화면 → 자재(y 부호) → 베이스
        dst = KEEP_PLACE_XY if kind == "keep" else DISCARD_PLACE_XY
        STEPS += [("touch", f"옮기기 {k + 1}/{len(KEEP)} 집기", bp[0], bp[1], PAD_HOLD_S, None, PAD_SURFACE_Z, SUPPLY_ABOVE),
                  ("touch", f"옮기기 {k + 1}/{len(KEEP)} 놓기({'쓸' if kind == 'keep' else '버릴'} 부분)", dst[0], dst[1], PAD_RELEASE_S,
                   None, PAD_SURFACE_Z, APPROACH_ABOVE)]   # 놓는 자리는 조각이 쌓이므로 50mm 위부터 접촉 찾기
    if END_TOOL == "knife":
        STEPS += CHANGE["pad"]
elif not CHANGE_ONLY and END_TOOL == "pad":
    STEPS += CHANGE["knife"]
print(f"STAGE 준비: 쥔 공구 {HOLD}, 단계 {len(STEPS)}개, 좌표계 ID {jig}", flush=True)

# 5) 실행
result = "ok"
for step in STEPS:
    kind, NAME = step[0], step[1]
    if kind == "cut":
        l = step[2]
        lid = int(l[4]) if len(l) > 4 else None
        print(f"STAGE {NAME}: ({l[0]:g},{l[1]:g})→({l[2]:g},{l[3]:g})", flush=True)
        os.makedirs(LOGS, exist_ok=True)
        lpath = os.path.join(LOGS, f"auto_line_{os.getpid()}_{lid if lid is not None else NAME.split()[1].replace('/', 'of')}.log")
        cmd = [sys.executable, "-u", os.path.join(LOGIC, "line_cut.py")] + [str(v) for v in l[:4]] + ["--hmi", f"--material={MAT_NAME}"] \
            + ([f"--batch={OPT['batch']}"] if OPT.get("batch") else [])
        print(f"LINE_START {lid}", flush=True)
        with open(lpath, "w") as lf:
            child = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for out in child.stdout:
                lf.write(out); lf.flush()
                print(out, end="", flush=True)
            rc = child.wait()
        print(f"LINE_RESULT {lid} {rc} {child.pid} {lpath}", flush=True)   # 웹 기록용: 선 번호, 종료 코드, line_cut PID(CSV 찾기), 선 로그
        if rc != 0:
            result = f"cut_{rc}"; break
    elif kind == "tcp":
        if get_tcp() != step[2]:
            if get_robot_state() != 1:
                result = f"tcp_state_{get_robot_state()}"; break
            set_robot_mode(ROBOT_MODE_MANUAL)   # TCP·공구 설정은 수동 모드에서 (자동 모드에서 −1, 12-17 확인)
            wait(0.5)
            set_tool(TOOL_NAME)
            r = set_tcp(step[2])
            set_robot_mode(ROBOT_MODE_AUTONOMOUS)
            wait(0.5)
            print(f"  {NAME}: set_tcp({step[2]!r}) {r}, 지금 TCP {get_tcp()!r}, 공구 {get_tool()!r}, robot_mode {get_robot_mode()}")
        if get_tcp() != step[2] or get_robot_mode() != ROBOT_MODE_AUTONOMOUS:
            result = f"tcp_{step[2]}"; break
    elif kind == "tool":
        STORE, DO = step[2], step[3]
        print(f"STAGE 툴 체인지: {NAME} 자리 {[round(v, 2) for v in STORE]}", flush=True)
        above = list(STORE[:2]) + [STORE[2] + TOOL_ABOVE] + list(STORE[3:])
        r = safety.lift_to_air()
        if r == 0:
            r = movel(posx(list(STORE[:2]) + [max(AIR_Z, above[2])] + list(STORE[3:])), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if r == 0:
            r = movel(posx(above), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if r == 0:
            r = movel(posx(list(STORE)), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
        if r != 0:
            result = f"{NAME}_move_{r}"; break
        r1 = set_digital_output(DO, ON)
        wait(GRIP_PULSE_S)
        r2 = set_digital_output(DO, OFF)
        wait(TOOL_SETTLE_S)
        print(f"  그리퍼 {'열기' if DO == DO_OPEN else '닫기'}: 출력 {DO} ON {r1} / OFF {r2}")
        r = movel(posx(above), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
        if r != 0:
            result = f"{NAME}_lift_{r}"; break
    elif kind == "touch":   # 접촉 찾기로 내려 닿고 기다린 뒤 올림 (pick_place.py와 같은 방식)
        bx, by, hold = step[2], step[3], step[4]
        ori_set = step[5] if len(step) > 5 else None          # 정한 자세(공급소 집기·지그 놓기), 없으면 지금 자세
        surf = step[6]                                       # 닿을 것으로 보는 높이 (공급소 = 찍은 z, 그 밖 = PAD_SURFACE_Z)
        z_above = surf + APPROACH_ABOVE                      # 50mm 위에서 곧게 내려간다(사용자)
        z_start = min(surf + step[7], z_above)               # 여기까지는 빠르게, 아래는 접촉 찾기
        ts = time.monotonic()
        print(f"STAGE {NAME}: 베이스 ({bx:.2f},{by:.2f})", flush=True)
        p, _ = get_current_posx(DR_BASE)
        if abs(abs(p[4]) - 180.0) > 5.0:
            result = f"tool_not_down_B{p[4]:.1f}"; break
        ORI = list(ori_set) if ori_set else list(p[3:])
        r = safety.lift_to_air()
        if r == 0:
            r = movel(posx([bx, by, max(AIR_Z, z_above)] + ORI), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if r == 0:
            r = movel(posx([bx, by, z_above] + ORI), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if r == 0 and z_start < z_above:
            r = movel(posx([bx, by, z_start] + ORI), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
        if r != 0:
            result = f"{NAME}_move_{r}"; break
        wait(0.3)
        base = [0.0, 0.0, 0.0]   # 공중 힘 평균 (기준)
        for _ in range(5):
            f = get_tool_force(DR_BASE)
            base = [base[i] + f[i] / 5 for i in range(3)]
            wait(0.02)
        touched, z = "none", z_start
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
        print(f"  {'접촉' if touched == 'touched' else '중단 ' + touched if touched != 'none' else '안 닿음'}, 베이스 z {q[2]:.2f}, "
              f"힘 변화 {round(f[2] - base[2], 1)}N, {time.monotonic() - ts:.1f}초")
        if touched != "touched":
            result = f"{NAME}_{'no_contact' if touched == 'none' else touched}"; break
        wait(hold)   # 흡착 켬·끔 자리 (지금은 기다리기만, 그리퍼 출력은 건드리지 않음)
        r = safety.lift_to_air()
        if r != 0:
            result = f"{NAME}_lift_{r}"; break

# 6) 상승 (정지가 실패했으면 움직이지 않는다)
r2 = None if result == "stop_failed" else safety.lift_to_air()
if result == "ok" and r2 != 0:
    result = "lift_failed"
CODE = 0 if result == "ok" else 4 if result == "stop_failed" else (int(result[4:]) if result.startswith("cut_") else 2)
print(f"TCP {get_tcp()!r}, 공구 {get_tool()!r}. 전체 {time.monotonic() - T0:.1f}초, " + ("끝" if result == "ok" else f"중단 ({result}, 상승 {r2})"))
rclpy.shutdown()
sys.exit(CODE)
