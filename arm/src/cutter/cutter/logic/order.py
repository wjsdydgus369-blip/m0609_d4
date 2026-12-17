#!/usr/bin/env python3
"""여러 선의 재단 순서·방향 정하기 (GTSP, 2026-12-16). 계산만 한다: 로봇·ROS를 부르지 않는다. 함수만, class 없음.

문제: 선 하나는 정방향(점1→점2)과 역방향(점2→점1) 두 가지로 그을 수 있다. 모든 선을 한 번씩, 둘 중 한 방향으로 긋는
  가장 짧은 순서 = 일반화 외판원 문제(GTSP). 시작 위치에서 출발하고 돌아오지 않는다(열린 경로).
방법 (GTSP_경로최적화_정리.pdf 5.2~5.5와 같음)
  1) OR-Tools 라우팅 솔버: 노드 0 = 시작, 노드 1 = 끝(가상, 비용 0), 선 k마다 노드 2개(정, 역)를 AddDisjunction으로 묶어
     둘 중 정확히 하나만 방문. 초기 해 PATH_CHEAPEST_ARC, 개선 GUIDED_LOCAL_SEARCH, 시간 제한 TIME_LIMIT 초.
  2) 기준선: 최근접 이웃 + 2-opt(구간 뒤집기 = 순서와 방향을 함께 뒤집음, 한 선만 방향 바꾸기 포함), 입력 순서(모두 정방향).
  3) OR-Tools와 최근접+2-opt 중 비용이 작은 쪽을 쓴다. OR-Tools가 없으면(가상환경 밖) 최근접+2-opt만 쓴다.
비용(초) = 공중 이동 시간 + 칼날 회전 시간. 지금 line_cut 흐름(선 끝 → 올림 → 다음 선 시작 위로 이동 → 칼날 회전 → 내림)에 맞춤.
  공중 이동: 앞 선의 연장 끝점 → 다음 선의 앞당긴 시작점(positions.OVERRUN) 거리, 사다리꼴 속도(params.MOVE_VEL[0], MOVE_ACC[0]).
  칼날 회전: 칼날 각 차이(-180~180도), 사다리꼴(params.MOVE_VEL[1], MOVE_ACC[1]). 칼날 각 = atan2(dx, dy) 도 (line_cut 출력과 같음).
  올림·내림·접촉 찾기·끌기는 순서와 상관없어 넣지 않는다. 속도 비율(params.MOVE_SPEED %)은 속도에만 곱한다(가속 영향 미확인).
  값은 계산 추정치다(실제 이동 시간으로 맞추기 전).
넣지 않은 것: ㄱ자 쪽으로 미는 방향 선호, 떨어져 나가는 변을 마지막에 긋기, 6축 누적 회전(±360으로 도는 경우) — 선 목록만으로는 알 수 없음.

사용: order.py 파일 [--hmi] [--start=x,y[,칼날 각]] [--ov=연장 mm] [--speed=%] [--time=초] [--json]
  파일: 한 줄에 선 하나 "x1 y1 x2 y2" (공백이나 쉼표, # 뒤는 설명). "-"면 표준 입력.
  --hmi: HMI 화면 좌표(y 아래 +). 없으면 자재 좌표(y는 - 쪽). 출력도 입력과 같은 좌표로 낸다.
  --json: 결과를 JSON 한 줄로만 낸다(다른 프로그램이 읽을 때).
실행: ./safe_arm.sh order 파일 [옵션]  (가상환경 .venv_order의 OR-Tools 사용)"""
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # 같은 logic 폴더의 값 모듈
from positions import OVERRUN, OVERRUN_MAX
from params import MOVE_VEL, MOVE_ACC, MOVE_SPEED

TIME_LIMIT = 3.0       # OR-Tools·2-opt 탐색 시간 제한 초 (PDF 5.5와 같음)
SCALE = 1000           # OR-Tools 비용은 정수 → 초 x 1000 (ms)


def move_time(d, v, a):
    """거리(또는 각도) d를 최고 속도 v, 가속 a의 사다리꼴 속도로 갈 때 걸리는 시간 초"""
    if d <= 0:
        return 0.0
    if d >= v * v / a:
        return d / v + v / a
    return 2.0 * math.sqrt(d / a)


def wrap180(deg):
    """각도를 -180~180도로"""
    return (deg + 180.0) % 360.0 - 180.0


def make_nodes(lines, ov):
    """선 목록 [(x1, y1, x2, y2), ...](자재 좌표) → 노드 목록. 노드 2k = 선 k 정방향, 2k+1 = 역방향.
    노드 = (실제 시작 x, y, 실제 끝 x, y, 칼날 각 도). 시작은 ov만큼 앞당기고 끝은 ov만큼 연장(line_cut과 같음)"""
    nodes = []
    for x1, y1, x2, y2 in lines:
        for ax, ay, bx, by in ((x1, y1, x2, y2), (x2, y2, x1, y1)):
            length = math.hypot(bx - ax, by - ay)
            ux, uy = (bx - ax) / length, (by - ay) / length
            nodes.append((ax - ov * ux, ay - ov * uy, bx + ov * ux, by + ov * uy, math.degrees(math.atan2(bx - ax, by - ay))))
    return nodes


def step(pos, ang, node, vel):
    """위치 pos(x, y)·칼날 각 ang에서 node의 시작으로 갈 때 → (시간 초, 이동 거리 mm, 회전량 도)"""
    d = math.hypot(node[0] - pos[0], node[1] - pos[1])
    r = abs(wrap180(node[4] - ang))
    return move_time(d, vel[0], MOVE_ACC[0]) + move_time(r, vel[1], MOVE_ACC[1]), d, r


def tour(seq, nodes, start, vel):
    """노드 순서 seq의 합계 → (시간 초, 이동 거리 mm, 회전량 도)"""
    pos, ang = (start[0], start[1]), start[2]
    t = d = r = 0.0
    for i in seq:
        st, sd, sr = step(pos, ang, nodes[i], vel)
        t, d, r = t + st, d + sd, r + sr
        pos, ang = (nodes[i][2], nodes[i][3]), nodes[i][4]
    return t, d, r


def solve_nn2opt(nodes, start, vel, limit):
    """최근접 이웃으로 순서를 만든 뒤 2-opt로 고친다 → 노드 순서"""
    left = set(range(len(nodes) // 2))
    pos, ang, seq = (start[0], start[1]), start[2], []
    while left:
        i = min((2 * k + rev for k in left for rev in (0, 1)), key=lambda n: step(pos, ang, nodes[n], vel)[0])
        seq.append(i); left.discard(i // 2)
        pos, ang = (nodes[i][2], nodes[i][3]), nodes[i][4]
    best, t0, improved = tour(seq, nodes, start, vel)[0], time.monotonic(), True
    while improved and time.monotonic() - t0 < limit:
        improved = False
        for i in range(len(seq)):
            for j in range(i, len(seq)):   # i == j 이면 한 선의 방향만 바꿈
                cand = seq[:i] + [n ^ 1 for n in reversed(seq[i:j + 1])] + seq[j + 1:]
                c = tour(cand, nodes, start, vel)[0]
                if c < best - 1e-9:
                    seq, best, improved = cand, c, True
    return seq


def solve_ortools(nodes, start, vel, limit):
    """OR-Tools 라우팅 솔버로 GTSP를 푼다 → 노드 순서. OR-Tools가 없거나 해를 못 찾으면 None"""
    try:
        from ortools.constraint_solver import pywrapcp, routing_enums_pb2
    except ImportError:
        return None
    n = len(nodes) + 2                       # 0 = 시작, 1 = 끝(가상), 2.. = 선 노드
    cost = [[0] * n for _ in range(n)]       # cost[a][b] ms. 끝으로 가는 비용과 끝에서 나가는 비용은 0
    for b in range(2, n):
        cost[0][b] = int(round(SCALE * step((start[0], start[1]), start[2], nodes[b - 2], vel)[0]))
        for a in range(2, n):
            if a != b:
                cost[a][b] = int(round(SCALE * step((nodes[a - 2][2], nodes[a - 2][3]), nodes[a - 2][4], nodes[b - 2], vel)[0]))
    manager = pywrapcp.RoutingIndexManager(n, 1, [0], [1])   # 차 1대, 시작 0, 끝 1 → 돌아오지 않는 열린 경로
    routing = pywrapcp.RoutingModel(manager)
    cb = routing.RegisterTransitCallback(lambda i, j: cost[manager.IndexToNode(i)][manager.IndexToNode(j)])
    routing.SetArcCostEvaluatorOfAllVehicles(cb)
    for k in range(len(nodes) // 2):         # 선마다 (정, 역) 중 정확히 하나 방문 (벌점 없는 묶음 = 반드시 하나)
        routing.AddDisjunction([manager.NodeToIndex(2 + 2 * k), manager.NodeToIndex(3 + 2 * k)])
    par = pywrapcp.DefaultRoutingSearchParameters()
    par.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    par.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    par.time_limit.FromMilliseconds(max(int(limit * 1000), 100))
    sol = routing.SolveWithParameters(par)
    if sol is None:
        return None
    seq, i = [], routing.Start(0)
    while not routing.IsEnd(i):
        if manager.IndexToNode(i) >= 2:
            seq.append(manager.IndexToNode(i) - 2)
        i = sol.Value(routing.NextVar(i))
    return seq if sorted(s // 2 for s in seq) == list(range(len(nodes) // 2)) else None   # 모든 선이 한 번씩인지


def plan(lines, start=(0.0, 0.0, 0.0), ov=OVERRUN, speed=MOVE_SPEED, limit=TIME_LIMIT):
    """선 목록(자재 좌표) → 순서·방향 결과.
    start = (x, y, 칼날 각 도). 결과 = {"method": 쓴 방법, "order": [{"line": 입력 번호(1부터), "reverse": 역방향인지,
      "x1","y1","x2","y2": 그을 방향의 두 점, "angle": 칼날 각, "move_mm","turn_deg","time_s": 앞 선(또는 시작)에서 오는 값}],
      "compare": {방법: {"time_s", "move_mm", "turn_deg", "calc_s"}}}"""
    nodes = make_nodes(lines, ov)
    vel = (MOVE_VEL[0] * speed / 100.0, MOVE_VEL[1] * speed / 100.0)
    cands, compare = {}, {}
    for name, fn in (("ortools", solve_ortools), ("nn2opt", solve_nn2opt)):
        t0 = time.monotonic()
        seq = fn(nodes, start, vel, limit)
        if seq is not None:
            cands[name] = seq
            compare[name] = dict(zip(("time_s", "move_mm", "turn_deg"), (round(v, 3) for v in tour(seq, nodes, start, vel))), calc_s=round(time.monotonic() - t0, 2))
    seq_in = [2 * k for k in range(len(lines))]
    compare["input"] = dict(zip(("time_s", "move_mm", "turn_deg"), (round(v, 3) for v in tour(seq_in, nodes, start, vel))), calc_s=0.0)
    method = min(cands, key=lambda m: (compare[m]["time_s"], m != "ortools"))   # 같으면 OR-Tools
    order, pos, ang = [], (start[0], start[1]), start[2]
    for i in cands[method]:
        x1, y1, x2, y2 = lines[i // 2] if i % 2 == 0 else (lines[i // 2][2], lines[i // 2][3], lines[i // 2][0], lines[i // 2][1])
        st, sd, sr = step(pos, ang, nodes[i], vel)
        order.append({"line": i // 2 + 1, "reverse": i % 2 == 1, "x1": x1, "y1": y1, "x2": x2, "y2": y2, "angle": round(nodes[i][4], 2),
                      "move_mm": round(sd, 2), "turn_deg": round(sr, 2), "time_s": round(st, 3)})
        pos, ang = (nodes[i][2], nodes[i][3]), nodes[i][4]
    return {"method": method, "order": order, "compare": compare}


if __name__ == "__main__":
    OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--")}
    ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(ARGS) != 1:
        print("사용:" + __doc__.split("사용:")[1].split("실행:")[0]); sys.exit(1)
    HMI = "hmi" in OPT
    SGN = -1.0 if HMI else 1.0             # HMI 화면 좌표(y 아래 +) ↔ 자재 좌표(y 위 +)
    LINES = []
    for raw in (sys.stdin if ARGS[0] == "-" else open(ARGS[0], encoding="utf-8")):
        v = raw.split("#")[0].replace(",", " ").split()
        if not v:
            continue
        if len(v) != 4:
            print(f"중단: 한 줄에 숫자 4개(x1 y1 x2 y2)가 아님: {raw.strip()}"); sys.exit(1)
        x1, y1, x2, y2 = (float(s) for s in v)
        if (x1, y1) == (x2, y2):
            print(f"중단: 두 점이 같은 선: {raw.strip()}"); sys.exit(1)
        LINES.append((x1, SGN * y1, x2, SGN * y2))
    if not LINES:
        print("중단: 선이 없음"); sys.exit(1)
    ST = [float(s) for s in OPT["start"].split(",")] if OPT.get("start") else [0.0, 0.0]
    START = (ST[0], SGN * ST[1], ST[2] if len(ST) > 2 else 0.0)
    OV = float(OPT.get("ov", OVERRUN))
    SPEED = float(OPT.get("speed", MOVE_SPEED))
    LIMIT = float(OPT.get("time", TIME_LIMIT))
    if not 0 <= OV <= OVERRUN_MAX or not 1 <= SPEED <= 100 or not 0.1 <= LIMIT <= 60:
        print(f"중단: 연장 {OV:g}(0~{OVERRUN_MAX:g}) · 속도 {SPEED:g}%(1~100) · 시간 {LIMIT:g}초(0.1~60) 중 범위 밖"); sys.exit(1)
    RES = plan(LINES, START, OV, SPEED, LIMIT)
    for o in RES["order"]:                 # 출력은 입력과 같은 좌표로
        o["y1"], o["y2"] = SGN * o["y1"] + 0.0, SGN * o["y2"] + 0.0
    if "json" in OPT:
        print(json.dumps(RES, ensure_ascii=False)); sys.exit(0)
    NAMES = {"ortools": "OR-Tools GTSP", "nn2opt": "최근접 이웃+2-opt", "input": "입력 순서"}
    C = RES["compare"]
    print(f"선 {len(LINES)}개 ({'HMI 화면' if HMI else '자재'} 좌표), 시작 ({ST[0]:g},{ST[1]:g}) 칼날 {START[2]:g}도, 앞당김·연장 {OV:g}mm, "
          f"이동 {MOVE_VEL[0] * SPEED / 100:g}mm/s 회전 {MOVE_VEL[1] * SPEED / 100:g}도/s (계산 추정치)")
    if "ortools" not in C:
        print("  OR-Tools 없음 → 최근접 이웃+2-opt만 씀 (./safe_arm.sh order 로 실행하면 가상환경의 OR-Tools를 씀)")
    for m in ("ortools", "nn2opt", "input"):
        if m in C:
            print(f"  {NAMES[m]}: 공중 이동+회전 {C[m]['time_s']:.1f}초 (이동 {C[m]['move_mm']:.0f}mm, 회전 {C[m]['turn_deg']:.0f}도), 계산 {C[m]['calc_s']:.2f}초"
                  + (f", 입력 순서보다 {100 * (1 - C[m]['time_s'] / C['input']['time_s']):.0f}% 짧음" if m != "input" and C["input"]["time_s"] > 0 else ""))
    print(f"쓴 방법: {NAMES[RES['method']]}")
    for n, o in enumerate(RES["order"], 1):
        print(f"  {n}. 선 {o['line']} {'역' if o['reverse'] else '정'}방향 ({o['x1']:g},{o['y1']:g})→({o['x2']:g},{o['y2']:g}), 칼날 {o['angle']:.1f}도, "
              f"앞에서 이동 {o['move_mm']:.0f}mm 회전 {o['turn_deg']:.0f}도 {o['time_s']:.1f}초")
    print("이 순서로 재단할 때 명령 (실행하지는 않음):")
    for o in RES["order"]:
        print(f"  ./safe_arm.sh cut {o['x1']:g} {o['y1']:g} {o['x2']:g} {o['y2']:g}" + (" --hmi" if HMI else ""))
