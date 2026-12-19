#!/usr/bin/env python3
"""150x150 시험 재단 실행 파일 (2026-12-16). def/class 없음. 이 파일에는 로봇 호출이 없다.
사용자 지시: 시험용 자재를 자르려고 만드는 것이라 test에 따로 둔다. 배포본(dev/arm)과 팀 웹에는 넘기지 않는다.

하는 일: logic의 파일은 고치지 않는다. positions, materials 모듈을 먼저 읽어 자재 원점과 소재 표만 시험 값(cut150_values.py)으로 바꾼 뒤,
  원래 스크립트를 그대로 실행한다. 로봇 동작과 안전 검사는 모두 그 스크립트(DSR_ROBOT2 함수) 안에서 일어난다.
  cut    → cutter/logic/line_cut.py (실제 재단, --hmi를 붙여 넘긴다)
  follow → test/line_follow.py      (공중 따라가기, y 부호를 바꿔 넘긴다)
사용: ./safe_arm.sh test cut150 follow x1 y1 x2 y2 [높이=5] [연장]
      ./safe_arm.sh test cut150 cut    x1 y1 x2 y2 [패스 수] [앞당김·연장] [--thick= --mat-clear= --force= --speed= 등 line_cut 선택 인자]
  x, y: 화면 좌표 mm. 원점 = 조각의 왼쪽 위 귀(cut150_values.ORIGIN), x 오른쪽 +, y 아래 +, 0~SIZE
  --material=이름: cut150_values.MATERIALS의 이름 (없으면 CURRENT)
예: 오른쪽 변  ./safe_arm.sh test cut150 follow 150 0 150 150      아래 변  ./safe_arm.sh test cut150 follow 0 150 150 150
"""
import math, os, runpy, sys
HERE = os.path.dirname(os.path.abspath(__file__))
LOGIC = os.path.join(HERE, "..", "cutter", "logic")
sys.path.insert(0, LOGIC)
import positions, materials
import cut150_values as V

MODE = sys.argv[1] if len(sys.argv) > 1 else ""
NUMS = [a for a in sys.argv[2:] if not a.startswith("--")]    # 자리 인자 (좌표, 패스 수 등)
OPTS = [a for a in sys.argv[2:] if a.startswith("--")]        # 선택 인자
if MODE not in ("follow", "cut") or len(NUMS) < 4:
    print(__doc__); sys.exit(1)
NAME = V.CURRENT
for a in OPTS:
    if a.startswith("--material="):
        NAME = a.split("=", 1)[1]
if NAME not in V.MATERIALS:
    print(f"중단: 소재 '{NAME}'가 test/cut150_values.py에 없음 ({', '.join(V.MATERIALS)})"); sys.exit(1)

# 1) 자재 원점을 시험 원점으로 (식은 logic/positions.py의 MAT_X0, MAT_Y0와 같음. 지그 좌표계(JIG_CENTER, 축)는 그대로)
DX, DY = V.ORIGIN[0] - positions.JIG_CENTER[0], V.ORIGIN[1] - positions.JIG_CENTER[1]
positions.MATERIAL_POINT = [V.ORIGIN[0], V.ORIGIN[1]] + list(positions.MATERIAL_POINT[2:])
positions.MAT_X0 = DX * math.cos(positions.PHI) + DY * math.sin(positions.PHI)
positions.MAT_Y0 = -DX * math.sin(positions.PHI) + DY * math.cos(positions.PHI)
positions.MATERIAL = V.SIZE
positions.JIG_KEEPOUT = list(getattr(V, 'KEEPOUT', []))   # 지그 간섭 구역도 이 자리 값으로
positions.FIX_A, positions.FIX_T = V.FIX_A, V.FIX_T   # 보정도 이 자리 값으로 (타일 자리 보정을 여기 쓰지 않는다)
# 2) 소재 표를 시험 소재로 (타일 자리의 소재 이름으로는 이 자리에서 자르지 못하게 통째로 바꾼다)
materials.MATERIALS = dict(V.MATERIALS)
materials.CURRENT = V.CURRENT
OPTS = [a for a in OPTS if not a.startswith("--material=") and a != "--hmi"] + [f"--material={NAME}"]
print(f"150 시험 자리: 원점 BASE ({V.ORIGIN[0]:g}, {V.ORIGIN[1]:g}) = 지그 원점 기준 +({positions.MAT_X0:.2f}, {positions.MAT_Y0:.2f}), 소재 {NAME}, {MODE}")

# 3) 원래 스크립트를 그대로 실행 (종료 코드도 그 스크립트의 것)
if MODE == "cut":
    TARGET = os.path.join(LOGIC, "line_cut.py")
    ARGV = NUMS + OPTS + ["--hmi"]                      # 화면 좌표 → line_cut이 y 부호를 바꾼다
else:
    TARGET = os.path.join(HERE, "line_follow.py")
    NUMS[1], NUMS[3] = str(-float(NUMS[1])), str(-float(NUMS[3]))   # 화면 좌표 → 자재 좌표 (safe_arm.sh follow와 같음)
    ARGV = NUMS + OPTS
sys.argv = [TARGET] + ARGV
runpy.run_path(TARGET, run_name="__main__")
