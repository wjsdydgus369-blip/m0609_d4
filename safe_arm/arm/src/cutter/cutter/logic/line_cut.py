#!/usr/bin/env python3
"""UI 두 점 실제 재단 (실행부). 로봇 동작은 모듈 안에서 DSR_ROBOT2 함수로만 한다. raw 서비스는 승인된 move_stop만(safety.py).

사용: python3 cutter/logic/line_cut.py x1 y1 x2 y2 [패스 수] [앞당김·연장 mm=positions.OVERRUN] [--선택 인자]
  x, y: 자재 좌표 mm (원점 = 자재 왼쪽 위, x 0~w, y -h~0, 크기는 materials.py). --hmi면 HMI 화면 좌표(y 0~150, 아래 +)
  --material=이름 : materials.py의 소재(없으면 CURRENT). 두께·패스 수·끌기 속도·띄움 높이를 여기서 읽는다
  --thick=mm      : 소재 표의 두께 대신 이 값
  --batch=번호    : 같은 묶음 번호면 앞 선의 매트 높이를 다시 쓴다(앞 선이 정상 종료일 때만)
  --mat-z=높이    : 매트 접촉 높이(지그 z)를 직접 준다. 접촉 찾기를 건너뛴다
  --hmi           : 웹 HMI가 부를 때. y 부호를 바꾼다
  --top-contact=높이 : 시작점(앞당긴 점)이 자재 위일 때. 닿은 높이 = 자재 윗면으로 쓴다(매트 높이 = 닿은 높이 - 두께).
                    닿은 높이가 이 예상 높이(지그 z)와 TOP_TOL 넘게 다르면 중단. --mat-z, --batch 높이 다시 쓰기와 같이 못 씀
  --mat-clear=mm  : 소재 표의 띄움 대신 이 값 (1패스면 깊이 = 두께 - 띄움, 단계별 재단용)
  --force=N       : 끌기 중 수평 힘(끌며 자르는 힘) 한계를 이 값으로 낮춘다(Z 한계는 그대로, params 값보다 크게는 못 함)
  --speed=%       : 공중 이동·끌기 속도 비율을 이 값 이하로 낮춘다(10~100)
  --kickback=stop|log|off : 킥백 감지 방식(없으면 params.KICKBACK). stop = 정지 후 상승 + 다음 실행 잠금, log = 기록만, off = 끔
  --kick-ack      : 지난 실행이 킥백으로 멈춘 뒤, 칼·자재·고정을 확인했다는 표시. 잠금(logs/kickback_lock.json)을 풀고 실행한다

순서
  1. 준비·회전: 시작점 LEAD_IN 앞(자재 밖 매트) 위로 공중 이동, 칼날을 선 방향으로 돌림(J6 한계 안에서 가장 적게)
  2. 접촉 찾기: APPROACH_H에서 amovel로 천천히 내리며 |Fz| >= CONTACT_N이면 move_stop → 그 높이 = 매트 높이 zc.
     같은 --batch의 앞 선이 정상으로 끝났으면 그 높이를 다시 쓴다(logs/mat_state.json)
  3. 재단: 같은 방향으로 PASSES번 끈다. 깊이 = zc + MAT_CLEAR + (두께 - MAT_CLEAR) x (PASSES - k) / PASSES.
     패스 사이에는 자재 윗면 + LIFT로 올려 공중으로 시작 위치에 돌아온다(칼날 회전 없음)
  4. 상승: 결과와 상관없이 AIR_Z까지 올린다
모듈 (cutter/logic): params(공통 값) materials(소재 값) positions(위치) mat_state(매트 높이 다시 쓰기) record(CSV) db_log(DB, logs/cut_log.db)
  safety(연결·정지·상승) frame(지그 좌표계·변환) blade(칼날 방향·회전) contact(접촉 찾기) cut_pass(패스 하나)
종료 코드: 0 = 끝, 1 = 움직이기 전 중단(입력·연결·회전), 2 = 재단 중 중단(힘 초과·접촉 없음 등, 상승 후),
  3 = 밖에서 멈춤(목표 1mm 전에 동작이 끝남, 움직이지 않고 끝냄), 4 = move_stop 실패(STOP_FAILED 출력, 움직이지 않음 → 물리 비상정지)
안전: 끌기 중 수평 힘 >= SIDE_LIMIT 또는 |Fz| >= Z_LIMIT이면 move_stop 후 상승. 접촉이 MAX_DESCENT 안에 없으면 중단.
  킥백(보조 안전 기능): 끌기 중 수평 힘 변화율 >= KICK_DFDT 또는 뒤로 밀림 >= KICK_BACK이면 move_stop 후 상승, 이유 kickback(종료 코드 2).
  그 뒤에는 사람이 확인(--kick-ack 또는 ./safe_arm.sh kick-ack)하기 전까지 실행을 거부한다(종료 코드 1)
  높이 판정은 없다: 매트보다 높은 물체에 먼저 닿으면 그 높이를 매트로 안다(시작점 앞은 빈 매트여야 함)
기록: logs/linecut_*.csv (phase, t, 위치, 힘, 진행·옆 성분, event, pass)
KICKBACK 패스 k: …  : 킥백을 감지했을 때 한 줄(변화율, 뒤로 밀림, 앞뒤 힘)
웹이 읽는 줄(형식을 바꾸면 웹 기록이 빈다): "소재 …", "STAGE 준비/회전/하강/패스 k/P: …", "MAT_Z 높이 [reused]", "기록 경로.csv", "전체 N초, 끝 | 중단 (이유, 상승 r)"
  DIR_ERR 도        : 회전 뒤 칼날 방향 오차(목표 - 실제). 회전에 성공했을 때 한 번
  THROUGH 0|1 (…)   : 로봇 관통 판정. 모든 패스가 끝까지 갔고 마지막 패스 끝 높이가 목표 깊이와 DEPTH_TOL 안이면 1. 재단 단계에 들어갔을 때 한 번
  중단 이유 lift_failed : 재단은 끝났는데 마지막 상승만 실패(종료 코드 2)
힘 제어(set_desired_force)는 쓰지 않는다(12-11 시험에서 목표 힘이 반영되지 않음, 미해결)."""
import json, math, os, sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # 같은 logic 폴더의 모듈
from positions import MATERIAL, OVERRUN, OVERRUN_MAX, MAT_X0, MAT_Y0
from materials import CURRENT, MATERIALS
from params import H, APPROACH_H, MAX_DESCENT, CONTACT_N, AIR_Z, MOVE_VEL, MOVE_ACC, TCP_NAME, TOP_TOL, DEPTH_TOL
import mat_state
import db_log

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
MAT_CLEAR = float(OPT.get("mat-clear", MAT["mat_clear"]))    # 마지막 패스를 매트 접촉 높이보다 이만큼 위에서 끈다 mm (매트 긁힘 방지)
CUT_VEL = float(MAT["cut_vel"])        # 끌기 속도 mm/s (params.CUT_OP_SPEED가 곱해짐)
MAT_HINT = float(OPT["mat-z"]) if "mat-z" in OPT else None   # 매트 접촉 높이(지그 z)를 직접 줄 때
TOP_Z = float(OPT["top-contact"]) if OPT.get("top-contact") else None   # 시작점이 자재 위: 닿은 높이를 자재 윗면으로 쓴다(예상 높이, 지그 z)
if "top-contact" in OPT and (TOP_Z is None or MAT_HINT is not None):
    print("중단: --top-contact=예상 높이 로 주고, --mat-z와 같이 쓰지 않는다"); sys.exit(1)
BATCH = OPT.get("batch")
MAT_W, MAT_H = MAT.get("w", MATERIAL), MAT.get("h", MATERIAL)   # 소재 크기 (materials.py, 없으면 positions.MATERIAL)
if not (all(0 <= v <= MAT_W for v in (X1, X2)) and all(-MAT_H <= v <= 0 for v in (Y1, Y2))) or (X1, Y1) == (X2, Y2):
    print(f"중단: 점이 자재({MAT_W:g}x{MAT_H:g}) 밖이거나 두 점이 같음"); sys.exit(1)
if MAT_HINT is not None and not -8.0 <= MAT_HINT <= 10.0:
    print(f"매트 높이 {MAT_HINT:g}가 -8~10 밖 → 무시하고 접촉을 찾는다"); MAT_HINT = None
if not 0.5 <= THICK <= 20.0:
    print(f"중단: 두께 {THICK:g}mm가 0.5~20 밖"); sys.exit(1)
if not 0.0 <= MAT_CLEAR < THICK:
    print(f"중단: 띄움 {MAT_CLEAR:g}mm가 0~두께 {THICK:g} 밖"); sys.exit(1)
import params                          # --force, --speed: 아래 모듈(safety, contact, cut_pass)을 읽기 전에 값만 낮춘다
if "force" in OPT:                      # 수평(끌며 자르는) 힘 한계만 낮춘다. 수직 Z_LIMIT은 그대로 (사용자 12-16)
    params.SIDE_LIMIT = min(float(OPT["force"]), params.SIDE_LIMIT)
    if params.SIDE_LIMIT < 1.0:
        print(f"중단: 수평 힘 한계 {params.SIDE_LIMIT:g}N이 1N보다 작음"); sys.exit(1)
if "speed" in OPT:
    sp = int(float(OPT["speed"]))      # change_operation_speed는 정수만 받음
    if not 10 <= sp <= 100:
        print(f"중단: 속도 {sp:g}%가 10~100 밖"); sys.exit(1)
    params.MOVE_SPEED, params.CUT_OP_SPEED = min(params.MOVE_SPEED, sp), min(params.CUT_OP_SPEED, sp)
if "kickback" in OPT:                   # 킥백 감지 방식
    if OPT["kickback"] not in ("stop", "log", "off"):
        print(f"중단: --kickback={OPT['kickback']} (stop, log, off 중 하나)"); sys.exit(1)
    params.KICKBACK = OPT["kickback"]
if "force" in OPT or "speed" in OPT:
    print(f"바꾼 값: 힘 한계 수평·Z {params.SIDE_LIMIT:g}/{params.Z_LIMIT:g}N, 속도 이동 {params.MOVE_SPEED:g}% 끌기 {params.CUT_OP_SPEED:g}% (끌기 실제 {float(MAT['cut_vel']) * params.CUT_OP_SPEED / 100:g}mm/s)")
if not 1 <= PASSES <= 5:
    print(f"중단: 패스 수 {PASSES}가 1~5 밖"); sys.exit(1)
if MAT_HINT is None and TOP_Z is None:
    MAT_HINT = mat_state.load_hint(BATCH, MAT_NAME)
KICK_LOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "kickback_lock.json")   # 킥백으로 멈추면 생긴다
if os.path.exists(KICK_LOCK):           # 지난 실행이 킥백으로 멈춤 → 사람이 확인하기 전에는 움직이지 않는다
    if "kick-ack" not in OPT:
        print(f"중단: 지난 실행이 킥백으로 멈춤 {open(KICK_LOCK).read().strip()} → 칼·자재·고정을 확인한 뒤 ./safe_arm.sh kick-ack (또는 --kick-ack)"); sys.exit(1)
    os.remove(KICK_LOCK)
    print("킥백 잠금 해제(--kick-ack)")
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
    print(f"중단: TCP가 {TCP_NAME}가 아님"); rclpy.shutdown(); sys.exit(1)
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
DIR_ERR = blade.wrap180(target - blade.blade_angle([0, 0, 0] + ori, h_yaw))   # 회전 뒤 칼날 방향 오차 도 (목표 - 실제)
print(f"DIR_ERR {round(DIR_ERR, 2) + 0.0:.2f}")   # + 0.0: -0.00으로 찍히지 않게
print(f"  준비·이동·회전 {time.monotonic() - T0:.1f}초")

# 4) 매트 높이: 접촉을 찾거나(첫 선) 앞 선 높이를 다시 쓴다
f, w, out = record.open_log()
if MAT_HINT is None:
    result, zc = contact.find_mat(jig, XS, YS, ori, w, T0)
    if result == "ok" and TOP_Z is not None:   # 닿은 곳이 자재 윗면 → 매트 높이로 바꿔 아래 계산을 그대로 쓴다
        if abs(zc - TOP_Z) > TOP_TOL:
            print(f"중단: 닿은 높이 {zc:.2f}가 예상 윗면 {TOP_Z:.2f}와 {TOP_TOL:g}mm 넘게 다름"); result = "top_mismatch"
        else:
            print(f"  윗면 접촉: 닿은 높이 {zc:.2f} = 자재 윗면 → 매트 높이 {zc - THICK:.2f}, 이번 깊이 윗면에서 {THICK - MAT_CLEAR:g}mm까지")
            zc -= THICK
else:
    zc = MAT_HINT
    result = contact.reuse_mat(jig, XS, YS, ori, zc, cut_pass.depth(zc, 1, PASSES, THICK, MAT_CLEAR), w, T0)

# 5) 재단: PASSES번, 같은 방향, 매번 더 깊게
t2 = time.monotonic()
zt = zc + THICK if result == "ok" else 0.0   # 자재 윗면 = 매트 접촉 높이 + 두께
dz = None                                   # 마지막으로 끈 패스가 멈춘 곳 높이 - 목표 깊이 mm
for k in range(1, PASSES + 1):
    if result != "ok":
        break
    result, dz = cut_pass.run(jig, k, PASSES, cut_pass.depth(zc, k, PASSES, THICK, MAT_CLEAR), zt, (XS, YS, XE, YE), ori,
                              CUT_VEL, L + LEAD_IN + OV, w, T0)
if zt:
    print(f"  재단 전체 {time.monotonic() - t2:.1f}초 ({PASSES}패스)")
# 로봇 관통 판정: 모든 패스가 연장 끝점까지 갔고 마지막 패스 끝 높이가 목표 깊이와 DEPTH_TOL 안이면 1.
# 칼 끝 위치(TCP)로만 본다 → 자재가 실제로 잘렸는지, 칼날이 휘었는지는 모른다
THROUGH = int(result == "ok" and dz is not None and abs(dz) <= DEPTH_TOL)
print(f"THROUGH {THROUGH} (" + (f"마지막 패스 끝 높이 차이 {dz:+.2f}mm, 허용 {DEPTH_TOL:g}mm, 목표 깊이 윗면에서 {THICK - MAT_CLEAR:.2f}mm, 두께 {THICK:g}mm"
                               if result == "ok" and dz is not None else result) + ")")
f.close()

# 6) 상승 (중단이어도 올린다. 밖에서 멈췄거나 정지가 실패했으면 움직이지 않는다)
r2 = None if result in ("stopped_early", "stop_failed") else safety.lift_to_air()
print(f"기록 {os.path.normpath(out)}")
mat_state.save(BATCH, MAT_NAME, "ok" if result == "ok" and r2 == 0 else "failed", zc if result == "ok" else None)
if result == "ok" and r2 != 0:   # 재단은 끝났는데 마지막 상승만 실패 → 이유 이름을 따로 준다(종료 코드는 그대로 2)
    result = "lift_failed"
if result == "kickback":         # 킥백으로 멈춤 → 잠금을 남겨 사람이 확인하기 전에는 다음 실행을 막는다
    json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "line": [X1, Y1, X2, Y2], "material": MAT_NAME}, open(KICK_LOCK, "w"), ensure_ascii=False)
CODE = 0 if result == "ok" and r2 == 0 else 3 if result == "stopped_early" else 4 if result == "stop_failed" else 2   # 위 종료 코드
db_log.save_run({"x1": X1, "y1": Y1, "x2": X2, "y2": Y2, "hmi": "hmi" in OPT, "material": MAT_NAME, "thick": THICK, "passes": PASSES,
                 "cut_vel": CUT_VEL, "mat_clear": MAT_CLEAR, "lead_in": LEAD_IN, "overrun": OV, "line_len": L, "batch": BATCH, "jig_id": jig,
                 "tcp_name": TCP_NAME, "mat_z": zc, "mat_z_reused": MAT_HINT is not None, "rot_target": target,
                 "rot_err": DIR_ERR,
                 "depths": [cut_pass.depth(zc, k, PASSES, THICK, MAT_CLEAR) for k in range(1, PASSES + 1)] if zc is not None else [],
                 "start": (XS, YS), "end": (XE, YE), "result": result, "lift": r2, "exit_code": CODE, "total_s": time.monotonic() - T0}, out)
print(f"전체 {time.monotonic() - T0:.1f}초, " + ("끝" if result == "ok" and r2 == 0 else f"중단 ({result}, 상승 {r2})"))
rclpy.shutdown()
sys.exit(CODE)
