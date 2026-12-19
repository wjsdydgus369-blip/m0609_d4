"""선 끝 판정 (로봇 호출 없음, line_cut.py가 움직이기 전에 쓴다). 2026-12-18 사용자: "사각형 끝쪽에 작은 사각형이나 중심에 사각형을 자를 때
오버런 예외처리", "이런 유사한 상황들은 다 예외처리되게".

앞당김(시작 앞 LEAD_IN)·연장(끝 뒤 OVERRUN)은 칼이 판 밖 매트에서 내려가고 판 밖까지 끌고 나가려고 둔 것이다.
선 끝이 판 안쪽이면(가운데 사각형, 모서리 작은 사각형의 안쪽 꼭짓점, 다른 선에 닿는 T자 끝, 변에서 조금 떨어진 끝) 그 구간은
남길 자재를 자른다. 끝이 판 변에 있어도 그 구간이 지그 블록 자리를 지나면 칼이 지그에 닿는다.
→ end_reason이 그런 끝을 찾고, line_cut이 그 끝은 연장 없이 '수직 내리기 + 반대로 겹쳐 긋기'로 처리한다(positions.INNER_END)."""
from positions import JIG_KEEPOUT, JIG_MARGIN, EDGE_TOL


def jig_hit(px, py, w, h):
    """자재 좌표 점(y −)이 지그 블록 자리(+ JIG_MARGIN)면 그 블록 [x1, y1, x2, y2], 아니면 None. line_cut '지그(젠가) 간섭 검사'와 같은 식"""
    for a, b, c, d in JIG_KEEPOUT:
        if b == d:   # 위·아래 변에 붙은 블록
            lo, hi = min(a, c), max(a, c)
            hit = ((lo <= 0 or px >= lo - JIG_MARGIN) and (hi >= w or px <= hi + JIG_MARGIN)
                   and (py >= -JIG_MARGIN if b == 0 else py <= b + JIG_MARGIN))
        else:        # 왼쪽·오른쪽 변에 붙은 블록
            lo, hi = min(b, d), max(b, d)
            hit = ((lo <= -h or py >= lo - JIG_MARGIN) and (hi >= 0 or py <= hi + JIG_MARGIN)
                   and (px <= JIG_MARGIN if a == 0 else px >= a - JIG_MARGIN))
        if hit:
            return [a, b, c, d]
    return None


def inside(px, py, w, h):
    """점이 판 안쪽(변에서 EDGE_TOL 넘게 안)이면 True = 칼이 지나가면 남길 자재가 잘리는 자리"""
    return EDGE_TOL < px < w - EDGE_TOL and -h + EDGE_TOL < py < -EDGE_TOL


def end_reason(xa, ya, xb, yb, ext, w, h):
    """a → b 방향으로 b 뒤 ext mm(연장 구간)를 0.5mm 간격으로 본다.
    판 안쪽을 지나면 "inner"(남길 자재), 지그 블록 자리를 지나면 "jig", 둘 다 아니면 None(지금처럼 연장해도 됨)"""
    L = ((xb - xa) ** 2 + (yb - ya) ** 2) ** 0.5
    ux, uy = (xb - xa) / L, (yb - ya) / L
    n = int(ext / 0.5) + 1
    why = None
    for i in range(1, n + 1):
        s = ext * i / n
        px, py = xb + ux * s, yb + uy * s
        if inside(px, py, w, h):
            return "inner"
        if why is None and jig_hit(px, py, w, h):
            why = "jig"
    return why


def probe_point(x, y, w, h, out):
    """판 안쪽 점 (x, y)에서 가장 가까운 변 밖 out mm 매트 점(지그 블록 자리가 아닌 곳) → (x, y) 또는 None.
    양쪽 끝이 다 안쪽인 선(가운데 사각형)의 첫 선에서 매트 높이를 찾을 자리"""
    cands = [(x, (-out, y)), (w - x, (w + out, y)), (-y, (x, out)), (h + y, (x, -h - out))]   # (변까지 거리, 매트 점)
    for _, p in sorted(cands):
        if not jig_hit(p[0], p[1], w, h):
            return p
    return None
