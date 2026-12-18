"""자동 공정 단계 실행 (2026-12-18 auto_process.py 모듈화). 단계 종류마다 함수 하나, 결과는 "ok" 또는 실패 이유 문자열.
DSR_ROBOT2 함수만 사용. raw 서비스는 승인된 move_stop만(safety.quick_stop). 요청 시간 제한은 safety.watch(connect에서 켬)가 모든 요청에 건다.
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다.

ctx (types.SimpleNamespace): jig(지그 좌표계 ID), MAT_NAME, OPT, CUT_VEL_OPT, LOGIC(이 폴더), LOGS(로그 폴더),
  STACK_Z(놓는 자리별 지난번 닿은 베이스 z, 이번 실행 안에서만), STAY(그 자리에 멈춰 둠 → 끝에 올리지 않음)"""
import math
import os
import subprocess
import sys
import time

from DSR_ROBOT2 import (wait, get_tcp, set_tcp, get_tool, set_tool, get_robot_state, get_robot_mode, set_robot_mode,
                        get_current_posx, get_current_posj, get_tool_force, movel, movej, amovel, check_motion, set_digital_output, get_digital_output,
                        task_compliance_ctrl, release_compliance_ctrl, DR_BASE, ON, OFF, ROBOT_MODE_MANUAL, ROBOT_MODE_AUTONOMOUS)
from DR_common2 import posx, posj
import materials
import safety
import frame
from params import (PAD_GRAB_EXTRA_LIFT, AIR_Z, MOVE_VEL, MOVE_ACC, TOOL_NAME, PAD_MIN_Z, PAD_CHUNK,
                    PAD_DOWN_VEL, PAD_CONTACT_DN, PAD_FORCE_MAX, PAD_SIDE_MAX, PLACE_STACK_ABOVE,
                    DO_CLOSE, DO_OPEN, GRIP_PULSE_S, TOOL_ABOVE, TOOL_VEL, TOOL_ACC, TOOL_SETTLE_S, APPROACH_ABOVE,
                    PAD_PUT_SOFT_Z, PAD_PUT_VEL, PAD_PUT_ACC, PAD_PUT_STX,
                    J6_LIMIT, J6_TURN_VEL, J6_TURN_ACC, PAD_STOP_SETTLE_S, PAD_STOP_FZ_MAX, HOME_J_VEL, HOME_J_ACC, HOME_J_TOL)


def run(step, ctx):
    """단계 하나: 움직이는 단계면 먼저 6축 범위를 맞춘 뒤 종류별 함수 → "ok" 또는 실패 이유"""
    kind = step[0]
    if kind in ("tool", "touch", "cut"):
        r = j6_guard(step, ctx)
        if r != "ok":
            return r
    return RUN[kind](step, ctx)


def j6_guard(step, ctx):
    """6축 범위(사용자 12-17): movel은 자세를 가까운 쪽으로 돌리고, 자세가 같아도 1축이 돌면 6축이 같이 돈다 → 이 단계 좌표로 가면 J6가 얼마가 될지 먼저 계산한다.
    공구가 아래를 볼 때(B ≈ ±180) J1 − J6 ≈ A − C (12-17 실측 3곳 1도 안). J1 ≈ atan2(y, x).
    ±J6_LIMIT을 넘으면 공중(AIR_Z)에서 6축만 반대 방향으로 먼저 돌려 목표 자세를 맞춘다 → 뒤의 movel은 자세 변화 없이 J6가 범위 안에 남는다"""
    kind, NAME = step[0], step[1]
    if kind == "tool":
        TO = list(step[2][3:])
        PTS = [step[2][:2]] + ([[step[2][0] + step[4][0], step[2][1] + step[4][1]]] if len(step) > 4 and step[4] else [])
    elif kind == "cut":   # line_cut은 지금 자세 그대로 선 시작점 위로 간다(칼날 회전은 line_cut이 ±J6_LIMIT 안에서 고름) → 시작점까지만 본다
        TO, PTS = None, [frame.mat_to_base(ctx.jig, step[2][0], -step[2][1], 0.0)[:2]]
    else:
        TO, PTS = step[5].get("ori"), [[step[2], step[3]]]
    r = safety.lift_to_air()
    p, _ = get_current_posx(DR_BASE)
    j = get_current_posj()
    TO = list(TO) if TO else list(p[3:])
    d_ori = ((TO[0] - TO[2]) - (p[3] - p[5]) + 180.0) % 360.0 - 180.0
    J6S = [j[5] + (math.degrees(math.atan2(ty, tx) - math.atan2(p[1], p[0])) + 180.0) % 360.0 - 180.0 - d_ori for tx, ty in PTS]
    j6 = max(J6S, key=abs)
    if r == 0 and abs(j6) > J6_LIMIT:
        turn = -d_ori - (360.0 if j6 > 0 else -360.0)   # 가까운 쪽 대신 반대쪽으로 돈다
        print(f"  6축 범위: 지금 J6 {j[5]:.1f}, 이 단계로 가면 J6 {j6:.1f} → ±{J6_LIMIT:g} 밖. 공중에서 6축 {turn:+.1f}도 먼저 돌림 → 단계 뒤 J6 약 {j6 - (360.0 if j6 > 0 else -360.0):.1f}", flush=True)
        r = movej(posj(j[:5] + [j[5] + turn]), vel=J6_TURN_VEL, acc=J6_TURN_ACC)
        jn = get_current_posj()
        if r != 0 or abs(jn[5] - (j[5] + turn)) > 1.0:
            print(f"  6축 돌리기 실패 {r}: J6 {jn[5]:.1f} (목표 {j[5] + turn:.1f})")
            return f"{NAME}_j6turn_{r}"
    elif r != 0:
        return f"{NAME}_lift_{r}"
    return "ok"


def home(step, ctx):
    """공중으로 올린 뒤 관절 이동으로 천천히 홈 (home.py와 같은 값)"""
    NAME = step[1]
    print(f"STAGE {NAME}: 관절 {step[2]} (positions.HOME_POSJ), {HOME_J_VEL}도/s", flush=True)
    r = safety.lift_to_air()
    if r == 0:
        r = movej(posj(step[2]), vel=HOME_J_VEL, acc=HOME_J_ACC)
    jn = get_current_posj()
    off = max(abs(jn[i] - step[2][i]) for i in range(6))
    print(f"  홈 이동 {r}: 관절 {[round(v, 2) for v in jn]}, 가장 큰 차이 {off:.2f}도")
    if r != 0 or off > HOME_J_TOL:
        return f"home_{r}_off{off:.1f}"
    return "ok"


def _child(cmd, log_path, cwd=None):
    """스크립트를 따로 실행하며 출력을 그대로 보이고 로그 파일에도 남긴다 → (종료 코드, PID)"""
    with open(log_path, "w") as lf:
        child = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=cwd)
        for out in child.stdout:
            lf.write(out); lf.flush()
            print(out, end="", flush=True)
        return child.wait(), child.pid


def cut(step, ctx):
    """line_cut.py로 선 하나. 묶음 이름이 없으면 실행마다 스스로 만든다 → 둘째 선부터 앞 선 매트 높이를 다시 씀(접촉 다시 안 찾음)"""
    NAME, l = step[1], step[2]
    lid = int(l[4]) if len(l) > 4 else None
    print(f"STAGE {NAME}: ({l[0]:g},{l[1]:g})→({l[2]:g},{l[3]:g})", flush=True)
    os.makedirs(ctx.LOGS, exist_ok=True)
    lpath = os.path.join(ctx.LOGS, f"auto_line_{os.getpid()}_{lid if lid is not None else NAME.split()[1].replace('/', 'of')}.log")
    cmd = [sys.executable, "-u", os.path.join(ctx.LOGIC, "line_cut.py")] + [str(v) for v in l[:4]] + ["--hmi", f"--material={ctx.MAT_NAME}"] + ctx.CUT_VEL_OPT \
        + [f"--batch={ctx.OPT.get('batch') or 'auto_' + str(os.getpid())}"]
    print(f"LINE_START {lid}", flush=True)
    rc, pid = _child(cmd, lpath)
    print(f"LINE_RESULT {lid} {rc} {pid} {lpath}", flush=True)   # 웹 기록용: 선 번호, 종료 코드, line_cut PID(CSV 찾기), 선 로그
    return "ok" if rc == 0 else f"cut_{rc}"


def grip(step, ctx):
    """material_grip.py를 따로 실행(빈 손 확인·TCP·지그 좌표계는 그 스크립트가 함). 로그는 logs/auto_grip_<PID>.log"""
    NAME = step[1]
    print(f"STAGE {NAME}: {os.path.basename(step[2])}", flush=True)
    os.makedirs(ctx.LOGS, exist_ok=True)
    gpath = os.path.join(ctx.LOGS, f"auto_grip_{os.getpid()}.log")
    rc, _ = _child([sys.executable, "-u", step[2]], gpath, cwd=ctx.LOGS)
    print(f"  {NAME} 종료 {rc}, 로그 {gpath}", flush=True)
    return "ok" if rc == 0 else f"grip_{rc}"


def tcp(step, ctx):
    """TCP·공구 무게 바꾸기: 수동 모드에서 set_tool·set_tcp → 자동 모드 (자동 모드에서는 −1, 12-17 확인)"""
    NAME = step[1]
    if get_tcp() != step[2]:
        if get_robot_state() != 1:
            return f"tcp_state_{get_robot_state()}"
        set_robot_mode(ROBOT_MODE_MANUAL)
        wait(0.5)
        set_tool(TOOL_NAME)
        r = set_tcp(step[2])
        set_robot_mode(ROBOT_MODE_AUTONOMOUS)
        wait(0.5)
        print(f"  {NAME}: set_tcp({step[2]!r}) {r}, 지금 TCP {get_tcp()!r}, 공구 {get_tool()!r}, robot_mode {get_robot_mode()}")
    if get_tcp() != step[2] or get_robot_mode() != ROBOT_MODE_AUTONOMOUS:
        return f"tcp_{step[2]}"
    return "ok"


def tool(step, ctx):
    """툴 체인지(사용자 12-17): 보관 자리 위 TOOL_ABOVE → 곧게 내림 → 그리퍼 열기(내려놓기)/닫기(집기) → 출력 확인 → 올림.
    보관 자리는 그 자리 공구의 TCP로 찍은 좌표 (TCP는 앞 tcp 단계가 바꿈)"""
    NAME, STORE, DO = step[1], step[2], step[3]
    SIDE = step[4] if len(step) > 4 else None   # 거치는 점 [dx, dy]: 긴 공구(흡착 그리퍼)를 쥔 채 보관 자리로 들어오거나 나갈 때
    print(f"STAGE 툴 체인지: {NAME} 자리 {[round(v, 2) for v in STORE]}" + (f", 거치는 점 x{SIDE[0]:+g} y{SIDE[1]:+g}" if SIDE else ""), flush=True)
    above = list(STORE[:2]) + [STORE[2] + TOOL_ABOVE] + list(STORE[3:])
    via = [STORE[0] + SIDE[0], STORE[1] + SIDE[1], above[2]] + list(STORE[3:]) if SIDE else None
    r = safety.lift_to_air()
    # 들어올 때 분기(사용자 12-17 16:0x): 흡착 그리퍼를 쥐고 있을 때(놓기)만 거치는 점(positions.PAD_STORE_SIDE)으로 들어와 x를 맞춘 뒤 내린다.
    #   손이 비었을 때(집기)는 거치지 않고 바로 좌표 위로 가서 내려가 집는다. 집어서 나갈 때는 아래에서 그대로 50mm 올린 뒤 거치는 점을 거친다
    if r == 0 and via and DO == DO_OPEN:
        r = movel(posx(via[:2] + [max(AIR_Z, above[2])] + via[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if r == 0:
            r = movel(posx(via), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        if r == 0:
            r = movel(posx(above), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
    elif r == 0:
        r = movel(posx(list(STORE[:2]) + [max(AIR_Z, above[2])] + list(STORE[3:])), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0:
        r = movel(posx(above), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0 and DO == DO_CLOSE:   # 집기 전에 그리퍼를 연다(출력이 꺼져 있어 실제로 닫혀 있을 수 있음) — 공구 위 50mm에서
        o1, o2 = set_digital_output(DO_CLOSE, OFF), set_digital_output(DO_OPEN, ON)
        wait(GRIP_PULSE_S)
        print(f"  집기 전 그리퍼 열기: 출력 {DO_CLOSE}번 OFF {o1}, {DO_OPEN}번 ON {o2} → 읽은 값 {get_digital_output(DO_CLOSE)}/{get_digital_output(DO_OPEN)}")
    COMP = False   # 순응 제어를 켰는지
    if r == 0 and SIDE and DO == DO_OPEN:   # 흡착 그리퍼 내려놓기(사용자 12-17): 자리 위 PAD_PUT_SOFT_Z까지 위치 제어 → 순응 제어를 켜고 천천히 내려놓는다
        r = movel(posx(list(STORE[:2]) + [STORE[2] + PAD_PUT_SOFT_Z] + list(STORE[3:])), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
        if r == 0:
            rc = task_compliance_ctrl(stx=PAD_PUT_STX, time=0)
            COMP = rc == 0
            wait(0.5)
            print(f"  내려놓기: 자리 위 {PAD_PUT_SOFT_Z:g}mm에서 순응 제어 켬 {rc} (강성 {PAD_PUT_STX}), {PAD_PUT_VEL[0]:g}mm/s로 내림")
            if not COMP:
                return f"{NAME}_compliance_{rc}"
            r = movel(posx(list(STORE)), vel=PAD_PUT_VEL, acc=PAD_PUT_ACC, ref=DR_BASE)
            p, _ = get_current_posx(DR_BASE)
            print(f"  내려놓기 끝 {r}: 실제 z {p[2]:.2f} (자리 {STORE[2]:.2f}, 차이 {p[2] - STORE[2]:+.2f}mm), 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}")
    elif r == 0:
        r = movel(posx(list(STORE)), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
    if r != 0:
        if COMP:
            print(f"  순응 해제 {release_compliance_ctrl()}")
        return f"{NAME}_move_{r}"
    OTHER = DO_OPEN if DO == DO_CLOSE else DO_CLOSE
    r1 = set_digital_output(OTHER, OFF)   # 출력은 켠 채로 둔다(팀 예제 rokey1/grip_test.py와 같은 방식) → 다음 실행이 열림·닫힘을 읽는다
    r2 = set_digital_output(DO, ON)
    wait(GRIP_PULSE_S)
    wait(TOOL_SETTLE_S)
    if COMP:   # 그리퍼를 연 뒤 순응 제어를 끄고(위치 제어로) 올린다
        print(f"  순응 해제 {release_compliance_ctrl()}")
    g1, g2 = get_digital_output(DO), get_digital_output(OTHER)
    print(f"  그리퍼 {'열기' if DO == DO_OPEN else '닫기'}: 출력 {OTHER}번 OFF {r1}, {DO}번 ON {r2} → 읽은 값 {DO}번 {g1}, {OTHER}번 {g2}")
    if g1 != 1 or g2 != 0:
        return f"{NAME}_grip_output"
    r = movel(posx(above), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
    if r == 0 and via and DO == DO_CLOSE:   # 쥔 채 나감(집기): 50mm 올린 뒤 거치는 점으로 → 그 다음에 다른 좌표로 (사용자 12-17)
        r = movel(posx(via), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
    if r == 0 and SIDE and DO == DO_CLOSE:   # 12-18 사용자: 흡착 그리퍼를 집은 뒤 z로 50mm 더 올렸다가 재단한 조각을 집으러 간다
        r = movel(posx(list(above[:2]) + [above[2] + PAD_GRAB_EXTRA_LIFT] + list(above[3:])), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
        print(f"  흡착 그리퍼 쥐고 {PAD_GRAB_EXTRA_LIFT:g}mm 더 올림 {r}: z {get_current_posx(DR_BASE)[0][2]:.2f}", flush=True)
    if r != 0:
        return f"{NAME}_lift_{r}"
    return "ok"


def _descend(bx, by, z, z_low, ORI, base):
    """PAD_CHUNK mm씩 amovel로 내리며 힘을 본다 → "touched" / "force_limit" / "stop_failed" / "none"(z_low까지 안 닿음)"""
    touched = "none"
    while touched == "none" and z > z_low + 0.01:
        z = max(z - PAD_CHUNK, z_low)
        amovel(posx([bx, by, z] + ORI), vel=PAD_DOWN_VEL, acc=PAD_DOWN_VEL * 4, ref=DR_BASE)
        wait(0.05)
        while check_motion() != 0:
            f = get_tool_force(DR_BASE)
            dz, side = f[2] - base[2], math.hypot(f[0] - base[0], f[1] - base[1])
            if dz >= PAD_CONTACT_DN:
                touched = "touched"
            elif abs(dz) >= PAD_FORCE_MAX or side >= PAD_SIDE_MAX:
                touched = "force_limit"
            if touched != "none":
                if not safety.quick_stop():
                    touched = _after_stop_failed(base, touched)
                break
        if touched == "stop_failed":
            break
        while check_motion() != 0:
            wait(0.01)
    return touched


def _after_stop_failed(base, touched):
    """move_stop 응답 없음(12-17 여러 번). 한 번에 PAD_CHUNK mm까지만 명령했으므로 곧 스스로 멈춘다 (사용자 12-17 18:1x)
    → 동작이 끝나기를 기다린 뒤 힘을 다시 본다. 끝났고 힘이 한계 안이면 그대로 이어가고, 아니면 중단"""
    tw = time.monotonic()
    while check_motion() != 0 and time.monotonic() - tw < PAD_STOP_SETTLE_S:
        wait(0.02)
    moving = check_motion() != 0
    f = get_tool_force(DR_BASE)
    dz, side = f[2] - base[2], math.hypot(f[0] - base[0], f[1] - base[1])
    print(f"  move_stop 응답 없음 → 남은 동작 {'안 끝남' if moving else '끝남'} ({time.monotonic() - tw:.1f}초), 힘 변화 수직 {dz:.1f}N 수평 {side:.1f}N")
    if moving:
        return "stop_failed"
    if abs(dz) >= PAD_STOP_FZ_MAX or side >= PAD_SIDE_MAX:   # 남은 거리를 더 누른 만큼 수직 힘은 PAD_STOP_FZ_MAX까지 본다
        return "force_limit"
    return touched


def touch(step, ctx):
    """접촉 찾기로 내려 닿고 기다린 뒤 올림 (pick_place.py와 같은 방식). 조각 놓는 자리(stack)는 순응 제어로 내려가 닿은 z를 기억"""
    NAME, bx, by, hold, O = step[1], step[2], step[3], step[4], step[5]
    ori_set = O.get("ori")                               # 정한 자세(공구 자리), 없으면 지금 자세
    surf = O["surf"]                                     # 닿을 것으로 보는 높이
    z_above = surf + APPROACH_ABOVE                      # 50mm 위에서 곧게 내려간다(사용자)
    z_start = min(surf + O["start"], z_above)            # 여기까지는 빠르게, 아래는 접촉 찾기
    FLOOR = O.get("floor")                               # 멈출 높이: 있으면 거기까지만 내리고 안 닿아도 정상, 없으면 PAD_MIN_Z까지 안 닿으면 중단
    z_low = PAD_MIN_Z if FLOOR is None else FLOOR
    STK = O.get("stack")                                 # 조각 놓는 자리(쌓임, 사용자 12-18): 순응 제어로 내려가 닿은 z를 기억
    thick = materials.MATERIALS[ctx.MAT_NAME]["thick"]
    if STK and STK in ctx.STACK_Z:   # 앞 조각이 닿은 z + 소재 두께(그만큼 쌓임) + PLACE_STACK_ABOVE에서 시작
        z_start = ctx.STACK_Z[STK] + thick + PLACE_STACK_ABOVE
        z_above = max(z_above, z_start)
        print(f"  쌓인 자리: 지난번 닿은 z {ctx.STACK_Z[STK]:.2f} + 두께 {thick:g} + {PLACE_STACK_ABOVE:g} → z {z_start:.2f}부터 순응 제어로 내림", flush=True)
    if O.get("nosense"):   # 멈출 높이가 접근 높이보다 높으면 더 내려갔다가 올라오지 않게 맞춘다
        z_above, z_start = max(z_above, FLOOR), max(z_start, FLOOR)
    ts = time.monotonic()
    print(f"STAGE {NAME}: 베이스 ({bx:.2f},{by:.2f})", flush=True)
    p, _ = get_current_posx(DR_BASE)
    if abs(abs(p[4]) - 180.0) > 5.0:
        return f"tool_not_down_B{p[4]:.1f}"
    ORI = list(ori_set) if ori_set else list(p[3:])
    r = safety.lift_to_air()
    if r == 0:
        # 지금 높이가 더 높으면(흡착 그리퍼를 집고 더 올린 뒤) 그 높이 그대로 조각 위로 간다 (12-18)
        r = movel(posx([bx, by, max(AIR_Z, z_above, get_current_posx(DR_BASE)[0][2])] + ORI), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0:
        r = movel(posx([bx, by, z_above] + ORI), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0 and z_start < z_above:
        r = movel(posx([bx, by, z_start] + ORI), vel=TOOL_VEL, acc=TOOL_ACC, ref=DR_BASE)
    if r != 0:
        return f"{NAME}_move_{r}"
    if STK:   # 순응 제어를 켠 뒤 공중 힘을 잰다 (켤 때 힘 값이 바뀔 수 있음)
        rc = task_compliance_ctrl(stx=PAD_PUT_STX, time=0)
        print(f"  순응 제어 켬 {rc} (강성 {PAD_PUT_STX}), 닿을 때까지 {PAD_DOWN_VEL}mm/s로 {PAD_CHUNK:g}mm씩", flush=True)
        if rc != 0:
            release_compliance_ctrl()
            return f"{NAME}_compliance_{rc}"
    wait(0.3)
    base = [0.0, 0.0, 0.0]   # 공중 힘 평균 (기준)
    for _ in range(5):
        f = get_tool_force(DR_BASE)
        base = [base[i] + f[i] / 5 for i in range(3)]
        wait(0.02)
    z = z_start
    if O.get("nosense"):   # 접촉을 찾지 않고 멈출 높이(FLOOR)까지 위치 제어로만 내려 멈춘다 (사용자 12-17: 지그 위에서 멈추면 사람이 손으로 넣음)
        if z_start - FLOOR > 0.01:
            r = movel(posx([bx, by, FLOOR] + ORI), vel=PAD_DOWN_VEL, acc=PAD_DOWN_VEL * 4, ref=DR_BASE)
        if r != 0:
            return f"{NAME}_move_{r}"
        z = FLOOR
    touched = _descend(bx, by, z, z_low, ORI, base)
    if touched == "stop_failed":
        return "stop_failed"   # 정지 실패면 순응 제어도 건드리지 않고 그대로 (끝에서도 움직이지 않음)
    q, _ = get_current_posx(DR_BASE)
    if STK and touched == "touched":
        ctx.STACK_Z[STK] = q[2]
        print(f"  닿은 z 기억: {STK} 자리 {q[2]:.2f} → 다음 조각은 z {q[2] + thick + PLACE_STACK_ABOVE:.2f}부터", flush=True)
    f = get_tool_force(DR_BASE)
    reached = touched == "none" and FLOOR is not None    # 닿지 않고 멈출 높이까지 옴
    print(f"  {'접촉' if touched == 'touched' else '중단 ' + touched if touched != 'none' else '멈출 높이까지 옴(안 닿음)' if reached else '안 닿음'}, "
          f"베이스 z {q[2]:.2f}" + (f"(멈출 높이 {FLOOR:.2f})" if FLOOR is not None else "") + f", 힘 변화 {round(f[2] - base[2], 1)}N 수평 {math.hypot(f[0] - base[0], f[1] - base[1]):.1f}N, {time.monotonic() - ts:.1f}초")
    if touched == "touched" and not O.get("touch_ok", True):
        return f"{NAME}_touched_z{q[2]:.2f}"   # 닿으면 안 되는 자리(공구 자리 확인)에서 닿음 → 올리고 끝
    if touched != "touched" and not reached:
        return f"{NAME}_{'no_contact' if touched == 'none' else touched}"
    wait(hold)   # 조각 집기 · 놓기 기다림 (기다리기만, 그리퍼 출력은 건드리지 않음)
    if STK:
        print(f"  순응 해제 {release_compliance_ctrl()}", flush=True)
    if O.get("stay"):
        ctx.STAY = True   # 그 자리에 둔다(올리지 않음) → 사람이 눈으로 확인
        print(f"  이 자리에 멈춰 둠: 베이스 {[round(v, 2) for v in q]}")
        return "ok"
    r = safety.lift_to_air()
    if r != 0:
        return f"{NAME}_lift_{r}"
    return "ok"


def after_failure(step, result):
    """실패한 단계 정리: 조각 놓기(순응 제어 켠 채)에서 실패했으면 순응 제어를 푼다 (정지 실패면 건드리지 않음)"""
    if step[0] == "touch" and step[5].get("stack") and result != "stop_failed":
        print(f"  순응 해제 {release_compliance_ctrl()}", flush=True)


RUN = {"home": home, "cut": cut, "grip": grip, "tcp": tcp, "tool": tool, "touch": touch}
