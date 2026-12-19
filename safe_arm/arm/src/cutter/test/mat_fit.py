#!/usr/bin/env python3
"""자재 좌표 보정값 구하기 (제안 17-1, 2026-12-16 사용자 승인). def/class 없음. 로봇을 쓰지 않는다(계산만).
기준점마다 "원래 자재 좌표 m"과 "칼끝이 실제로 가야 하는 곳 n(지금 변환으로 본 자재 좌표, 보정 없음)"을 모아
  아핀  n = A·m + t  (점 3개 이상)  와  회전 + 이동(Kabsch 2D, 점 2개 이상)을 최소제곱으로 구하고 점별 남는 오차를 비교한다.
결과는 출력만 한다. positions.py(타일 자리) 또는 test/cut150_values.py(150 시험 자리)에 넣는 것은 사용자 승인 뒤 사람이.

입력 파일: 한 줄에 점 하나, 공백으로 4개 값. # 뒤는 주석
  기본(ㄱ, 권장): mx my bx by   = 자재 좌표 (mx, my)인 표시점에 칼끝을 표면 높이로 대고 읽은 TP 베이스 x, y
  --err (ㄴ):     mx my ex ey   = tour로 (mx, my)에 보낸 뒤 자로 잰 치우침(베이스 X, Y 방향 mm, 칼끝이 표시점보다 +X에 있으면 ex +)
  mx, my는 150 가정이 아니라 자재 실제 크기(자·버니어로 잰 값) 기준. 자재 좌표는 x 오른쪽 +, y 위 +(자재는 y −쪽)
사용: python3 test/mat_fit.py 점파일 [--station=tile|cut150] [--err]
"""
import math, os, runpy, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "cutter", "logic"))
import positions as P

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--")}
STATION = OPT.get("station", "tile")
if len(ARGS) != 1 or STATION not in ("tile", "cut150"):
    print(__doc__); sys.exit(1)
# 자재 원점의 지그 좌표 (MAT_X0, MAT_Y0): 타일 자리 = positions.py, 150 시험 자리 = cut150_values.ORIGIN (cut150.py와 같은 식)
if STATION == "cut150":
    V = runpy.run_path(os.path.join(HERE, "cut150_values.py"))
    DX, DY = V["ORIGIN"][0] - P.JIG_CENTER[0], V["ORIGIN"][1] - P.JIG_CENTER[1]
    MX0, MY0 = DX * math.cos(P.PHI) + DY * math.sin(P.PHI), -DX * math.sin(P.PHI) + DY * math.cos(P.PHI)
    NOW_A, NOW_T, TARGET = V["FIX_A"], V["FIX_T"], "test/cut150_values.py"
else:
    MX0, MY0, NOW_A, NOW_T, TARGET = P.MAT_X0, P.MAT_Y0, P.FIX_A, P.FIX_T, "cutter/logic/positions.py"
C, S = math.cos(P.PHI), math.sin(P.PHI)

M, N = [], []
for k, line in enumerate(open(ARGS[0]), 1):
    line = line.split("#", 1)[0].strip()
    if not line:
        continue
    v = [float(s) for s in line.split()]
    if len(v) != 4:
        print(f"중단: {k}번째 줄 값이 4개가 아님"); sys.exit(1)
    mx, my, a, b = v
    if "err" in OPT:      # ㄴ: n = m − e (베이스 치우침을 자재 축으로 돌림)
        N.append((mx - (a * C + b * S), my - (-a * S + b * C)))
    else:                 # ㄱ: 베이스 → 지그 축 → 자재 좌표 (보정 없는 변환, db_log와 같은 식)
        dx, dy = a - P.JIG_CENTER[0], b - P.JIG_CENTER[1]
        N.append((dx * C + dy * S - MX0, -dx * S + dy * C - MY0))
    M.append((mx, my))
M, N = np.array(M), np.array(N)
print(f"자리 {STATION}, 점 {len(M)}개, 입력 방식 {'ㄴ(치우침)' if 'err' in OPT else 'ㄱ(칼끝 베이스 좌표)'}, 지금 보정 A {NOW_A} t {NOW_T}")
for (mx, my), (nx, ny) in zip(M, N):
    print(f"  m ({mx:8.2f}, {my:8.2f}) → n ({nx:8.3f}, {ny:8.3f})  차이 ({nx - mx:+.3f}, {ny - my:+.3f})")
if len(M) < 2:
    print("중단: 점이 2개 미만"); sys.exit(1)

# 회전 + 이동 (Kabsch 2D)
mc, nc = M.mean(0), N.mean(0)
H = (M - mc).T @ (N - nc)
TH = math.atan2(H[0, 1] - H[1, 0], H[0, 0] + H[1, 1])
R = np.array([[math.cos(TH), -math.sin(TH)], [math.sin(TH), math.cos(TH)]])
RT = nc - R @ mc
ER = np.linalg.norm(M @ R.T + RT - N, axis=1)
print(f"\n회전 + 이동: 회전 {math.degrees(TH):+.4f}도, 이동 ({RT[0]:+.3f}, {RT[1]:+.3f}) / 남는 오차 평균 {ER.mean():.3f} 최대 {ER.max():.3f}mm")

# 아핀 (점 3개 이상, 일직선 아님)
X = np.hstack([M, np.ones((len(M), 1))])
if len(M) < 3 or np.linalg.matrix_rank(X) < 3:
    print("아핀: 점이 3개 미만이거나 일직선이라 구하지 않음 → 회전 + 이동만 참고"); sys.exit(1)
SOL = np.linalg.lstsq(X, N, rcond=None)[0]          # 3x2: [a11 a21; a12 a22; tx ty]
A, T = SOL[:2].T, SOL[2]
EA = np.linalg.norm(M @ A.T + T - N, axis=1)
ANG = math.atan2(A[1, 0], A[0, 0])                  # A = 회전(ANG) · [[SX, K], [0, SY]]
SX = math.hypot(A[0, 0], A[1, 0])
K = (A[0, 0] * A[0, 1] + A[1, 0] * A[1, 1]) / SX
SY = (A[0, 0] * A[1, 1] - A[0, 1] * A[1, 0]) / SX
print(f"아핀: 회전 {math.degrees(ANG):+.4f}도, x 배율 {SX:.5f}({(SX - 1) * 100:+.3f}%), y 배율 {SY:.5f}({(SY - 1) * 100:+.3f}%), 기울어짐 {math.degrees(math.atan2(K, SY)):+.4f}도, 이동 ({T[0]:+.3f}, {T[1]:+.3f})")
print(f"      남는 오차 평균 {EA.mean():.3f} 최대 {EA.max():.3f}mm" + ("  (점 3개 = 남는 오차 0이 당연. 4개 이상이어야 측정 품질을 볼 수 있음)" if len(M) == 3 else ""))
for i, ((mx, my), er, ea) in enumerate(zip(M, ER, EA), 1):
    print(f"  점 {i} ({mx:.1f}, {my:.1f}): 회전+이동 {er:.3f}, 아핀 {ea:.3f}mm")
SIZE = max(np.ptp(M[:, 0]), np.ptp(M[:, 1]), 150.0)
CORNER = max(float(np.linalg.norm(A @ c + T - c)) for c in np.array([[0, 0], [SIZE, 0], [SIZE, -SIZE], [0, -SIZE]]))
print(f"네 모서리({SIZE:g}mm) 보정량 최대 {CORNER:.2f}mm (한도 positions.FIX_MAX {P.FIX_MAX:g})")
print("\n판단 참고: 아핀의 남는 오차가 회전+이동보다 크게 줄지 않으면 회전+이동이 더 믿을 만함(배율·기울어짐은 측정 오차일 수 있음)")
print(f"\n{TARGET}에 넣을 값 (사용자 승인 뒤):")
print(f"  아핀:       FIX_A = [[{A[0, 0]:.6f}, {A[0, 1]:.6f}], [{A[1, 0]:.6f}, {A[1, 1]:.6f}]]   FIX_T = [{T[0]:.4f}, {T[1]:.4f}]")
print(f"  회전+이동:  FIX_A = [[{R[0, 0]:.6f}, {R[0, 1]:.6f}], [{R[1, 0]:.6f}, {R[1, 1]:.6f}]]   FIX_T = [{RT[0]:.4f}, {RT[1]:.4f}]")
