#!/usr/bin/env python3
"""자재 좌표 여러 점에서 칼끝으로 높이를 잰다 (2026-12-16, 아크릴 깊이 확인용). DSR_ROBOT2 함수만, def/class 없음. raw는 승인된 move_stop만(safety.quick_stop).
순서 (점마다, frame_x3_probe.py와 같은 방법)
  0) 지금 자리에서 똑바로 AIR_Z까지 올림 (칼날 자세 그대로)
  1) 점 위 공중 → 지그 z PRE_H까지 내려옴 → amovel로 천천히 하강, |Fz| >= CONTACT_N 이면 move_stop
  2) 멈춘 상태에서 task_compliance_ctrl → 1초 (눌린 힘을 풂) → z 읽기 → release_compliance_ctrl
  3) AIR_Z까지 올림
출력: 점마다 접촉 순간 지그 z, 힘 푼 뒤 지그 z, 그 차이
사용: python3 height_probe.py x1 y1 [x2 y2 ...]   (자재 좌표 mm, y는 - 쪽)"""
import os, sys, time
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cutter", "logic"))
from params import AIR_Z, CONTACT_N, MOVE_VEL, MOVE_ACC
PTS = [float(v) for v in sys.argv[1:]]
if not PTS or len(PTS) % 2:
    print("사용: python3 height_probe.py x1 y1 [x2 y2 ...]"); sys.exit(1)
PRE_H = 10.0           # 빠르게 내려올 높이 (지그 z)
MAX_DESCENT = 20.0     # PRE_H에서 더 내려갈 수 있는 최대 거리 → 지그 z -10까지 (매트 -5.5 아래 4.5mm)
STX = [3000, 3000, 500, 200, 200, 200]   # 순응 강성 (frame_x3_probe.py와 같음)
SPEED, OP_SPEED = 50, 35                  # 이동 50% (사용자 12-16), 접촉 찾기 35%
DESC_VEL = 10
rclpy.init()
node = rclpy.create_node("height_probe", namespace="dsr01"); DR_init.__dsr__node = node
import DSR_ROBOT2 as dr
from DSR_ROBOT2 import (wait, get_current_posx, get_tool_force, change_operation_speed, movel, amovel, check_motion,
                        check_force_condition, task_compliance_ctrl, release_compliance_ctrl, DR_BASE, DR_AXIS_Z, DR_MV_MOD_REL)
from DR_common2 import posx
import safety, frame
safety.connect(node)
if not safety.tcp_ok():
    print("중단: TCP가 knife_tmp가 아님")
    rclpy.shutdown(); sys.exit(1)
for cli in (dr._ros2_check_force_condition, dr._ros2_task_compliance_ctrl, dr._ros2_release_compliance_ctrl):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("서비스 기다림", cli.srv_name)
jig = frame.register_jig()
if jig is None:
    rclpy.shutdown(); sys.exit(1)
change_operation_speed(SPEED)
cur, _ = get_current_posx(DR_BASE)
ori = list(cur[3:])
r = movel(posx([0, 0, max(AIR_Z - cur[2], 0), 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
print(f"상승: z {cur[2]:.2f} → {AIR_Z}: movel {r}")
res = []
for i in range(0, len(PTS), 2):
    if r != 0:
        break
    x, y = PTS[i], PTS[i + 1]
    change_operation_speed(SPEED)
    b = frame.mat_to_base(jig, x, y, PRE_H)
    r = movel(posx([b[0], b[1], AIR_Z] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0:
        r = movel(posx([b[0], b[1], b[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r != 0:
        print(f"중단: 점 ({x:g},{y:g}) 위 이동 실패 {r}"); break
    change_operation_speed(OP_SPEED)
    amovel(posx([0, 0, -MAX_DESCENT, 0, 0, 0]), vel=DESC_VEL, acc=DESC_VEL * 4, ref=DR_BASE, mod=DR_MV_MOD_REL)
    touched = False
    while check_motion() != 0:
        if check_force_condition(DR_AXIS_Z, min=CONTACT_N, ref=DR_BASE) == 0:
            touched = True
            if not safety.quick_stop():
                r = -1; break
            break
        wait(0.01)
    if r != 0:
        break
    t0 = time.monotonic()
    while check_motion() != 0 and time.monotonic() - t0 < 3.0:
        wait(0.05)
    p, _ = get_current_posx(DR_BASE)
    z_touch = frame.base_to_mat(jig, p)[2]
    if not touched:
        print(f"점 ({x:g},{y:g}): 접촉 없음 (지그 z {z_touch:.2f}까지 내려감)")
    else:
        rc = task_compliance_ctrl(stx=STX, time=0)
        wait(1.0)
        q, _ = get_current_posx(DR_BASE)
        f = get_tool_force(DR_BASE)
        rr = release_compliance_ctrl()
        z_free = frame.base_to_mat(jig, q)[2]
        res.append((x, y, z_touch, z_free))
        print(f"점 ({x:g},{y:g}): 접촉 순간 지그 z {z_touch:.3f}, 힘 푼 뒤 {z_free:.3f} (차이 {z_free - z_touch:+.3f}), 힘 {[round(v, 1) for v in f[:3]]}, 순응 {rc}/{rr}")
    change_operation_speed(SPEED)
    p, _ = get_current_posx(DR_BASE)
    r = movel(posx([0, 0, AIR_Z - p[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
if len(res) >= 2:
    print("높이 차이 (2번째 점부터 - 1번째 점): " + ", ".join(f"({x:g},{y:g}) 접촉 {zt - res[0][2]:+.3f} / 힘 푼 뒤 {zf - res[0][3]:+.3f}" for x, y, zt, zf in res[1:]))
rclpy.shutdown()
