"""지그(젠가) 간섭 검사와 양쪽 수직 내리기(--plunge) 판단 (2026-12-17 시연 준비). 계산만 한다: 로봇·ROS를 부르지 않는다.

line_cut.py의 '지그(젠가) 간섭 검사'와 같은 식을 함수로 뺀 것. line_cut·auto_process·웹(safe_arm_link.jig_hit)이 같은 판단을 쓰게 한다.
좌표는 자재 좌표(x 0~w 오른쪽 +, y -h~0, 위가 0). 화면 좌표(y 아래 +)면 y 부호를 바꿔 넘긴다.
  hit(x1, y1, x2, y2, lead, over)  → 걸리면 (이름, px, py, 블록), 아니면 None
  decide(x1, y1, x2, y2, lead, over) → "normal"(앞당김·연장 그대로) | "plunge"(양쪽 수직 내리기) | "skip"(5mm 이하, 건너뜀) | "blocked"(자를 수 없음)
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from positions import JIG_KEEPOUT, JIG_MARGIN, MATERIAL, PLUNGE_STOP, PLUNGE_BACK, INNER_END
import edge

PLUNGE_MIN = PLUNGE_STOP + PLUNGE_BACK + 5.0   # line_cut --plunge가 받는 가장 짧은 선 mm (line_cut.py와 같은 값)
END_RUN_MAX = PLUNGE_STOP + PLUNGE_BACK         # 12-18: 선 자체가 지그 여유 구역에 들어가도 되는 길이(끝에서부터). 이보다 길면 칼이 지그 옆을 따라감


def _blocked_at(px, py, keepout, margin, mat_w, mat_h):
    for a, b, c, d in keepout:
        if b == d:
            lo, hi = min(a, c), max(a, c)
            if ((lo <= 0 or px >= lo - margin) and (hi >= mat_w or px <= hi + margin)
                    and (py >= -margin if b == 0 else py <= b + margin)):
                return (a, b, c, d)
        else:
            lo, hi = min(b, d), max(b, d)
            if ((lo <= -mat_h or py >= lo - margin) and (hi >= 0 or py <= hi + margin)
                    and (px <= margin if a == 0 else px >= a - margin)):
                return (a, b, c, d)
    return None


def body_runs(x1, y1, x2, y2, mat_w=MATERIAL, mat_h=MATERIAL, keepout=None, margin=None):
    """선 자체(앞당김·연장 빼고)가 지그 여유 구역에 드는 구간들 [(시작 s, 끝 s)] mm (12-18, 0.5mm 간격)."""
    keepout = JIG_KEEPOUT if keepout is None else keepout
    margin = JIG_MARGIN if margin is None else margin
    L = math.hypot(x2 - x1, y2 - y1)
    n = max(1, int(L / 0.5))
    runs, cur = [], None
    for i in range(n + 1):
        s = L * i / n
        inside = _blocked_at(x1 + (x2 - x1) * s / L, y1 + (y2 - y1) * s / L, keepout, margin, mat_w, mat_h) is not None
        if inside and cur is None:
            cur = [s, s]
        elif inside:
            cur[1] = s
        elif cur is not None:
            runs.append(tuple(cur)); cur = None
    if cur is not None:
        runs.append(tuple(cur))
    return runs, L


def why_blocked(x1, y1, x2, y2, mat_w=MATERIAL, mat_h=MATERIAL, keepout=None, margin=None):
    """양쪽 수직 내리기로도 못 자르는 이유(12-18), 자를 수 있으면 None.
    - 선이 짧아 수직 내리기(끝점 PLUNGE_STOP 앞 멈춤 + PLUNGE_BACK 겹침)를 못 함
    - 선 자체가 지그 여유 구역에 끝이 아닌 곳에서 들어감(칼이 지그를 지나감)
    - 끝에서 들어간 구간이 END_RUN_MAX보다 김(지그 옆을 따라 긋게 됨)"""
    runs, L = body_runs(x1, y1, x2, y2, mat_w, mat_h, keepout, margin)
    from positions import END_TURN
    _min = PLUNGE_MIN if END_TURN else SKIP_MAX   # 12-18: 돌리지 않으면(지그 쪽 끝에서 내려 시작) 겹쳐 긋기 길이가 필요 없다
    if L <= _min:
        return f"선 길이 {L:.1f}mm가 지그 쪽 수직 내리기에 너무 짧음(최소 {_min:g}mm)"
    for a, b in runs:
        at_end = a <= 0.5 or b >= L - 0.5
        if not at_end:
            return f"선 가운데({a:.0f}~{b:.0f}mm)가 지그 여유 구역을 지나감"
        if b - a > END_RUN_MAX:
            return f"선이 지그 옆을 {b - a:.0f}mm 따라감(끝에서 {END_RUN_MAX:g}mm까지만 됨)"
    return None


def hit(x1, y1, x2, y2, lead, over, mat_w=MATERIAL, mat_h=MATERIAL, keepout=None, margin=None):
    """선(앞당김 lead, 연장 over 포함)이 지그 블록 자리에 걸리면 (구간 이름, px, py, 블록), 아니면 None. 0.5mm 간격으로 본다"""
    keepout = JIG_KEEPOUT if keepout is None else keepout
    margin = JIG_MARGIN if margin is None else margin
    L = math.hypot(x2 - x1, y2 - y1)
    if L <= 0:
        return ("길이 0", x1, y1, None)
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    if INNER_END == "auto" and keepout is JIG_KEEPOUT and margin == JIG_MARGIN:   # 안쪽 끝 예외(12-18, edge.py): line_cut이 연장하지 않을 끝은 그 구간을 보지 않는다
        if lead > 0 and edge.end_reason(x2, y2, x1, y1, lead, mat_w, mat_h):
            lead = 0.0
        if over > 0 and edge.end_reason(x1, y1, x2, y2, over, mat_w, mat_h):
            over = 0.0
    n1, n2, n3 = int(lead / 0.5) + 1, int(over / 0.5) + 1, int(L / 0.5) + 1
    pts = ([(0.0, "시작점"), (L, "끝점")]
           + [(-lead * i / n1, f"시작점 앞당김 {lead:g}mm 구간") for i in range(1, n1 + 1)]
           + [(L + over * i / n2, f"끝점 연장 {over:g}mm 구간") for i in range(1, n2 + 1)]
           + [(L * i / n3, "선 가운데") for i in range(1, n3)])
    for s, name in pts:
        px, py = x1 + ux * s, y1 + uy * s
        for a, b, c, d in keepout:
            if b == d:   # 위·아래 변에 붙은 블록
                lo, hi = min(a, c), max(a, c)
                h = ((lo <= 0 or px >= lo - margin) and (hi >= mat_w or px <= hi + margin)
                     and (py >= -margin if b == 0 else py <= b + margin))
            else:        # 왼쪽·오른쪽 변에 붙은 블록
                lo, hi = min(b, d), max(b, d)
                h = ((lo <= -mat_h or py >= lo - margin) and (hi >= 0 or py <= hi + margin)
                     and (px <= margin if a == 0 else px >= a - margin))
            if h:
                return (name, px, py, (a, b, c, d))
    return None


SKIP_MAX = 5.0   # 12-18: 이만큼(mm) 이하 짧은 선은 못 자르니(지그 옆 수직 내리기·안쪽 끝 처리 모두 안 됨) 타일 전체를 막지 말고 그 선만 건너뛴다(남은 부분은 손으로 뗌)


def skip_note(x1, y1, x2, y2):
    """건너뛸 짧은 선 설명"""
    return f"{math.hypot(x2 - x1, y2 - y1):.1f}mm 아주 짧은 선이라 건너뜀 → 남은 부분은 손으로 떼세요"


def decide(x1, y1, x2, y2, lead, over, mat_w=MATERIAL, mat_h=MATERIAL, keepout=None, margin=None):
    """normal: 앞당김·연장 그대로 자를 수 있음 / plunge: 걸리지만 양쪽 수직 내리기로 자를 수 있음 / blocked: 선이 너무 짧아 못 자름.
    양쪽 수직 내리기는 앞당김·연장 없이 선 위에서만 움직이므로 지그 검사를 하지 않는다(2026-12-17 사용자 결정, line_cut과 같음)"""
    if math.hypot(x2 - x1, y2 - y1) <= SKIP_MAX:   # 아주 짧은 선은 지그와 상관없이 건너뜀(line_cut이 못 자름)
        return "skip"
    if hit(x1, y1, x2, y2, lead, over, mat_w, mat_h, keepout, margin) is None:
        return "normal"
    # 12-18: 예전엔 길이만 봤다 → 지그 옆을 따라가는 선도 "plunge"가 되어 line_cut이 지그 검사 없이 그었다. 이제 선 자체도 본다
    if not why_blocked(x1, y1, x2, y2, mat_w, mat_h, keepout, margin):
        return "plunge"
    return "blocked"


if __name__ == "__main__" and "--json" in sys.argv:   # 웹이 부름(12-18): stdin [[x1,y1,x2,y2], ...] 화면 좌표 → [{decision, why}]
    import json
    from positions import OVERRUN
    out = []
    for x1, y1, x2, y2 in json.load(sys.stdin):
        d = decide(x1, -y1, x2, -y2, OVERRUN, OVERRUN)
        out.append({"decision": d, "why": why_blocked(x1, -y1, x2, -y2) if d == "blocked" else skip_note(x1, y1, x2, y2) if d == "skip" else None})
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)

if __name__ == "__main__":   # 확인용: jig_check.py x1 y1 x2 y2 [--hmi]  (앞당김·연장 = positions.OVERRUN)
    from positions import OVERRUN
    a = [v for v in sys.argv[1:] if not v.startswith("--")]
    x1, y1, x2, y2 = (float(v) for v in a[:4])
    if "--hmi" in sys.argv:
        y1, y2 = -y1, -y2
    print(decide(x1, y1, x2, y2, OVERRUN, OVERRUN), hit(x1, y1, x2, y2, OVERRUN, OVERRUN))
