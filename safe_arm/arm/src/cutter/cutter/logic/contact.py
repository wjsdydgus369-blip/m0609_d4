"""매트 접촉: 힘을 보며 내리기(amovel + check_force_condition, 닿으면 move_stop).
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다."""
import time
from DSR_ROBOT2 import (get_current_posx, get_tool_force, change_operation_speed, movel, amovel, check_motion,
                        check_force_condition, wait, DR_BASE, DR_AXIS_Z, DR_MV_MOD_REL)
from DR_common2 import posx
from params import (APPROACH_H, MAX_DESCENT, APPROACH_VEL, CONTACT_N, HINT_ABOVE, HINT_DOWN_VEL, OP_SPEED, CUT_OP_SPEED,
                    MOVE_VEL, MOVE_ACC, END_TOL, CONTACT_DN, PROBE_LIFT, SLOW_VEL, SLOW_DESCENT, RISE_N)
import frame
import record
import safety


STAT = {"gap": 0.0, "step": 0.0, "first_rise": False, "n": 0}   # 마지막 descend_until_force의 표본 틈(초)·표본 사이 가장 큰 z 이동(mm)·처음부터 닿아 있었나
FAST_STEP_MAX = 0.5        # 빠른 하강(약 3.5mm/s, 한 바퀴 0.2mm 안팎)에서 표본 사이 z가 평소의 3배·이 값보다 많이 움직였으면 = 답이 늦어 감시 없이 내려감 → 매트를 더 눌렀을 수 있음
SLOW_STEP_MAX = 0.2        # 천천히 다시(약 1mm/s, 한 바퀴 0.05mm 안팎)에서 평소의 3배·이 값보다 크면 그 높이를 믿지 않고 다시 찾는다
CONTACT_REPROBE = 2        # 그렇게 다시 찾는 횟수
REPROBE_EXTRA = 3.0        # 다시 찾을 때 PROBE_LIFT·SLOW_DESCENT에 더하는 mm (눌린 만큼 넉넉히 올림)


def descend_until_force(target, vel, w, t0, mod=None, fz0=None):
    """target까지 amovel로 내리며 접촉이면 Quick stop → (결과, 힘이 처음 오른 베이스 z 또는 None).
    결과 "touched" / "none"(안 닿음) / "stop_failed"(정지 실패, 기다리지 않음). 멈출 때까지 기다린다.
    접촉 = |Fz| >= CONTACT_N, 또는 fz0(내리기 직전 공중 fz)가 있으면 Fz - fz0 >= CONTACT_DN.
    힘이 처음 오른 z = Fz - fz0 >= RISE_N 이 처음 된 표본의 z (fz0가 있을 때만)"""
    if mod is None:
        amovel(target, vel=vel, acc=vel * 4, ref=DR_BASE)
    else:
        amovel(target, vel=vel, acc=vel * 4, ref=DR_BASE, mod=mod)
    wait(0.05)
    touched, z_rise = "none", None
    STAT.update(gap=0.0, step=0.0, steps=[], first_rise=False, n=0)
    tp = zp = None
    while check_motion() != 0:
        p, _ = get_current_posx(DR_BASE)
        f = get_tool_force(DR_BASE)
        tn = time.monotonic()   # 12-18: 표본 사이 가장 긴 틈(드라이버 답이 늦으면 그동안 감시 없이 내려가 매트를 눌러 높이가 틀림)
        if tp is not None:
            STAT["gap"] = max(STAT["gap"], tn - tp)
            STAT["steps"].append(abs(p[2] - zp))
        tp, zp = tn, p[2]
        STAT["n"] += 1
        record.row(w, "approach", t0, p, f)
        if fz0 is not None and z_rise is None and f[2] - fz0 >= RISE_N:
            z_rise = p[2]
            STAT["first_rise"] = STAT["n"] <= 2   # 내리기 시작하자마자 이미 힘이 올라 있음 = 처음부터 매트에 닿아 있었음
        if abs(f[2]) >= CONTACT_N or (fz0 is not None and f[2] - fz0 >= CONTACT_DN):
            touched = "touched" if safety.quick_stop() else "stop_failed"
            break
    st_ = sorted(STAT["steps"])
    # 표본 사이 이동이 평소(중앙값)의 3배를 넘고 기준 mm도 넘으면 = 그 사이 답이 늦어 감시 없이 내려감
    STAT["step"] = st_[-1] if len(st_) >= 3 and st_[-1] > 3 * st_[len(st_) // 2] else 0.0
    if touched == "stop_failed":
        return touched, z_rise
    while check_motion() != 0:
        wait(0.01)
    return touched, z_rise


def move_above(jig, x, y, z, ori):
    """자재 (x, y), 지그 z 위치로 공중 이동(위치 제어) → movel 결과"""
    b = frame.mat_to_base(jig, x, y, z)
    return movel(posx([b[0], b[1], b[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)


def find_mat(jig, x, y, ori, w, t0):
    """APPROACH_H에서 최대 MAX_DESCENT 내리며 접촉을 찾는다 → (결과, 매트 높이 지그 z)
    1) 공중 fz를 읽고 빠르게 내려 가볍게 닿으면(공중값 + CONTACT_DN) 멈춤 2) PROBE_LIFT 올렸다가
    3) 공중 fz를 다시 읽고 SLOW_VEL로 다시 내려 닿음 → 힘이 처음 RISE_N 오른 높이를 매트 높이로 (없으면 멈춘 높이)"""
    r = move_above(jig, x, y, APPROACH_H, ori)
    if r != 0:
        return f"approach_move_{r}", None
    t1 = time.monotonic()
    change_operation_speed(OP_SPEED)
    fz0 = sum(get_tool_force(DR_BASE)[2] for _ in range(5)) / 5   # 내리기 직전 공중 fz
    d, _ = descend_until_force(posx([0, 0, -MAX_DESCENT, 0, 0, 0]), APPROACH_VEL, w, t0, mod=DR_MV_MOD_REL, fz0=fz0)
    if d == "stop_failed":
        return d, None
    touched = d == "touched"
    z_rise = None
    fast_bad = touched and STAT["step"] > FAST_STEP_MAX   # 빠른 첫 접촉 중 답이 늦어 감시 없이 내려감 → 더 눌렸을 수 있음
    extra = REPROBE_EXTRA if fast_bad else 0.0
    if fast_bad:
        print(f"  접촉 찾기: 빠른 하강 중 표본 사이 {STAT['step']:.2f}mm 움직임(틈 {STAT['gap']:.2f}초, 기준 {FAST_STEP_MAX:g}mm) → 매트를 더 눌렀을 수 있어 {PROBE_LIFT + extra:g}mm 올려 천천히 다시", flush=True)
    z_first = None
    for attempt in range(CONTACT_REPROBE + 1 if touched else 0):
        if attempt == 0 or z_first is None:
            z_first = None if fast_bad else get_current_posx(DR_BASE)[0][2]   # 빠른 첫 접촉에서 멈춘 높이(베이스). 천천히 다시 찾을 때 처음 오른 표본이 없으면 이 높이를 쓴다
        r = movel(posx([0, 0, PROBE_LIFT + extra, 0, 0, 0]), vel=SLOW_VEL * 2, acc=SLOW_VEL * 8, ref=DR_BASE, mod=DR_MV_MOD_REL)
        if r != 0:
            return f"probe_lift_{r}", None
        wait(0.5)
        # 12-17 실기: 올린 직후 힘 값이 아직 돌아오는 중(−0.24 → 3N대)이라 이 값을 기준으로 삼으면 공중에서 "처음 오름"으로 잡힘(0.56mm 높게)
        # → 기준은 처음 내리기 전 공중값 fz0를 그대로 쓰고, fz1은 기록만 한다
        fz1 = sum(get_tool_force(DR_BASE)[2] for _ in range(5)) / 5
        d, z_rise = descend_until_force(posx([0, 0, -(SLOW_DESCENT + (extra + 0.7 if extra else 0.0)), 0, 0, 0]), SLOW_VEL, w, t0, mod=DR_MV_MOD_REL, fz0=fz0)
        if d == "stop_failed":
            return d, None
        touched = d == "touched"
        print(f"  접촉 찾기: 공중 fz {fz0:.2f}(기준) / 올린 직후 {fz1:.2f}N(기록만), 천천히 다시 내림 {'닿음' if touched else '안 닿음'}")
        if not touched:
            return "no_contact_slow", None
        bad = STAT["step"] > SLOW_STEP_MAX or STAT["first_rise"] or z_rise is None and z_first is None
        if not bad:
            break
        if attempt >= CONTACT_REPROBE:
            print(f"  접촉 찾기: {CONTACT_REPROBE + 1}번 해도 믿을 만한 높이를 못 얻음 → 마지막 값을 씀(매트 자국 확인)", flush=True)
            break
        extra = REPROBE_EXTRA
        print(f"  접촉 찾기: 다시 ({attempt + 1}/{CONTACT_REPROBE}) — 표본 사이 {STAT['step']:.2f}mm(기준 {SLOW_STEP_MAX:g}), 처음부터 닿음 {STAT['first_rise']} → {PROBE_LIFT + extra:g}mm 올려 천천히", flush=True)
    p, _ = get_current_posx(DR_BASE)
    record.row(w, "approach", t0, p, get_tool_force(DR_BASE), event="contact" if touched else "no_contact")
    q = frame.base_to_mat(jig, p)
    print(f"STAGE 하강: {'접촉' if touched else '접촉 없음'}, 지그 z {q[2]:.2f}, 자재 ({q[0]:.2f},{q[1]:.2f}), 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}, {time.monotonic() - t1:.1f}초")
    if not touched and q[2] > APPROACH_H - MAX_DESCENT + END_TOL:   # 안 닿았는데 하강 한계 전에 멈춤 = 밖에서 멈춤
        return "stopped_early", q[2]
    if not touched:
        return "no_contact", q[2]   # 닿으면 그 높이를 매트로 쓴다(높이 판정 없음)
    # 처음 오른 표본이 없으면(통신이 멈춰 표본을 놓침) 빠른 첫 접촉 높이를 쓴다 (멈춘 높이는 매트를 눌러 낮다)
    zb = z_rise if z_rise is not None else z_first if z_first is not None else p[2]
    zc = frame.base_to_mat(jig, list(p[:2]) + [zb] + list(p[3:]))[2]
    print(f"  매트 높이: {'힘이 처음 오른' if z_rise is not None else '처음 오른 표본 없음 → 빠른 첫 접촉'} 지그 z {zc:.2f} (멈춘 곳 {q[2]:.2f}, 더 눌린 {zc - q[2]:.2f}mm)")
    if zc - q[2] > 0.5:
        print(f"  주의: 멈춘 곳이 매트 높이보다 {zc - q[2]:.2f}mm 깊음 (통신 지연 의심) → 매트 자국 확인")
    print(f"MAT_Z {zc:.2f}")
    return "ok", zc


def reuse_mat(jig, x, y, ori, zc, z1, w, t0):
    """앞 선의 매트 높이 zc를 다시 쓴다: 매트 + HINT_ABOVE까지 빠르게, 1패스 깊이 z1까지는 힘을 보며.
    닿으면 예상 못 한 접촉 → 결과 "unexpected_contact" """
    r = move_above(jig, x, y, zc + HINT_ABOVE, ori)
    if r != 0:
        return f"approach_move_{r}"
    t1 = time.monotonic()
    b = frame.mat_to_base(jig, x, y, z1)
    change_operation_speed(CUT_OP_SPEED)
    d, _ = descend_until_force(posx([b[0], b[1], b[2]] + ori), HINT_DOWN_VEL, w, t0)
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
