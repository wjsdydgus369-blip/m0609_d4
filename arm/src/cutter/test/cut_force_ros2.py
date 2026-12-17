#!/usr/bin/env python3
"""직선 한 줄 절단 + 힘 기록 (doosan-robot2 서비스만 사용)

값 읽기, 이동, 힘 제어, 조건 판정을 모두 dsr_msgs2 서비스로 한다.
이 파일은 서비스를 순서대로 부르고, 받은 값을 가공 없이 CSV에 적기만 한다.

사용 서비스 (네임스페이스 /dsr01, 교육장 로봇의 ros2 service list로 확인한 이름)
  dsr_controller2/aux_control/get_current_posx   현재 위치 (ref=DR_BASE)
  dsr_controller2/aux_control/get_tool_force     공구에 걸린 외력 (ref=DR_BASE)
  dsr_controller2/force/task_compliance_ctrl     순응 제어 시작
  dsr_controller2/force/set_desired_force        목표 힘 설정 (Z만 힘 제어)
  dsr_controller2/force/check_force_condition    접촉 판정, 칼 걸림 판정
  dsr_controller2/force/release_force            목표 힘 해제
  dsr_controller2/force/release_compliance_ctrl  순응 제어 종료
  dsr_controller2/motion/move_line               이동 (자를 때는 비동기)
  dsr_controller2/motion/check_motion            이동 중인지
  dsr_controller2/motion/move_stop               급정지
  dsr_controller2/tool/get_current_tool          현재 공구 이름 확인 (TOOL_NAME과 같아야 진행)
  dsr_controller2/tcp/get_current_tcp            현재 TCP 이름 확인 (TCP_NAME과 같아야 진행)
    * set_current_tool/tcp는 manual 모드에서만 된다. 드라이버는 autonomous로 바꾸므로 TP에서 고르고 여기서는 확인만 한다.
  dsr_controller2/motion/change_operation_speed  전체 속도 비율 % (--op-speed, 기본 10)

쓰는 법
  python3 cut_force_ros2.py --here                      현재 위치 출력 -> P_START에 붙여 넣기
  python3 cut_force_ros2.py --force 5 --dx 100          5N으로 누르며 X로 100mm
  python3 cut_force_ros2.py --force 8 --dx 100 --passes 2 --note blade1

실제 로봇에서 돌려 보지 않았다. 처음에는 칼 없이 펜이나 빈 그리퍼로 3~5N부터.
가상 모드(host 127.0.0.1)에서는 힘 관련 서비스가 아무것도 하지 않고 true만 돌려준다.
"""
import argparse
import csv
import time
from datetime import datetime

import rclpy
from dsr_msgs2.srv import (
    GetCurrentPosx, GetToolForce,
    TaskComplianceCtrl, SetDesiredForce, CheckForceCondition,
    ReleaseForce, ReleaseComplianceCtrl,
    MoveLine, CheckMotion, MoveStop,
    GetCurrentTool, GetCurrentTcp, ChangeOperationSpeed,
)

# ───────── 여기만 고친다 ─────────
NS = "dsr01"
P_START = [359.37, -158.29, 115.28, 159.02, -179.60, 159.06]   # --here 결과로 바꾼다 (베이스 좌표, 자를 선 시작점 5~10mm 위)
SIDE_LIMIT = 40.0      # 수평 힘이 이 값(N)을 넘으면 칼 걸림으로 보고 정지
MAX_DESCENT = 20.0     # 시작 높이에서 이만큼(mm) 내려가도 접촉이 없으면 중단
PRESS_TIMEOUT = 8.0    # 이 시간(s) 안에 목표 힘에 못 미치면 중단
LIFT = 20.0            # 끝나고 들어 올리는 높이 mm
MOVE_TIMEOUT = 120.0   # 동기 이동 응답 대기 s (속도 비율 10%면 20mm에 약 7s)
TOOL_NAME = "Tool Weight"   # 컨트롤러에 등록된 공구 이름
TCP_NAME = "GripperDA_v2"   # 컨트롤러에 등록된 TCP 이름
# ────────────────────────────────

DR_BASE = 0
AXIS_X, AXIS_Y, AXIS_Z = 0, 1, 2          # CheckForceCondition axis
MOVE_ABS, MOVE_REL = 0, 1
SYNC, ASYNC = 0, 1
DR_QSTOP = 1


def call(node, client, req, timeout=5.0):
    # 동기(sync) 이동은 동작이 끝나야 응답이 온다 -> 이동 호출은 timeout을 길게 준다
    fut = client.call_async(req)
    rclpy.spin_until_future_complete(node, fut, timeout_sec=timeout)
    if fut.result() is None:
        raise RuntimeError(f"응답 없음: {client.srv_name}")
    return fut.result()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--here", action="store_true")
    ap.add_argument("--force", type=float, default=5.0, help="누르는 힘 N")
    ap.add_argument("--speed", type=float, default=5.0, help="자르는 속도 mm/s")
    ap.add_argument("--dx", type=float, default=100.0)
    ap.add_argument("--dy", type=float, default=0.0)
    ap.add_argument("--passes", type=int, default=1)
    ap.add_argument("--note", default="")
    ap.add_argument("--op-speed", type=int, default=10, choices=range(1, 101), metavar="1~100",
                    help="change_operation_speed 전체 속도 비율 %% (기본 10)")
    a = ap.parse_args()

    rclpy.init()
    node = rclpy.create_node("cut_force_log", namespace=NS)
    cli = {
        "posx": node.create_client(GetCurrentPosx, "dsr_controller2/aux_control/get_current_posx"),
        "force": node.create_client(GetToolForce, "dsr_controller2/aux_control/get_tool_force"),
        "comp": node.create_client(TaskComplianceCtrl, "dsr_controller2/force/task_compliance_ctrl"),
        "fd": node.create_client(SetDesiredForce, "dsr_controller2/force/set_desired_force"),
        "cond": node.create_client(CheckForceCondition, "dsr_controller2/force/check_force_condition"),
        "rel_f": node.create_client(ReleaseForce, "dsr_controller2/force/release_force"),
        "rel_c": node.create_client(ReleaseComplianceCtrl, "dsr_controller2/force/release_compliance_ctrl"),
        "move": node.create_client(MoveLine, "dsr_controller2/motion/move_line"),
        "moving": node.create_client(CheckMotion, "dsr_controller2/motion/check_motion"),
        "stop": node.create_client(MoveStop, "dsr_controller2/motion/move_stop"),
        "tool": node.create_client(GetCurrentTool, "dsr_controller2/tool/get_current_tool"),
        "tcp": node.create_client(GetCurrentTcp, "dsr_controller2/tcp/get_current_tcp"),
        "opspeed": node.create_client(ChangeOperationSpeed, "dsr_controller2/motion/change_operation_speed"),
    }
    for name, c in cli.items():
        if not c.wait_for_service(timeout_sec=3.0):
            print(f"서비스 없음: /{NS}/{c.srv_name}  (ros2 service list로 이름 확인)")
            rclpy.shutdown()
            return

    def posx():
        r = call(node, cli["posx"], GetCurrentPosx.Request(ref=DR_BASE))
        return list(r.task_pos_info[0].data[:6])

    def tool_force():
        return list(call(node, cli["force"], GetToolForce.Request(ref=DR_BASE)).tool_force)

    def force_over(axis, fmin):
        req = CheckForceCondition.Request(axis=axis, min=float(fmin), max=1000.0, ref=DR_BASE)  # max는 사실상 제한 없음
        return call(node, cli["cond"], req).success

    def move(pos, vel, mode, sync):
        req = MoveLine.Request(pos=[float(v) for v in pos], vel=[float(vel), 30.0],
                               acc=[float(vel) * 4, 60.0], ref=DR_BASE, mode=mode, sync_type=sync)
        call(node, cli["move"], req, timeout=MOVE_TIMEOUT)

    def moving():
        return call(node, cli["moving"], CheckMotion.Request()).status != 0

    try:
        # 공구·TCP 이름 확인. 다르면 아무 동작도 하지 않고 끝낸다 (TP에서 골라야 함).
        tool = call(node, cli["tool"], GetCurrentTool.Request()).info
        tcp = call(node, cli["tcp"], GetCurrentTcp.Request()).info
        print(f"현재 공구={tool!r}, TCP={tcp!r}")
        if tool != TOOL_NAME or tcp != TCP_NAME:
            print(f"공구/TCP가 {TOOL_NAME!r}/{TCP_NAME!r}가 아님 -> 종료 (TP에서 선택)")
            return
        ok_sp = call(node, cli["opspeed"], ChangeOperationSpeed.Request(speed=a.op_speed)).success
        print(f"change_operation_speed({a.op_speed}%) success={ok_sp}")
        if not ok_sp:
            print("속도 비율 설정 실패 -> 종료")
            return

        if a.here:
            print("P_START = [" + ", ".join(f"{v:.2f}" for v in posx()) + "]")
            return

        tag = f"F{a.force:g}_v{a.speed:g}_op{a.op_speed}" + (f"_{a.note}" if a.note else "")
        out = f"cutlog_{datetime.now():%Y%m%d_%H%M%S}_{tag}.csv"
        f = open(out, "w", newline="", encoding="utf-8")
        w = csv.writer(f)
        w.writerow(["pass", "phase", "t", "x", "y", "z", "rx", "ry", "rz",
                    "fx", "fy", "fz", "mx", "my", "mz", "event"])

        def log(n, phase, t0, event=""):
            p, fc = posx(), tool_force()          # 서비스가 준 값을 그대로 적는다
            w.writerow([n, phase, round(time.monotonic() - t0, 4), *p, *fc, event])
            return p

        print(f"누르는 힘 {a.force}N, 속도 {a.speed}mm/s, 이동 ({a.dx}, {a.dy})mm, {a.passes}회 -> {out}")
        for n in range(1, a.passes + 1):
            move(P_START, 30, MOVE_ABS, SYNC)
            time.sleep(0.5)
            t0 = time.monotonic()
            z0 = log(n, "air", t0, "before_press")[2]   # 공중 값: 나중에 0점으로 쓴다
            result = "ok"
            try:
                # 1) 누르기: Z만 힘 제어, X·Y는 위치 유지
                ok = call(node, cli["comp"], TaskComplianceCtrl.Request(
                    stx=[3000.0, 3000.0, 3000.0, 200.0, 200.0, 200.0], ref=DR_BASE, time=0.0)).success
                print(f"  task_compliance_ctrl success={ok}")
                if not ok:
                    raise RuntimeError("compliance_rejected")
                ok = call(node, cli["fd"], SetDesiredForce.Request(
                    fd=[0.0, 0.0, -a.force, 0.0, 0.0, 0.0], dir=[0, 0, 1, 0, 0, 0],
                    ref=DR_BASE, time=0.0, mod=0)).success
                print(f"  set_desired_force success={ok}")
                if not ok:
                    raise RuntimeError("force_rejected")
                while not force_over(AXIS_Z, 0.8 * a.force):
                    p = log(n, "press", t0)
                    if z0 - p[2] > MAX_DESCENT:
                        raise RuntimeError("no_contact")
                    if time.monotonic() - t0 > PRESS_TIMEOUT:
                        raise RuntimeError("press_timeout")
                log(n, "press", t0, "contact")
                time.sleep(0.3)

                # 2) 끌기: 힘 제어를 유지한 채 상대 이동(비동기), 끝날 때까지 기록
                move([a.dx, a.dy, 0, 0, 0, 0], a.speed, MOVE_REL, ASYNC)
                time.sleep(0.05)
                while moving():
                    log(n, "cut", t0)
                    if force_over(AXIS_X, SIDE_LIMIT) or force_over(AXIS_Y, SIDE_LIMIT):
                        call(node, cli["stop"], MoveStop.Request(stop_mode=DR_QSTOP))
                        raise RuntimeError("side_force_limit")
                log(n, "cut", t0, "cut_end")
            except RuntimeError as e:
                result = str(e)
                log(n, "abort", t0, result)
            finally:
                # 3) 어떤 경우에도 힘 제어 해제 후 들어 올리기
                ok_f = call(node, cli["rel_f"], ReleaseForce.Request(time=0.3)).success
                time.sleep(0.4)
                ok_c = call(node, cli["rel_c"], ReleaseComplianceCtrl.Request()).success
                print(f"  release_force success={ok_f}, release_compliance_ctrl success={ok_c}")
                move([0, 0, LIFT, 0, 0, 0], 30, MOVE_REL, SYNC)
                f.flush()
            print(f"  {n}회차: {result}")
            if result != "ok":
                break
        f.close()
        print("기록:", out)
    finally:
        rclpy.shutdown()


if __name__ == "__main__":
    main()
