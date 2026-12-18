"""조각 나누기 · 집는 순서 (2026-12-18 auto_process.py 모듈화, 계산만 · 로봇 연결 없음).
선으로 판(MAT_W×MAT_H)을 1mm 칸으로 나눠(선에서 PIECE_GAP 안은 칼 자국) 이어진 칸끼리 조각 1개.
집는 점 = 조각 안에서 가장자리·칼 자국에서 가장 먼 칸(흡착판이 조각 밖으로 덜 나가게). PIECE_MIN_AREA보다 작으면 집지 않음.
버릴 부분 지정은 나중에 → 지금은 모든 조각 = 쓸 부분(KEEP_PLACE_XY에 쌓음, 놓는 높이는 접촉으로 찾음)
좌표는 화면 좌표(HMI·tile.json과 같음: 왼쪽 위 원점, y 아래 +)"""
import collections
import math

from params import PIECE_GAP, PIECE_MIN_AREA, PAD_RADIUS
from positions import JIG_KEEPOUT


def split(lines, mat_w, mat_h):
    """→ (PIECES, KEEP). PIECES = [[집는 x, 집는 y, 종류("keep"/"skip"), 넓이 mm², 집는 점 여유 mm, 지그 블록에 닿는 변 길이 mm], ...]
    KEEP = 집을 조각을 집는 순서로 (12-17 사용자: 지그 없는 쪽 조각부터 = 지그 블록에 닿는 변이 짧은 조각 먼저, 같으면 조각 번호 순)"""
    NX, NY = int(mat_w), int(mat_h)
    CUT = [[False] * NY for _ in range(NX)]
    for x1, y1, x2, y2 in (l[:4] for l in lines):
        dx, dy = x2 - x1, y2 - y1
        LL = dx * dx + dy * dy
        for i in range(NX):
            for j in range(NY):
                cx, cy = i + 0.5, j + 0.5
                t = max(0.0, min(1.0, ((cx - x1) * dx + (cy - y1) * dy) / LL)) if LL > 0 else 0.0
                if math.hypot(cx - x1 - t * dx, cy - y1 - t * dy) <= PIECE_GAP:
                    CUT[i][j] = True
    # 가장자리·칼 자국까지 거리(두 번 훑는 근사 거리 변환, 대각 1.414)
    D = [[0.0 if CUT[i][j] else min(i + 0.5, NX - i - 0.5, j + 0.5, NY - j - 0.5) for j in range(NY)] for i in range(NX)]
    for i in range(NX):
        for j in range(NY):
            for di, dj, w in ((-1, 0, 1.0), (0, -1, 1.0), (-1, -1, 1.414), (-1, 1, 1.414)):
                if 0 <= i + di < NX and 0 <= j + dj < NY and D[i + di][j + dj] + w < D[i][j]:
                    D[i][j] = D[i + di][j + dj] + w
    for i in range(NX - 1, -1, -1):
        for j in range(NY - 1, -1, -1):
            for di, dj, w in ((1, 0, 1.0), (0, 1, 1.0), (1, 1, 1.414), (1, -1, 1.414)):
                if 0 <= i + di < NX and 0 <= j + dj < NY and D[i + di][j + dj] + w < D[i][j]:
                    D[i][j] = D[i + di][j + dj] + w
    LABEL = [[0] * NY for _ in range(NX)]
    PIECES = []
    for i0 in range(NX):
        for j0 in range(NY):
            if CUT[i0][j0] or LABEL[i0][j0]:
                continue
            LABEL[i0][j0] = len(PIECES) + 1
            q, cells = collections.deque([(i0, j0)]), []
            while q:
                i, j = q.popleft()
                cells.append((i, j))
                for ni, nj in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                    if 0 <= ni < NX and 0 <= nj < NY and not CUT[ni][nj] and not LABEL[ni][nj]:
                        LABEL[ni][nj] = LABEL[i0][j0]
                        q.append((ni, nj))
            area = float(len(cells))
            gx, gy = sum(c[0] + 0.5 for c in cells) / area, sum(c[1] + 0.5 for c in cells) / area
            best = None   # 가장자리에서 가장 먼 칸, 같으면 무게중심에 가까운 칸
            for c in cells:
                score = (round(D[c[0]][c[1]], 1), -math.hypot(c[0] + 0.5 - gx, c[1] + 0.5 - gy))
                if best is None or score > best[0]:
                    best = (score, c)
            bi, bj = best[1]
            jig_len = 0   # 이 조각의 바깥 변 중 지그 블록(positions.JIG_KEEPOUT, 자재 좌표 y − → 화면 y +)이 붙은 길이 mm
            for i, j in cells:
                for ka, kb, kc, kd in JIG_KEEPOUT:
                    if kb == kd and j == (0 if kb == 0 else NY - 1) and min(ka, kc) <= i + 0.5 <= max(ka, kc):       # 위·아래 변의 블록
                        jig_len += 1
                    if ka == kc and i == (0 if ka == 0 else NX - 1) and min(-kb, -kd) <= j + 0.5 <= max(-kb, -kd):   # 왼쪽·오른쪽 변의 블록
                        jig_len += 1
            PIECES.append([bi + 0.5, bj + 0.5, "keep", area, D[bi][bj], jig_len])
            if area < PIECE_MIN_AREA:
                PIECES[-1][2] = "skip"
    KEEP = [p for _, _, p in sorted((p[5], n, p) for n, p in enumerate(PIECES) if p[2] != "skip")]
    return PIECES, KEEP


def report(PIECES, KEEP):
    """조각마다 한 줄 + 집는 순서 출력"""
    for k, (px, py, kind, area, clr, jig_len) in enumerate(PIECES):
        print(f"  조각 {k + 1}: 넓이 {area:.0f}mm², 집는 점 화면 ({px:g},{py:g}), 가장자리까지 {clr:.1f}mm, 지그에 닿는 변 {jig_len}mm"
              + (" → 부스러기, 안 집음" if kind == "skip" else (f" (흡착판 반지름 {PAD_RADIUS:g}mm보다 좁음 — 놓칠 수 있음)" if clr < PAD_RADIUS else "")))
    if KEEP:
        print("  집는 순서(지그 없는 쪽부터): " + " → ".join(f"조각 {PIECES.index(p) + 1}" for p in KEEP))
