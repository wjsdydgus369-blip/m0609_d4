#!/usr/bin/env python3
"""180도 돌린 칼끝 어긋남 재기 (2026-12-18, 사용자 "한번 테스트로 긋고 내가 위치를 직접교시해서 맞춰줄까?").

순서 (사람이 하나씩 실행한다):
  1) 보통으로 한 줄 긋기 (돌리지 않음, 옆 보정 끔):  ./safe_arm.sh cut 95 0 95 60 --hmi --material=폼보드 --batch=tt --side-fix=0
  2) go: 칼을 들어 같은 선의 한 점 위로 가서, 칼날을 그 선과 반대 방향(180도)으로 돌린 뒤
         자재 윗면 위 HOVER mm까지 내려 멈춘다. 이때 명령한 칼끝 위치를 logs/turn_teach.json에 남긴다. 스크립트는 끝난다(로봇은 그 자리).
         ./safe_arm.sh turn-teach go 95 0 95 60 --hmi [--at=30] [--hover=1.0] [--side-fix=0]
         (12-18) go도 돌린 패스처럼 BLADE_SIDE_MM 보정을 넣는다. 1)과 go를 같은 보정(둘 다 기본, 또는 둘 다 --side-fix=0)으로 해야 read 값이 맞다
  3) TP 직접 교시로 칼끝을 1)의 자국 위에 맞춘다 (칼날 방향은 돌리지 말고 옆으로만 옮긴다). 끝나면 직접 교시를 끈다.
  4) read: 지금 칼끝 위치를 읽어(움직이지 않음) 명령 위치와의 차이를 선 기준 옆·진행 방향으로 보여 준다.
         ./safe_arm.sh turn-teach read [--save]
     옆 차이 = 칼끝 옆 어긋남의 2배(원래 선 왼쪽 +). 칼끝 옆 어긋남(TCP) = 그 절반 → params.BLADE_SIDE_MM.
     --save면 params.py의 BLADE_SIDE_MM = 옆 차이/2, TURN_FIX_MM = 0으로 바꾼다(12-18 저녁: 옆 보정은 BLADE_SIDE 하나로, 돌린 패스엔 자동 반대).
     예전 파일은 params.py.turnfix.bak.
read는 로봇을 움직이지 않는다. go만 움직인다(공중 이동·회전·천천히 내림, 자재에 닿기 전 HOVER mm에서 멈춤).
"""
import json, math, os, re, shutil, sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
HERE = os.path.dirname(os.path.abspath(__file__))
LOGIC = os.path.join(HERE, "..", "cutter", "logic")
sys.path.insert(0, LOGIC)
from params import AIR_Z, MOVE_VEL, MOVE_ACC, TCP_NAME, TOOL_NAME
import params
from materials import CURRENT, MATERIALS
import mat_state

STATE = os.path.join(HERE, "..", "logs", "turn_teach.json")
OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--")}
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
MODE = ARGS[0] if ARGS else ""
if MODE not in ("go", "read"):
    print(__doc__); sys.exit(2)
DOWN_VEL = 5.0   # go: 자재 위로 내릴 때 mm/s

if MODE == "go":
    if len(ARGS) < 5:
        print("사용: turn_teach.py go x1 y1 x2 y2 --hmi [--at=mm] [--hover=mm] [--material=이름]"); sys.exit(2)
    X1, Y1, X2, Y2 = (float(v) for v in ARGS[1:5])
    if "hmi" in OPT:
        Y1, Y2 = -Y1, -Y2
    L = math.hypot(X2 - X1, Y2 - Y1)
    AT = float(OPT.get("at") or L / 2)
    HOVER = float(OPT.get("hover") or 1.0)
    MAT_NAME = OPT.get("material", CURRENT)
    if MAT_NAME not in MATERIALS or L < 5 or not 0 < AT < L or not 0.5 <= HOVER <= 20:
        print("중단: 소재 이름, 선 길이(5mm 이상), --at(선 안), --hover(0.5~20mm) 중 맞지 않는 것이 있음"); sys.exit(1)
    THICK = float(MATERIALS[MAT_NAME]["thick"])
    MAT_Z = float(OPT["mat-z"]) if OPT.get("mat-z") else mat_state.last_ok(8 * 3600)
    if MAT_Z is None:
        print("중단: 매트 높이를 모름 → 먼저 1) 보통 재단을 한 줄 하거나 --mat-z=값"); sys.exit(1)
    UX, UY = (X2 - X1) / L, (Y2 - Y1) / L
    PX, PY = X1 + UX * AT, Y1 + UY * AT
    # 12-18: 돌린 패스와 같게 칼끝 옆 보정(BLADE_SIDE_MM)을 반대로 넣는다(line_cut 반대편 패스 = −SIDE_FIX). --side-fix=0이면 끔(처음 재기)
    SFIX = float(OPT["side-fix"]) if OPT.get("side-fix") not in (None, "") else params.BLADE_SIDE_MM
    _th = math.atan2(UY, UX)
    PX, PY = PX - SFIX * math.sin(_th), PY + SFIX * math.cos(_th)
    PZ = MAT_Z + THICK + HOVER   # 지그 z: 자재 윗면 위 HOVER

rclpy.init()
node = rclpy.create_node("turn_teach", namespace="dsr01"); DR_init.__dsr__node = node
from DSR_ROBOT2 import get_current_posx, get_tool, movel, DR_BASE
from DR_common2 import posx
import safety, frame, blade
safety.connect(node)
if not safety.tcp_ok():
    print(f"중단: TCP가 {TCP_NAME}가 아님"); rclpy.shutdown(); sys.exit(1)
jig = frame.register_jig()
if jig is None:
    rclpy.shutdown(); sys.exit(1)

if MODE == "go":
    if get_tool() != TOOL_NAME:
        print(f"중단: 공구 무게가 {TOOL_NAME}가 아님 → 1) 보통 재단을 먼저 하면 불러와짐"); rclpy.shutdown(); sys.exit(1)
    h_yaw = blade.home_yaw()
    if h_yaw is None:
        print("중단: fkin 실패"); rclpy.shutdown(); sys.exit(1)
    fwd = blade.line_angle(*frame.fix(X1, Y1), *frame.fix(X2, Y2))
    target = blade.wrap180(fwd + 180.0)
    bA = frame.mat_to_base(jig, PX, PY, PZ)
    print(f"STAGE 준비: 선 ({X1:g},{-Y1 + 0.0:g})→({X2:g},{-Y2 + 0.0:g})의 시작에서 {AT:g}mm 점 ({PX:.2f},{-PY + 0.0:.2f}) (화면 좌표), "
          f"칼날 {fwd:.1f}도 → 반대 {target:.1f}도, 윗면 위 {HOVER:g}mm (지그 z {PZ:.2f}, 매트 {MAT_Z:.2f} + 두께 {THICK:g})")
    r = safety.lift_to_air()
    if r == 0:
        cur, _ = get_current_posx(DR_BASE)
        r = movel(posx([bA[0], bA[1], AIR_Z] + list(cur[3:])), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r != 0:
        print("중단: 점 위 공중 이동 실패", r); rclpy.shutdown(); sys.exit(1)
    ori = blade.rotate_to(target, h_yaw)
    if ori is None:
        rclpy.shutdown(); sys.exit(1)
    r = movel(posx([bA[0], bA[1], bA[2]] + list(ori)), vel=DOWN_VEL, acc=DOWN_VEL * 2, ref=DR_BASE)
    if r != 0:
        print("중단: 내리기 실패", r); rclpy.shutdown(); sys.exit(1)
    p, _ = get_current_posx(DR_BASE)
    q = frame.base_to_mat(jig, p)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "line": [X1, Y1, X2, Y2], "u": [UX, UY], "cmd_mat": [PX, PY, PZ], "side_fix": SFIX,
               "now_mat": q, "now_base": list(p), "target_deg": target}, open(STATE, "w"), ensure_ascii=False, indent=1)
    print(f"STAGE 멈춤: 칼끝 자재 ({q[0]:.2f},{-q[1] + 0.0:.2f}) 지그 z {q[2]:.2f} (명령과 차이 {math.hypot(q[0] - PX, q[1] - PY):.2f}mm) → {STATE}")
    print("이제 TP 직접 교시로 칼끝을 1)의 자국 바로 위에 옆으로만 맞추세요(칼날은 돌리지 말고). 끝나면 직접 교시를 끄고: ./safe_arm.sh turn-teach read")
    rclpy.shutdown(); sys.exit(0)

# read: 움직이지 않는다
try:
    S = json.load(open(STATE))
except (OSError, ValueError):
    print(f"중단: {STATE}가 없음 → 먼저 go"); rclpy.shutdown(); sys.exit(1)
h_yaw = blade.home_yaw()
p, _ = get_current_posx(DR_BASE)
q = frame.base_to_mat(jig, p)
(UX, UY), (PX, PY, PZ) = S["u"], S["cmd_mat"]
SF0 = float(S.get("side_fix", 0.0))   # go에서 넣은 보정 → 새 값 = 그 보정 + 남은 차이/2 (1)도 같은 보정으로 그었을 때)
dx, dy = q[0] - PX, q[1] - PY
along = dx * UX + dy * UY        # 원래 선 진행 방향 +
left = -dx * UY + dy * UX        # 원래 선 왼쪽 + (오른쪽 법선 (uy, -ux)의 반대, line_cut의 SIDE_FIX와 같은 식)
ang = blade.blade_angle(p, h_yaw) if h_yaw is not None else None
dang = None if ang is None else blade.wrap180(ang - S["target_deg"])
print(f"명령 칼끝 자재 ({PX:.2f},{-PY + 0.0:.2f}), 지금 ({q[0]:.2f},{-q[1] + 0.0:.2f}) (화면 좌표), 높이 차이 {q[2] - PZ:+.2f}mm")
print(f"차이: 원래 선 왼쪽으로 {left:+.2f}mm, 진행 방향으로 {along:+.2f}mm" + (f", 칼날 방향 {dang:+.2f}도 바뀜" if dang is not None else ""))
if dang is not None and abs(dang) > 2.0:
    print("  주의: 교시 중 칼날 방향이 2도 넘게 바뀜 → 옆 차이가 정확하지 않을 수 있음(다시 go부터 권장)")
print(f"→ 칼끝 옆 어긋남(TCP) {SF0 + left / 2:.2f}mm (원래 선 왼쪽 +) → BLADE_SIDE_MM = {SF0 + left / 2:.2f} (지금 {params.BLADE_SIDE_MM:g}, TURN_FIX_MM 지금 {params.TURN_FIX_MM:g} → 0)")
print("  1)을 --side-fix=0 없이(보정 켠 채) 그었으면 이 값은 보정 뒤 남은 차이라 지금 값에 더해야 함 → 1)부터 --side-fix=0으로 다시 권장")
if "save-zero" in OPT:
    OPT["save"] = ""
elif "save" in OPT and math.hypot(dx, dy) < 0.1:   # 12-18: go 뒤 교시 없이 read --save → 0으로 덮어쓰던 것 막음
    print(f"저장 안 함: go 뒤 칼끝이 {math.hypot(dx, dy):.2f}mm만 움직임 → 직접 교시로 자국 위에 맞추지 않은 것으로 보여요. 이미 자국 위라 0이 맞으면 --save-zero")
    OPT.pop("save")
if "save" in OPT:
    path = os.path.join(LOGIC, "params.py")
    src = open(path).read()
    new, n = re.subn(r"^BLADE_SIDE_MM = [-0-9.]+", f"BLADE_SIDE_MM = {SF0 + left / 2:.2f}", src, count=1, flags=re.M)
    new, n2 = re.subn(r"^TURN_FIX_MM = [-0-9.]+", "TURN_FIX_MM = 0.0", new, count=1, flags=re.M)
    if n != 1 or n2 != 1:
        print("중단: params.py에서 BLADE_SIDE_MM·TURN_FIX_MM 줄을 못 찾음"); rclpy.shutdown(); sys.exit(1)
    shutil.copy(path, path + ".turnfix.bak")
    open(path, "w").write(new)
    print(f"저장: params.py BLADE_SIDE_MM = {SF0 + left / 2:.2f}, TURN_FIX_MM = 0.0 (예전 파일 params.py.turnfix.bak)")
rclpy.shutdown()
