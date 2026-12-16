"""매트 접촉: 힘을 보며 내리기(amovel + check_force_condition, 닿으면 move_stop).
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다."""
import time
from DSR_ROBOT2 import (get_current_posx, get_tool_force, change_operation_speed, movel, amovel, check_motion,
                        check_force_condition, wait, DR_BASE, DR_AXIS_Z, DR_MV_MOD_REL)
from DR_common2 import posx
from params import (APPROACH_H, MAX_DESCENT, APPROACH_VEL, CONTACT_N, HINT_ABOVE, HINT_DOWN_VEL, OP_SPEED, CUT_OP_SPEED,
                    MOVE_VEL, MOVE_ACC, END_TOL)
import frame
import record
import safety


def descend_until_force(target, vel, w, t0, mod=None):
    """target까지 amovel로 내리며 |Fz| >= CONTACT_N이면 Quick stop → "touched" / "none"(안 닿음) / "stop_failed"(정지 실패, 기다리지 않음).
    멈출 때까지 기다린다"""
    if mod is None:
        amovel(target, vel=vel, acc=vel * 4, ref=DR_BASE)
    else:
        amovel(target, vel=vel, acc=vel * 4, ref=DR_BASE, mod=mod)
    wait(0.05)
    touched = "none"
    while check_motion() != 0:
        p, _ = get_current_posx(DR_BASE)
        record.row(w, "approach", t0, p, get_tool_force(DR_BASE))
        if check_force_condition(DR_AXIS_Z, min=CONTACT_N, ref=DR_BASE) == 0:
            touched = "touched" if safety.quick_stop() else "stop_failed"
            break
    if touched == "stop_failed":
        return touched
    while check_motion() != 0:
        wait(0.01)
    return touched


def move_above(jig, x, y, z, ori):
    """자재 (x, y), 지그 z 위치로 공중 이동(위치 제어) → movel 결과"""
    b = frame.mat_to_base(jig, x, y, z)
    return movel(posx([b[0], b[1], b[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)


def find_mat(jig, x, y, ori, w, t0):
    """APPROACH_H에서 최대 MAX_DESCENT 내리며 접촉을 찾는다 → (결과, 매트 높이 지그 z)"""
    r = move_above(jig, x, y, APPROACH_H, ori)
    if r != 0:
        return f"approach_move_{r}", None
    t1 = time.monotonic()
    change_operation_speed(OP_SPEED)
    d = descend_until_force(posx([0, 0, -MAX_DESCENT, 0, 0, 0]), APPROACH_VEL, w, t0, mod=DR_MV_MOD_REL)
    if d == "stop_failed":
        return d, None
    touched = d == "touched"
    p, _ = get_current_posx(DR_BASE)
    record.row(w, "approach", t0, p, get_tool_force(DR_BASE), event="contact" if touched else "no_contact")
    q = frame.base_to_mat(jig, p)
    print(f"STAGE 하강: {'접촉' if touched else '접촉 없음'}, 지그 z {q[2]:.2f}, 자재 ({q[0]:.2f},{q[1]:.2f}), 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}, {time.monotonic() - t1:.1f}초")
    if not touched and q[2] > APPROACH_H - MAX_DESCENT + END_TOL:   # 안 닿았는데 하강 한계 전에 멈춤 = 밖에서 멈춤
        return "stopped_early", q[2]
    if not touched:
        return "no_contact", q[2]   # 닿으면 그 높이를 매트로 쓴다(높이 판정 없음)
    print(f"MAT_Z {q[2]:.2f}")
    return "ok", q[2]


def reuse_mat(jig, x, y, ori, zc, z1, w, t0):
    """앞 선의 매트 높이 zc를 다시 쓴다: 매트 + HINT_ABOVE까지 빠르게, 1패스 깊이 z1까지는 힘을 보며.
    닿으면 예상 못 한 접촉 → 결과 "unexpected_contact" """
    r = move_above(jig, x, y, zc + HINT_ABOVE, ori)
    if r != 0:
        return f"approach_move_{r}"
    t1 = time.monotonic()
    b = frame.mat_to_base(jig, x, y, z1)
    change_operation_speed(CUT_OP_SPEED)
    d = descend_until_force(posx([b[0], b[1], b[2]] + ori), HINT_DOWN_VEL, w, t0)
    if d == "stop_failed":
        return d
    result = "unexpected_contact" if d == "touched" else "ok"
    p, _ = get_current_posx(DR_BASE)
    if result == "ok" and abs(frame.base_to_mat(jig, p)[2] - z1) > END_TOL:   # 1패스 깊이까지 못 감 = 밖에서 멈춤
        result = "stopped_early"
    record.row(w, "approach", t0, p, get_tool_force(DR_BASE), event="hint_down" if result == "ok" else result)
    q = frame.base_to_mat(jig, p)
    print(f"STAGE 하강: 매트 높이 다시 씀(접촉 찾기 생략) 지그 z {zc:.2f}, 1패스 깊이 z {q[2]:.2f}까지 내림: {result}, 자재 ({q[0]:.2f},{q[1]:.2f}), 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}, {time.monotonic() - t1:.1f}초")
    if result == "ok":
        print(f"MAT_Z {zc:.2f} reused")
    return result
