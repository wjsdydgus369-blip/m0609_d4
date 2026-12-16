#!/usr/bin/env python3
"""흡착판(양면 테이프) 집기·옮기기 시험 (2026-12-13). DSR_ROBOT2 함수만 사용, def/class 없음. raw 서비스는 승인된 move_stop만.

순서
 1) P_PICK(사진 14508) 위 50mm → P_PICK 까지 수직 하강 (이동 속도)
 2) amovel 하강(위치 제어), |Fz| >= force 이면 move_stop → 정지 상태에서 순응제어 켜고 1초 유지 → 테이프에 자재가 붙음
 3) 순응 해제 → z +50 들어 올림
 4) P_PLACE(사진 14507) 위로 이동 → P_PLACE 까지 수직 하강
 5) amovel 하강, 접촉하면 move_stop → 정지 상태에서 순응제어 켜기
 6) 순응 유지한 채 WAIT_S초 대기 (사람이 손으로 자재를 떼어냄, 순응이라 당겨도 로봇이 버티지 않고 따라옴)
 7) 순응 해제 → z +50 들어 올리고 끝
2026-12-13 1차: 순응 켠 채 amovel → 0mm(no_contact). 그래서 순응은 접촉·정지 후에 켠다.
사용: python3 place_pad.py [--tcp knife_tmp_legacy] [--force 10] [--wait 15]
"""
import argparse
import time

import rclpy
import DR_init
from dsr_msgs2.srv import MoveStop

DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"

# TP 사진 값 (BASE 표시). 08 = 처음(집기), 07 = 이후(놓기)
P_PICK = [429.74, -29.98, 110.05, 179.29, 179.08, 179.83]    # 14508.jpg
# ⚠ positions.py의 P_PLACE(585.50, -169.92, 135.84)와 다르다. 어느 쪽이 맞는지 미확인
P_PLACE = [552.83, -202.15, 107.77, 170.57, 179.01, 171.25]  # 14507.jpg
TOOL_NAME = "Tool Weight"
ABOVE = 50.0          # 집기·놓기 전 위에서 접근하는 높이 / 접촉 후 들어 올리는 높이 (mm)
MAX_DESCENT = 50.0    # 사진 위치에서 이만큼 더 내려가며 접촉을 찾는다. 끝까지 안 닿으면 중단
APPROACH_VEL = 10     # 하강 속도 mm/s (작업 속도 비율이 곱해짐)
MOVE_VEL, MOVE_ACC = 30, 60
STX = [3000, 3000, 500, 200, 200, 200]   # 순응 강성: X·Y 단단하게, Z만 부드럽게 (N/m, Nm/rad)

ap = argparse.ArgumentParser()
ap.add_argument("--tcp", default="knife_tmp_legacy", help="사진을 찍을 때 TP에서 선택돼 있던 TCP 이름")
ap.add_argument("--force", type=float, default=10.0, help="접촉으로 볼 |Fz| N")
ap.add_argument("--wait", type=float, default=15.0, help="놓기 위치에서 기다리는 시간 s")
ap.add_argument("--op-speed", type=int, default=35, help="하강(작업) 속도 비율 %%")
ap.add_argument("--move-speed", type=int, default=50, help="이동 속도 비율 %%")
a = ap.parse_args()

rclpy.init()
node = rclpy.create_node("place_pad", namespace="dsr01")
DR_init.__dsr__node = node
from DSR_ROBOT2 import (wait, get_tool, get_tcp, get_current_posx, get_tool_force, change_operation_speed, movel, amovel,
                        check_motion, check_force_condition, task_compliance_ctrl, release_compliance_ctrl,
                        DR_BASE, DR_AXIS_Z, DR_MV_MOD_REL, DR_QSTOP)
from DR_common2 import posx
import DSR_ROBOT2 as dr

stop_cli = node.create_client(MoveStop, "dsr_controller2/motion/move_stop")   # DRL 함수 없음 (승인됨)
for cli in (dr._ros2_get_current_tool, dr._ros2_get_current_tcp, dr._ros2_get_current_posx, dr._ros2_get_tool_force,
            dr._ros2_change_operation_speed, dr._ros2_movel, dr._ros2_check_motion,
            dr._ros2_check_force_condition, dr._ros2_task_compliance_ctrl, dr._ros2_release_compliance_ctrl, stop_cli):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
print("로봇 서비스 연결 완료")

result = "ok"
comp_on = False
try:
    print(f"공구={get_tool()!r}, TCP={get_tcp()!r}")
    if get_tool() != TOOL_NAME or get_tcp() != a.tcp:
        raise RuntimeError(f"tool_tcp_mismatch (필요: {TOOL_NAME!r}/{a.tcp!r})")

    for nm, P in (("집기", P_PICK), ("놓기", P_PLACE)):
        # 위에서 접근: 현재 높이와 목표+50 중 높은 쪽으로 이동 → 목표 위 50 → 목표까지 수직 하강
        if change_operation_speed(a.move_speed) != 0:
            raise RuntimeError("move_speed_failed")
        cur, _ = get_current_posx(DR_BASE)
        safe_z = max(cur[2], P[2] + ABOVE)
        r = movel(posx([0, 0, safe_z - cur[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
        r2 = movel(posx([P[0], P[1], safe_z] + P[3:]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        r3 = movel(posx(P), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
        p, _ = get_current_posx(DR_BASE)
        print(f"[{nm}] 위 {safe_z:.1f} 경유 → 사진 위치 movel {r},{r2},{r3} 도착 {[round(v, 2) for v in p[:3]]}")
        if r != 0 or r2 != 0 or r3 != 0:
            raise RuntimeError(f"{nm}_move_failed")

        # 하강은 순응 없이 위치 제어(amovel)로, 힘을 받으면 정지 (12-11·12-13 트러블슈팅: 순응·힘 제어 중엔 이동 명령이 안 먹음)
        if change_operation_speed(a.op_speed) != 0:
            raise RuntimeError("op_speed_failed")
        amovel(posx([0, 0, -MAX_DESCENT, 0, 0, 0]), vel=APPROACH_VEL, acc=APPROACH_VEL * 4, ref=DR_BASE, mod=DR_MV_MOD_REL)
        touched = False
        while check_motion() != 0:
            if check_force_condition(DR_AXIS_Z, min=a.force, ref=DR_BASE) == 0:
                fut = stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP))
                rclpy.spin_until_future_complete(node, fut)
                touched = True
                break
        while check_motion() != 0:
            wait(0.01)
        p, _ = get_current_posx(DR_BASE)
        print(f"[{nm}] {'접촉' if touched else '접촉 없음'} z {p[2]:.2f} (사진 z에서 {P[2] - p[2]:.1f}mm 하강), 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}")
        if not touched:
            raise RuntimeError(f"{nm}_no_contact")

        # 정지한 상태에서 순응제어 켜기 (cut_force_dsr.py와 같음: task_compliance_ctrl은 정지 상태에서 부른다)
        r = task_compliance_ctrl(stx=STX, time=0)
        print(f"[{nm}] 접촉 후 task_compliance_ctrl = {r}")
        if r != 0:
            raise RuntimeError("compliance_rejected")
        comp_on = True
        if nm == "집기":
            wait(1.0)   # 테이프가 붙도록 잠깐 유지
            print(f"[집기] 1초 유지 후 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}")

        if nm == "놓기":
            print(f"[놓기] 순응 유지한 채 {a.wait:.0f}초 대기 — 지금 손으로 자재를 떼어내세요")
            t_end = time.monotonic() + a.wait
            while time.monotonic() < t_end:
                wait(1.0)
                print(f"   남은 {t_end - time.monotonic():4.0f}s, 힘 {[round(v, 1) for v in get_tool_force(DR_BASE)[:3]]}")

        r = release_compliance_ctrl()
        comp_on = False
        if change_operation_speed(a.move_speed) != 0:
            raise RuntimeError("move_speed_failed")
        r2 = movel(posx([0, 0, ABOVE, 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
        p, _ = get_current_posx(DR_BASE)
        print(f"[{nm}] 순응 해제 {r}, +{ABOVE:.0f}mm 들어 올림 {r2} → z {p[2]:.2f}")
        if r2 != 0:
            raise RuntimeError(f"{nm}_lift_failed")
except Exception as e:
    result = str(e)
finally:
    if comp_on:
        print("순응 해제(종료 처리):", release_compliance_ctrl())
    print("결과:", result)
    rclpy.shutdown()
