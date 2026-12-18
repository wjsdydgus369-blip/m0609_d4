"""지그 좌표계 등록과 자재 좌표 ↔ 베이스 좌표 변환.
자재 좌표: 원점 = 자재 왼쪽 위, x 오른쪽 0~150, y 위 + (자재는 y -150~0), z = 지그 z(0 = 지그 윗면).
좌표계 번호는 logs/jig_frame.json에 남겨 다음 실행에 다시 쓴다(제어기 사용자 좌표계 한도 20개, 두산 API 1.32 문서).
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다."""
import json
import math
import os
from DSR_ROBOT2 import set_user_cart_coord, coord_transform, DR_BASE
from DR_common2 import posx
from positions import JIG_FRAME_X1, JIG_FRAME_X2, JIG_FRAME_X3, JIG1_ORIGIN, MAT_X0, MAT_Y0, FIX_A, FIX_T
from positions import TOOL_FRAME_X1, TOOL_FRAME_X2, TOOL_FRAME_X3, TOOL_ORIGIN


STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "jig_frame.json")
TOOL_STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "tool_frame.json")
CHECK_X = 100.0   # 확인용 지그 X축 위 점 mm


def register_jig():
    """지그 좌표계 번호 → 좌표계 ID, 이상이면 None.
    지난번 번호가 같은 값으로 등록돼 있고 원점·X축 위 점이 1mm 안에 맞으면 그 번호를 다시 쓰고, 아니면 새로 등록한다"""
    vals = {"x1": JIG_FRAME_X1, "x2": JIG_FRAME_X2, "x3": JIG_FRAME_X3, "origin": JIG1_ORIGIN}
    phi = math.atan2(JIG_FRAME_X2[1] - JIG_FRAME_X1[1], JIG_FRAME_X2[0] - JIG_FRAME_X1[0])
    want = [JIG1_ORIGIN[:3], [JIG1_ORIGIN[0] + CHECK_X * math.cos(phi), JIG1_ORIGIN[1] + CHECK_X * math.sin(phi), JIG1_ORIGIN[2]]]
    try:
        prev = json.load(open(STATE))
    except (OSError, ValueError):
        prev = {}
    jig = prev.get("id") if prev.get("values") == vals else None
    if isinstance(jig, int) and jig >= 101:
        got = [coord_transform(posx([x, 0, 0, 0, 0, 0]), jig, DR_BASE) for x in (0.0, CHECK_X)]
        if all(not isinstance(g, int) and max(abs(g[i] - w[i]) for i in range(3)) <= 1.0 for g, w in zip(got, want)):
            print(f"지그 좌표계 번호 다시 씀: {jig}")
            return jig
        print(f"지난 좌표계 번호 {jig}가 맞지 않음 → 새로 등록")
    jig = set_user_cart_coord(x1=posx(JIG_FRAME_X1), x2=posx(JIG_FRAME_X2), x3=posx(JIG_FRAME_X3), pos=posx(JIG1_ORIGIN))
    o = coord_transform(posx([0, 0, 0, 0, 0, 0]), jig, DR_BASE) if isinstance(jig, int) and jig >= 101 else -1
    if isinstance(o, int) or max(abs(o[i] - JIG1_ORIGIN[i]) for i in range(3)) > 1.0:
        print("중단: 지그 좌표계 등록 이상", jig, o if isinstance(o, int) else list(o[:3]))
        return None
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump({"id": jig, "values": vals}, open(STATE, "w"))
    print(f"지그 좌표계 새로 등록: {jig}")
    return jig


def register_tool_frame():
    """공구·자재 자리 좌표계 번호 → 좌표계 ID, 이상이면 None (2026-12-17 사용자: 공구 집을 자리 세 점으로 사용자 좌표계).
    register_jig와 같은 방식: 지난번 번호가 같은 값으로 등록돼 있고 확인 점이 1mm 안에 맞으면 그 번호를 다시 쓰고, 아니면 새로 등록한다.
    확인 점 = 원점, X축 위 100, Y축 위 100, Z축 위 100 (Z가 위를 향하는지까지 본다). 번호는 logs/tool_frame.json"""
    vals = {"x1": TOOL_FRAME_X1, "x2": TOOL_FRAME_X2, "x3": TOOL_FRAME_X3, "origin": TOOL_ORIGIN}
    phi = math.atan2(TOOL_FRAME_X2[1] - TOOL_FRAME_X1[1], TOOL_FRAME_X2[0] - TOOL_FRAME_X1[0])
    o = TOOL_ORIGIN
    pts = [[0.0, 0.0, 0.0], [CHECK_X, 0.0, 0.0], [0.0, CHECK_X, 0.0], [0.0, 0.0, CHECK_X]]
    want = [o[:3], [o[0] + CHECK_X * math.cos(phi), o[1] + CHECK_X * math.sin(phi), o[2]],
            [o[0] - CHECK_X * math.sin(phi), o[1] + CHECK_X * math.cos(phi), o[2]], [o[0], o[1], o[2] + CHECK_X]]
    try:
        prev = json.load(open(TOOL_STATE))
    except (OSError, ValueError):
        prev = {}
    tool = prev.get("id") if prev.get("values") == vals else None
    if isinstance(tool, int) and tool >= 101:
        got = [coord_transform(posx(p + [0, 0, 0]), tool, DR_BASE) for p in pts]
        if all(not isinstance(g, int) and max(abs(g[i] - w[i]) for i in range(3)) <= 1.0 for g, w in zip(got, want)):
            print(f"공구 좌표계 번호 다시 씀: {tool}")
            return tool
        print(f"지난 공구 좌표계 번호 {tool}가 맞지 않음 → 새로 등록")
    tool = set_user_cart_coord(x1=posx(TOOL_FRAME_X1), x2=posx(TOOL_FRAME_X2), x3=posx(TOOL_FRAME_X3), pos=posx(TOOL_ORIGIN))
    got = [coord_transform(posx(p + [0, 0, 0]), tool, DR_BASE) for p in pts] if isinstance(tool, int) and tool >= 101 else [-1]
    if any(isinstance(g, int) for g in got) or any(max(abs(g[i] - w[i]) for i in range(3)) > 1.0 for g, w in zip(got, want)):
        print("중단: 공구 좌표계 등록 이상", tool, [g if isinstance(g, int) else [round(v, 2) for v in g[:3]] for g in got])
        return None
    os.makedirs(os.path.dirname(TOOL_STATE), exist_ok=True)
    json.dump({"id": tool, "values": vals}, open(TOOL_STATE, "w"))
    print(f"공구 좌표계 새로 등록: {tool}")
    return tool


def jig_rotation():
    """지그 X축이 베이스 X축에서 돈 각 도(반시계 +)"""
    return math.degrees(math.atan2(JIG_FRAME_X2[1] - JIG_FRAME_X1[1], JIG_FRAME_X2[0] - JIG_FRAME_X1[0]))


def fix(x, y):
    """자재 좌표 → 보정 좌표 (x', y') = FIX_A·(x, y) + FIX_T (계산만, 제안 17-1)"""
    return (FIX_A[0][0] * x + FIX_A[0][1] * y + FIX_T[0], FIX_A[1][0] * x + FIX_A[1][1] * y + FIX_T[1])


def unfix(u, v):
    """보정 좌표 → 자재 좌표 (fix의 역, 계산만)"""
    det = FIX_A[0][0] * FIX_A[1][1] - FIX_A[0][1] * FIX_A[1][0]
    du, dv = u - FIX_T[0], v - FIX_T[1]
    return ((FIX_A[1][1] * du - FIX_A[0][1] * dv) / det, (-FIX_A[1][0] * du + FIX_A[0][0] * dv) / det)


def mat_to_base(jig, x, y, z):
    """자재 좌표 (x, y)와 지그 z → 베이스 posx (자세 0,0,0). 보정(fix)을 거친다"""
    u, v = fix(x, y)
    return coord_transform(posx([MAT_X0 + u, MAT_Y0 + v, z, 0, 0, 0]), jig, DR_BASE)


def base_to_mat(jig, p):
    """베이스 posx → [자재 x, 자재 y, 지그 z]. 보정을 되돌린다(unfix)"""
    q = coord_transform(posx(list(p)), DR_BASE, jig)
    x, y = unfix(q[0] - MAT_X0, q[1] - MAT_Y0)
    return [x, y, q[2]]
