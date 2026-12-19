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
  --cut-vel=mm/s  : 끌기 속도만 바꾼다(소재 표 cut_vel 대신, 패스 수 · 두께 그대로). 범위 params.CUT_VEL_RANGE. 웹 조건 튜닝 적용(12-18)
  --kickback=stop|log|off : 킥백 감지 방식(없으면 params.KICKBACK). stop = 정지 후 상승 + 다음 실행 잠금, log = 기록만, off = 끔
  --resume-pass=k : 이어 자르기(비상정지 뒤 그 자리에서 마저). 매트 높이(--mat-z 또는 같은 --batch)가 있어야 한다.
                    칼이 자재 안에 꽂혀 있으면: 높이가 k패스 깊이와 RESUME_Z_TOL, 선에서 RESUME_SIDE_TOL, 칼날 방향이 ROT_TOL 안일 때만
                    지금 자리에서 연장 끝점까지 끌고 남은 패스를 한다(칼을 들거나 돌리지 않음, 아니면 움직이지 않고 종료 1).
                    칼이 자재 윗면보다 위면: 보통 순서(공중 이동·회전·내리기)로 k패스부터. 힘 한계·킥백은 그대로
  --resume-at=x,y : (선택) 웹이 기억한 멈춘 지점(--hmi면 화면 좌표). 지금 칼끝과 RESUME_AT_TOL 넘게 다르면 중단
  --auto-plunge   : 앞당김·연장이 지그 블록 자리에 걸리면 저절로 --plunge(양쪽 수직 내리기)로 자른다 (2026-12-17 시연 준비, 웹·자동 공정이 넘김)
  --side-fix=mm   : 칼끝 옆 어긋남 보정(없으면 params.BLADE_SIDE_MM). 끄는 경로를 진행 방향(atan2) 오른쪽으로 옮긴다. 0 = 끔
  --anomaly=stop|warn|off : RLS 이상 감지(없으면 rls.ANOMALY = 12-18 저녁 기본 warn(경고·기록만)). 패스마다 끄는 힘으로 k를 갱신하고 자재 없음·힘 이상이면 남은 패스를 멈춤(종료 2)
  --tool-skip     : 공구 무게가 이미 TOOL_NAME이고 자동 모드면 모드 전환·set_tool을 건너뜀 (기본 꺼짐 = 늘 불러옴. 환경 변수 TOOL_SKIP=1도 같음)
칼날 수명(2026-12-18): 실제 패스마다 끈 거리와 마모 지수(같은 조건 k_meas / 새 칼 기준)를 logs/blade_state.json·cut_log.db blade_passes에 쌓고 "BLADE ..." 줄을 출력. 교체하면 ./safe_arm.sh blade new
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
안쪽 끝 예외(2026-12-18, positions.INNER_END = "auto", edge.py): 시작 앞·끝 뒤 구간이 판 안쪽(남길 자재: 가운데 사각형, 모서리 작은 사각형의 안쪽 꼭짓점,
  다른 선에 닿는 T자 끝, 변에서 조금 떨어진 끝)이나 지그 블록 자리를 지나면 그 끝은 연장하지 않는다.
  끝만 → 판 밖에서 시작, 끝점 PLUNGE_STOP 앞까지, 칼을 돌려 끝점에서 수직으로 내려 반대로 겹쳐 긋기 / 시작만 → 방향을 뒤집어 같게 /
  양쪽 → 시작점에서 수직으로 내려 시작(매트 높이가 없으면 가장 가까운 변 밖 매트에서 찾음), 반대편도 시작점 PLUNGE_STOP 앞에서 멈춤. 이어 자르기와 같이 못 씀
힘 제어(set_desired_force)는 쓰지 않는다(12-11 시험에서 목표 힘이 반영되지 않음, 미해결)."""
import json, math, os, sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # 같은 logic 폴더의 모듈
from positions import MATERIAL, OVERRUN, OVERRUN_MAX, MAT_X0, MAT_Y0
from materials import CURRENT, MATERIALS
from params import H, LIFT, APPROACH_H, MAX_DESCENT, CONTACT_N, AIR_Z, MOVE_VEL, MOVE_ACC, TCP_NAME, TOOL_NAME, TOP_TOL, DEPTH_TOL
from params import RESUME_Z_TOL, RESUME_SIDE_TOL, RESUME_AT_TOL, ROT_TOL, END_TOL
import mat_state
import db_log
import rls
import blade_life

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
AIR_H = float(OPT["air"]) if OPT.get("air") else None   # --air=높이(지그 z): 접촉 없이 같은 경로(회전·수직 내리기 포함)를 이 높이로만 지나간다(공중 확인)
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
if "cut-vel" in OPT:                    # 끌기 속도 mm/s만 바꾼다(소재 표 cut_vel 대신, 패스 수 · 두께는 그대로). 웹 조건 튜닝 "이 속도 적용"(12-18)
    try:
        CUT_VEL = float(OPT["cut-vel"])
    except ValueError:
        print(f"중단: --cut-vel={OPT['cut-vel']}가 숫자가 아님"); sys.exit(1)
    if not params.CUT_VEL_RANGE[0] <= CUT_VEL <= params.CUT_VEL_RANGE[1]:
        print(f"중단: 끌기 속도 {CUT_VEL:g}mm/s가 {params.CUT_VEL_RANGE[0]:g}~{params.CUT_VEL_RANGE[1]:g} 밖(params.CUT_VEL_RANGE)"); sys.exit(1)
if "kickback" in OPT:                   # 킥백 감지 방식
    if OPT["kickback"] not in ("stop", "log", "off"):
        print(f"중단: --kickback={OPT['kickback']} (stop, log, off 중 하나)"); sys.exit(1)
    params.KICKBACK = OPT["kickback"]
if "anomaly" in OPT:                    # RLS 이상 감지 방식 (2026-12-17): stop | warn | off
    if OPT["anomaly"] not in ("stop", "warn", "off"):
        print(f"중단: --anomaly={OPT['anomaly']} (stop, warn, off 중 하나)"); sys.exit(1)
    rls.ANOMALY = OPT["anomaly"]
VEL_EFF = CUT_VEL * params.CUT_OP_SPEED / 100   # 칼날 수명: 같은 조건 비교용 실제 끌기 속도 (--speed 반영)
if "force" in OPT or "speed" in OPT:
    print(f"바꾼 값: 힘 한계 수평·Z {params.SIDE_LIMIT:g}/{params.Z_LIMIT:g}N, 속도 이동 {params.MOVE_SPEED:g}% 끌기 {params.CUT_OP_SPEED:g}% (끌기 실제 {float(MAT['cut_vel']) * params.CUT_OP_SPEED / 100:g}mm/s)")
if not 1 <= PASSES <= 5:
    print(f"중단: 패스 수 {PASSES}가 1~5 밖"); sys.exit(1)
if MAT_HINT is None and TOP_Z is None:
    MAT_HINT = mat_state.load_hint(BATCH, MAT_NAME)
RESUME_K = int(OPT["resume-pass"]) if OPT.get("resume-pass", "").isdigit() else None   # 이어 자르기 (2026-12-17 사용자 승인)
RESUME_AT = None
if "resume-pass" in OPT:
    if RESUME_K is None or not 1 <= RESUME_K <= PASSES:
        print(f"중단: --resume-pass는 1~{PASSES} 사이 정수"); sys.exit(1)
    if MAT_HINT is None or "plunge" in OPT or "air" in OPT or TOP_Z is not None:
        print("중단: 이어 자르기는 매트 높이(--mat-z 또는 같은 --batch)가 있어야 하고 --plunge·--air·--top-contact와 같이 못 씀"); sys.exit(1)
    if OPT.get("resume-at"):
        try:
            RESUME_AT = [float(v) for v in OPT["resume-at"].split(",")]
        except ValueError:
            RESUME_AT = []
        if len(RESUME_AT) != 2:
            print("중단: --resume-at=x,y"); sys.exit(1)
        if "hmi" in OPT:
            RESUME_AT[1] = -RESUME_AT[1]
if TOP_Z is not None and not MAT.get("top_contact"):   # 12-17: 폼보드는 칼이 윗면에 파고든 뒤에야 접촉으로 판정 → 윗면 높이를 믿을 수 없음
    print(f"중단: 소재 {MAT_NAME}은 칼로 윗면 찾기(--top-contact)를 쓰지 않는다(materials.py top_contact) → 시작점을 자재 밖에 두거나 --mat-z"); sys.exit(1)
KICK_LOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "kickback_lock.json")   # 킥백으로 멈추면 생긴다
if os.path.exists(KICK_LOCK):           # 지난 실행이 킥백으로 멈춤 → 사람이 확인하기 전에는 움직이지 않는다
    if "kick-ack" not in OPT:
        print(f"중단: 지난 실행이 킥백으로 멈춤 {open(KICK_LOCK).read().strip()} → 칼·자재·고정을 확인한 뒤 ./safe_arm.sh kick-ack (또는 --kick-ack)"); sys.exit(1)
    os.remove(KICK_LOCK)
    print("킥백 잠금 해제(--kick-ack)")
# 12-18 21시 run 85·86: 명령 두 개가 3초 차이로 동시에 돌아 앞의 것이 접촉 찾다 끌려 올라가 멈춤 → 한 번에 하나만
import fcntl
_RUN_LOCK = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "line_cut.lock"), "a+")
try:
    fcntl.flock(_RUN_LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)   # 프로세스가 끝나면 저절로 풀림
except OSError:
    print("중단: 다른 재단(line_cut)이 아직 도는 중 → 그 재단이 끝난 뒤 실행 (명령은 한 줄씩, 앞의 것이 끝나고 다음)"); sys.exit(1)
mat_state.save(BATCH, MAT_NAME, "running")
print(f"소재 {MAT_NAME}: 두께 {THICK:g}mm, {PASSES}패스, 끌기 {CUT_VEL:g}mm/s, 띄움 {MAT_CLEAR:g}mm" + (f", 묶음 {BATCH}" if BATCH else "") + (f", 매트 높이 다시 씀 {MAT_HINT:.2f}" if MAT_HINT is not None else ""))
BLADE = blade_life.load()   # 칼날 수명: 지금 칼 상태(logs/blade_state.json). 교체 권장이어도 멈추지 않고 알리기만
try:
    _be0 = blade_life.estimate(BLADE)
    if _be0["level"] == "replace":   # 알리기만(멈추지 않음)
        print(f"칼날 주의: {blade_life.LEVEL_TEXT[_be0['level']]} — " + blade_life.line(_be0)[6:] + " → 칼을 바꿨으면 ./safe_arm.sh blade new")
except Exception as _e:
    BLADE = blade_life._new(); print(f"  칼날 상태 읽기 건너뜀: {_e!r}")
if not 0 <= OV <= OVERRUN_MAX:
    print(f"중단: 앞당김·연장 {OV:g}mm가 0~{OVERRUN_MAX:g} 밖"); sys.exit(1)
L = math.hypot(X2 - X1, Y2 - Y1)
# 지그(젠가) 간섭 구간 (positions.JIG_KEEPOUT = 지그가 붙은 변 위 선분, 2026-12-17 사용자 지시): 걸리면 움직이지 않는다.
#   선을 줄이거나 방향을 바꾸지 않는다. 검사는 아래 '지그(젠가) 간섭 검사'
from positions import JIG_KEEPOUT, PLUNGE_STOP, PLUNGE_BACK
# 12-18 꺾인 점 조건 찾기(test/corner_tune.py, Optuna): 한 번만 바꾸는 옵션. 범위 밖이면 움직이기 전에 멈춤
_TUNE = {"plunge-stop": (1.0, 10.0), "plunge-back": (3.0, 30.0), "turn-plunge-vel": (0.3, 5.0), "back-cut-vel": (1.0, 20.0), "exit-back": (0.0, 8.0), "exit-vel": (2.0, 100.0)}
for _k, (_lo, _hi) in _TUNE.items():
    if OPT.get(_k) not in (None, ""):
        try:
            _v = float(OPT[_k])
        except ValueError:
            _v = None
        if _v is None or not _lo <= _v <= _hi:
            print(f"중단: --{_k}={OPT[_k]}가 {_lo:g}~{_hi:g} 밖"); sys.exit(1)
if OPT.get("plunge-stop"):
    PLUNGE_STOP = float(OPT["plunge-stop"])
if OPT.get("plunge-back"):
    PLUNGE_BACK = float(OPT["plunge-back"])
if OPT.get("exit-vel"):
    params.EXIT_VEL = [float(OPT["exit-vel"]), params.EXIT_VEL[1]]
PLUNGE_PROBE_IN = 5.0   # 양쪽 수직 내리기의 윗면 접촉 찾기: 시작점에서 선 안쪽으로 이만큼 mm (2026-12-17 시연 준비)
import jig_check
from positions import END_TURN, END_STOP_JIG
JIG_START = None   # 12-18 돌리지 않는 지그 쪽 끝: (원래 시작, 원래 끝) = 지그 쪽 끝에서 수직으로 내려 시작(앞당김 0), 지그 검사는 선 자체만
if "auto-plunge" in OPT and "plunge" not in OPT and not END_TURN and L > 0 \
        and jig_check.hit(X1, Y1, X2, Y2, LEAD_IN, OV, MAT_W, MAT_H) is not None:
    _ux, _uy = (X2 - X1) / L, (Y2 - Y1) / L
    _js = LEAD_IN > 0 and jig_check.hit(X1, Y1, X1 - _ux * LEAD_IN, Y1 - _uy * LEAD_IN, 0, 0, MAT_W, MAT_H) is not None   # 시작 앞이 지그
    _je = OV > 0 and jig_check.hit(X2, Y2, X2 + _ux * OV, Y2 + _uy * OV, 0, 0, MAT_W, MAT_H) is not None            # 끝 뒤가 지그
    _wb = jig_check.why_blocked(X1, Y1, X2, Y2, MAT_W, MAT_H)
    if _wb and L > jig_check.SKIP_MAX:
        print(f"중단: 지그 때문에 못 자름 — {_wb} (화면 좌표, 여유 {jig_check.JIG_MARGIN:g}mm)"); sys.exit(1)
    if _js or _je:
        if _je and not _js:   # 지그 쪽 끝을 시작으로 → 거기서 수직으로 내려 판 밖(지그 없는 쪽)으로 끌고 나간다
            X1, Y1, X2, Y2 = X2, Y2, X1, Y1
            _js, _je = True, False
            print("지그 쪽 끝을 시작점으로: 선 방향을 뒤집음 (돌리지 않음)")
        JIG_START = ((X1, Y1), (X2, Y2))
        LEAD_IN = 0.0
        if _je:   # 양 끝 다 지그 → 끝 쪽 지그 벽 END_STOP_JIG 앞에서 멈춘다(남은 만큼 손으로)
            OV = 0.0
            L -= END_STOP_JIG
            X2, Y2 = X1 + (X2 - X1) * L / (L + END_STOP_JIG), Y1 + (Y2 - Y1) * L / (L + END_STOP_JIG)
            print(f"  경고: 양 끝이 다 지그 → 끝 쪽 지그 앞 {END_STOP_JIG:g}mm에서 멈춤, 남은 {END_STOP_JIG:g}mm는 손으로 떼세요")
        from positions import PLUNGE_VEL
        params.DOWN_VEL = min(params.DOWN_VEL, PLUNGE_VEL)
        print(f"지그 쪽 끝: 시작점 ({X1:g},{-Y1 + 0.0:g})에서 수직으로 내려 시작(앞당김 0, 칼 안 돌림), "
              + (f"끝은 판 밖 {OV:g}mm까지" if OV > 0 else "끝도 지그라 연장 0") + f", 내리는 속도 {params.DOWN_VEL:g}mm/s (화면 좌표)")
if "auto-plunge" in OPT and "plunge" not in OPT and END_TURN:   # 2026-12-17 시연 준비: 앞당김·연장이 지그에 걸리면 저절로 양쪽 수직 내리기
    _jh = jig_check.hit(X1, Y1, X2, Y2, LEAD_IN, OV, MAT_W, MAT_H)
    if _jh is not None and L > jig_check.PLUNGE_MIN:
        print(f"자동 양쪽 수직 내리기: {_jh[0]} ({_jh[1]:.1f}, {-_jh[2] + 0.0:.1f})이 지그 간섭 구간 → --plunge로 자름 (화면 좌표)")
        OPT["plunge"] = ""
PLUNGE = None   # --plunge일 때만 양쪽 수직 내리기 (아래 반대편 블록은 PLUNGE가 None이면 건너뜀)
BACK_LEN = PLUNGE_STOP + PLUNGE_BACK   # 반대편에서 끝점부터 거꾸로 긋는 길이 mm (안쪽 끝 예외에서는 선 길이에 맞춰 줄일 수 있음)
INNER = None        # 안쪽 끝 예외(positions.INNER_END): None = 아님, "end" = 끝만 연장 못 함, "both" = 양쪽 다
START_DOWN = False  # 시작점이 자재 위: 매트 높이를 안 뒤 시작점 위 공중(윗면 + LIFT)에서 수직으로 내려 시작(접촉 찾기를 자재 위에서 하지 않음)
PROBE_PT = None     # 매트 높이를 찾을 판 밖 매트 점(양쪽 다 안쪽인데 매트 높이가 없을 때)
if JIG_START:   # 시작점이 지그 쪽 판 가장자리(자재 위) → 매트 높이를 안 뒤 시작점 위 공중에서 수직으로 내린다
    import edge
    START_DOWN = True
    if MAT_HINT is None and AIR_H is None:   # 매트 높이를 모름 → 가까운 판 밖 매트(지그 아닌 곳)에서 먼저 찾는다
        PROBE_PT = edge.probe_point(X1, Y1, MAT_W, MAT_H, OVERRUN)
        if PROBE_PT is None:
            print("중단: 지그 쪽 끝 선인데 매트 높이를 찾을 판 밖 자리가 모두 지그에 걸림 → --mat-z 또는 앞 선과 같은 --batch로"); sys.exit(1)
if "plunge" in OPT:   # 2026-12-17 사용자: 지그 끝 점이라도 앞당김·연장 없이 시작점에서 수직으로 내려 끝점 PLUNGE_STOP 앞까지,
    #                   칼을 돌려 끝점에서 수직으로 내려 PLUNGE_STOP + PLUNGE_BACK 만큼 반대로 긋는다 → 안전구역 끝점 검사는 하지 않는다
    if L <= PLUNGE_STOP + PLUNGE_BACK + 5.0:
        print(f"중단: 선 길이 {L:.1f}mm가 양쪽 수직 내리기에 너무 짧음"); sys.exit(1)
    if MAT_HINT is None and AIR_H is None and not MAT.get("top_contact"):   # 수직 내리기는 자재 윗면을 칼로 찾는다 → 위와 같은 까닭
        print(f"중단: 소재 {MAT_NAME}은 칼로 윗면을 찾지 않는다 → 양쪽 수직 내리기는 --mat-z=매트 높이 또는 앞 선과 같은 --batch로"); sys.exit(1)
    PLUNGE = ((X1, Y1), (X2, Y2))
    L -= PLUNGE_STOP
    X2, Y2 = X1 + (X2 - X1) * L / (L + PLUNGE_STOP), Y1 + (Y2 - Y1) * L / (L + PLUNGE_STOP)
    OV = LEAD_IN = 0.0
    START_DOWN = MAT_HINT is not None or AIR_H is not None   # 매트 높이를 다시 쓰면 reuse_mat(자재 안에서 힘을 보며 내림 → 자재에 닿아 멈춤) 대신
    from positions import PLUNGE_VEL
    params.DOWN_VEL = min(params.DOWN_VEL, PLUNGE_VEL)   # 자재 위에서 수직으로 내리므로 천천히 (cut_pass를 불러오기 전)
    print(f"양쪽 수직 내리기: 시작점에서 끝점 {PLUNGE_STOP:g}mm 앞 ({X2:.2f},{-Y2 + 0.0:.2f})까지, 칼을 돌려 끝점에서 {PLUNGE_STOP + PLUNGE_BACK:g}mm 반대로. "
          f"앞당김·연장 0, 내리는 속도 {params.DOWN_VEL:g}mm/s, 안전구역 끝점 검사 안 함 (화면 좌표)")
# 안쪽 끝 예외 (2026-12-18 사용자 "사각형 끝쪽에 작은 사각형이나 중심에 사각형을 자를 때 오버런 예외처리", "유사한 상황 다 예외처리"):
#   앞당김·연장 구간이 판 안쪽(남길 자재)이나 지그 블록 자리를 지나는 끝은 연장하지 않는다 (cutter/logic/edge.py, positions.INNER_END)
from positions import INNER_END, INNER_MIN
import edge
from positions import INNER_TURN
_inner_any = INNER_TURN and "inner" in (edge.end_reason(X2, Y2, X1, Y1, LEAD_IN, MAT_W, MAT_H) if LEAD_IN > 0 else None,
                                         edge.end_reason(X1, Y1, X2, Y2, OV, MAT_W, MAT_H) if OV > 0 else None)
if "inner-stop" in OPT:   # 한 번만 돌리지 않고 멈춤(--inner-stop=mm)
    _inner_any = False
if INNER_END == "auto" and PLUNGE is None and (LEAD_IN > 0 or OV > 0) and not END_TURN and not _inner_any:
    # 12-18 실기(180도 돌리면 2mm 어긋남): 돌리지 않는다. 남길 자재 쪽 끝은 연장 없이 끝점에서 멈추고, 시작 앞도 그렇면 시작점에서 수직으로 내린다
    _ws = edge.end_reason(X2, Y2, X1, Y1, LEAD_IN, MAT_W, MAT_H) if LEAD_IN > 0 else None
    _we = edge.end_reason(X1, Y1, X2, Y2, OV, MAT_W, MAT_H) if OV > 0 else None
    _wn = {"inner": "판 안쪽(남길 자재)", "jig": "지그 블록 자리"}
    if _ws and not _we:   # 시작 쪽만 → 방향을 뒤집어 판 밖에서 시작하게
        X1, Y1, X2, Y2 = X2, Y2, X1, Y1
        _ws, _we = None, _ws
        print(f"안쪽 끝: 선 방향을 뒤집음 (화면 좌표)")
    if _we:
        INNER = "stop"
        OV = 0.0
        from positions import INNER_STOP
        if OPT.get("inner-stop") not in (None, ""):   # 12-18: 한 번만 바꾸기(--inner-stop=0 → 끝점까지)
            INNER_STOP = float(OPT["inner-stop"])
        _cut = INNER_STOP * (2 if _ws else 1)
        if INNER_STOP > 0 and L - _cut > 1.0:   # 칼날이 끝점 앞으로 더 나가 남길 자재를 자르지 않게 끝점(·시작점) INNER_STOP 앞에서 멈춤
            _ux, _uy = (X2 - X1) / L, (Y2 - Y1) / L
            X2, Y2 = X2 - _ux * INNER_STOP, Y2 - _uy * INNER_STOP
            if _ws:
                X1, Y1 = X1 + _ux * INNER_STOP, Y1 + _uy * INNER_STOP
            L -= _cut
            print(f"  경고: 판 안쪽 끝은 {INNER_STOP:g}mm 앞에서 멈춤(남길 자재 보호) → 남은 {INNER_STOP:g}mm는 손으로 떼세요")
        if _ws:
            LEAD_IN = 0.0
            START_DOWN = True
            if MAT_HINT is None and AIR_H is None:
                PROBE_PT = edge.probe_point(X1, Y1, MAT_W, MAT_H, OVERRUN)
                if PROBE_PT is None:
                    print("중단: 양쪽 끝이 판 안쪽인데 매트 높이를 찾을 판 밖 자리가 모두 지그에 걸림 → --mat-z 또는 앞 선과 같은 --batch로"); sys.exit(1)
            from positions import PLUNGE_VEL
            params.DOWN_VEL = min(params.DOWN_VEL, PLUNGE_VEL)
        print(f"안쪽 끝: 끝점 ({X2:g},{-Y2 + 0.0:g}) 뒤가 {_wn[_we]} → 연장 0, 칼 안 돌리고 끝점에서 멈춤"
              + (f", 시작 앞도 {_wn[_ws]} → 시작점에서 수직으로 내려 시작" if _ws else f", 시작은 판 밖 {LEAD_IN:g}mm 앞에서") + " (화면 좌표)")
elif INNER_END == "auto" and PLUNGE is None and (LEAD_IN > 0 or OV > 0):
    _ws = edge.end_reason(X2, Y2, X1, Y1, LEAD_IN, MAT_W, MAT_H) if LEAD_IN > 0 else None   # 시작 앞 구간
    _we = edge.end_reason(X1, Y1, X2, Y2, OV, MAT_W, MAT_H) if OV > 0 else None            # 끝 뒤 구간
    _wn = {"inner": "판 안쪽(남길 자재)", "jig": "지그 블록 자리"}
    if _ws and not _we:   # 시작 쪽만 → 방향을 뒤집어 판 밖에서 시작하게
        print(f"안쪽 끝: 시작점 ({X1:g},{-Y1 + 0.0:g}) 앞 {LEAD_IN:g}mm가 {_wn[_ws]} → 선 방향을 뒤집음 (화면 좌표)")
        X1, Y1, X2, Y2 = X2, Y2, X1, Y1
        _ws, _we = None, _ws
    if _we:
        if "resume-pass" in OPT:
            print("중단: 안쪽 끝 선(수직 내리기·반대로 긋기)은 이어 자르기를 못 함 → 홈 후퇴 뒤 처음부터"); sys.exit(1)
        INNER = "both" if _ws else "end"
        PLUNGE = ((X1, Y1), (X2, Y2))
        if INNER == "both":   # 시작도 자재 위 → 앞당김 없이 시작점에서 수직으로, 반대편도 시작점 PLUNGE_STOP 앞에서 멈춘다
            BACK_LEN = min(PLUNGE_STOP + PLUNGE_BACK, L - PLUNGE_STOP)
            LEAD_IN = 0.0
            START_DOWN = True
            if MAT_HINT is None and AIR_H is None:   # 매트 높이를 모름 → 가장 가까운 변 밖 매트에서 찾는다(자재 위에서는 칼로 윗면을 못 믿음)
                PROBE_PT = edge.probe_point(X1, Y1, MAT_W, MAT_H, OVERRUN)
                if PROBE_PT is None:
                    print("중단: 양쪽 끝이 판 안쪽인데 매트 높이를 찾을 판 밖 자리가 모두 지그에 걸림 → --mat-z 또는 앞 선과 같은 --batch로"); sys.exit(1)
        else:                 # 시작은 판 밖에서 앞당겨 그대로, 반대편은 시작점까지 가도 됨(판 변)
            BACK_LEN = min(PLUNGE_STOP + PLUNGE_BACK, L)
        if L - PLUNGE_STOP < INNER_MIN or BACK_LEN < PLUNGE_STOP + INNER_MIN:
            print(f"중단: 선 길이 {L:.1f}mm가 안쪽 끝 처리(끝점 {PLUNGE_STOP:g}mm 앞에서 멈추고 반대로 겹쳐 긋기)에 너무 짧음 (화면 좌표)"); sys.exit(1)
        _ov0, OV = OV, 0.0
        from positions import PLUNGE_VEL, TURN_PLUNGE_VEL
        params.DOWN_VEL = min(params.DOWN_VEL, PLUNGE_VEL, (float(OPT["turn-plunge-vel"]) if OPT.get("turn-plunge-vel") else TURN_PLUNGE_VEL) if _inner_any else PLUNGE_VEL)   # 12-18: 판 안쪽 끝 돌려 내리기는 더 천천히   # 끝점(·시작점)에서 자재 안으로 수직으로 내리므로 천천히 (cut_pass를 불러오기 전)
        print(f"안쪽 끝({'양쪽' if INNER == 'both' else '끝'}): 끝점 ({X2:g},{-Y2 + 0.0:g}) 뒤 {_ov0:g}mm가 {_wn[_we]}"
              + (f", 시작점 ({X1:g},{-Y1 + 0.0:g}) 앞도 {_wn[_ws]}" if _ws else "")
              + f" → 연장 0, 끝점 {PLUNGE_STOP:g}mm 앞까지 긋고 칼을 돌려 끝점에서 수직으로 내려 {BACK_LEN:g}mm 반대로"
              + (", 시작점에서 수직으로 내려 시작" if INNER == "both" else f", 시작은 판 밖 {LEAD_IN:g}mm 앞에서")
              + (f", 매트 높이는 판 밖 ({PROBE_PT[0]:g},{-PROBE_PT[1] + 0.0:g})에서 찾음" if PROBE_PT else "")
              + f", 내리는 속도 {params.DOWN_VEL:g}mm/s (화면 좌표)")
from positions import JIG_MARGIN
# 지그(젠가) 간섭 검사: 시작점·끝점, 앞당김 구간, 연장 구간, 선 가운데를 0.5mm 간격으로 본다 (화면 hmi.js·웹 safe_arm_link.jig_hit과 같은 식).
#   블록 자리 = 선분이 놓인 변의 바깥쪽 전부 + 변 안쪽 JIG_MARGIN. 변 방향으로는 선분 ± JIG_MARGIN (선분이 자재 모서리에 닿으면 모서리 밖으로 끝없이)
_jh = None if (PLUNGE and INNER is None) or JIG_START else jig_check.hit(X1, Y1, X2, Y2, LEAD_IN, OV, MAT_W, MAT_H)   # 지그 쪽 끝 선은 위에서 선 자체를 봤다
if PLUNGE and INNER is None:   # 12-18: 양쪽 수직 내리기도 선 자체가 지그 옆을 따라가거나 가운데로 지나가면 움직이지 않는다(예전엔 검사 없음)
    _wb = jig_check.why_blocked(PLUNGE[0][0], PLUNGE[0][1], PLUNGE[1][0], PLUNGE[1][1], MAT_W, MAT_H)
    if _wb:
        print(f"중단: 양쪽 수직 내리기로도 못 자름 — {_wb} (화면 좌표 ({PLUNGE[0][0]:g},{-PLUNGE[0][1] + 0.0:g})→({PLUNGE[1][0]:g},{-PLUNGE[1][1] + 0.0:g}), 여유 {JIG_MARGIN:g}mm)"); sys.exit(1)
if _jh is not None:
    _nm, _px, _py, (_a, _b, _c, _d) = _jh
    print(f"중단: {_nm} ({_px:.1f}, {-_py + 0.0:.1f})이 지그 간섭 구간 ({_a:g},{-_b + 0.0:g})~({_c:g},{-_d + 0.0:g}) 자리 → 자를 수 없음 (화면 좌표, 여유 {JIG_MARGIN:g}mm)"
          + ("" if "auto-plunge" in OPT else " → --auto-plunge면 양쪽 수직 내리기로 자름"))
    sys.exit(1)
if INNER and INNER != "stop":   # 지그 검사는 원래 끝점까지 본 뒤 앞으로 긋는 끝을 끝점 PLUNGE_STOP 앞으로 줄인다
    L -= PLUNGE_STOP
    X2, Y2 = X1 + (X2 - X1) * L / (L + PLUNGE_STOP), Y1 + (Y2 - Y1) * L / (L + PLUNGE_STOP)
XE, YE = X2 + OV * (X2 - X1) / L, Y2 + OV * (Y2 - Y1) / L   # 연장한 끝점 (자재 좌표, 선 방향으로 OV mm)
XS, YS = X1 - LEAD_IN * (X2 - X1) / L, Y1 - LEAD_IN * (Y2 - Y1) / L   # 처음 내리는 위치 (자재 좌표, 선 반대 방향으로 LEAD_IN mm)
# 칼끝 옆 어긋남 보정 (아크탄젠트 대각선 실측 2026-12-17, 대각선_실측_결과_20261217.md): 칼끝이 진행 방향 왼쪽으로 약 0.9mm 치우쳐 긋는다.
#   진행 방향 각 = atan2(dy, dx), 오른쪽 법선 = (sin, −cos) → 끄는 경로(시작·끝·접촉 자리)만 오른쪽으로 SIDE_FIX mm 옮긴다.
#   칼날 방향(line_angle)·지그 검사·기록 좌표는 원래 선 그대로. --side-fix=mm로 바꾸고, 0이면 끈다
SIDE_FIX = float(OPT["side-fix"]) if OPT.get("side-fix") not in (None, "") else params.BLADE_SIDE_MM
_th = math.atan2(Y2 - Y1, X2 - X1)
SX, SY = SIDE_FIX * math.sin(_th), -SIDE_FIX * math.cos(_th)   # 진행 방향 오른쪽으로 SIDE_FIX
XS, YS, XE, YE = XS + SX, YS + SY, XE + SX, YE + SY
if SIDE_FIX:
    print(f"칼끝 옆 보정: 진행 방향 {math.degrees(_th):.1f}도(atan2), 오른쪽으로 {SIDE_FIX:g}mm → 경로 ({SX:+.2f}, {SY:+.2f})mm (자재 좌표)")

# 2) 로봇 연결 (DSR_ROBOT2를 쓰는 모듈은 노드를 정한 뒤 불러야 한다)
T0 = time.monotonic()
rclpy.init()
node = rclpy.create_node("line_cut", namespace="dsr01"); DR_init.__dsr__node = node
from DSR_ROBOT2 import get_current_posx, movel, DR_BASE
from DR_common2 import posx
import safety, frame, blade, contact, cut_pass, record
# 자재 좌표 보정(제안 17-1): 단위가 아니면 한 줄 출력, 네 모서리 보정량이 FIX_MAX를 넘거나 뒤집힌 변환이면 움직이기 전 중단
from positions import FIX_A, FIX_T, FIX_MAX
FIX_ON = FIX_A != [[1.0, 0.0], [0.0, 1.0]] or FIX_T != [0.0, 0.0]
FIX_D = [math.hypot(*(a - b for a, b in zip(frame.fix(cx, cy), (cx, cy)))) for cx, cy in ((0, 0), (MAT_W, 0), (MAT_W, -MAT_H), (0, -MAT_H))]
if FIX_ON:
    print(f"FIX 보정 켬: A {FIX_A}, t {FIX_T}, 네 모서리 보정량 {[round(d, 2) for d in FIX_D]}mm (한도 {FIX_MAX:g})")
if max(FIX_D) > FIX_MAX or FIX_A[0][0] * FIX_A[1][1] - FIX_A[0][1] * FIX_A[1][0] <= 0:
    print(f"중단: 보정량 {max(FIX_D):.2f}mm가 한도 {FIX_MAX:g}mm를 넘거나 보정 행렬이 뒤집힘 → positions.py FIX_A·FIX_T 확인"); rclpy.shutdown(); sys.exit(1)
safety.connect(node)
# 공구 무게 불러오기 (2026-12-17 사용자 "항상 Tool Weight를 불러오게"): 대기 상태일 때만 수동 모드 → set_tool → 자동 모드.
# set_tool은 자동 모드에서 −1(12-17 로봇에서 확인). 안 되면 움직이기 전 중단
import DSR_ROBOT2 as _dr
from DSR_ROBOT2 import get_tool, set_tool, get_robot_state, get_robot_mode, set_robot_mode, wait, ROBOT_MODE_MANUAL, ROBOT_MODE_AUTONOMOUS
for _cli in (_dr._ros2_get_current_tool, _dr._ros2_set_current_tool, _dr._ros2_get_robot_state, _dr._ros2_get_robot_mode, _dr._ros2_set_robot_mode):
    while not _cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", _cli.srv_name)
_st, _tool0 = get_robot_state(), get_tool()
if _st != 1:
    print(f"중단: 로봇이 대기 상태가 아님 (robot_state {_st}) → 공구 무게를 불러오지 않음"); rclpy.shutdown(); sys.exit(1)
# 툴체인지 서비스 보강(12-18): 걸린 시간 출력. 재시도는 환경 변수 TCP_RETRY(기본 1 = 재시도 없음).
# --tool-skip(또는 환경 변수 TOOL_SKIP=1)일 때만: 이미 TOOL_NAME이고 자동 모드면 모드 전환·set_tool을 건너뜀. 기본은 꺼짐 = 늘 불러옴(12-17 사용자)
_t0 = time.monotonic()
if ("tool-skip" in OPT or os.environ.get("TOOL_SKIP") == "1") and _tool0 == TOOL_NAME and get_robot_mode() == ROBOT_MODE_AUTONOMOUS:
    print(f"공구 무게 이미 {TOOL_NAME!r}, 자동 모드 → 모드 전환 건너뜀 (--tool-skip)")
else:
    for _try in range(max(1, int(os.environ.get("TCP_RETRY", "3")))):   # 12-18 오후 기본 3번(실패 시 1초 쉬고 다시). TCP_RETRY=1이면 예전처럼 한 번
        set_robot_mode(ROBOT_MODE_MANUAL)
        wait(0.5)
        _r = set_tool(TOOL_NAME)
        set_robot_mode(ROBOT_MODE_AUTONOMOUS)
        wait(0.5)
        print(f"공구 무게 불러옴 ({_try + 1}번째): {_tool0!r} → set_tool({TOOL_NAME!r}) 결과 {_r}, 지금 {get_tool()!r}, robot_mode {get_robot_mode()}")
        if get_tool() == TOOL_NAME and get_robot_mode() == ROBOT_MODE_AUTONOMOUS:
            break
        wait(1.0)
print(f"공구 무게 단계 {time.monotonic() - _t0:.1f}초")
if get_tool() != TOOL_NAME or get_robot_mode() != ROBOT_MODE_AUTONOMOUS:
    print(f"중단: 공구 무게를 {TOOL_NAME}로 불러오지 못했거나 자동 모드가 아님"); rclpy.shutdown(); sys.exit(1)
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
target = blade.line_angle(*frame.fix(X1, Y1), *frame.fix(X2, Y2))   # 칼날 방향은 보정한 두 점으로 (보정 없으면 같음)
print(f"STAGE 준비: 자재 ({X1:g},{Y1:g})→({X2:g},{Y2:g}) [지그 원점 기준 +({MAT_X0:.2f},{MAT_Y0:.2f})] 접촉 하강(z {APPROACH_H:g}에서 최대 {MAX_DESCENT:g}mm, {CONTACT_N:g}N), 좌표계 ID {jig}, 목표 칼날 방향 {target:.1f}도(↓=0, 시계 +)")
print(f"  시작점 앞당김 {LEAD_IN:g}mm: 처음 내리는 위치 자재 ({XS:.2f},{YS:.2f}), 지그 ({MAT_X0 + frame.fix(XS, YS)[0]:.2f},{MAT_Y0 + frame.fix(XS, YS)[1]:.2f}), 베이스 {[round(v, 2) for v in b1[:3]]}")
print(f"  끝점 연장 {OV:g}mm: 선 길이 {L:.2f} → {L + OV:.2f}, 연장 끝점 자재 ({XE:.2f},{YE:.2f}), 베이스 {[round(v, 2) for v in b2[:3]]}")
RESUME_HERE, RESUME_LEN = False, None   # 이어 자르기: 칼이 자재 안에 꽂혀 있어 지금 자리에서 시작하는지, 그때 남은 끌 거리 mm
if RESUME_K is not None:
    p0, _ = get_current_posx(DR_BASE)
    q0 = frame.base_to_mat(jig, p0)
    zk0 = cut_pass.depth(MAT_HINT, RESUME_K, PASSES, THICK, MAT_CLEAR)
    if q0[2] >= MAT_HINT + THICK + 0.5:   # 칼이 자재 위 공중 → 보통 순서로 RESUME_K 패스부터
        print(f"STAGE 이어 자르기: 칼이 자재 위(지그 z {q0[2]:.2f}) → 공중 이동·회전 뒤 패스 {RESUME_K}/{PASSES}부터")
    else:
        _ux, _uy = (XE - XS) / (L + LEAD_IN + OV), (YE - YS) / (L + LEAD_IN + OV)
        s0 = (q0[0] - XS) * _ux + (q0[1] - YS) * _uy        # 앞당긴 시작점에서 선을 따라 간 거리
        side0 = -(q0[0] - XS) * _uy + (q0[1] - YS) * _ux    # 선에서 옆으로 벗어난 거리
        ang0 = blade.blade_angle(p0, h_yaw)
        dang0 = None if ang0 is None else blade.wrap180(target - ang0)
        bad = []
        if abs(q0[2] - zk0) > RESUME_Z_TOL:
            bad.append(f"높이 {q0[2]:.2f}가 패스 {RESUME_K} 깊이 {zk0:.2f}와 {RESUME_Z_TOL:g}mm 넘게 다름")
        if abs(side0) > RESUME_SIDE_TOL:
            bad.append(f"칼끝이 선에서 {side0:+.2f}mm 벗어남(허용 {RESUME_SIDE_TOL:g})")
        if not 0.0 <= s0 < L + LEAD_IN + OV - END_TOL:
            bad.append(f"칼끝이 선 구간 밖(시작에서 {s0:.1f}mm, 끝 {L + LEAD_IN + OV:.1f})")
        if dang0 is None or abs(dang0) > ROT_TOL:
            bad.append("칼날 방향을 모름(칼이 누움)" if dang0 is None else f"칼날 방향이 목표와 {dang0:+.2f}도 다름(허용 {ROT_TOL:g}, 꽂힌 채로는 돌리지 않음)")
        if RESUME_AT is not None and math.hypot(q0[0] - RESUME_AT[0], q0[1] - RESUME_AT[1]) > RESUME_AT_TOL:
            bad.append(f"멈춘 지점({RESUME_AT[0]:g},{RESUME_AT[1]:g})과 지금 칼끝({q0[0]:.2f},{q0[1]:.2f})이 {RESUME_AT_TOL:g}mm 넘게 다름")
        if bad:
            print("중단: 이어 자르기 조건이 맞지 않아 움직이지 않음 — " + "; ".join(bad) + " → 홈 후퇴 뒤 처음부터"); rclpy.shutdown(); sys.exit(1)
        RESUME_HERE, RESUME_LEN = True, L + LEAD_IN + OV - s0
        print(f"STAGE 이어 자르기: 칼이 자재 안(지그 z {q0[2]:.2f}, 자재 ({q0[0]:.2f},{q0[1]:.2f}), 선에서 {side0:+.2f}mm, 방향 차이 {dang0:+.2f}도) "
              f"→ 그 자리에서 패스 {RESUME_K}/{PASSES} 남은 {RESUME_LEN:.2f}mm부터")
if RESUME_HERE:   # 칼을 들거나 돌리지 않는다
    ori = list(p0[3:])
    DIR_ERR = dang0
else:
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
if RESUME_HERE:   # 칼이 이미 패스 깊이에 있음 → 매트 높이는 받은 값, 접촉 찾기·내리기 없음
    zc, result = MAT_HINT, "ok"
    print(f"MAT_Z {zc:.2f} reused")
elif AIR_H is not None:   # 공중 확인: 모든 패스를 AIR_H 한 높이로 (두께·띄움 0, 1패스)
    THICK, MAT_CLEAR, PASSES, zc, result = 0.0, 0.0, 1, AIR_H, "ok"
    print(f"STAGE 공중 확인: 접촉 없이 지그 z {AIR_H:g} 높이로 같은 경로만 지나감")
elif PROBE_PT is not None:   # 안쪽 끝(양쪽): 시작점이 자재 위 → 판 밖 매트에서 매트 높이를 찾는다 (닿은 곳 = 매트)
    print(f"  안쪽 끝: 매트 높이를 판 밖 ({PROBE_PT[0]:.2f},{PROBE_PT[1]:.2f})에서 찾음 (자재 좌표)")
    result, zc = contact.find_mat(jig, PROBE_PT[0], PROBE_PT[1], ori, w, T0)
elif MAT_HINT is None:
    # 양쪽 수직 내리기 + 접촉 찾기(묶음의 첫 선): 시작점이 판 가장자리라 0.5mm만 어긋나도 판 밖 매트에 닿아 매트를 윗면으로 알 수 있다(12-17 시연 준비, 모의 시험에서 확인)
    #   → 선 안쪽 PLUNGE_PROBE_IN mm에서 윗면을 찾고, 그 높이 + LIFT로 올려 시작점 위로 옮긴 뒤 수직으로 내린다
    _pin = min(PLUNGE_PROBE_IN, L / 2.0) if PLUNGE and INNER is None else 0.0
    _px, _py = XS + _pin * (X2 - X1) / L, YS + _pin * (Y2 - Y1) / L
    result, zc = contact.find_mat(jig, _px, _py, ori, w, T0)
    if result == "ok" and TOP_Z is not None:   # 닿은 곳이 자재 윗면 → 매트 높이로 바꿔 아래 계산을 그대로 쓴다
        if abs(zc - TOP_Z) > TOP_TOL:
            print(f"중단: 닿은 높이 {zc:.2f}가 예상 윗면 {TOP_Z:.2f}와 {TOP_TOL:g}mm 넘게 다름"); result = "top_mismatch"
        else:
            print(f"  윗면 접촉: 닿은 높이 {zc:.2f} = 자재 윗면 → 매트 높이 {zc - THICK:.2f}, 이번 깊이 윗면에서 {THICK - MAT_CLEAR:g}mm까지")
            zc -= THICK
    elif result == "ok" and PLUNGE and INNER is None:   # 양쪽 수직 내리기: 시작점이 자재 위라 닿은 곳 = 자재 윗면
        print(f"  양쪽 수직 내리기: 선 안쪽 {_pin:g}mm에서 닿은 높이 {zc:.2f} = 자재 윗면 → 매트 높이 {zc - THICK:.2f}, 윗면 + {LIFT:g}mm로 올려 시작점 위로")
        _b = frame.mat_to_base(jig, _px, _py, zc + LIFT)
        _r = movel(posx([_b[0], _b[1], _b[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if _r == 0:
            _b = frame.mat_to_base(jig, XS, YS, zc + LIFT)
            _r = movel(posx([_b[0], _b[1], _b[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if _r != 0:
            result = f"plunge_probe_move_{_r}"
        zc -= THICK
    elif result == "ok" and params.SUPPLY_CHECK and INNER is None and L > 4.0:
        # 12-19 사용자 "소재 공급할때 소재 없다는것도 알려야함": 묶음 첫 선은 판 밖 매트 높이를 잰 뒤, 선 위 판 안쪽 한 점에서 윗면을 한 번 더 찾는다.
        #   윗면이 매트 + 두께 절반보다 낮으면 판이 지그에 없음(공급소에 자재 없음·집기 실패) → 자르지 않고 끝냄(종료 2, 자동 공정은 중단·공구 정리·홈).
        #   점은 자를 선 위라 자국이 남지 않는다. 칼을 곧게 들어 옮기고, 끝나면 판 밖 시작점 위로 돌아와 1패스가 예전처럼 수직으로 내린다
        from DSR_ROBOT2 import DR_MV_MOD_REL
        _ux, _uy = (X2 - X1) / L, (Y2 - Y1) / L
        _cd = min(params.SUPPLY_CHECK_IN, L / 2.0)
        _cx, _cy = X1 + SX + _cd * _ux, Y1 + SY + _cd * _uy
        _h = max(contact.APPROACH_H, zc + THICK + LIFT)
        _q = frame.base_to_mat(jig, get_current_posx(DR_BASE)[0])
        _r = movel(posx([0, 0, _h - _q[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)   # 곧게 위로(판 모서리에 안 걸리게)
        _res, _zt = contact.find_mat(jig, _cx, _cy, ori, w, T0) if _r == 0 else (f"supply_lift_{_r}", None)
        if _res == "ok" and _zt is not None:
            print(f"  자재 확인: 선 위 판 안쪽 {_cd:g}mm ({_cx:.2f},{_cy:.2f})에서 윗면 지그 z {_zt:.2f} (매트 {zc:.2f} + 두께 {THICK:g} 예상 {zc + THICK:.2f})")
        if _res == "ok" and _zt is not None and _zt - zc < THICK * 0.5:
            print(f"ANOMALY stop no_material: 투입 소재 없음 — 판 윗면이 매트와 같은 높이({_zt - zc:+.2f}mm) → 지그에 자재가 없음. 자르지 않고 끝냄", flush=True)
            result = "no_material_supply"
        elif _res not in ("ok", "no_contact"):
            result = f"supply_check_{_res}"
        if result == "ok":
            _q = frame.base_to_mat(jig, get_current_posx(DR_BASE)[0])
            _r = movel(posx([0, 0, _h - _q[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
            if _r == 0:
                _r = contact.move_above(jig, XS, YS, _h, ori)   # 판 밖 시작점 위 → 1패스가 여기서 이번 깊이로 곧게 내림
            if _r != 0:
                result = f"supply_back_{_r}"
        print(f"MAT_Z {zc:.2f}")   # 웹이 마지막 MAT_Z 줄을 매트 높이로 읽으므로 윗면 확인(find_mat이 찍은 줄) 뒤에 매트 높이를 다시 알린다
elif START_DOWN:   # 시작점이 자재 위(--plunge·안쪽 끝 양쪽) + 매트 높이를 앎 → reuse_mat(힘을 보며 내림)은 자재에 닿아 멈추므로 쓰지 않는다
    zc, result = MAT_HINT, "ok"
    print(f"MAT_Z {zc:.2f} reused")
else:
    zc = MAT_HINT
    result = contact.reuse_mat(jig, XS, YS, ori, zc, cut_pass.depth(zc, 1, PASSES, THICK, MAT_CLEAR), w, T0)
if START_DOWN and result == "ok":   # 시작점 위 공중(윗면 + LIFT)까지 → 1패스가 거기서 수직으로 DOWN_VEL(PLUNGE_VEL)로 내린다(2패스부터와 같은 내리기)
    r = safety.lift_to_air()
    bu = frame.mat_to_base(jig, XS, YS, zc + THICK + LIFT)
    if r == 0:
        r = movel(posx([bu[0], bu[1], AIR_Z] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0:
        r = movel(posx([bu[0], bu[1], bu[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r != 0:
        result = f"plunge_prep_{r}"
    else:
        print(f"STAGE 하강: 시작점이 자재 위 → 윗면 + {LIFT:g}mm에서 수직으로 내림 (매트 높이 지그 z {zc:.2f})")

# 5) 재단: PASSES번, 같은 방향, 매번 더 깊게
t2 = time.monotonic()
zt = zc + THICK if result == "ok" else 0.0   # 자재 윗면 = 매트 접촉 높이 + 두께
dz = None                                   # 마지막으로 끈 패스가 멈춘 곳 높이 - 목표 깊이 mm
RLS_BY_PASS = {}                            # 패스 번호 → rls.py 결과 (F, 깊이, 이번 k, 추정 k, P) → db_log passes.rls_*
_PAUSE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "pause.flag")


def _wait_pause(nxt):
    """12-19 사용자 "정지 눌러도 안멈추던데": 웹 정지(logs/pause.flag)를 선 끝까지 기다리지 않고 패스와 패스 사이에서도 받는다.
    패스가 끝나면 칼은 이미 공중(또는 자국 위)에 있다 → 움직이지 않고 그 자리에서 재개(파일 지움)까지 기다린다. 끄는 도중에는 멈추지 않음"""
    if not os.path.exists(_PAUSE):
        return
    print(f"STAGE 일시정지: {nxt} 앞에서 멈춤(칼은 그 자리) → 재개를 기다림", flush=True)
    _t = time.monotonic()
    while os.path.exists(_PAUSE):
        time.sleep(0.5)
    print(f"STAGE 재개: {nxt}부터 ({time.monotonic() - _t:.0f}초 멈춤)", flush=True)


for k in range(RESUME_K or 1, PASSES + 1):   # 이어 자르기면 멈춘 패스부터
    if result != "ok":
        break
    if k > (RESUME_K or 1):
        _wait_pause(f"패스 {k}/{PASSES}")
    _here = RESUME_HERE and k == RESUME_K
    result, dz = cut_pass.run(jig, k, PASSES, cut_pass.depth(zc, k, PASSES, THICK, MAT_CLEAR), zt, (XS, YS, XE, YE), ori,
                              CUT_VEL, RESUME_LEN if _here else L + LEAD_IN + OV, w, T0, here=_here)
    _rk = None
    try:   # 12-18: RLS·칼날 계산이 잘못돼도 재단은 그대로(예외로 스크립트가 죽지 않게)
        if result == "ok" and AIR_H is None and rls.ANOMALY != "off":   # RLS 소재 확인·이상 감지 (2026-12-17): 패스마다 k 갱신, 자재 없음·힘 이상이면 남은 패스 멈춤
            _zk = cut_pass.depth(zc, k, PASSES, THICK, MAT_CLEAR)
            _r = rls.update(MAT_NAME, rls.pass_force(cut_pass.LAST, LEAD_IN, L), zt - _zk, on_base=k == PASSES and MAT_CLEAR < rls.BASE_CLEAR)
            print(rls.line(k, PASSES, _r))
            _rk = _r
            if _r["k_meas"] is not None:   # 12-18 RLS 하나로: DB passes.rls_* 칸도 이 값(소재별 a)으로 쓴다(db_log가 따로 계산하지 않음)
                RLS_BY_PASS[k] = (round(_r["F"], 3), round(_r["depth"], 3), round(_r["k_meas"], 3), round(_r["k_est"], 3), round(_r["k_var"], 4))
            rls.save_db({"batch": BATCH, "line": [X1, Y1, X2, Y2]}, k, _r)
            if _r["level"] != "normal":
                print(f"ANOMALY {_r['level'] if rls.ANOMALY == 'stop' else 'warn'} {_r['code']}: 패스 {k}/{PASSES}, k {_r['k_meas']:.3f} (기준 {rls.BASE[MAT_NAME]['k0']:g}), {rls.MESSAGE[_r['code']]}"
                      + (" → 남은 패스 멈춤" if _r["level"] == "stop" and rls.ANOMALY == "stop" else " → 기록만"))
            if _r["level"] == "stop" and rls.ANOMALY == "stop":
                result = f"anomaly_{_r['code']}"
        if AIR_H is None:   # 칼날 수명 (2026-12-18): 끈 거리는 실제 패스마다, 마모 점은 RLS가 정상·경고로 본 패스만(바닥 판 긁는 패스 뺌)
            _drag = max((s_ for s_, _ in cut_pass.LAST), default=0.0)
            _on_base = k == PASSES and MAT_CLEAR < rls.BASE_CLEAR
            _key = blade_life.cond(MAT_NAME, k, PASSES, MAT_CLEAR, VEL_EFF) if blade_life.usable(_rk, _on_base) else None
            _be, _bw = blade_life.add(BLADE, _drag, _rk, _key)
            blade_life.save(BLADE)
            print(blade_life.line(_be))
            blade_life.save_db({"batch": BATCH}, k, _be, _drag, _key is not None)
    except Exception as _e:
        print(f"  RLS·칼날 계산 건너뜀: {_e!r}")
if PLUNGE and result == "ok":   # 반대편: 공중으로 올려 B 위로, 칼을 180도 돌려 B에서 수직으로 내려 A 쪽으로 겹쳐 자른다
    (PAx, PAy), (PBx, PBy) = PLUNGE
    LP = math.hypot(PAx - PBx, PAy - PBy)
    UXa, UYa = (PAx - PBx) / LP, (PAy - PBy) / LP
    CX, CY = PBx + UXa * BACK_LEN, PBy + UYa * BACK_LEN
    PBx, PBy, CX, CY = PBx - SX, PBy - SY, CX - SX, CY - SY   # 반대 방향으로 끌므로 옆 보정도 반대쪽(진행 방향 오른쪽)
    # 12-18 돌린 뒤 어긋남 보정: 칼끝이 진행 방향 왼쪽으로 치우쳐 반대로 그으면 정방향 자국의 오른쪽에 생긴다 → 원래 선의 왼쪽으로 TURN_FIX mm
    _tf = float(OPT["turn-fix"]) if OPT.get("turn-fix") not in (None, "") else params.TURN_FIX_MM
    _tx, _ty = -_tf * math.sin(_th), _tf * math.cos(_th)   # 원래 진행 방향 왼쪽 = 오른쪽 법선 (sin, -cos)의 반대
    PBx, PBy, CX, CY = PBx + _tx, PBy + _ty, CX + _tx, CY + _ty
    if _tf:
        print(f"  돌린 뒤 옆 보정: 원래 선 왼쪽으로 {_tf:g}mm → ({_tx:+.2f}, {_ty:+.2f})mm (자재 좌표, --turn-fix=mm로 바꿈, 0이면 끔)")
    print(f"STAGE 반대편: B ({PBx:.2f},{PBy:.2f})에서 ({CX:.2f},{CY:.2f})까지 {BACK_LEN:g}mm")
    # 12-18 22시 사용자 "처음 재단때 올리면서 말려 올라간 느낌": 정방향이 멈춘 자리에서 수직으로 빼면 밑면 껍질이 칼에 끌려 올라옴
    #   → 이미 자른 칼자국 쪽으로 EXIT_BACK mm 물러나며 비스듬히, EXIT_TURN_VEL로 천천히 뺀다 (0이면 예전처럼 수직)
    from positions import EXIT_BACK, EXIT_TURN_VEL
    _eb = float(OPT["exit-back"]) if OPT.get("exit-back") not in (None, "") else EXIT_BACK
    _ev = float(OPT["exit-vel"]) if OPT.get("exit-vel") else EXIT_TURN_VEL
    r = 0
    if AIR_H is None:
        _b0, _b1 = frame.mat_to_base(jig, 0, 0, 0), frame.mat_to_base(jig, UXa, UYa, 0)
        _dx, _dy = _b1[0] - _b0[0], _b1[1] - _b0[1]
        print(f"  정방향 끝에서 칼 빼기: 칼자국 쪽으로 {_eb:g}mm 물러나며 {THICK + LIFT:g}mm 올림, {_ev:g}mm/s")
        from DSR_ROBOT2 import change_operation_speed, DR_MV_MOD_REL
        change_operation_speed(params.MOVE_SPEED)
        r = movel(posx([_dx * _eb, _dy * _eb, THICK + LIFT, 0, 0, 0]), vel=[_ev, params.EXIT_VEL[1]], acc=params.EXIT_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
    if r == 0:
        r = safety.lift_to_air(0.0)
    if r == 0:
        bB = frame.mat_to_base(jig, PBx, PBy, H)
        cur, _ = get_current_posx(DR_BASE)
        r = movel(posx([bB[0], bB[1], AIR_Z] + list(cur[3:])), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    ori2 = blade.rotate_to(blade.wrap180(target + 180.0), h_yaw) if r == 0 else None
    if ori2 is None:
        result = f"plunge_back_prep_{r}"
    from positions import BACK_PASSES, TURN_CUT_VEL
    BACK_VEL = min(CUT_VEL, float(OPT["back-cut-vel"]) if OPT.get("back-cut-vel") else TURN_CUT_VEL)   # 12-18: 돌린 패스만 느리게
    BP = int(OPT["back-passes"]) if OPT.get("back-passes", "").isdigit() else BACK_PASSES   # 12-18: 돌린 패스만 따로(--back-passes=n 한 번만)
    BP = max(1, min(BP, 8))
    if AIR_H is not None:   # 공중 확인은 같은 높이라 한 번만
        BP = PASSES
    print(f"  돌린 패스 {BP}번 (정방향 {PASSES}번), 끌기 {BACK_VEL:g}mm/s, 깊이 " + ", ".join(f"{zt - cut_pass.depth(zc, k, BP, THICK, MAT_CLEAR):.2f}" for k in range(1, BP + 1)) + "mm (윗면에서)")
    for k in range(1, BP + 1):
        _wait_pause(f"돌린 패스 {k}/{BP}")
        if result != "ok":
            break
        result, dz = cut_pass.run(jig, PASSES + k, PASSES + BP, cut_pass.depth(zc, k, BP, THICK, MAT_CLEAR), zt, (PBx, PBy, CX, CY), ori2,
                                  BACK_VEL, BACK_LEN, w, T0, lift=k < BP)
        if AIR_H is None:   # 칼날 수명: 반대편 짧은 패스는 끈 거리만 셈
            try:
                _drag = max((s_ for s_, _ in cut_pass.LAST), default=0.0)
                _be, _ = blade_life.add(BLADE, _drag)
                blade_life.save(BLADE)
                blade_life.save_db({"batch": BATCH}, PASSES + k, _be, _drag, False)
            except Exception as _e:
                print(f"  칼날 계산 건너뜀: {_e!r}")
    if AIR_H is None:
        try:
            print(blade_life.line(blade_life.estimate(BLADE)))
        except Exception:
            pass
if zt:
    print(f"  재단 전체 {time.monotonic() - t2:.1f}초 ({PASSES}패스)")
# 로봇 관통 판정: 모든 패스가 연장 끝점까지 갔고 마지막 패스 끝 높이가 목표 깊이와 DEPTH_TOL 안이면 1.
# 칼 끝 위치(TCP)로만 본다 → 자재가 실제로 잘렸는지, 칼날이 휘었는지는 모른다
THROUGH = int(result == "ok" and dz is not None and abs(dz) <= DEPTH_TOL)
print(f"THROUGH {THROUGH} (" + (f"마지막 패스 끝 높이 차이 {dz:+.2f}mm, 허용 {DEPTH_TOL:g}mm, 목표 깊이 윗면에서 {THICK - MAT_CLEAR:.2f}mm, 두께 {THICK:g}mm"
                               if result == "ok" and dz is not None else result) + ")")
f.close()

# 6) 상승 (중단이어도 올린다. 밖에서 멈췄거나 정지가 실패했으면 움직이지 않는다)
r2 = None if result in ("stopped_early", "stop_failed") else safety.lift_to_air(THICK + LIFT)   # 12-18: 자재에서 칼을 빼는 동안 천천히
print(f"기록 {os.path.normpath(out)}")
mat_state.save(BATCH, MAT_NAME, "ok" if result == "ok" and r2 == 0 and AIR_H is None else "failed", zc if result == "ok" and AIR_H is None else None)
if result == "ok" and r2 != 0:   # 재단은 끝났는데 마지막 상승만 실패 → 이유 이름을 따로 준다(종료 코드는 그대로 2)
    result = "lift_failed"
if result == "kickback":         # 킥백으로 멈춤 → 잠금을 남겨 사람이 확인하기 전에는 다음 실행을 막는다
    json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "line": [X1, Y1, X2, Y2], "material": MAT_NAME}, open(KICK_LOCK, "w"), ensure_ascii=False)
CODE = 0 if result == "ok" and r2 == 0 else 3 if result == "stopped_early" else 4 if result == "stop_failed" else 2   # 위 종료 코드
if AIR_H is None: db_log.save_run({"x1": X1, "y1": Y1, "x2": X2, "y2": Y2, "hmi": "hmi" in OPT, "material": MAT_NAME, "thick": THICK, "passes": PASSES,
                 "cut_vel": CUT_VEL * params.CUT_OP_SPEED / 100, "mat_clear": MAT_CLEAR,   # 실제 끌기 속도(--speed 반영)
                 "rls_k_ref": MAT.get("rls_k"), "rls": RLS_BY_PASS if rls.ANOMALY != "off" else None, "resume_pass": RESUME_K if RESUME_HERE else None, "lead_in": LEAD_IN, "overrun": OV, "line_len": L, "batch": BATCH, "jig_id": jig,
                 "tcp_name": TCP_NAME, "mat_z": zc, "mat_z_reused": MAT_HINT is not None, "rot_target": target,
                 "rot_err": DIR_ERR,
                 "depths": [cut_pass.depth(zc, k, PASSES, THICK, MAT_CLEAR) for k in range(1, PASSES + 1)] if zc is not None else [],
                 "start": (XS, YS), "end": (XE, YE), "result": result, "lift": r2, "exit_code": CODE, "total_s": time.monotonic() - T0}, out)
print(f"전체 {time.monotonic() - T0:.1f}초, " + ("끝" if result == "ok" and r2 == 0 else f"중단 ({result}, 상승 {r2})"))
rclpy.shutdown()
sys.exit(CODE)
