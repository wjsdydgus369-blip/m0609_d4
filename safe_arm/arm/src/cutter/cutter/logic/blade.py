"""칼날 방향: 계산(로봇 호출 없음)과 공중 회전(movel).
칼날 방향 = 위에서 본 공구 방향, 기준 자세 HOME_J에서 0도, 시계 방향 +.  ZYZ(a, b, c)에서 위에서 본 각:
  yaw = atan2(sin a·cos b·cos c + cos a·sin c, cos a·cos b·cos c − sin a·sin c)
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다."""
import math
from DSR_ROBOT2 import get_current_posx, get_current_posj, fkin, movel, DR_BASE
from DR_common2 import posx, posj
from params import HOME_J, MIN_DOWN, J6_LIMIT, MOVE_VEL, MOVE_ACC, ROT_TOL
import frame


def wrap180(deg):
    """각을 -180 ~ 180으로"""
    return (deg + 180.0) % 360.0 - 180.0


def top_yaw(a, b, c):
    """ZYZ 자세(도) → 위에서 본 공구 방향(도)"""
    a, b, c = (math.radians(v) for v in (a, b, c))
    return math.degrees(math.atan2(math.sin(a) * math.cos(b) * math.cos(c) + math.cos(a) * math.sin(c),
                                   math.cos(a) * math.cos(b) * math.cos(c) - math.sin(a) * math.sin(c)))


def home_yaw():
    """기준 자세 HOME_J의 위에서 본 방향(fkin) → 도, 실패면 None"""
    hk = fkin(posj(HOME_J), DR_BASE)
    if isinstance(hk, int):
        return None
    return top_yaw(*hk[3:6])


def blade_angle(p, h_yaw):
    """현재 posx → 칼날 방향(도). 칼이 MIN_DOWN보다 누우면 None"""
    if -math.cos(math.radians(p[4])) < MIN_DOWN:
        return None
    return -wrap180(top_yaw(*p[3:6]) - h_yaw)


def line_angle(x1, y1, x2, y2):
    """자재 좌표의 선 (x1,y1)→(x2,y2)에 맞는 칼날 방향(도, ↓=0, 시계 +)"""
    return math.degrees(math.atan2(x2 - x1, y2 - y1)) - frame.jig_rotation()


def choose_rotation(rot0, j6):
    """같은 칼날 방향이 되는 rot0, rot0−360, rot0+360 중 돌린 뒤 J6가 ±J6_LIMIT 안인 것만 남기고
    회전량이 작은 것 → (거의 같으면) J6가 0에 가까워지는 것. 늘 한 방향만 고르면 J6가 쌓여 한계를 넘는다 → 도, 없으면 None"""
    cands = sorted((round(abs(c)), abs(j6 + c), c) for c in (rot0, rot0 - 360.0, rot0 + 360.0) if abs(j6 + c) <= J6_LIMIT)
    return cands[0][2] if cands else None


def rotate_to(target, h_yaw):
    """공중에서 칼날을 target 방향으로 돌리고 ROT_TOL 안인지 확인 → 자세 [a, b, c], 실패면 None"""
    p, _ = get_current_posx(DR_BASE)
    j = get_current_posj()
    now = blade_angle(p, h_yaw)
    if now is None:
        print("중단: 칼날 방향을 계산할 수 없음(칼이 누움)")
        return None
    rot0 = wrap180(target - now)
    rot = choose_rotation(rot0, j[5])
    if rot is None:
        print(f"중단: 어느 방향으로 돌려도 6축 한계를 넘음 (J6 {j[5]:.1f}, 돌릴 양 {rot0:+.1f})")
        return None
    print(f"STAGE 회전: 지금 {now:.1f}도 → 목표 {target:.1f}도, 돌릴 양 {rot:+.1f}도 (C {p[5]:.2f} → {p[5] + rot:.2f}, J6 {j[5]:.1f} → {j[5] + rot:.1f})")
    print("  방향 후보 " + ", ".join(f"{c:+.1f}(J6 {j[5] + c:.1f}{'' if abs(j[5] + c) <= J6_LIMIT else ' 한계 밖'})" for c in (rot0, rot0 - 360.0, rot0 + 360.0)) + f" → {rot:+.1f} 선택")
    r = 0
    if abs(rot) >= 1.0:
        r = movel(posx(list(p[:5]) + [p[5] + rot]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    p, _ = get_current_posx(DR_BASE)
    j = get_current_posj()
    now = blade_angle(p, h_yaw)
    err = None if now is None else wrap180(target - now)
    print(f"  회전 movel {r}: 방향 {now if now is None else round(now, 2)}도, 목표와 차이 {err if err is None else round(err, 2)}도, J6 {j[5]:.1f}")
    if r != 0 or err is None or abs(err) > ROT_TOL:
        print("중단: 회전 뒤 방향이 목표와 1도 넘게 다름 → 내려가지 않음")
        return None
    return list(p[3:])
