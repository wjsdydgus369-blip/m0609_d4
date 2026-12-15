"""지그 좌표계 등록과 자재 좌표 ↔ 베이스 좌표 변환.
자재 좌표: 원점 = 자재 왼쪽 위, x 오른쪽 0~150, y 위 + (자재는 y -150~0), z = 지그 z(0 = 지그 윗면).
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다."""
import math
from DSR_ROBOT2 import set_user_cart_coord, coord_transform, DR_BASE
from DR_common2 import posx
from positions import JIG_FRAME_X1, JIG_FRAME_X2, JIG_FRAME_X3, JIG1_ORIGIN, MAT_X0, MAT_Y0


def register_jig():
    """지그 좌표계를 등록하고 원점이 1mm 안에 맞는지 확인 → 좌표계 ID, 이상이면 None"""
    jig = set_user_cart_coord(x1=posx(JIG_FRAME_X1), x2=posx(JIG_FRAME_X2), x3=posx(JIG_FRAME_X3), pos=posx(JIG1_ORIGIN))
    o = coord_transform(posx([0, 0, 0, 0, 0, 0]), jig, DR_BASE)
    if jig < 101 or max(abs(o[i] - JIG1_ORIGIN[i]) for i in range(3)) > 1.0:
        print("중단: 지그 좌표계 등록 이상", jig, list(o[:3]))
        return None
    return jig


def jig_rotation():
    """지그 X축이 베이스 X축에서 돈 각 도(반시계 +)"""
    return math.degrees(math.atan2(JIG_FRAME_X2[1] - JIG_FRAME_X1[1], JIG_FRAME_X2[0] - JIG_FRAME_X1[0]))


def mat_to_base(jig, x, y, z):
    """자재 좌표 (x, y)와 지그 z → 베이스 posx (자세 0,0,0)"""
    return coord_transform(posx([MAT_X0 + x, MAT_Y0 + y, z, 0, 0, 0]), jig, DR_BASE)


def base_to_mat(jig, p):
    """베이스 posx → [자재 x, 자재 y, 지그 z]"""
    q = coord_transform(posx(list(p)), DR_BASE, jig)
    return [q[0] - MAT_X0, q[1] - MAT_Y0, q[2]]
