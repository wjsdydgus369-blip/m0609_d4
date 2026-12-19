#!/usr/bin/env python3
"""자동 공정 — 타일 한 장 (2026-12-17 사용자): 자재 집어 지그에 놓기 → 커터칼로 → 절단 → 흡착 그리퍼로 → 조각을 쓸/버릴 자리로.
자재 집어 지그에 놓기(12-18 사용자): 흡착 그리퍼 대신 RG2 그리퍼로 세워 둔 자재를 집어 Ry 기울여 지그에 놓고 홈 = test/material_grip.py를 그대로 실행(빈 손에서, 쥔 공구는 먼저 내려놓음).
--no-supply면 자재 놓기를 빼고(사람이 지그에 올림) 절단부터. 끝날 때 쥐는 공구 = params.END_TOOL(12-17 기본 none → 흡착 그리퍼까지 내려놓고 홈으로).
DSR_ROBOT2 함수만 사용, def/class 없음. raw 서비스는 승인된 move_stop만(safety.quick_stop).

사용: python3 auto_process.py --lines="x1,y1,x2,y2[,line_id];..." [--material=이름] [--batch=묶음] [--cut-vel=mm/s] [--check]
      [--cut-vel=mm/s]                     끌기 속도만 바꿔 line_cut.py에 그대로 넘김(웹 조건 튜닝 적용, 12-18). 범위는 params.CUT_VEL_RANGE
      [--no-supply]                        자재를 사람이 올려 둠(공급소 집기·지그 놓기 뺌)
      [--tool-skip]                        (12-18, 기본 꺼짐) 선마다 line_cut이 공구 무게가 이미 맞으면 모드 전환을 건너뜀. 환경 변수 TOOL_SKIP=1도 같음
      [--stop-on-fail]                     (12-18 저녁) 선·자재 단계가 실패하면 남은 작업을 그만둠(예전). 기본은 그 선을 LINE_RETRY(1)번 다시 한 뒤 건너뛰고 이어 감. FAIL_POLICY=abort도 같음
      [--no-auto-plunge] [--no-order] [--no-abort-cleanup]  (12-18 오후 기본 켬, 환경 변수 AUTO_PLUNGE·CUT_ORDER·ABORT_CLEANUP=0으로도 끔)
                                           지그에 걸리는 선 수직 내리기 / 재단 순서·방향 최적화 / 실패 뒤 공구 정리·홈
      python3 auto_process.py --probe-knife  커터칼 집는 자리 확인: (흡착 그리퍼를 쥐고 있으면 내려놓고) 빈 손으로 찍은 좌표까지 힘을 보며 내려가 멈춰 둔다
      python3 auto_process.py --grab-knife 커터칼 집기만: 빈 손일 때 커터칼 TCP로 바꾸고 보관 자리에서 집는다(흡착 그리퍼 자리로는 가지 않음). 무엇을 쥐고 있으면 움직이지 않음
      python3 auto_process.py --change     공구 바꾸기만: 쥔 공구를 그 자리에 놓고 다른 공구를 집는다(TCP도 바뀜). 빈 손이면 흡착 그리퍼를 집는다
쥔 공구: 그리퍼 출력이 열림(DO_OPEN 켜짐) = 빈 손, 닫힘(DO_CLOSE 켜짐) = 쥠 → TCP 이름으로 어느 공구인지. 그 밖은 움직이기 전 중단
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
from params import AUTO_PLUNGE as AUTO_PLUNGE_DEFAULT   # 팀 7ea7fbd: params.AUTO_PLUNGE = False면 끔(--auto-plunge로 다시 켬)
from params import (CUT_VEL_RANGE, PAD_GRAB_EXTRA_LIFT, AIR_Z, MOVE_VEL, MOVE_ACC, TOOL_NAME, TCP_NAME, PAD_TCP_NAME, PAD_MIN_Z,
                    PAD_DOWN_VEL, PAD_CONTACT_DN, PAD_FORCE_MAX, PAD_SIDE_MAX, PAD_HOLD_S, PLACE_STACK_HOLD_S, PLACE_STACK_ABOVE,
                    DO_CLOSE, DO_OPEN, GRIP_PULSE_S, TOOL_ABOVE, TOOL_VEL, TOOL_ACC, TOOL_SETTLE_S,
                    PIECE_GAP, PIECE_MIN_AREA, PAD_RADIUS, END_TOOL, SUPPLY_ABOVE, APPROACH_ABOVE, PAD_SURFACE_Z, PAD_EMPTY_Z, PAD_EMPTY_MIN_THICK,
                    PAD_PUT_SOFT_Z, PAD_PUT_VEL, PAD_PUT_ACC, PAD_PUT_STX,
                    J6_LIMIT, J6_TURN_VEL, J6_TURN_ACC, HOME_J_VEL, HOME_J_ACC, HOME_J_TOL)
from positions import (TOOL_KNIFE_STORE, TOOL_PAD_STORE, KEEP_PLACE_XY, DISCARD_PLACE_XY, AUTO_LINES, MATERIAL,
                       PAD_STORE_SIDE, JIG_KEEPOUT, HOME_POSJ, MATERIAL_PICK_TOP)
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
PROBE = "probe-knife" in OPT            # 커터칼 집는 자리 확인: 빈 손으로 찍은 좌표까지 힘을 보며 내려가 그 자리에 멈춰 둔다(그리퍼는 건드리지 않음)
PUT_ONLY = "put-tool" in OPT            # 쥔 공구를 제자리에 놓기만(사용자 12-17): 다른 공구는 집지 않는다
GRAB_KNIFE = "grab-knife" in OPT        # 커터칼 집기만(사용자 12-17 19:4x "나이프 집기 코드 실행"): 빈 손 → 커터칼 TCP → 보관 자리에서 집기
TOOL_SKIP = "tool-skip" in OPT or os.environ.get("TOOL_SKIP") == "1"
# 12-18 오후 기본 켬(사용자 "옵튜나·RLS·이상탐지·예외처리 다 적용"). 끄려면 --no-… 옵션 또는 환경 변수 =0 (웹으로 돌릴 때는 웹을 그 환경 변수로 띄움)
_on = lambda opt, env: "no-" + opt not in OPT and (opt in OPT or os.environ.get(env, "1") == "1")
AUTO_PLUNGE = _on("auto-plunge", "AUTO_PLUNGE") and (AUTO_PLUNGE_DEFAULT or "auto-plunge" in OPT)       # 지그에 걸리는 선을 양쪽 수직 내리기로 자름 (끄면 그런 선이 있으면 시작 전 거부)
CUT_ORDER = _on("order", "CUT_ORDER")                 # 재단 순서·방향 최적화 (끄면 받은 순서 그대로)
ABORT_CLEANUP = _on("abort-cleanup", "ABORT_CLEANUP") # 절단·자재 단계 실패 뒤 공구 정리·홈 (끄면 올린 자리에서 멈춤). 킥백 잠금·정지 실패면 켜져 있어도 움직이지 않음
# 12-18 저녁(사용자 "무조건 움직이게"): 선 하나가 실패해도 공정 전체를 끝내지 않는다.
#   선 실패(재단 중 멈춤·밖에서 멈춤·드라이버 무응답) → 로봇이 대기 상태면 올려서 그 선을 LINE_RETRY번 다시 → 그래도 안 되면 건너뛰고 다음 단계.
#   자재 단계 실패도 건너뛰고 다음으로. 멈추는 것: 킥백·힘 한계·정지 실패·로봇 대기 상태 아님(보호 정지 등)·신호(웹 비상정지)·공구/홈 단계 실패·그리퍼 상태 모름
#   예전(실패하면 남은 작업 그만두고 공구 정리·홈)으로: --stop-on-fail 또는 FAIL_POLICY=abort
FAIL_POLICY = "abort" if "stop-on-fail" in OPT or os.environ.get("FAIL_POLICY") == "abort" else "continue"
LINE_RETRY = max(0, int(os.environ.get("LINE_RETRY", "1") or 0))
DANGER = ("kickback", "side_force_limit", "z_force_limit", "stop_failed")   # line_cut 패스 결과 중 이것이면 다시 하지도 이어 가지도 않음
CHANGE_ONLY = "change" in OPT or PROBE or PUT_ONLY or GRAB_KNIFE
if not LINES and not CHANGE_ONLY:   # 선을 안 주면 고정 선(positions.AUTO_LINES, 사용자 12-17)
    LINES = [list(map(float, l)) for l in AUTO_LINES]
SUPPLY = not CHANGE_ONLY and "no-supply" not in OPT
CUT_VEL_OPT = []                        # --cut-vel: 움직이기 전에 범위를 보고 line_cut.py에 그대로 넘긴다(12-18)
if "cut-vel" in OPT:
    try:
        _v = float(OPT["cut-vel"])
    except ValueError:
        print(f"중단: --cut-vel={OPT['cut-vel']}가 숫자가 아님"); sys.exit(1)
    if not CUT_VEL_RANGE[0] <= _v <= CUT_VEL_RANGE[1]:
        print(f"중단: 끌기 속도 {_v:g}mm/s가 {CUT_VEL_RANGE[0]:g}~{CUT_VEL_RANGE[1]:g} 밖(params.CUT_VEL_RANGE)"); sys.exit(1)
    CUT_VEL_OPT = [f"--cut-vel={_v:g}"]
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
PIECES = []   # [집는 x, 집는 y, 종류, 넓이 mm², 집는 점 여유 mm, 지그 블록에 닿는 변 길이 mm]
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
        jig_len = 0   # 이 조각의 바깥 변 중 지그 블록(positions.JIG_KEEPOUT, 자재 좌표 y − → 화면 y +)이 붙은 길이 mm
        for i, j in cells:
            for ka, kb, kc, kd in JIG_KEEPOUT:
                if kb == kd and j == (0 if kb == 0 else NY - 1) and min(ka, kc) <= i + 0.5 <= max(ka, kc):       # 위·아래 변의 블록
                    jig_len += 1
                if ka == kc and i == (0 if ka == 0 else NX - 1) and min(-kb, -kd) <= j + 0.5 <= max(-kb, -kd):   # 왼쪽·오른쪽 변의 블록
                    jig_len += 1
        PIECES.append([bi + 0.5, bj + 0.5, "keep", area, D[bi][bj], jig_len])
        if area < PIECE_MIN_AREA:
            PIECES[-1][2] = "skip"
# 12-19 사용자 "버릴 부분 쓸 부분 나눠서 구역 이동": --keep={"polys":[...],"holes":[...]}(판 화면 좌표)이 있으면
#   집는 점이 쓸 부분 영역 안인 조각 = 쓸 부분(KEEP_PLACE_XY), 밖 = 버릴 부분(DISCARD_PLACE_XY). 없으면 예전처럼 모두 쓸 부분
def _inside(x, y, poly):
    c = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            c = not c
    return c
KEEP_AREA = None
if OPT.get("keep"):
    try:
        KEEP_AREA = json.loads(OPT["keep"])
    except ValueError:
        print("중단: --keep 형식이 틀림"); sys.exit(1)
    for p in PIECES:
        if p[2] == "skip":
            continue
        inn = any(_inside(p[0], p[1], q) for q in KEEP_AREA.get("polys") or []) and not any(_inside(p[0], p[1], q) for q in KEEP_AREA.get("holes") or [])
        p[2] = "keep" if inn else "discard"
    print("  쓸·버릴 부분: " + ", ".join(f"조각 {n + 1} {'쓸' if p[2] == 'keep' else '버릴' if p[2] == 'discard' else '부스러기'}" for n, p in enumerate(PIECES))
          + ("" if DISCARD_PLACE_XY else " (버릴 부분 자리 DISCARD_PLACE_XY가 아직 없어 버릴 부분도 쓸 부분 자리에 놓음)"), flush=True)
# 집는 순서(12-17 사용자): 지그 없는 쪽 조각부터 = 지그 블록에 닿는 변이 짧은 조각 먼저 (같으면 조각 번호 순)
KEEP = [p for _, _, p in sorted((p[5], n, p) for n, p in enumerate(PIECES) if p[2] != "skip")]
# 12-18 사용자 "데코타일은 바닥 종이를 자르지 않으니 중심점을 잡고 옮기게": 소재에 whole_move가 있으면(데코타일) 조각마다 집지 않고
#   판 전체를 한 번 집어 통째로 쓸 부분 자리(KEEP_PLACE_XY)로 옮긴다. 집는 점 = 판 중심에서 가장 가까운, 칼 자국·가장자리에서 PAD_RADIUS 이상 떨어진 칸
#   (흡착판이 칼 자국 위에 걸리면 공기가 새므로). 그런 칸이 없으면 칼 자국에서 가장 먼 칸. --pieces = 조각마다(예전), --whole-move = 어느 소재든 통째로
WHOLE_MOVE = "pieces" not in OPT and ("whole-move" in OPT or bool(materials.MATERIALS[MAT_NAME].get("whole_move")))
if WHOLE_MOVE and PIECES:
    CX, CY = MAT_W / 2, MAT_H / 2
    ok = [(math.hypot(i + 0.5 - CX, j + 0.5 - CY), i, j) for i in range(NX) for j in range(NY) if not CUT[i][j] and D[i][j] >= PAD_RADIUS]
    if ok:
        _, wi, wj = min(ok)
    else:
        _, wi, wj = max((D[i][j], i, j) for i in range(NX) for j in range(NY) if not CUT[i][j])
    print(f"통째로 옮기기(소재 {MAT_NAME}): 조각 {len(PIECES)}개가 밑면 종이로 붙어 있음 → 판 중심 ({CX:g},{CY:g})에 가장 가까운 집는 점 화면 ({wi + 0.5:g},{wj + 0.5:g}),"
          f" 중심에서 {math.hypot(wi + 0.5 - CX, wj + 0.5 - CY):.1f}mm, 칼 자국·가장자리까지 {D[wi][wj]:.1f}mm"
          + ("" if ok else f" (흡착판 반지름 {PAD_RADIUS:g}mm보다 가까움 — 공기가 샐 수 있음)"), flush=True)
    PIECES = [[wi + 0.5, wj + 0.5, "keep", float(MAT_W * MAT_H), D[wi][wj], 0]]
    KEEP = list(PIECES)
print("커터칼 집기만" if GRAB_KNIFE else "쥔 공구 제자리에 놓기만" if PUT_ONLY else "커터칼 집는 자리 확인" if PROBE else "공구 바꾸기만" if CHANGE_ONLY else f"자동 공정: 소재 {MAT_NAME}, 선 {len(LINES)}개 → 조각 {len(PIECES)}개 (집을 것 {len(KEEP)}, 부스러기 {len(PIECES) - len(KEEP)})")
for k, (px, py, kind, area, clr, jig_len) in enumerate(PIECES):
    print(f"  조각 {k + 1}: 넓이 {area:.0f}mm², 집는 점 화면 ({px:g},{py:g}), 가장자리까지 {clr:.1f}mm, 지그에 닿는 변 {jig_len}mm"
          + (" → 부스러기, 안 집음" if kind == "skip" else (f" (흡착판 반지름 {PAD_RADIUS:g}mm보다 좁음 — 놓칠 수 있음)" if clr < PAD_RADIUS else "")))
if KEEP:
    print("  집는 순서(지그 없는 쪽부터): " + " → ".join(f"조각 {PIECES.index(p) + 1}" for p in KEEP))
# 재단 순서·방향 최적화 (2026-12-17 시연 준비): order.py(GTSP: OR-Tools 또는 최근접+2-opt)로 공중 이동·칼날 회전 시간이 가장 짧은 순서를 실제로 쓴다.
#   선을 뒤집으면 앞당김 쪽이 바뀌므로, 뒤집은 선이 지그에 걸리는데 원래 방향은 안 걸리면 원래 방향으로 둔다. --no-order면 입력 순서 그대로
import jig_check
import grip_memory   # 12-18: 그리퍼 마지막 명령 기억 (팀 웹 1초 펄스 대응)
from positions import OVERRUN
if LINES and len(LINES) > 1 and CUT_ORDER and "no-order" not in OPT:
    try:
        import order as _order
        _res = _order.plan([[l[0], -l[1], l[2], -l[3]] for l in LINES], limit=1.0)   # 화면 → 자재 좌표
        _new = []
        for o in _res["order"]:
            src = LINES[o["line"] - 1]
            x1, y1, x2, y2 = o["x1"], -o["y1"] + 0.0, o["x2"], -o["y2"] + 0.0
            if o["reverse"] and jig_check.decide(x1, -y1, x2, -y2, OVERRUN, OVERRUN) != "normal" \
                    and jig_check.decide(src[0], -src[1], src[2], -src[3], OVERRUN, OVERRUN) == "normal":
                x1, y1, x2, y2 = src[:4]
            _new.append([x1, y1, x2, y2] + src[4:])
        _c = _res["compare"]
        print(f"재단 순서 최적화({_res['method']}): 이동·회전 예상 {_c['input']['time_s']:.1f}초 → {_c[_res['method']]['time_s']:.1f}초, 순서 "
              + " → ".join(f"{o['line']}{'(역)' if o['reverse'] else ''}" for o in _res["order"]))
        LINES = _new
    except Exception as e:   # 계산이 안 되면 입력 순서 그대로 자른다
        print(f"재단 순서 최적화 건너뜀 (입력 순서 그대로): {e!r}")
# 첫 선은 지그에 안 걸리는 선으로 (12-18): 양쪽 수직 내리기는 같은 묶음의 앞 선 매트 높이가 있어야 한다
#   (팀 9cd9c4d: 폼보드는 칼로 윗면을 찾지 않음 → --mat-z·같은 --batch 없는 --plunge 거부). 모든 선이 걸리면 움직이기 전 중단
_dec = [jig_check.decide(l[0], -l[1], l[2], -l[3], OVERRUN, OVERRUN) for l in LINES]
if "skip" in _dec and not CHANGE_ONLY:   # 12-18: 지그 바로 옆의 아주 짧은 선은 건너뛴다(웹이 그 선을 완료+건너뜀으로 남김)
    for l, d in zip(LINES, _dec):
        if d == "skip":
            print(f"  경고: ({l[0]:g},{l[1]:g})→({l[2]:g},{l[3]:g}) {jig_check.skip_note(*l[:4])}")
    LINES = [l for l, d in zip(LINES, _dec) if d != "skip"]
    _dec = [d for d in _dec if d != "skip"]
    if not LINES:
        print("중단: 자를 선이 모두 건너뛸 짧은 선이에요"); sys.exit(1)
if AUTO_PLUNGE and LINES and not CHANGE_ONLY and _dec[0] == "plunge" and not materials.MATERIALS[MAT_NAME].get("top_contact") and "mat-z" not in OPT:
    if "normal" not in _dec:
        # 12-18 사용자 "지그 쪽에서도 폼보드가 잘리게": 모든 선이 지그에 걸린 타일(예: KT-06)은 먼저 높이를 찾을 선이 없어 멈췄다
        #   → 오늘 정상으로 끝난 선의 매트 높이(logs/mat_state.json, MAT_Z_MAX_AGE_H시간 안)를 쓴다. 없으면 예전처럼 움직이기 전 중단
        import mat_state
        MAT_Z_MAX_AGE_H = 8
        _z = mat_state.last_ok(MAT_Z_MAX_AGE_H * 3600)
        if _z is None:
            print(f"중단: 모든 선이 지그에 걸려 매트 높이를 먼저 찾을 선이 없음 ({MAT_NAME}은 칼로 윗면을 찾지 않음), {MAT_Z_MAX_AGE_H}시간 안에 잰 매트 높이도 없음"
                  " → 지그에 안 걸리는 선을 하나 넣거나 --mat-z"); sys.exit(1)
        OPT["mat-z"] = f"{_z:.3f}"
        print(f"  모든 선이 지그에 걸림 → 최근 정상 재단의 매트 높이 {_z:.2f}(지그 z, {MAT_Z_MAX_AGE_H}시간 안)를 써서 양쪽 수직 내리기로 자름")
    else:
        _i = _dec.index("normal")
        LINES.insert(0, LINES.pop(_i))
        print(f"  첫 선을 {_i + 1}번째 선으로 바꿈: 양쪽 수직 내리기 선은 앞 선의 매트 높이를 다시 써야 해서")
for l in LINES:
    _jd = jig_check.decide(l[0], -l[1], l[2], -l[3], OVERRUN, OVERRUN)
    if _jd != "normal":
        print(f"  선 ({l[0]:g},{l[1]:g})→({l[2]:g},{l[3]:g}): 지그 간섭 → " + ("양쪽 수직 내리기(--plunge)로 자름" if _jd == "plunge" else "너무 짧아 자를 수 없음"))
if not CHANGE_ONLY and not AUTO_PLUNGE and any(jig_check.decide(l[0], -l[1], l[2], -l[3], OVERRUN, OVERRUN) == "plunge" for l in LINES):
    print("중단: 지그에 걸리는 선이 있음 (움직이지 않음). 양쪽 수직 내리기가 꺼져 있음(--no-auto-plunge 또는 AUTO_PLUNGE=0)"); sys.exit(1)
if not CHANGE_ONLY and any(jig_check.decide(l[0], -l[1], l[2], -l[3], OVERRUN, OVERRUN) == "blocked" for l in LINES):
    print("중단: 지그에 걸리고 양쪽 수직 내리기에도 짧은 선이 있음 (움직이지 않음)"); sys.exit(1)
MISSING = [n for n, v in (("TOOL_KNIFE_STORE(커터칼 보관)", TOOL_KNIFE_STORE), ("TOOL_PAD_STORE(흡착 그리퍼 보관)", TOOL_PAD_STORE),
                          ("KEEP_PLACE_XY(쓸 부분 자리)", KEEP_PLACE_XY), ("MATERIAL_PICK_TOP(자재 집기)", MATERIAL_PICK_TOP))
           if v is None and not (CHANGE_ONLY and ("KEEP" in n or "MATERIAL_PICK" in n)) and not (not SUPPLY and "MATERIAL_PICK" in n)]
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
                        get_current_posx, get_current_posj, get_tool_force, movel, movej, amovel, check_motion, set_digital_output, get_digital_output,
                        task_compliance_ctrl, release_compliance_ctrl, DR_BASE, ON, OFF, ROBOT_MODE_MANUAL, ROBOT_MODE_AUTONOMOUS)
from DR_common2 import posx, posj
import safety
import frame

safety.connect(node)
for cli in (dr._ros2_set_current_tcp, dr._ros2_get_current_tool, dr._ros2_set_current_tool, dr._ros2_get_robot_state,
            dr._ros2_get_robot_mode, dr._ros2_set_robot_mode, dr._ros2_set_digital_output, dr._ros2_get_digital_output):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
if get_robot_state() != 1:
    print(f"중단: 로봇이 대기 상태가 아님 (robot_state {get_robot_state()})"); rclpy.shutdown(); sys.exit(1)
TCP0 = get_tcp()
DO_C, DO_O = get_digital_output(DO_CLOSE), get_digital_output(DO_OPEN)
# 쥔 공구 판단 (사용자 12-17 "두 분기"): 닫기 출력만 켜짐 = 공구를 쥠 → TCP 이름으로 어느 공구인지(knife_tmp = 커터칼, GripperDA_v2 = 흡착 그리퍼).
# 그 밖(열림, 둘 다 꺼짐 등) = 아무것도 안 쥠 → 집을 공구의 TCP로 바꾸고 집는다(자동 공정·공구 바꾸기 = 흡착 그리퍼 먼저: 자재부터 지그에 놓아야 자름)
GRIP, GRIP_WHY = grip_memory.decide(DO_C, DO_O)   # 12-18 통합본 수정: 출력 0/0(팀 웹 1초 펄스 뒤)이면 마지막 그리퍼 명령 기록으로 판단
print(f"그리퍼 판단: {GRIP_WHY} → {'닫힘(공구를 쥠)' if GRIP == 'close' else '열림(빈 손)' if GRIP == 'open' else '모름'}", flush=True)
if GRIP == "close":
    if TCP0 not in (TCP_NAME, PAD_TCP_NAME):
        print(f"중단: 그리퍼는 닫힘(공구를 쥠)인데 TCP {TCP0!r}로는 어느 공구인지 모름 → TP에서 {TCP_NAME}(커터칼) 또는 {PAD_TCP_NAME}(흡착 그리퍼)를 고른 뒤 다시"); rclpy.shutdown(); sys.exit(1)
    HOLD = "pad" if TCP0 == PAD_TCP_NAME else "knife"
elif GRIP == "open":   # 빈 손
    HOLD = "none"
else:   # 12-18 예외 처리: 모르면 빈 손으로 보고 그리퍼를 열면 쥔 공구가 떨어진다 → 움직이지 않는다
    print(f"중단: 공구를 쥐었는지 모름({GRIP_WHY}) → 화면이나 TP에서 그리퍼를 한 번 열거나 닫아 상태를 정한 뒤 다시 (움직이지 않음)")
    rclpy.shutdown(); sys.exit(1)
jig = frame.register_jig()
if jig is None:
    rclpy.shutdown(); sys.exit(1)

# 4) 순서 만들기: (종류, 이름, 값...)
# --tool-air=mm (12-18 사용자 "공중 100mm에서 테스트"): 공구 보관 자리 좌표의 z를 그만큼 올려 같은 경로를 공중에서 돈다(그리퍼는 공중에서 열고 닫음). 공구 단계만 도는 옵션에서만
TOOL_AIR = float(OPT["tool-air"]) if OPT.get("tool-air") else 0.0
if TOOL_AIR:
    if not CHANGE_ONLY or not 0.0 < TOOL_AIR <= 200.0:
        print("중단: --tool-air는 0 초과 200 이하, --change·--put-tool·--grab-knife와만 같이 씀"); rclpy.shutdown(); sys.exit(1)
    TOOL_KNIFE_STORE = list(TOOL_KNIFE_STORE[:2]) + [TOOL_KNIFE_STORE[2] + TOOL_AIR] + list(TOOL_KNIFE_STORE[3:])
    TOOL_PAD_STORE = list(TOOL_PAD_STORE[:2]) + [TOOL_PAD_STORE[2] + TOOL_AIR] + list(TOOL_PAD_STORE[3:])
    print(f"공중 시험: 공구 보관 자리 z를 {TOOL_AIR:g}mm 올림 → 커터칼 z {TOOL_KNIFE_STORE[2]:.2f}, 흡착 그리퍼 z {TOOL_PAD_STORE[2]:.2f}", flush=True)
STEPS = []
CHANGE = {"knife": [("tcp", "커터칼 TCP", TCP_NAME), ("tool", "커터칼 보관", TOOL_KNIFE_STORE, DO_OPEN),
                    ("tcp", "흡착 그리퍼 TCP", PAD_TCP_NAME), ("tool", "흡착 그리퍼 집기", TOOL_PAD_STORE, DO_CLOSE, PAD_STORE_SIDE)],
          "pad": [("tcp", "흡착 그리퍼 TCP", PAD_TCP_NAME), ("tool", "흡착 그리퍼 보관", TOOL_PAD_STORE, DO_OPEN, PAD_STORE_SIDE),
                  ("tcp", "커터칼 TCP", TCP_NAME), ("tool", "커터칼 집기", TOOL_KNIFE_STORE, DO_CLOSE)]}
# 쥔 공구 → 다른 공구. 보관 자리는 그 자리 공구의 TCP로 찍은 좌표라 그 TCP로 바꾼 뒤 간다(빈 그리퍼로 집으러 갈 때도 같은 플랜지 위치)
GRAB = {"pad": CHANGE["knife"][2:], "knife": CHANGE["pad"][2:]}   # 빈 손 → 그 공구 집기: TCP를 그 공구로 바꾸고 보관 자리에서 닫는다
if PROBE:   # 흡착 그리퍼를 쥐고 있으면 먼저 내려놓고, 빈 손으로 커터칼 TCP → 찍은 좌표까지 힘을 보며 내려가 멈춰 둔다
    if HOLD == "knife":
        print("중단: 커터칼을 쥐고 있어 집는 자리를 확인할 수 없음"); rclpy.shutdown(); sys.exit(1)
    STEPS += (CHANGE["pad"][:2] if HOLD == "pad" else []) + [("tcp", "커터칼 TCP", TCP_NAME),
              ("touch", "커터칼 집는 자리 확인", TOOL_KNIFE_STORE[0], TOOL_KNIFE_STORE[1], 0.0,
               {"ori": TOOL_KNIFE_STORE[3:], "surf": TOOL_KNIFE_STORE[2], "start": APPROACH_ABOVE, "floor": TOOL_KNIFE_STORE[2], "touch_ok": False, "stay": True})]
elif PUT_ONLY:
    if HOLD == "none":
        print("중단: 쥔 공구가 없어 놓을 것이 없음"); rclpy.shutdown(); sys.exit(1)
    STEPS += CHANGE[HOLD][:2]   # 그 공구의 TCP → 보관 자리에 놓기(열기)
elif GRAB_KNIFE:   # 빈 손 → 커터칼 TCP → 보관 자리 위 50mm → 그리퍼 열기 → 내림 → 닫기 → 올림 (자동 공정의 "커터칼 집기" 단계 그대로)
    if HOLD != "none":
        print(f"중단: 이미 공구를 쥐고 있음({HOLD}) → 커터칼 집기만은 빈 손에서"); rclpy.shutdown(); sys.exit(1)
    STEPS += GRAB["knife"]
elif CHANGE_ONLY:
    STEPS += GRAB["pad"] if HOLD == "none" else CHANGE[HOLD]   # 빈 손이면 흡착 그리퍼를 집는다(자동 공정의 첫 공구)
if SUPPLY:   # 자재 집어 지그에 놓기(사용자 12-18 "흡착 그리퍼로 집어 옮기던 것을 집어서 옮기는 것으로 대체"): 빈 손이어야 하므로 쥔 공구를 먼저 내려놓는다
    STEPS += CHANGE[HOLD][:2] if HOLD != "none" else []
    STEPS += [("grip", "자재 집어 지그에 놓기", os.path.join(HERE, "material_grip.py"))]   # 12-18 실제 로봇에서 확인한 시험 코드 그대로 (집기 → Ry 기울여 놓기 → 홈)
    STEPS += GRAB["knife"]
elif not CHANGE_ONLY:   # 자재를 사람이 올려 둠 → 커터칼이 있어야 함
    STEPS += GRAB["knife"] if HOLD == "none" else CHANGE["pad"] if HOLD == "pad" else []
STEPS += [] if CHANGE_ONLY else [("cut", f"절단 {k + 1}/{len(LINES)}", l) for k, l in enumerate(LINES)]
if KEEP and not CHANGE_ONLY:
    STEPS += CHANGE["knife"]
    for k, (px, py, kind, area, clr, jig_len) in enumerate(KEEP):
        bp = frame.mat_to_base(jig, px, -py, 0.0)   # 화면 → 자재(y 부호) → 베이스
        dst = KEEP_PLACE_XY if kind == "keep" or not DISCARD_PLACE_XY else DISCARD_PLACE_XY   # 12-19 버릴 자리가 없으면 쓸 부분 자리에
        STEPS += [("touch", f"옮기기 {k + 1}/{len(KEEP)} 집기", bp[0], bp[1], PAD_HOLD_S, {"surf": PAD_SURFACE_Z, "start": SUPPLY_ABOVE, "piece": True}),
                  ("touch", f"옮기기 {k + 1}/{len(KEEP)} 놓기({'쓸' if kind == 'keep' else '버릴'} 부분{'' if dst is not KEEP_PLACE_XY or kind == 'keep' else ', 버릴 자리 없어 쓸 자리에'})", dst[0], dst[1], PLACE_STACK_HOLD_S,
                   {"surf": PAD_SURFACE_Z, "start": APPROACH_ABOVE, "stack": "keep" if dst is KEEP_PLACE_XY else "discard"})]   # 놓는 자리는 조각이 쌓이므로 50mm 위부터 접촉 찾기
    if END_TOOL == "knife":
        STEPS += CHANGE["pad"]
    elif END_TOOL == "none":
        STEPS += CHANGE["pad"][:2]   # 흡착 그리퍼 TCP → 보관 자리에 내려놓기(순응 제어) → 빈 손
elif not CHANGE_ONLY and END_TOOL == "pad":
    STEPS += CHANGE["knife"]
elif not CHANGE_ONLY and END_TOOL == "none":
    STEPS += CHANGE["knife"][:2]     # 옮길 조각이 없으면 커터칼을 내려놓는다
if not CHANGE_ONLY and END_TOOL == "none":   # 공구 정리 뒤 홈으로 (사용자 12-17 18:1x)
    STEPS += [("home", "홈으로", list(HOME_POSJ))]
print(f"STAGE 준비: 쥔 공구 {HOLD}(그리퍼 출력 닫기 {DO_C}/열기 {DO_O}, TCP {TCP0!r}), 단계 {len(STEPS)}개, 좌표계 ID {jig}", flush=True)

# 5) 실행
result, STAY = "ok", False
HELD = HOLD    # 지금 쥔 공구 (공구 단계가 끝날 때마다 바뀜) → 중단 뒤 공구 정리에 쓴다
ABORT = None   # 절단·자재 집기/놓기 실패로 남은 작업을 그만둔 단계 (2026-12-17 시연 준비)
KICK_LOCK = os.path.join(LOGS, "kickback_lock.json")
STACK_Z = {}   # 놓는 자리별 지난번 닿은 베이스 z (사용자 12-18: 다음 조각은 그 z + 두께 + PLACE_STACK_ABOVE에서 순응 제어로). 이번 실행 안에서만 기억
SKIPPED = []   # 건너뛴 단계 [(이름, 결과)] (사용자 12-17 18:2x "마지막 작업까지 무조건 이어지게")
i = 0
PAUSE_FLAG = os.path.join(LOGS, "pause.flag")   # 12-19 사용자 "정지는 작업상태에서 정지하고 재개하면 작업 이어가게": 웹 정지 버튼이 만들고 재개 버튼이 지운다
if os.path.exists(PAUSE_FLAG):   # 지난 작업에 남은 정지는 지운다(시작하자마자 서지 않게)
    os.remove(PAUSE_FLAG)


def wait_if_paused(name):
    """단계와 단계 사이(선 하나 재단이 끝난 뒤 등)에서만 멈춘다: 공중으로 올린 뒤 재개(PAUSE_FLAG 지움)까지 기다린다.
    끌기 도중에는 멈추지 않는다(다음 단계부터). 비상정지는 이 대기 중에도 그대로 듣는다(웹이 프로세스 묶음을 끝냄). 0 = 이어 감"""
    if not os.path.exists(PAUSE_FLAG):
        return 0
    print(f"STAGE 일시정지: 다음 단계 '{name}' 앞에서 멈춤 → 공중으로 올리고 재개를 기다림", flush=True)
    r = safety.lift_to_air()
    if r != 0:
        print(f"  일시정지 올리기 실패 {r}", flush=True)
        return r
    t = time.monotonic()
    while os.path.exists(PAUSE_FLAG):
        time.sleep(0.5)
    print(f"STAGE 재개: '{name}'부터 이어 감 ({time.monotonic() - t:.0f}초 멈춤)", flush=True)
    return 0


while i < len(STEPS):
    for i in range(i, len(STEPS)):
        step = STEPS[i]
        kind, NAME = step[0], step[1]
        if i > 0 and wait_if_paused(NAME) != 0:
            result = "pause_lift_failed"; break
        if kind in ("tool", "touch", "cut"):
            # 6축 범위(사용자 12-17): movel은 자세를 가까운 쪽으로 돌리고, 자세가 같아도 1축이 돌면 6축이 같이 돈다 → 이 단계 좌표로 가면 J6가 얼마가 될지 먼저 계산한다.
            #   공구가 아래를 볼 때(B ≈ ±180) J1 − J6 ≈ A − C (12-17 실측 3곳 1도 안). J1 ≈ atan2(y, x).
            #   ±J6_LIMIT을 넘으면 공중(AIR_Z)에서 6축만 반대 방향으로 먼저 돌려 목표 자세를 맞춘다 → 뒤의 movel은 자세 변화 없이 J6가 범위 안에 남는다
            if kind == "tool":
                TO = list(step[2][3:])
                PTS = [step[2][:2]] + ([[step[2][0] + step[4][0], step[2][1] + step[4][1]]] if len(step) > 4 and step[4] else [])
            elif kind == "cut":   # line_cut은 지금 자세 그대로 선 시작점 위로 간다(칼날 회전은 line_cut이 ±J6_LIMIT 안에서 고름) → 시작점까지만 본다
                TO, PTS = None, [frame.mat_to_base(jig, step[2][0], -step[2][1], 0.0)[:2]]
            else:
                TO, PTS = step[5].get("ori"), [[step[2], step[3]]]
            r = safety.lift_to_air()
            p, _ = get_current_posx(DR_BASE)
            j = get_current_posj()
            TO = list(TO) if TO else list(p[3:])
            d_ori = ((TO[0] - TO[2]) - (p[3] - p[5]) + 180.0) % 360.0 - 180.0
            J6S = [j[5] + (math.degrees(math.atan2(ty, tx) - math.atan2(p[1], p[0])) + 180.0) % 360.0 - 180.0 - d_ori for tx, ty in PTS]
            j6 = max(J6S, key=abs)
            if r == 0 and abs(j6) > J6_LIMIT:
                turn = -d_ori - (360.0 if j6 > 0 else -360.0)   # 가까운 쪽 대신 반대쪽으로 돈다
                print(f"  6축 범위: 지금 J6 {j[5]:.1f}, 이 단계로 가면 J6 {j6:.1f} → ±{J6_LIMIT:g} 밖. 공중에서 6축 {turn:+.1f}도 먼저 돌림 → 단계 뒤 J6 약 {j6 - (360.0 if j6 > 0 else -360.0):.1f}", flush=True)
                r = movej(posj(j[:5] + [j[5] + turn]), vel=J6_TURN_VEL, acc=J6_TURN_ACC)
                jn = get_current_posj()
                if r != 0 or abs(jn[5] - (j[5] + turn)) > 1.0:
                    print(f"  6축 돌리기 실패 {r}: J6 {jn[5]:.1f} (목표 {j[5] + turn:.1f})")
                    result = f"{NAME}_j6turn_{r}"; break
            elif r != 0:
                result = f"{NAME}_lift_{r}"; break
        if kind == "home":   # 공중으로 올린 뒤 관절 이동으로 천천히 홈 (home.py와 같은 값)
            print(f"STAGE {NAME}: 관절 {step[2]} (positions.HOME_POSJ), {HOME_J_VEL}도/s", flush=True)
            r = safety.lift_to_air()
            if r == 0:
                r = movej(posj(step[2]), vel=HOME_J_VEL, acc=HOME_J_ACC)
            jn = get_current_posj()
            off = max(abs(jn[i] - step[2][i]) for i in range(6))
            print(f"  홈 이동 {r}: 관절 {[round(v, 2) for v in jn]}, 가장 큰 차이 {off:.2f}도")
            if r != 0 or off > HOME_J_TOL:
                result = f"home_{r}_off{off:.1f}"; break
            continue
        if kind == "cut":
            l = step[2]
            lid = int(l[4]) if len(l) > 4 else None
            print(f"STAGE {NAME}: ({l[0]:g},{l[1]:g})→({l[2]:g},{l[3]:g})", flush=True)
            os.makedirs(LOGS, exist_ok=True)
            lpath = os.path.join(LOGS, f"auto_line_{os.getpid()}_{lid if lid is not None else NAME.split()[1].replace('/', 'of')}.log")
            cmd = [sys.executable, "-u", os.path.join(LOGIC, "line_cut.py")] + [str(v) for v in l[:4]] + ["--hmi", f"--material={MAT_NAME}"] + CUT_VEL_OPT + (["--auto-plunge"] if AUTO_PLUNGE else []) + (["--tool-skip"] if TOOL_SKIP else []) \
                + ([f"--mat-z={OPT['mat-z']}"] if "mat-z" in OPT else []) \
                + [f"--batch={OPT.get('batch') or 'auto_' + str(os.getpid())}"]   # 묶음 이름이 없으면 실행마다 스스로 만든다 → 둘째 선부터 앞 선 매트 높이를 다시 씀(접촉 다시 안 찾음)
            DANGER_HIT = None
            for attempt in range(LINE_RETRY + 1):
                print(f"LINE_START {lid}", flush=True)
                with open(lpath, "a" if attempt else "w") as lf:
                    child = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                    for out in child.stdout:
                        lf.write(out); lf.flush()
                        print(out, end="", flush=True)
                        if out.startswith(("STAGE 패스", "KICKBACK")) and any(f": {d}" in out for d in DANGER):
                            DANGER_HIT = next(d for d in DANGER if f": {d}" in out)
                        if out.startswith("ANOMALY stop no_material: 투입 소재 없음"):   # 12-19 지그에 판이 없음 → 다시 하지 않고 작업 중단(공구 정리·홈)
                            DANGER_HIT = "no_material"
                    rc = child.wait()
                print(f"LINE_RESULT {lid} {rc} {child.pid} {lpath}", flush=True)   # 웹 기록용: 선 번호, 종료 코드, line_cut PID(CSV 찾기), 선 로그
                if rc == 0 or attempt >= LINE_RETRY or DANGER_HIT or rc not in (2, 3, 6) or os.path.exists(KICK_LOCK):
                    break
                st_ = get_robot_state()
                if st_ != 1:
                    print(f"  선 다시 하지 않음: 로봇 상태 {st_} (대기 상태 아님)", flush=True)
                    break
                rl_ = safety.lift_to_air()
                if rl_ != 0:
                    break
                print(f"RETRY {NAME}: 종료 {rc} → 올림, 같은 선 다시 ({attempt + 1}/{LINE_RETRY})", flush=True)
            if rc != 0:
                result = f"cut_{rc}" + (f"_{DANGER_HIT}" if DANGER_HIT else ""); break
        elif kind == "grip":   # material_grip.py를 따로 실행(빈 손 확인·TCP·지그 좌표계는 그 스크립트가 함). 로그는 logs/auto_grip_<PID>.log
            print(f"STAGE {NAME}: {os.path.basename(step[2])}", flush=True)
            os.makedirs(LOGS, exist_ok=True)
            gpath = os.path.join(LOGS, f"auto_grip_{os.getpid()}.log")
            with open(gpath, "w") as gf:
                child = subprocess.Popen([sys.executable, "-u", step[2]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=LOGS)
                for out in child.stdout:
                    gf.write(out); gf.flush()
                    print(out, end="", flush=True)
                rc = child.wait()
            print(f"  {NAME} 종료 {rc}, 로그 {gpath}", flush=True)
            if rc != 0:
                result = f"grip_{rc}"; break
        elif kind == "tcp":
            t_tcp = time.monotonic()
            if get_tcp() != step[2]:
                if get_robot_state() != 1:
                    result = f"tcp_state_{get_robot_state()}"; break
                for k_try in range(max(1, int(os.environ.get("TCP_RETRY", "3")))):   # 12-18 오후: 기본 3번(안 될 때 1초 쉬고 다시). TCP_RETRY=1이면 예전처럼 한 번
                    set_robot_mode(ROBOT_MODE_MANUAL)   # TCP·공구 설정은 수동 모드에서 (자동 모드에서 −1, 12-17 확인)
                    wait(0.5)
                    set_tool(TOOL_NAME)
                    r = set_tcp(step[2])
                    set_robot_mode(ROBOT_MODE_AUTONOMOUS)
                    wait(0.5)
                    print(f"  {NAME} ({k_try + 1}번째): set_tcp({step[2]!r}) {r}, 지금 TCP {get_tcp()!r}, 공구 {get_tool()!r}, robot_mode {get_robot_mode()}", flush=True)
                    if get_tcp() == step[2] and get_robot_mode() == ROBOT_MODE_AUTONOMOUS:
                        break
                    if get_robot_state() != 1:
                        break
                    wait(1.0)
            print(f"  {NAME}: {time.monotonic() - t_tcp:.1f}초", flush=True)
            if get_tcp() != step[2] or get_robot_mode() != ROBOT_MODE_AUTONOMOUS:
                result = f"tcp_{step[2]}"; break
        elif kind == "tool":
            STORE, DO = step[2], step[3]
            SIDE = step[4] if len(step) > 4 else None   # 거치는 점 [dx, dy]: 긴 공구(흡착 그리퍼)를 쥔 채 보관 자리로 들어오거나 나갈 때
            print(f"STAGE 툴 체인지: {NAME} 자리 {[round(v, 2) for v in STORE]}" + (f", 거치는 점 x{SIDE[0]:+g} y{SIDE[1]:+g}" if SIDE else ""), flush=True)
            above = list(STORE[:2]) + [STORE[2] + TOOL_ABOVE] + list(STORE[3:])
            via = [STORE[0] + SIDE[0], STORE[1] + SIDE[1], above[2]] + list(STORE[3:]) if SIDE else None
            r = safety.lift_to_air()
            # 들어올 때 분기(사용자 12-17 16:0x): 흡착 그리퍼를 쥐고 있을 때(놓기)만 거치는 점(positions.PAD_STORE_SIDE, 12-18부터 x +80)으로 들어와 x를 맞춘 뒤 내린다.
            #   손이 비었을 때(집기)는 거치지 않고 바로 좌표 위로 가서 내려가 집는다. 집어서 나갈 때는 아래에서 그대로 50mm 올린 뒤 x −80을 거친다
            if r == 0 and via and DO == DO_OPEN:
                # 12-19 사용자 "흡착판 보관대랑 부딪힘 … 돌아가는길에 y좌표로 들어가게": 조각을 건너뛰어 놓는 자리를 안 거치고 바로 오면
                #   대각선으로 보관대 옆을 들이받았다 → 공중 높이에서 먼저 x만 보관 자리 x로 맞춘 뒤, y로만 들어간다(놓는 자리에서 올 때와 같은 길)
                _p, _ = get_current_posx(DR_BASE)
                _hz = max(AIR_Z, above[2], _p[2])
                r = movel(posx([via[0], _p[1], _hz] + via[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
                print(f"  보관대 앞: x만 {via[0]:.1f}로 맞춤 {r} (y {_p[1]:.1f} 그대로, z {_hz:.1f}) → y로 들어감", flush=True)
                if r == 0:
                    r = movel(posx(via[:2] + [_hz] + via[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
                if r == 0:
                    r = movel(posx(via[:2] + [max(AIR_Z, above[2])] + via[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
                if r == 0:
                    r = movel(posx(via), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
                if r == 0:
                    r = movel(posx(above), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
            elif r == 0:
                r = movel(posx(list(STORE[:2]) + [max(AIR_Z, above[2])] + list(STORE[3:])), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
            if r == 0:
                r = movel(posx(above), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
            if r == 0 and DO == DO_CLOSE:   # 집기 전에 그리퍼를 연다(출력이 꺼져 있어 실제로 닫혀 있을 수 있음) — 공구 위 50mm에서
                o1, o2 = set_digital_output(DO_CLOSE, OFF), set_digital_output(DO_OPEN, ON)
                grip_memory.save("open", "auto_process 집기 전 열기")
                wait(GRIP_PULSE_S)
                print(f"  집기 전 그리퍼 열기: 출력 {DO_CLOSE}번 OFF {o1}, {DO_OPEN}번 ON {o2} → 읽은 값 {get_digital_output(DO_CLOSE)}/{get_digital_output(DO_OPEN)}")
            COMP = False   # 순응 제어를 켰는지
            if r == 0 and SIDE and DO == DO_OPEN:   # 흡착 그리퍼 내려놓기(사용자 12-17): 자리 위 PAD_PUT_SOFT_Z까지 위치 제어 → 순응 제어를 켜고 천천히 내려놓는다
                r = movel(posx(list(STORE[:2]) + [STORE[2] + PAD_PUT_SOFT_Z] + list(STORE[3:])), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
                if r == 0:
                    rc = task_compliance_ctrl(stx=PAD_PUT_STX, time=0)
                    COMP = rc == 0
                    wait(0.5)
                    print(f"  내려놓기: 자리 위 {PAD_PUT_SOFT_Z:g}mm에서 순응 제어 켬 {rc} (강성 {PAD_PUT_STX}), {PAD_PUT_VEL[0]:g}mm/s로 내림")
                    if not COMP:
                        result = f"{NAME}_compliance_{rc}"; break
                    r = movel(posx(list(STORE)), vel=PAD_PUT_VEL, acc=PAD_PUT_ACC, ref=DR_BASE)
                    p, _ = get_current_posx(DR_BASE)
                    print(f"  내려놓기 끝 {r}: 실제 z {p[2]:.2f} (자리 {STORE[2]:.2f}, 차이 {p[2] - STORE[2]:+.2f}mm), 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}")
            elif r == 0:
                r = movel(posx(list(STORE)), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
            if r != 0:
                if COMP:
                    print(f"  순응 해제 {release_compliance_ctrl()}")
                result = f"{NAME}_move_{r}"; break
            OTHER = DO_OPEN if DO == DO_CLOSE else DO_CLOSE
            r1 = set_digital_output(OTHER, OFF)   # 출력은 켠 채로 둔다(팀 예제 rokey1/grip_test.py와 같은 방식) → 다음 실행이 열림·닫힘을 읽는다
            r2 = set_digital_output(DO, ON)
            grip_memory.save("open" if DO == DO_OPEN else "close", f"auto_process {NAME}")
            wait(GRIP_PULSE_S)
            wait(TOOL_SETTLE_S)
            if COMP:   # 그리퍼를 연 뒤 순응 제어를 끄고(위치 제어로) 올린다
                print(f"  순응 해제 {release_compliance_ctrl()}")
            g1, g2 = get_digital_output(DO), get_digital_output(OTHER)
            if g1 == 1 and g2 == 0:
                HELD = "none" if DO == DO_OPEN else "pad" if get_tcp() == PAD_TCP_NAME else "knife"
            print(f"  그리퍼 {'열기' if DO == DO_OPEN else '닫기'}: 출력 {OTHER}번 OFF {r1}, {DO}번 ON {r2} → 읽은 값 {DO}번 {g1}, {OTHER}번 {g2}")
            if g1 != 1 or g2 != 0:
                result = f"{NAME}_grip_output"; break
            r = movel(posx(above), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
            if r == 0 and via and DO == DO_CLOSE:   # 쥔 채 나감(집기): 50mm 올린 뒤 거치는 점(x −80)으로 → 그 다음에 다른 좌표로 (사용자 12-17)
                r = movel(posx(via), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
            if r == 0 and SIDE and DO == DO_CLOSE:   # 12-18 사용자: 흡착 그리퍼를 집은 뒤 z로 50mm 더 올렸다가 재단한 조각을 집으러 간다
                r = movel(posx(list(above[:2]) + [above[2] + PAD_GRAB_EXTRA_LIFT] + list(above[3:])), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
                print(f"  흡착 그리퍼 쥐고 {PAD_GRAB_EXTRA_LIFT:g}mm 더 올림 {r}: z {get_current_posx(DR_BASE)[0][2]:.2f}", flush=True)
            if r != 0:
                result = f"{NAME}_lift_{r}"; break
        elif kind == "touch":   # 접촉 찾기로 내려 닿고 기다린 뒤 올림 (pick_place.py와 같은 방식)
            bx, by, hold, O = step[2], step[3], step[4], step[5]
            ori_set = O.get("ori")                               # 정한 자세(공급소 집기·지그 놓기·공구 자리), 없으면 지금 자세
            surf = O["surf"]                                     # 닿을 것으로 보는 높이 (공급소 = 찍은 z, 그 밖 = PAD_SURFACE_Z 등)
            z_above = surf + APPROACH_ABOVE                      # 50mm 위에서 곧게 내려간다(사용자)
            z_start = min(surf + O["start"], z_above)            # 여기까지는 빠르게, 아래는 접촉 찾기
            FLOOR = O.get("floor")                               # 멈출 높이: 있으면 거기까지만 내리고 안 닿아도 정상, 없으면 PAD_MIN_Z까지 안 닿으면 중단
            z_low = PAD_MIN_Z if FLOOR is None else FLOOR
            STK = O.get("stack")                                 # 조각 놓는 자리(쌓임, 사용자 12-18): 순응 제어로 내려가 닿은 z를 기억
            if STK and STK in STACK_Z:   # 앞 조각이 닿은 z + 소재 두께(그만큼 쌓임) + PLACE_STACK_ABOVE에서 시작
                z_start = STACK_Z[STK] + materials.MATERIALS[MAT_NAME]["thick"] + PLACE_STACK_ABOVE
                z_above = max(z_above, z_start)
                print(f"  쌓인 자리: 지난번 닿은 z {STACK_Z[STK]:.2f} + 두께 {materials.MATERIALS[MAT_NAME]['thick']:g} + {PLACE_STACK_ABOVE:g} → z {z_start:.2f}부터 순응 제어로 내림", flush=True)
            if O.get("nosense"):   # 멈출 높이가 접근 높이보다 높으면 더 내려갔다가 올라오지 않게 맞춘다
                z_above, z_start = max(z_above, FLOOR), max(z_start, FLOOR)
            ts = time.monotonic()
            print(f"STAGE {NAME}: 베이스 ({bx:.2f},{by:.2f})", flush=True)
            p, _ = get_current_posx(DR_BASE)
            if abs(abs(p[4]) - 180.0) > 5.0:
                result = f"tool_not_down_B{p[4]:.1f}"; break
            ORI = list(ori_set) if ori_set else list(p[3:])
            r = safety.lift_to_air()
            if r == 0:
                # 지금 높이가 더 높으면(흡착 그리퍼를 집고 더 올린 뒤) 그 높이 그대로 조각 위로 간다 (12-18)
                r = movel(posx([bx, by, max(AIR_Z, z_above, get_current_posx(DR_BASE)[0][2])] + ORI), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
            if r == 0:
                r = movel(posx([bx, by, z_above] + ORI), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
            if r == 0 and z_start < z_above:
                r = movel(posx([bx, by, z_start] + ORI), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
            if r != 0:
                result = f"{NAME}_move_{r}"; break
            if STK:   # 순응 제어를 켠 뒤 공중 힘을 잰다 (켤 때 힘 값이 바뀔 수 있음)
                rc = task_compliance_ctrl(stx=PAD_PUT_STX, time=0)
                print(f"  순응 제어 켬 {rc} (강성 {PAD_PUT_STX}), 닿을 때까지 {PAD_DOWN_VEL}mm/s로 한 번에", flush=True)
                if rc != 0:
                    release_compliance_ctrl(); result = f"{NAME}_compliance_{rc}"; break
            wait(0.3)
            base = [0.0, 0.0, 0.0]   # 공중 힘 평균 (기준)
            for _ in range(5):
                f = get_tool_force(DR_BASE)
                base = [base[i] + f[i] / 5 for i in range(3)]
                wait(0.02)
            touched, z = "none", z_start
            if O.get("nosense"):   # 접촉을 찾지 않고 멈출 높이(FLOOR)까지 위치 제어로만 내려 멈춘다 (사용자 12-17: 지그 위에서 멈추면 사람이 손으로 넣음)
                if z_start - FLOOR > 0.01:
                    r = movel(posx([bx, by, FLOOR] + ORI), vel=PAD_DOWN_VEL, acc=PAD_DOWN_VEL * 4, ref=DR_BASE)
                if r != 0:
                    result = f"{NAME}_move_{r}"; break
                z = FLOOR
            # 12-18 사용자 "집기·쌓기 모두 한 번에": 멈출 높이(z_low)까지 amovel 한 번으로 내리며 힘을 계속 본다 (material_grip 자재 집기와 같은 방식)
            #   전: PAD_CHUNK 3mm씩 끊어 내림(12-17, 정지가 안 통해도 3mm 이상 안 내려가게) → 3mm마다 섰다 가며 힘이 튐(31N), 요청이 많음
            #   주의: 이제 정지(move_stop)가 끝내 안 통하면 z_low까지 내려간다. 정지는 별도 콜백 그룹이라 동기 이동에도 막히지 않음(12-18 가상 시험)
            if touched == "none" and z > z_low + 0.01:
                amovel(posx([bx, by, z_low] + ORI), vel=PAD_DOWN_VEL, acc=PAD_DOWN_VEL * 4, ref=DR_BASE)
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
                            print(f"  move_stop 응답 없음: 힘 변화 수직 {dz:.1f}N 수평 {side:.1f}N → 정지 실패로 끝냄(더 움직이지 않음)", flush=True)
                            touched = "stop_failed"
                        break
                if touched != "stop_failed":
                    while check_motion() != 0:
                        wait(0.01)
            if touched == "stop_failed":
                result = "stop_failed"; break   # 정지 실패면 순응 제어도 건드리지 않고 그대로 (아래에서 움직이지 않음)
            q, _ = get_current_posx(DR_BASE)
            if STK and touched == "touched":
                STACK_Z[STK] = q[2]
                print(f"  닿은 z 기억: {STK} 자리 {q[2]:.2f} → 다음 조각은 z {q[2] + materials.MATERIALS[MAT_NAME]['thick'] + PLACE_STACK_ABOVE:.2f}부터", flush=True)
            f = get_tool_force(DR_BASE)
            reached = touched == "none" and FLOOR is not None    # 닿지 않고 멈출 높이까지 옴
            print(f"  {'접촉' if touched == 'touched' else '중단 ' + touched if touched != 'none' else '멈출 높이까지 옴(안 닿음)' if reached else '안 닿음'}, "
                  f"베이스 z {q[2]:.2f}" + (f"(멈출 높이 {FLOOR:.2f})" if FLOOR is not None else "") + f", 힘 변화 {round(f[2] - base[2], 1)}N 수평 {math.hypot(f[0] - base[0], f[1] - base[1]):.1f}N, {time.monotonic() - ts:.1f}초")
            # 12-19 사용자 "흡착판으로 옮기는거 투입 소재가 없는거 예외처리": 조각 집기에서 닿은 높이가 빈 지그 높이(PAD_EMPTY_Z) + 두께 절반보다 낮으면
            #   조각이 없음(앞 조각에 붙어 같이 갔거나 사람이 치움, 12-18 16:50 실제로 z 67.64) → 이 조각 집기·놓기를 건너뛰고 다음 조각으로.
            #   얇은 소재(두께 < PAD_EMPTY_MIN_THICK, 데코타일 1.6mm)는 차이가 작아 판단하지 않는다
            _th = materials.MATERIALS[MAT_NAME]["thick"]
            if O.get("piece") and touched == "touched" and _th >= PAD_EMPTY_MIN_THICK and q[2] < PAD_EMPTY_Z + _th * 0.5:
                print(f"  조각 없음: 닿은 z {q[2]:.2f} < 빈 지그 {PAD_EMPTY_Z:g} + 두께 {_th:g}의 절반 → 이 조각은 건너뜀", flush=True)
                result = f"{NAME}_no_piece"; break
            if touched == "touched" and not O.get("touch_ok", True):
                result = f"{NAME}_touched_z{q[2]:.2f}"; break   # 닿으면 안 되는 자리(공구 자리 확인)에서 닿음 → 올리고 끝
            if touched != "touched" and not reached:
                result = f"{NAME}_{'no_contact' if touched == 'none' else touched}"; break
            wait(hold)   # 흡착 켬·끔 자리 / 지그 위 멈춤 / 조각 놓기 3초 (기다리기만, 그리퍼 출력은 건드리지 않음)
            if STK:
                print(f"  순응 해제 {release_compliance_ctrl()}", flush=True)
            if O.get("stay"):
                STAY = True   # 그 자리에 둔다(올리지 않음) → 사람이 눈으로 확인
                print(f"  이 자리에 멈춰 둠: 베이스 {[round(v, 2) for v in q]}")
            else:
                r = safety.lift_to_air()
                if r != 0:
                    result = f"{NAME}_lift_{r}"; break
    else:
        break   # 모든 단계 끝
    # 단계가 실패해 멈춤. 접촉(집기·놓기·지그)·절단 단계는 공중으로 올린 뒤 다음 단계로 이어간다.
    #   그대로 멈추는 경우: 정지 실패(로봇이 아직 움직일 수 있음), 로봇이 대기 상태가 아님(보호 정지 등), 공구·TCP·홈 단계(쥔 공구가 틀어지면 다음 공구 자리에서 부딪힘), 올리기 실패
    if STEPS[i][0] == "touch" and STEPS[i][5].get("stack") and result != "stop_failed":   # 조각 놓기에서 실패 → 순응 제어를 풀고 올린다
        print(f"  순응 해제 {release_compliance_ctrl()}", flush=True)
    st = get_robot_state()
    # 12-18: 재단 스크립트가 1(움직이기 전 거부)·2(재단 중 멈춤) 말고 끝났으면(3 밖에서 멈춤·4 정지 실패·6 드라이버 무응답·신호) 더 움직이지 않는다
    # 12-18 저녁: 이어 가지 않는 것 = 정지 실패, 킥백·힘 한계(DANGER), line_cut 정지 실패(4)·신호(음수·130·143). 1·2·3·6(드라이버 무응답, 위에서 다시 해 봄)은 이어 감
    _hard = result == "stop_failed" or result.startswith("pause_") or any(d in result for d in DANGER) or (result.startswith("cut_") and result[4:].lstrip("-").isdigit() and int(result[4:]) not in (1, 2, 3, 6))
    if STEPS[i][0] not in ("touch", "cut") or _hard or st != 1:
        print(f"  이어갈 수 없음: {STEPS[i][1]} {result}, 로봇 상태 {st}", flush=True)
        break
    rl = safety.lift_to_air()
    if rl != 0:
        result = f"{STEPS[i][1]}_skip_lift_{rl}"; break
    # 2026-12-17 시연 준비: 절단이 실패했거나 자재 집기·놓기가 실패하면 남은 절단·옮기기는 하지 않는다
    #   (안 잘린 판을 조각으로 집어 옮기거나, 판 없이 빈 지그를 자르는 것을 막음). 공구만 제자리에 놓고 홈으로.
    #   킥백 잠금이 생겼으면 사람이 칼·자재를 볼 때까지 더 움직이지 않는다
    if os.path.exists(KICK_LOCK):
        print(f"  이어갈 수 없음: {STEPS[i][1]} {result}, 킥백 잠금 → 칼·자재 확인 뒤 ./safe_arm.sh kick-ack", flush=True)
        break
    if (FAIL_POLICY == "abort" or result.endswith("_no_material")) and (STEPS[i][0] == "cut" or STEPS[i][1].startswith("자재 ")):
        if result.endswith("_no_material"):
            print(f"NO_MATERIAL 투입 소재 없음: 지그에 자재가 없어요(공급소가 비었거나 집기 실패). 자재를 채운 뒤 다시 시작하세요", flush=True)
        if os.path.exists(KICK_LOCK):
            print(f"  이어갈 수 없음: {STEPS[i][1]} {result}, 킥백 잠금 → 칼·자재 확인 뒤 ./safe_arm.sh kick-ack", flush=True)
            break
        if not ABORT_CLEANUP:   # 12-18 오후 기본 켬(공구 정리·홈). --no-abort-cleanup / ABORT_CLEANUP=0이면 올린 자리에서 멈춤
            print(f"ABORT {STEPS[i][1]}: {result} → 남은 절단·옮기기를 하지 않고 올린 자리에서 멈춤 (쥔 공구 {HELD})", flush=True)
            result = f"{STEPS[i][1]}_{result}"; break
        ABORT = (STEPS[i][1], result)
        CLEAN = (CHANGE[HELD][:2] if HELD in CHANGE else []) + [("home", "홈으로", list(HOME_POSJ))]
        print(f"ABORT {STEPS[i][1]}: {result} → 남은 절단·옮기기를 하지 않음. 쥔 공구({HELD}) 정리 후 홈으로 ({len(CLEAN)}단계)", flush=True)
        STEPS = STEPS[:i + 1] + CLEAN
        result, i = "ok", i + 1
        continue
    print(f"SKIP {STEPS[i][1]}: {result} → 올림 {rl}, 다음 단계로 이어감", flush=True)
    SKIPPED.append((STEPS[i][1], result))
    if result.endswith("_no_piece") and i + 1 < len(STEPS) and "놓기" in STEPS[i + 1][1]:   # 집은 게 없으니 그 조각 놓기도 건너뜀
        print(f"SKIP {STEPS[i + 1][1]}: 집은 조각이 없음", flush=True)
        i += 1
    result, i = "ok", i + 1

if result == "ok" and ABORT:   # 공구 정리·홈은 끝났지만 작업은 중단
    result = f"{ABORT[0]}_{ABORT[1]}"
    print(f"중단 이유: {ABORT[0]} 실패({ABORT[1]})로 남은 작업을 하지 않음", flush=True)
# 6) 상승 (정지가 실패했으면 움직이지 않는다)
r2 = None if result == "stop_failed" or (result == "ok" and STAY) else safety.lift_to_air()
if result == "ok" and not STAY and r2 != 0:
    result = "lift_failed"
CODE = (2 if SKIPPED else 0) if result == "ok" else 4 if result == "stop_failed" else (int(result[4:]) if result.startswith("cut_") and result[4:].isdigit() else 2)
print(f"TCP {get_tcp()!r}, 공구 {get_tool()!r}. 전체 {time.monotonic() - T0:.1f}초, " + ("끝" if result == "ok" else f"중단 ({result}, 상승 {r2})") + (f", 건너뛴 단계 {len(SKIPPED)}개: " + "; ".join(r for n, r in SKIPPED) if SKIPPED else ""))
rclpy.shutdown()
sys.exit(CODE)
