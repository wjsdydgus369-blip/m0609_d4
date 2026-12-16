"""패스 하나: 자재 밖에서 깊이 zk로 내리고, 연장 끝점까지 끈다(amovel + 힘 감시, 한계면 move_stop).
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다."""
import math
import time
from DSR_ROBOT2 import (get_current_posx, get_tool_force, change_operation_speed, movel, amovel, check_motion,
                        check_force_condition, wait, DR_BASE, DR_AXIS_Z)
from DR_common2 import posx
from params import LIFT, SIDE_LIMIT, Z_LIMIT, MOVE_SPEED, CUT_OP_SPEED, MOVE_VEL, MOVE_ACC, DOWN_VEL, DOWN_ACC, END_TOL
import frame
import record
import safety


def depth(zc, k, passes, thick, mat_clear):
    """k번째 패스 깊이(지그 z). 마지막 패스 = 매트 높이 + mat_clear, 그 위를 passes로 고르게 나눈다"""
    return zc + mat_clear + (thick - mat_clear) * (passes - k) / passes


def run(jig, k, passes, zk, zt, path, ori, cut_vel, target_len, w, t0):
    """k번째 패스. path = (시작 x, y, 연장 끝 x, y) 자재 좌표, zt = 자재 윗면 지그 z
    → (결과("ok" 또는 중단 이유), 멈춘 곳 높이 - 목표 깊이 mm. 끌기 전에 끝났으면 None)"""
    xs, ys, xe, ye = path
    tk = time.monotonic()
    bs = frame.mat_to_base(jig, xs, ys, zk)   # 이번 패스 시작 (자재 밖, 깊이 zk)
    bc = frame.mat_to_base(jig, xe, ye, zk)   # 이번 패스 끝 (연장 끝점, 깊이 zk)
    change_operation_speed(MOVE_SPEED)
    r = 0
    if k > 1:   # 앞 패스 끝에서 올라온 뒤 공중으로 시작 위치 위로 돌아옴 (칼날 회전 없음)
        bu = frame.mat_to_base(jig, xs, ys, zt + LIFT)
        r = movel(posx([bu[0], bu[1], bu[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0:
        r = movel(posx([bs[0], bs[1], bs[2]] + ori), vel=DOWN_VEL, acc=DOWN_ACC, ref=DR_BASE)   # 자재 밖에서 이번 깊이로
    if r != 0:
        return f"pass{k}_move_{r}", None
    change_operation_speed(CUT_OP_SPEED)
    pc0, _ = get_current_posx(DR_BASE)
    ux, uy = bc[0] - pc0[0], bc[1] - pc0[1]
    un = math.hypot(ux, uy)
    ux, uy = ux / un, uy / un   # 베이스 기준 진행 방향 단위벡터 (힘 나누기용)
    fal = []
    fmax = [0.0, 0.0, 0.0]
    result = "ok"
    amovel(posx([bc[0], bc[1], bc[2]] + ori), vel=cut_vel, acc=cut_vel * 4, ref=DR_BASE)
    wait(0.05)
    while check_motion() != 0:
        p, _ = get_current_posx(DR_BASE)
        fo = get_tool_force(DR_BASE)
        fa, fs = fo[0] * ux + fo[1] * uy, -fo[0] * uy + fo[1] * ux   # 진행 방향 성분(+ = 진행 방향), 옆 성분
        fal.append(fa)
        record.row(w, "cut", t0, p, fo, round(fa, 3), round(fs, 3), k=k)
        fmax = [max(fmax[0], abs(fa)), max(fmax[1], abs(fs)), max(fmax[2], abs(fo[2]))]
        if math.hypot(fo[0], fo[1]) >= SIDE_LIMIT:   # 수평 힘 크기 (대각선이면 축별 검사는 약 56N까지 못 잡음)
            result = "side_force_limit"
        elif check_force_condition(DR_AXIS_Z, min=Z_LIMIT, ref=DR_BASE) == 0:
            result = "z_force_limit"
        if result != "ok":
            if not safety.quick_stop():
                return "stop_failed", None   # 정지 실패: 기다리지 않고 바로 끝낸다
            break
    while check_motion() != 0:
        wait(0.01)
    p, _ = get_current_posx(DR_BASE)
    q = frame.base_to_mat(jig, p)
    if result == "ok" and math.hypot(q[0] - xe, q[1] - ye) > END_TOL:   # 연장 끝점 전에 멈춤 = 밖에서 멈춤(웹 비상정지 등)
        result = "stopped_early"
    record.row(w, "cut", t0, p, get_tool_force(DR_BASE), event="cut_end" if result == "ok" else result, k=k)
    print(f"STAGE 패스 {k}/{passes}: {result}, 지그 z {zk:.2f} (윗면에서 {zt - zk:.2f}mm), 끈 거리 {math.dist(pc0[:3], p[:3]):.2f}mm (목표 {target_len:.2f}), 도착 자재 {[round(v, 2) for v in q]}, 연장 끝점과 차이 {math.hypot(q[0] - xe, q[1] - ye):.2f}mm, 진행 방향 힘 평균 {(sum(fal) / len(fal) if fal else 0):.1f} 최대 |{fmax[0]:.1f}|, 옆 최대 |{fmax[1]:.1f}|, |fz| 최대 {fmax[2]:.1f} N, {time.monotonic() - tk:.1f}초")
    if result == "ok" and k < passes:   # 끝점에서 바로 위로
        change_operation_speed(MOVE_SPEED)
        be = frame.mat_to_base(jig, xe, ye, zt + LIFT)
        r = movel(posx([be[0], be[1], be[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if r != 0:
            result = f"pass{k}_lift_{r}"
    return result, q[2] - zk
