"""가짜 DSR_ROBOT2 (safe_arm/arm/sim, 2026-12-18): 위치·힘을 흉내 내는 M0609. 실제 로봇·ROS 없이 스크립트 흐름을 시험한다.

실제 DSR_ROBOT2와 같이 함수마다 client.call_async → rclpy.spin_until_future_complete(시간 제한 없음)를 쓴다
→ dsr_guard(요청 시간 제한)가 실제와 같은 길로 시험된다.
흉내 내는 것: 위치(이동 시간 동안 이어짐), 6축, 사용자 좌표계(수평 지그), TCP·공구 이름·모드, 그리퍼 출력,
  힘(매트·자재 눌림 Fz, 자재 안 끌기 저항 F = k·깊이^a), move_stop, 순응 제어 켬/끔.
흉내 내지 않는 것: 역기구학·충돌·실제 힘 잡음·칼날 휨·자재 밀림. 결과의 "통과"는 흐름이 맞다는 뜻이지 실기 확인이 아님.
상태는 SIM_STATE 파일(기본 /tmp/m0609_sim_state.json)에 남아 다음 스크립트(auto_process → line_cut)로 이어진다.
환경 변수: sim/README.md"""
import json
import math
import os
import random
import time

import rclpy
import DR_init
from DR_common2 import posx, posj
from dsr_msgs2.srv import (GetRobotState, GetCurrentTcp, GetCurrentPosx, GetCurrentPosj, SetUserCartCoord2, CoordTransform, Fkin, Ikin,
                           ChangeOperationSpeed, MoveLine, MoveJoint, CheckMotion, CheckForceCondition, GetToolForce, GetCurrentTool,
                           SetCurrentTool, SetCurrentTcp, GetRobotMode, SetRobotMode, GetCtrlBoxDigitalOutput, SetCtrlBoxDigitalOutput,
                           TaskComplianceCtrl, ReleaseComplianceCtrl, SetDesiredForce, ReleaseForce, MoveStop)

g_node = DR_init.__dsr__node
DR_BASE, DR_TOOL, DR_WORLD = 0, 1, 2
DR_MV_MOD_ABS, DR_MV_MOD_REL = 0, 1
DR_AXIS_X, DR_AXIS_Y, DR_AXIS_Z, DR_AXIS_A, DR_AXIS_B, DR_AXIS_C = 0, 1, 2, 10, 11, 12
DR_FC_MOD_ABS, DR_FC_MOD_REL = 0, 1
DR_QSTOP, DR_SSTOP, DR_HOLD = 1, 2, 3
DR_COND_NONE = -10000
ON, OFF = 1, 0
ROBOT_MODE_MANUAL, ROBOT_MODE_AUTONOMOUS = 0, 1
SPEED = float(os.environ.get("SIM_SPEED", "20"))   # 시간을 이만큼 빨리 (이동·wait 모두)
STATE_FILE = os.environ.get("SIM_STATE", "/tmp/m0609_sim_state.json")
_rng = random.Random(int(os.environ.get("SIM_SEED", "1")) + os.getpid())

try:   # 지그·자재 위치는 로봇 코드 값 그대로
    import positions as _P
    import params as _Q
except ImportError:
    _P = _Q = None


def _default():
    return {"pos": [367.0, 6.0, 200.0, 0.0, 180.0, 0.0], "j": [0.0, 0.0, 90.0, 0.0, 90.0, 0.0],
            "tcp": os.environ.get("SIM_TCP", "knife_tmp"), "tool": "", "mode": ROBOT_MODE_AUTONOMOUS,
            "do": {"1": int(os.environ.get("SIM_DO1", "1")), "2": int(os.environ.get("SIM_DO2", "0"))},
            "frames": {}, "comp": False, "speed": 100.0, "robot_state": int(os.environ.get("SIM_ROBOT_STATE", "1"))}


def _load():
    try:
        s = json.load(open(STATE_FILE))
        for k, v in _default().items():
            s.setdefault(k, v)
        return s
    except (OSError, ValueError):
        return _default()


S = _load()
M = None   # 진행 중 이동 {"p0", "p1", "t0", "dur"}


def _save():
    s = dict(S)
    s["pos"] = _now_pos()
    try:
        json.dump(s, open(STATE_FILE, "w"))
    except OSError:
        pass


def _now_pos():
    if M is None:
        return list(S["pos"])
    f = 1.0 if M["dur"] <= 0 else min(1.0, (time.monotonic() - M["t0"]) / M["dur"])
    return [a + (b - a) * f for a, b in zip(M["p0"], M["p1"])]


def _moving():
    global M
    if M is not None and time.monotonic() - M["t0"] >= M["dur"]:
        S["pos"] = list(M["p1"])
        M = None
        _save()
    return M is not None


def _start(target, vel, acc):
    """이동 시작 → 걸리는 실제 초"""
    global M
    p0 = _now_pos()
    _moving()
    v = vel[0] if isinstance(vel, (list, tuple)) else float(vel or 50)
    w = vel[1] if isinstance(vel, (list, tuple)) and len(vel) > 1 else 30.0
    d = math.dist(p0[:3], target[:3])
    r = abs(((target[5] - p0[5]) + 180) % 360 - 180)
    dur = max(d / max(v, 0.1), r / max(w, 0.1)) / (S["speed"] / 100.0) / SPEED
    dc = ((target[5] - p0[5]) + 180) % 360 - 180   # 6축은 C 변화만큼 (위에서 내려다보는 칼날 회전)
    S["j"][5] += dc
    M = {"p0": p0, "p1": list(target), "t0": time.monotonic(), "dur": dur}
    S["pos"] = list(target)
    _save()
    return dur


# ── 힘 ──
def _jig_xyz(p):
    """베이스 → 지그 좌표 (수평 지그, positions 값)"""
    o, a, b = _P.JIG1_ORIGIN, _P.JIG_FRAME_X1, _P.JIG_FRAME_X2
    phi = math.atan2(b[1] - a[1], b[0] - a[0])
    dx, dy = p[0] - o[0], p[1] - o[1]
    return dx * math.cos(phi) + dy * math.sin(phi), -dx * math.sin(phi) + dy * math.cos(phi), p[2] - o[2]


def _force():
    p = _now_pos()
    fz_air = 4.0 + _rng.gauss(0, 0.08)
    fx = fy = _rng.gauss(0, 0.05)
    fz = fz_air
    if _P is None:
        return [fx, fy, fz, 0, 0, 0]
    if S["tcp"] != getattr(_Q, "TCP_NAME", "knife_tmp"):   # 흡착 그리퍼 등: 판·놓는 자리 = PAD_SURFACE_Z 평면
        surf = getattr(_Q, "PAD_SURFACE_Z", 64.0) - 1.0
        if p[2] < surf:
            fz += 3.0 * (surf - p[2])
        return [fx, fy, fz, 0, 0, 0]
    jx, jy, jz = _jig_xyz(p)
    mx, my = jx - _P.MAT_X0, jy - _P.MAT_Y0
    mat_z = float(os.environ.get("SIM_MAT_Z", "4.0"))
    thick = float(os.environ.get("SIM_THICK", "5.0"))
    w = float(os.environ.get("SIM_W", "150"))
    inside = 0.0 <= mx <= w and -w <= my <= 0.0 and os.environ.get("SIM_NO_MATERIAL") != "1"
    top = mat_z + (thick if inside else 0.0)
    if jz < mat_z:                                    # 매트(딱딱함)
        fz += 25.0 * (mat_z - jz)
    if inside and jz < top:                           # 자재(무름): 아래로 미는 힘 조금 + 끌면 저항
        d = min(top - jz, thick)
        fz += 0.4 * d
        if M is not None and _moving():
            ux, uy = M["p1"][0] - M["p0"][0], M["p1"][1] - M["p0"][1]
            n = math.hypot(ux, uy)
            if n > 1e-6:
                F = float(os.environ.get("SIM_K", "2.0")) * d ** float(os.environ.get("SIM_A", "0.29")) * (1 + _rng.gauss(0, 0.05))
                fx, fy = fx - F * ux / n, fy - F * uy / n
    if M is not None and _moving():                   # 공중 끌기 0점 (진행 반대 약 1.1N, 12-17 평균)
        ux, uy = M["p1"][0] - M["p0"][0], M["p1"][1] - M["p0"][1]
        n = math.hypot(ux, uy)
        if n > 1e-6:
            fx, fy = fx - 1.1 * ux / n, fy - 1.1 * uy / n
    return [fx, fy, fz, 0, 0, 0]


# ── 서버 쪽(가짜 드라이버) ──
def _R(t, **kw):
    return t.Response(success=True, **kw)


def _srv_movel(req):
    p = list(req.pos)
    if req.mode == DR_MV_MOD_REL:
        c = _now_pos()
        p = [a + b for a, b in zip(c, p)]
    dur = _start(p, req.vel, req.acc)
    return _R(MoveLine, res=0), (0.0 if req.sync_type == 1 else dur)


def _srv_movej(req):
    global M
    j = list(req.pos)
    p = _now_pos()
    _moving()
    dj = max(abs(a - b) for a, b in zip(j, S["j"]))
    if all(abs(a - b) < 1e-6 for a, b in zip(j[:5], S["j"][:5])):   # 6축만: 자세만 돈다
        tgt = p[:5] + [p[5] + (j[5] - S["j"][5])]
    else:                                                          # 그 밖: 홈 자세로 본다
        tgt = [367.0, 6.0, 200.0, 0.0, 180.0, j[5]]
    v = req.vel[0] if isinstance(req.vel, (list, tuple)) else float(req.vel or 30)
    dur = dj / max(v, 0.1) / (S["speed"] / 100.0) / SPEED
    M = {"p0": p, "p1": tgt, "t0": time.monotonic(), "dur": dur}
    S["pos"], S["j"] = tgt, j
    _save()
    return _R(MoveJoint, res=0), dur


def _srv_stop(req):
    global M
    if M is not None:
        S["pos"] = _now_pos()
        M = None
        _save()
    print("[sim] move_stop", flush=True)
    return _R(MoveStop), 0.0


def _frame_tf(fid, p, inverse):
    f = S["frames"][str(fid)]
    o, phi = f["o"], f["phi"]
    if inverse:   # 베이스 → 사용자
        dx, dy = p[0] - o[0], p[1] - o[1]
        return [dx * math.cos(phi) + dy * math.sin(phi), -dx * math.sin(phi) + dy * math.cos(phi), p[2] - o[2]] + list(p[3:])
    return [o[0] + p[0] * math.cos(phi) - p[1] * math.sin(phi), o[1] + p[0] * math.sin(phi) + p[1] * math.cos(phi), o[2] + p[2]] + list(p[3:])


def _srv_coord(req):
    p = list(req.pos_in)
    a, b = req.ref_in, req.ref_out
    if any(r != DR_BASE and str(r) not in S["frames"] for r in (a, b)):   # 등록 안 된 좌표계 → 실패(-1)
        return CoordTransform.Response(success=False), 0.0
    if a == b:
        out = p
    elif a == DR_BASE:
        out = _frame_tf(b, p, True)
    elif b == DR_BASE:
        out = _frame_tf(a, p, False)
    else:
        out = _frame_tf(b, _frame_tf(a, p, False), True)
    return _R(CoordTransform, conv_posx=out), 0.0


def _srv_user(req):
    x1, x2, pos = list(req.pos1), list(req.pos2), list(req.pos)
    fid = 101 + len(S["frames"])
    S["frames"][str(fid)] = {"o": pos[:3], "phi": math.atan2(x2[1] - x1[1], x2[0] - x1[0])}
    _save()
    return _R(SetUserCartCoord2, id=fid), 0.0


def _set(key, val, ok=True):
    def h(req):
        if ok is not True and not ok():
            return _R(SetCurrentTool, success=False), 0.0
        S[key] = getattr(req, val)
        _save()
        return _R(SetCurrentTool), 0.0
    return h


_HANDLERS = {
    "get_robot_state": lambda r: (_R(GetRobotState, robot_state=S["robot_state"]), 0.0),
    "get_current_tcp": lambda r: (_R(GetCurrentTcp, info=S["tcp"]), 0.0),
    "get_current_posx": lambda r: (_R(GetCurrentPosx, pos=_now_pos(), sol=2), 0.0),
    "get_current_posj": lambda r: (_R(GetCurrentPosj, pos=list(S["j"])), 0.0),
    "set_user_cart_coord2": _srv_user,
    "coord_transform": _srv_coord,
    "fkin": lambda r: (_R(Fkin, conv_posx=[367.0, 6.0, 200.0, 0.0, 180.0, list(r.pos)[5]]), 0.0),
    "ikin": lambda r: (_R(Ikin, conv_posj=list(S["j"])), 0.0),
    "change_operation_speed": lambda r: (S.__setitem__("speed", float(r.speed)) or _R(ChangeOperationSpeed), 0.0),
    "move_line": _srv_movel,
    "move_joint": _srv_movej,
    "check_motion": lambda r: (_R(CheckMotion, status=2 if _moving() else 0), 0.0),
    "check_force_condition": lambda r: (_R(CheckForceCondition, status=0 if (r.min != DR_COND_NONE and abs(_force()[r.axis if r.axis < 3 else 2]) >= r.min) else -1), 0.0),
    "get_tool_force": lambda r: (_R(GetToolForce, tool_force=_force()), 0.0),
    "get_current_tool": lambda r: (_R(GetCurrentTool, info=S["tool"]), 0.0),
    "set_current_tool": _set("tool", "name", ok=lambda: S["mode"] == ROBOT_MODE_MANUAL),   # 자동 모드면 거절(12-17 실기와 같음)
    "set_current_tcp": _set("tcp", "name"),
    "get_robot_mode": lambda r: (_R(GetRobotMode, robot_mode=S["mode"]), 0.0),
    "set_robot_mode": _set("mode", "robot_mode"),
    "get_ctrl_box_digital_output": lambda r: (_R(GetCtrlBoxDigitalOutput, value=S["do"].get(str(r.index), 0)), 0.0),
    "set_ctrl_box_digital_output": lambda r: (S["do"].__setitem__(str(r.index), int(r.value)) or _save() or _R(SetCtrlBoxDigitalOutput), 0.0),
    "task_compliance_ctrl": lambda r: (S.__setitem__("comp", True) or _R(TaskComplianceCtrl), 0.0),
    "release_compliance_ctrl": lambda r: (S.__setitem__("comp", False) or _R(ReleaseComplianceCtrl), 0.0),
    "set_desired_force": lambda r: (_R(SetDesiredForce), 0.0),
    "release_force": lambda r: (_R(ReleaseForce), 0.0),
    "move_stop": _srv_stop,
}
rclpy._SERVICES.update(_HANDLERS)

_c = g_node.create_client
_ros2_get_robot_state = _c(GetRobotState, "system/get_robot_state")
_ros2_get_robot_mode = _c(GetRobotMode, "system/get_robot_mode")
_ros2_set_robot_mode = _c(SetRobotMode, "system/set_robot_mode")
_ros2_get_current_tcp = _c(GetCurrentTcp, "tcp/get_current_tcp")
_ros2_set_current_tcp = _c(SetCurrentTcp, "tcp/set_current_tcp")
_ros2_get_current_tool = _c(GetCurrentTool, "tool/get_current_tool")
_ros2_set_current_tool = _c(SetCurrentTool, "tool/set_current_tool")
_ros2_get_current_posx = _c(GetCurrentPosx, "aux_control/get_current_posx")
_ros2_get_current_posj = _c(GetCurrentPosj, "aux_control/get_current_posj")
_ros2_get_tool_force = _c(GetToolForce, "aux_control/get_tool_force")
_ros2_set_user_cart_coord2 = _c(SetUserCartCoord2, "force/set_user_cart_coord2")
_ros2_coord_transform = _c(CoordTransform, "force/coord_transform")
_ros2_fkin = _c(Fkin, "motion/fkin")
_ros2_ikin = _c(Ikin, "motion/ikin")
_ros2_change_operation_speed = _c(ChangeOperationSpeed, "motion/change_operation_speed")
_ros2_movel = _c(MoveLine, "motion/move_line")
_ros2_movej = _c(MoveJoint, "motion/move_joint")
_ros2_check_motion = _c(CheckMotion, "motion/check_motion")
_ros2_check_force_condition = _c(CheckForceCondition, "force/check_force_condition")
_ros2_get_digital_output = _c(GetCtrlBoxDigitalOutput, "io/get_ctrl_box_digital_output")
_ros2_set_digital_output = _c(SetCtrlBoxDigitalOutput, "io/set_ctrl_box_digital_output")
_ros2_task_compliance_ctrl = _c(TaskComplianceCtrl, "force/task_compliance_ctrl")
_ros2_release_compliance_ctrl = _c(ReleaseComplianceCtrl, "force/release_compliance_ctrl")
_ros2_set_desired_force = _c(SetDesiredForce, "force/set_desired_force")
_ros2_release_force = _c(ReleaseForce, "force/release_force")


def _call(cli, **kw):
    """실제 DSR_ROBOT2와 같이: 시간 제한 없이 기다린다 → 응답, 못 받으면 None"""
    fut = cli.call_async(cli.srv_type.Request(**kw))
    rclpy.spin_until_future_complete(g_node, fut)
    return fut.result()


def wait(second):
    time.sleep(second / SPEED)


def _v(res, key, bad=-1):
    return bad if res is None else getattr(res, key)


def get_robot_state():
    return _v(_call(_ros2_get_robot_state), "robot_state")


def get_robot_mode():
    return _v(_call(_ros2_get_robot_mode), "robot_mode")


def set_robot_mode(mode):
    return 0 if _v(_call(_ros2_set_robot_mode, robot_mode=mode), "success", False) else -1


def get_tcp():
    return _v(_call(_ros2_get_current_tcp), "info", "")


def set_tcp(name):
    return 0 if _v(_call(_ros2_set_current_tcp, name=name), "success", False) else -1


def get_tool():
    return _v(_call(_ros2_get_current_tool), "info", "")


def set_tool(name):
    return 0 if _v(_call(_ros2_set_current_tool, name=name), "success", False) else -1


def get_current_posx(ref=None):
    r = _call(_ros2_get_current_posx, ref=ref or DR_BASE)
    return (None, None) if r is None else (posx(r.pos), r.sol)


def get_current_posj():
    r = _call(_ros2_get_current_posj)
    return None if r is None else posj(r.pos)


def get_tool_force(ref=None):
    r = _call(_ros2_get_tool_force, ref=ref or DR_BASE)
    return None if r is None else list(r.tool_force)


def set_user_cart_coord(x1, x2, x3, pos, ref=None):
    return _v(_call(_ros2_set_user_cart_coord2, pos1=list(x1), pos2=list(x2), pos3=list(x3), pos=list(pos), ref=ref or DR_BASE), "id")


def coord_transform(pose_in, ref_in=DR_BASE, ref_out=None):
    r = _call(_ros2_coord_transform, pos_in=list(pose_in), ref_in=ref_in, ref_out=ref_out)
    return -1 if r is None or not r.success else posx(r.conv_posx)


def fkin(pos, ref=None):
    r = _call(_ros2_fkin, pos=list(pos), ref=ref or DR_BASE)
    return -1 if r is None else posx(r.conv_posx)


def ikin(pos, sol_space, ref=None):
    r = _call(_ros2_ikin, pos=list(pos), sol_space=sol_space, ref=ref or DR_BASE)
    return -1 if r is None else posj(r.conv_posj)


def change_operation_speed(speed):
    return 0 if _v(_call(_ros2_change_operation_speed, speed=speed), "success", False) else -1


def _ml(pos, vel, acc, ref, mod, sync):
    r = _call(_ros2_movel, pos=list(pos), vel=vel, acc=acc, ref=ref or DR_BASE, mode=mod, sync_type=sync)
    return -1 if r is None or not r.success else 0


def movel(pos, vel=None, acc=None, time=None, radius=None, ref=None, mod=DR_MV_MOD_ABS, **_):
    return _ml(pos, vel or [50, 30], acc, ref, mod, 0)


def amovel(pos, vel=None, acc=None, time=None, ref=None, mod=DR_MV_MOD_ABS, **_):
    return _ml(pos, vel or [50, 30], acc, ref, mod, 1)


def movej(pos, vel=None, acc=None, time=None, **_):
    r = _call(_ros2_movej, pos=list(pos), vel=vel or 30, acc=acc, sync_type=0)
    return -1 if r is None or not r.success else 0


def check_motion():
    return _v(_call(_ros2_check_motion), "status")


def check_force_condition(axis, min=DR_COND_NONE, max=DR_COND_NONE, ref=None):
    return _v(_call(_ros2_check_force_condition, axis=axis, min=min, max=max, ref=ref or DR_BASE), "status")


def get_digital_output(index):
    return _v(_call(_ros2_get_digital_output, index=index), "value")


def set_digital_output(index, val=None):
    return 0 if _v(_call(_ros2_set_digital_output, index=index, value=val), "success", False) else -1


def task_compliance_ctrl(stx=None, time=0):
    return 0 if _v(_call(_ros2_task_compliance_ctrl, stx=stx, time=time), "success", False) else -1


def release_compliance_ctrl():
    return 0 if _v(_call(_ros2_release_compliance_ctrl), "success", False) else -1


def set_desired_force(fd=None, dir=None, time=0, mod=DR_FC_MOD_ABS):
    return 0 if _v(_call(_ros2_set_desired_force, fd=fd, dir=dir, time=time, mod=mod), "success", False) else -1


def release_force(time=0):
    return 0 if _v(_call(_ros2_release_force, time=time), "success", False) else -1
