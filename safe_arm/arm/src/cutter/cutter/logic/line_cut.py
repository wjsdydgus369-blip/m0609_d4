#!/usr/bin/env python3
"""UI 두 점 실제 재단 (실행부). 로봇 동작은 모듈 안에서 DSR_ROBOT2 함수로만 한다. raw 서비스는 승인된 move_stop만(safety.py).

사용: python3 cutter/logic/line_cut.py x1 y1 x2 y2 [패스 수] [앞당김·연장 mm=positions.OVERRUN] [--선택 인자]
  x, y: 자재 좌표 mm (원점 = 자재 왼쪽 위, x 0~150, y -150~0). --hmi면 HMI 화면 좌표(y 0~150, 아래 +)
  --material=이름 : materials.py의 소재(없으면 CURRENT). 두께·패스 수·끌기 속도·띄움 높이를 여기서 읽는다
  --thick=mm      : 소재 표의 두께 대신 이 값
  --batch=번호    : 같은 묶음 번호면 앞 선의 매트 높이를 다시 쓴다(앞 선이 정상 종료일 때만)
  --mat-z=높이    : 매트 접촉 높이(지그 z)를 직접 준다. 접촉 찾기를 건너뛴다
  --hmi           : 웹 HMI가 부를 때. y 부호를 바꾼다

순서
  1. 준비·회전: 시작점 LEAD_IN 앞(자재 밖 매트) 위로 공중 이동, 칼날을 선 방향으로 돌림(J6 한계 안에서 가장 적게)
  2. 접촉 찾기: APPROACH_H에서 amovel로 천천히 내리며 |Fz| >= CONTACT_N이면 move_stop → 그 높이 = 매트 높이 zc.
     같은 --batch의 앞 선이 정상으로 끝났으면 그 높이를 다시 쓴다(logs/mat_state.json)
  3. 재단: 같은 방향으로 PASSES번 끈다. 깊이 = zc + MAT_CLEAR + (두께 - MAT_CLEAR) x (PASSES - k) / PASSES.
     패스 사이에는 자재 윗면 + LIFT로 올려 공중으로 시작 위치에 돌아온다(칼날 회전 없음)
  4. 상승: 결과와 상관없이 AIR_Z까지 올린다
모듈 (cutter/logic): params(공통 값) materials(소재 값) positions(위치) mat_state(매트 높이 다시 쓰기) record(CSV)
  safety(연결·정지·상승) frame(지그 좌표계·변환) blade(칼날 방향·회전) contact(접촉 찾기) cut_pass(패스 하나)
종료 코드: 0 = 끝, 1 = 움직이기 전 중단(입력·연결·회전), 2 = 재단 중 중단(힘 초과·접촉 없음 등, 상승 후)
안전: 끌기 중 수평 힘 >= SIDE_LIMIT 또는 |Fz| >= Z_LIMIT이면 move_stop 후 상승. 접촉이 MAX_DESCENT 안에 없으면 중단.
  높이 판정은 없다: 매트보다 높은 물체에 먼저 닿으면 그 높이를 매트로 안다(시작점 앞은 빈 매트여야 함)
기록: logs/linecut_*.csv (phase, t, 위치, 힘, 진행·옆 성분, event, pass)
힘 제어(set_desired_force)는 쓰지 않는다(12-11 시험에서 목표 힘이 반영되지 않음, 미해결)."""
import math, os, sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # 같은 logic 폴더의 모듈
from positions import MATERIAL, OVERRUN, OVERRUN_MAX, MAT_X0, MAT_Y0
from materials import CURRENT, MATERIALS
from params import H, APPROACH_H, MAX_DESCENT, CONTACT_N, AIR_Z, MOVE_VEL, MOVE_ACC
import mat_state

# 1) 인자 읽기·검사 (로봇 연결 전)
OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--")}   # 선택 인자 --이름=값
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]   # 자리 인자 (음수 좌표 -100은 그대로)
MAT_NAME = OPT.get("material", CURRENT)
if MAT_NAME not in MATERIALS:
    print(f"중단: 소재 '{MAT_NAME}'가 materials.py에 없음 ({', '.join(MATERIALS)})"); sys.exit(1)
MAT = MATERIALS[MAT_NAME]
X1, Y1, X2, Y2 = (float(v) for v in ARGS[0:4])
if "hmi" in OPT:                       # HMI 화면 좌표(y 아래 +) → 자재 좌표(y 위 +, 자재는 y -쪽)
    Y1, Y2 = -Y1, -Y2
PASSES = int(ARGS[4]) if len(ARGS) > 4 else MAT["passes"]   # 패스 수 (자리 인자 > 소재 표)
OV = float(ARGS[5]) if len(ARGS) > 5 else OVERRUN   # 끝점 연장 = 시작점 앞당김 mm (positions: LEAD_IN = OVERRUN)
LEAD_IN = OV
THICK = float(OPT.get("thick", MAT["thick"]))   # 소재 두께 mm (--thick > 소재 표)
MAT_CLEAR = float(MAT["mat_clear"])    # 마지막 패스를 매트 접촉 높이보다 이만큼 위에서 끈다 mm (매트 긁힘 방지)
CUT_VEL = float(MAT["cut_vel"])        # 끌기 속도 mm/s (params.CUT_OP_SPEED가 곱해짐)
MAT_HINT = float(OPT["mat-z"]) if "mat-z" in OPT else None   # 매트 접촉 높이(지그 z)를 직접 줄 때
BATCH = OPT.get("batch")
if not (all(0 <= v <= MATERIAL for v in (X1, X2)) and all(-MATERIAL <= v <= 0 for v in (Y1, Y2))) or (X1, Y1) == (X2, Y2):
    print("중단: 점이 자재 밖이거나 두 점이 같음"); sys.exit(1)
if MAT_HINT is not None and not -8.0 <= MAT_HINT <= 10.0:
    print(f"매트 높이 {MAT_HINT:g}가 -8~10 밖 → 무시하고 접촉을 찾는다"); MAT_HINT = None
if not 0.5 <= THICK <= 20.0:
    print(f"중단: 두께 {THICK:g}mm가 0.5~20 밖"); sys.exit(1)
if not 1 <= PASSES <= 5:
    print(f"중단: 패스 수 {PASSES}가 1~5 밖"); sys.exit(1)
if MAT_HINT is None:
    MAT_HINT = mat_state.load_hint(BATCH, MAT_NAME)
mat_state.save(BATCH, MAT_NAME, "running")
print(f"소재 {MAT_NAME}: 두께 {THICK:g}mm, {PASSES}패스, 끌기 {CUT_VEL:g}mm/s, 띄움 {MAT_CLEAR:g}mm" + (f", 묶음 {BATCH}" if BATCH else "") + (f", 매트 높이 다시 씀 {MAT_HINT:.2f}" if MAT_HINT is not None else ""))
if not 0 <= OV <= OVERRUN_MAX:
    print(f"중단: 앞당김·연장 {OV:g}mm가 0~{OVERRUN_MAX:g} 밖"); sys.exit(1)
L = math.hypot(X2 - X1, Y2 - Y1)
XE, YE = X2 + OV * (X2 - X1) / L, Y2 + OV * (Y2 - Y1) / L   # 연장한 끝점 (자재 좌표, 선 방향으로 OV mm)
XS, YS = X1 - LEAD_IN * (X2 - X1) / L, Y1 - LEAD_IN * (Y2 - Y1) / L   # 처음 내리는 위치 (자재 좌표, 선 반대 방향으로 LEAD_IN mm)

# 2) 로봇 연결 (DSR_ROBOT2를 쓰는 모듈은 노드를 정한 뒤 불러야 한다)
T0 = time.monotonic()
rclpy.init()
node = rclpy.create_node("line_cut", namespace="dsr01"); DR_init.__dsr__node = node
from DSR_ROBOT2 import get_current_posx, movel, DR_BASE
from DR_common2 import posx
import safety, frame, blade, contact, cut_pass, record
safety.connect(node)
if not safety.tcp_ok():
    print("중단: TCP가 knife_tmp가 아님"); rclpy.shutdown(); sys.exit(1)
jig = frame.register_jig()   # 이상이면 이유를 출력하고 None
if jig is None:
    rclpy.shutdown(); sys.exit(1)
h_yaw = blade.home_yaw()
if h_yaw is None:
    print("중단: fkin 실패"); rclpy.shutdown(); sys.exit(1)

# 3) 준비·회전: 시작점(LEAD_IN 앞) 위 공중으로, 칼날을 선 방향으로
b1 = frame.mat_to_base(jig, XS, YS, H)
b2 = frame.mat_to_base(jig, XE, YE, H)
target = blade.line_angle(X1, Y1, X2, Y2)
print(f"STAGE 준비: 자재 ({X1:g},{Y1:g})→({X2:g},{Y2:g}) [지그 원점 기준 +({MAT_X0:.2f},{MAT_Y0:.2f})] 접촉 하강(z {APPROACH_H:g}에서 최대 {MAX_DESCENT:g}mm, {CONTACT_N:g}N), 좌표계 ID {jig}, 목표 칼날 방향 {target:.1f}도(↓=0, 시계 +)")
print(f"  시작점 앞당김 {LEAD_IN:g}mm: 처음 내리는 위치 자재 ({XS:.2f},{YS:.2f}), 지그 ({MAT_X0 + XS:.2f},{MAT_Y0 + YS:.2f}), 베이스 {[round(v, 2) for v in b1[:3]]}")
print(f"  끝점 연장 {OV:g}mm: 선 길이 {L:.2f} → {L + OV:.2f}, 연장 끝점 자재 ({XE:.2f},{YE:.2f}), 베이스 {[round(v, 2) for v in b2[:3]]}")
r = safety.lift_to_air()
if r == 0:
    cur, _ = get_current_posx(DR_BASE)
    r = movel(posx([b1[0], b1[1], AIR_Z] + list(cur[3:])), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)   # 자세는 그대로 두고 시작점 위로
if r != 0:
    print("중단: 시작점 위 이동 실패", r); rclpy.shutdown(); sys.exit(1)
ori = blade.rotate_to(target, h_yaw)
if ori is None:
    rclpy.shutdown(); sys.exit(1)
print(f"  준비·이동·회전 {time.monotonic() - T0:.1f}초")

# 4) 매트 높이: 접촉을 찾거나(첫 선) 앞 선 높이를 다시 쓴다
f, w, out = record.open_log()
if MAT_HINT is None:
    result, zc = contact.find_mat(jig, XS, YS, ori, w, T0)
else:
    zc = MAT_HINT
    result = contact.reuse_mat(jig, XS, YS, ori, zc, cut_pass.depth(zc, 1, PASSES, THICK, MAT_CLEAR), w, T0)

# 5) 재단: PASSES번, 같은 방향, 매번 더 깊게
t2 = time.monotonic()
zt = zc + THICK if result == "ok" else 0.0   # 자재 윗면 = 매트 접촉 높이 + 두께
for k in range(1, PASSES + 1):
    if result != "ok":
        break
    result = cut_pass.run(jig, k, PASSES, cut_pass.depth(zc, k, PASSES, THICK, MAT_CLEAR), zt, (XS, YS, XE, YE), ori,
                          CUT_VEL, L + LEAD_IN + OV, w, T0)
if zt:
    print(f"  재단 전체 {time.monotonic() - t2:.1f}초 ({PASSES}패스)")
f.close()

# 6) 상승 (중단이어도 항상)
r2 = safety.lift_to_air()
print(f"기록 {os.path.normpath(out)}")
mat_state.save(BATCH, MAT_NAME, "ok" if result == "ok" and r2 == 0 else "failed", zc if result == "ok" else None)
print(f"전체 {time.monotonic() - T0:.1f}초, " + ("끝" if result == "ok" and r2 == 0 else f"중단 ({result}, 상승 {r2})"))
rclpy.shutdown()
sys.exit(0 if result == "ok" and r2 == 0 else 2)   # 0 = 끝, 2 = 재단 중단(웹이 failed로 기록), 1 = 시작 전 중단
