#!/usr/bin/env python3
"""order.py(재단 순서·방향, GTSP) 확인 (2026-12-16). 로봇·ROS를 쓰지 않는다. 실행: ./safe_arm.sh order check
1) 값 확인: 사다리꼴 시간, 앞당김·연장 점과 칼날 각(12-16 line_cut 실제 출력과 비교)
2) 정답과 비교: 선 2~9개 무작위 문제를 모든 경우를 따지는 방법(부분집합 DP)으로 풀어 OR-Tools·최근접+2-opt 결과와 비교
3) 큰 문제(선 30개): 모든 선이 한 번씩인지, OR-Tools <= 입력 순서인지
4) plan() 결과 모양: 선 번호·방향·두 점"""
import math, os, random, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cutter", "logic"))
import order
from params import MOVE_VEL, MOVE_ACC

FAIL = []


def exact(nodes, start, vel):
    """부분집합 DP로 구한 최소 시간(초). 상태 = (그은 선 집합, 마지막 노드)"""
    m = len(nodes) // 2
    best = {(1 << (i // 2), i): order.step((start[0], start[1]), start[2], nodes[i], vel)[0] for i in range(2 * m)}
    for mask in range(1, 1 << m):
        for last in range(2 * m):
            c = best.get((mask, last))
            if c is None:
                continue
            for nxt in range(2 * m):
                if mask >> (nxt // 2) & 1:
                    continue
                v = c + order.step((nodes[last][2], nodes[last][3]), nodes[last][4], nodes[nxt], vel)[0]
                k = (mask | 1 << (nxt // 2), nxt)
                if v < best.get(k, 1e18):
                    best[k] = v
    return min(best[((1 << m) - 1, i)] for i in range(2 * m))


# 1) 값 확인
if abs(order.move_time(100, 100, 200) - 1.5) > 1e-9 or abs(order.move_time(20, 100, 200) - 2 * math.sqrt(0.1)) > 1e-9 or order.move_time(0, 100, 200) != 0:
    FAIL.append("사다리꼴 시간")
N = order.make_nodes([(50, 0, 0, -100), (50, 0, 50, -215)], 10.0)
# line_cut 출력(12-16): (50,0)→(0,-100) 처음 내리는 위치 (54.47,8.94), 연장 끝점 (-4.47,-108.94), 칼날 -153.5도 / (50,0)→(50,-215) (50,10)→(50,-225), 179.9도
for got, want in ((N[0], (54.47, 8.94, -4.47, -108.94, -153.43)), (N[2], (50, 10, 50, -225, 180.0)), (N[1], (-4.47, -108.94, 54.47, 8.94, 26.57)), (N[3], (50, -225, 50, 10, 0.0))):
    if any(abs(g - w) > 0.01 for g, w in zip(got, want)):
        FAIL.append(f"노드 {got} != {want}")
print("1) 값 확인:", "실패" if FAIL else "통과")

# 2) 정답과 비교
random.seed(20261216)
VEL = (MOVE_VEL[0], MOVE_VEL[1])
gap_or, gap_nn, worst_or, n_case, t0 = [], [], 0.0, 0, time.monotonic()
for m in (2, 3, 4, 5, 6, 7, 8, 9):
    for _ in range(4):
        lines = []
        while len(lines) < m:
            x1, y1, x2, y2 = random.uniform(0, 300), random.uniform(-215, 0), random.uniform(0, 300), random.uniform(-215, 0)
            if math.hypot(x2 - x1, y2 - y1) > 5:
                lines.append((x1, y1, x2, y2))
        start = (random.uniform(0, 300), random.uniform(-215, 0), random.uniform(-180, 180))
        nodes = order.make_nodes(lines, 10.0)
        opt = exact(nodes, start, VEL)
        so = order.solve_ortools(nodes, start, VEL, 0.5)
        sn = order.solve_nn2opt(nodes, start, VEL, 0.5)
        if so is None:
            FAIL.append("OR-Tools 해 없음(가상환경 밖?)"); break
        for seq in (so, sn):
            if sorted(i // 2 for i in seq) != list(range(m)):
                FAIL.append(f"선 {m}개: 모든 선이 한 번씩이 아님 {seq}")
        co, cn = order.tour(so, nodes, start, VEL)[0], order.tour(sn, nodes, start, VEL)[0]
        if co < opt - 1e-6 or cn < opt - 1e-6:
            FAIL.append(f"선 {m}개: 정답 {opt:.3f}보다 작은 값 {co:.3f}/{cn:.3f} (비용 계산이 서로 다름)")
        gap_or.append(100 * (co / opt - 1)); gap_nn.append(100 * (cn / opt - 1)); n_case += 1
if gap_or:
    print(f"2) 정답과 비교 {n_case}건 (선 2~9개): OR-Tools 정답과 같음 {sum(g < 0.05 for g in gap_or)}건, 평균 +{sum(gap_or) / len(gap_or):.2f}% 최대 +{max(gap_or):.2f}% / "
          f"최근접+2-opt 정답과 같음 {sum(g < 0.05 for g in gap_nn)}건, 평균 +{sum(gap_nn) / len(gap_nn):.2f}% 최대 +{max(gap_nn):.2f}% ({time.monotonic() - t0:.0f}초)")
    if max(gap_or) > 1.0:
        FAIL.append(f"OR-Tools가 정답보다 {max(gap_or):.2f}% 김")

# 3) 큰 문제
lines = [(random.uniform(0, 300), random.uniform(-215, 0), random.uniform(0, 300), random.uniform(-215, 0)) for _ in range(30)]
res = order.plan(lines, (0.0, 0.0, 0.0), 10.0, 100, 3.0)
C = res["compare"]
if sorted(o["line"] for o in res["order"]) != list(range(1, 31)):
    FAIL.append("선 30개: 모든 선이 한 번씩이 아님")
if "ortools" not in C or not C[res["method"]]["time_s"] <= C["nn2opt"]["time_s"] + 1e-6 <= C["input"]["time_s"] + 1e-6:
    FAIL.append(f"선 30개: 비용 순서가 이상함 {C}")
print("3) 선 30개: " + ", ".join(f"{k} {v['time_s']:.1f}초" for k, v in C.items()) + f", 쓴 방법 {res['method']}")

# 4) 결과 모양: 역방향이면 두 점이 바뀌어 있어야 하고, 시간 합이 비교표와 같아야 함
for o in res["order"]:
    a = lines[o["line"] - 1]
    want = (a[2], a[3], a[0], a[1]) if o["reverse"] else a
    if (o["x1"], o["y1"], o["x2"], o["y2"]) != want:
        FAIL.append(f"선 {o['line']}: 방향과 두 점이 안 맞음")
if abs(sum(o["time_s"] for o in res["order"]) - C[res["method"]]["time_s"]) > 0.05:
    FAIL.append("순서별 시간 합이 비교표와 다름")
print("4) 결과 모양:", "통과" if not any("선 " in f and "방향" in f or "합이" in f for f in FAIL) else "실패")
print("전체:", "통과" if not FAIL else "실패 " + " | ".join(FAIL))
sys.exit(1 if FAIL else 0)
