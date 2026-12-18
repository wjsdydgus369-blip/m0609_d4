"""지그(젠가) 간섭 검사와 양쪽 수직 내리기(--plunge) 판단 (2026-12-17 시연 준비). 계산만 한다: 로봇·ROS를 부르지 않는다.

line_cut.py의 '지그(젠가) 간섭 검사'와 같은 식을 함수로 뺀 것. line_cut·auto_process·웹(safe_arm_link.jig_hit)이 같은 판단을 쓰게 한다.
좌표는 자재 좌표(x 0~w 오른쪽 +, y -h~0, 위가 0). 화면 좌표(y 아래 +)면 y 부호를 바꿔 넘긴다.
  hit(x1, y1, x2, y2, lead, over)  → 걸리면 (이름, px, py, 블록), 아니면 None
  decide(x1, y1, x2, y2, lead, over) → "normal"(앞당김·연장 그대로) | "plunge"(양쪽 수직 내리기) | "blocked"(자를 수 없음)
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from positions import JIG_KEEPOUT, JIG_MARGIN, MATERIAL, PLUNGE_STOP, PLUNGE_BACK

PLUNGE_MIN = PLUNGE_STOP + PLUNGE_BACK + 5.0   # line_cut --plunge가 받는 가장 짧은 선 mm (line_cut.py와 같은 값)


def hit(x1, y1, x2, y2, lead, over, mat_w=MATERIAL, mat_h=MATERIAL, keepout=None, margin=None):
    """선(앞당김 lead, 연장 over 포함)이 지그 블록 자리에 걸리면 (구간 이름, px, py, 블록), 아니면 None. 0.5mm 간격으로 본다"""
    keepout = JIG_KEEPOUT if keepout is None else keepout
    margin = JIG_MARGIN if margin is None else margin
    L = math.hypot(x2 - x1, y2 - y1)
    if L <= 0:
        return ("길이 0", x1, y1, None)
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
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


def decide(x1, y1, x2, y2, lead, over, mat_w=MATERIAL, mat_h=MATERIAL, keepout=None, margin=None):
    """normal: 앞당김·연장 그대로 자를 수 있음 / plunge: 걸리지만 양쪽 수직 내리기로 자를 수 있음 / blocked: 선이 너무 짧아 못 자름.
    양쪽 수직 내리기는 앞당김·연장 없이 선 위에서만 움직이므로 지그 검사를 하지 않는다(2026-12-17 사용자 결정, line_cut과 같음)"""
    if hit(x1, y1, x2, y2, lead, over, mat_w, mat_h, keepout, margin) is None:
        return "normal"
    return "plunge" if math.hypot(x2 - x1, y2 - y1) > PLUNGE_MIN else "blocked"


if __name__ == "__main__":   # 확인용: jig_check.py x1 y1 x2 y2 [--hmi]  (앞당김·연장 = positions.OVERRUN)
    from positions import OVERRUN
    a = [v for v in sys.argv[1:] if not v.startswith("--")]
    x1, y1, x2, y2 = (float(v) for v in a[:4])
    if "--hmi" in sys.argv:
        y1, y2 = -y1, -y2
    print(decide(x1, y1, x2, y2, OVERRUN, OVERRUN), hit(x1, y1, x2, y2, OVERRUN, OVERRUN))
