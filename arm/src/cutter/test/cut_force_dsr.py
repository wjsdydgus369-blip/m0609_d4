#!/usr/bin/env python3
"""직선 한 줄 절단 + 힘 기록 (DRL: DSR_ROBOT2 함수만 사용)

cut_force_ros2.py와 같은 시험을 DSR_ROBOT2 함수로 다시 쓴 것이다.
사용자 함수·클래스를 만들지 않는다. 받은 값은 가공 없이 CSV에 적는다.

DSR_ROBOT2 반환값 (dsr_common2/imp/DSR_ROBOT2.py 소스로 확인)
  check_force_condition  : 조건 충족 0, 아니면 -1
  task_compliance_ctrl, set_desired_force, release_force, release_compliance_ctrl,
  change_operation_speed, set_tool, set_tcp : 성공 0, 실패 -1
  get_current_posx(ref)  : (posx, sol)
  get_tool_force(ref)    : [fx, fy, fz, mx, my, mz] (실패 -1)
  check_motion()         : 0 정지, 1 계산 중, 2 동작 중
  movel                  : 동작이 끝날 때까지 기다린다(시간 제한 없음). amovel은 바로 돌아온다.
  급정지                 : DSR_ROBOT2에 함수가 없어 두산 서비스 motion/move_stop을 직접 부른다 (사용자 승인 2026-12-11)
  그리퍼(RG2)            : 컨트롤 박스 디지털 출력 set_digital_output (DRL). 1번 ON = 닫기, 2번 ON = 열기 (사용자 지정 2026-12-11)
  set_user_cart_coord(x1,x2,x3,pos) : 사용자 좌표계 ID(101~) 반환, 실패 -1. ref를 넘기면 다른 형식이 되므로 넘기지 않는다(베이스 기준)
  coord_transform(pose, ref_in, ref_out) : 좌표 변환 posx
  set_tool / set_tcp     : manual 모드에서만 된다. 드라이버는 autonomous로 시작하므로 -1이 나오면
                           get_tool() / get_tcp()로 이름을 확인해 맞을 때만 진행한다.

쓰는 법
  python3 cut_force_dsr.py --here                      현재 위치 출력 -> P_START에 붙여 넣기
  python3 cut_force_dsr.py --force 3 --dx 30 --note air
  python3 cut_force_dsr.py --no-force --dx 0 --dy 290   힘 제어 없이 접촉 높이 그대로 y+ 290mm 긋기
  python3 cut_force_dsr.py --frame --no-force --dx 0 --dy 290   판 기준 사용자 좌표계(FRAME_X1~3)로 긋기
  python3 cut_force_dsr.py --pick                      칼 집기만: 열기 -> 접근 -> 50mm 하강 -> 닫기 -> 50mm 상승
  python3 cut_force_dsr.py --no-force --dx 0 --dy 120 --offsets 0,50,100   여러 줄: 줄마다 P_START에서 x로 0/50/100mm 옮겨 같은 방향으로 긋기
  python3 cut_force_dsr.py --air --dx 0 --dy 120 --offsets 0,50,100        공중 예행: 내려가지 않고 P_START 높이에서 같은 경로만 따라감
--offsets / --air는 2026-12-11 밤 실제 로봇 없이 작성. 가상 모드(sodvir)에서만 확인했다.
"""
import argparse
import csv
import math
import os
import sys
import time
from datetime import datetime

import rclpy
import DR_init
from dsr_msgs2.srv import MoveStop
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cutter", "logic"))   # positions.py
from positions import OVERRUN, OVERRUN_MAX   # 끝점 연장 기본값 (cutter/logic)

ROBOT_ID = "dsr01"
ROBOT_MODEL = "m0609"
DR_init.__dsr__id = ROBOT_ID
DR_init.__dsr__model = ROBOT_MODEL

# ───────── 여기만 고친다 ─────────
# ⚠ 아래 P_START, FRAME_X1~3, BOARD_TOP_Z는 2026-12-13 타공판 시절 값이다. 지금 매트·지그(positions.py)와 다르다.
#   이 파일을 다시 쓰려면 --here로 P_START를 새로 찍고, --frame은 쓰지 않는다(옛 좌표계).
P_START = [394.50, -109.86, 76.00, 174.00, 179.66, 174.29]   # 2026-12-13 지그 좌표 (70, -150) = 지그 원점 [323.76, 39.79] + 타공판 기울기 0.284도, z = 직전 접촉 65.67 + 약 10mm, 자세는 직전값. 직전 [458.61, -54.43, 66.08, 174.00, 179.66, 174.29] (knife_tmp, --here). 그 이전(GripperDA_v2 기준) [368.47, -75.45, 99.70, 24.03, -179.19, 23.22]
SIDE_LIMIT = 40.0      # 수평 힘이 이 값(N)을 넘으면 칼 걸림으로 보고 중단
Z_LIMIT = 40.0         # 끄는 중 Z 힘이 이 값(N)을 넘으면 판에 박힌 것으로 보고 중단 (--no-force 추가 때 함께 넣음)
MAX_DESCENT = 45.0     # 시작 높이에서 이만큼(mm) amovel로 내려가며 접촉을 찾는다. 끝까지 닿지 않으면 no_contact
APPROACH_VEL = 10      # 접근(하강) 속도 mm/s (속도 비율이 곱해짐: 15%면 1.5mm/s)
CONTACT_N = 8.0        # 접근 중 |Fz|가 이 값(N) 이상이면 접촉으로 보고 move_stop
PRESS_TIMEOUT = 10.0   # 힘 제어를 건 뒤 이 시간(s) 안에 목표 힘의 80%에 못 미치면 중단
HOLD_TIME = 3.0        # --dx 0 --dy 0일 때 끌지 않고 힘 제어만 유지하며 기록하는 시간 s
LIFT = 20.0            # 끝나고 들어 올리는 높이 mm
MOVE_VEL, MOVE_ACC = 30, 60   # 시작점 이동·들어 올리기 속도 mm/s, mm/s2 (속도 비율이 곱해짐)
TOOL_NAME = "Tool Weight"
TCP_NAME = "knife_tmp_legacy"   # 2026-12-16 새 TCP. 이전: 2026-12-13 사용자 지시로 변경(이전 "GripperDA_v2"). 칼끝 대략 TCP(TP 등록값, 축 미확정). FRAME_X1~3은 베이스 위치라 그대로 유효
DR_QSTOP = 1           # MoveStop.srv stop_mode: Quick stop (Stop Category 2)
# 판 기준 사용자 좌표계 (--frame). 베이스 기준 posx를 --here로 읽어 넣는다. 세 점 모두 같은 자세(rx,ry,rz)로 잰다.
#   X1 = 원점 꼭짓점, X2 = 원점에서 판 모서리를 따라 베이스 +X 쪽 점, X3 = 원점에서 판 모서리를 따라 베이스 +Y 쪽 점
#   -> 사용자 X축 = X1→X2, Y축은 X3 쪽. 베이스와 축 방향이 비슷해 --dx/--dy 뜻이 그대로 유지된다.
# 2026-12-12 12시 타공 보드로 교체 후 다시 찍음 (TP 조그 화면, 표시 BASE, TCP GripperDA_v2).
#   X·Y는 사용자 사진 값, Z는 그리퍼가 타공 보드 윗면에 닿은 높이 44.43(height.jpg)으로 세 점 모두 통일(보드가 수평이라는 가정, 미확인).
#   사진 이름: point1=원점, point2=베이스 +X 쪽, point3=베이스 +Y 쪽(긋는 방향). 이전(18:36 매트) 값은 작업기록.md에 있음.
FRAME_X1 = [165.73, -264.67, 44.43, 125.10, 179.86, 125.25]   # point1 (원점), 찍은 z 143.42
FRAME_X2 = [591.69, -262.56, 44.43, 157.67, 179.75, 158.44]   # point2 (베이스 +X 쪽), 찍은 z 145.33
FRAME_X3 = [163.56, 208.05, 44.43, 62.82, -180.00, 62.91]     # point3 (베이스 +Y 쪽), 찍은 z 149.50
BOARD_TOP_Z = 44.43    # 그리퍼(GripperDA_v2)가 타공 보드 윗면에 닿은 z (height.jpg, x 365.42 y 7.47)
# 칼 집기 (관절값이라 TCP를 바꿔도 같은 자세, 2026-12-11 기록)
# 2026-12-14 커팅매트로 돌아온 뒤 새 집는 위치 (knife_pick.jpg, TP 표시 BASE): posx [365.34, -4.26, 31.47, 176.24, 179.68, 176.09]
#   접근 위치는 실행할 때 DRL로 구한다: fkin(P_TOOL_PICK_J) → z + PICK_DROP → ikin(PICK_SOL) → movej, 그다음 수직 하강 (사용자 지시: 50mm 위에서 내려온다)
#   이전(타공 보드 2026-12-12): 접근 [9.20, 41.59, 45.18, -0.11, 93.93, 8.50], 집기 [9.19, 41.72, 52.74, -0.11, 86.24, 8.50] (posx [625.34, 108.58, 80.43, 7.49, -179.30, 6.70], sol 2)
P_TOOL_PICK_J = [0.00, 6.70, 112.41, -0.02, 61.21, 0.00]        # 집는 위치의 관절값 (같은 사진)
PICK_SOL = 2           # ikin 해 공간. 이전 집는 위치에서 쓴 값. 새 위치에서는 미확인 → PICK_J_TOL 확인으로 거른다
PICK_J_TOL = 30.0      # 접근 관절값이 집는 관절값과 이보다 많이 다르면(팔 모양이 다른 해) 움직이지 않는다 deg
PICK_DROP = 50.0       # 접근 위치에서 수직으로 내려가는 거리 mm
GRIP_WAIT = 1.5        # 그리퍼 명령 뒤 기다리는 시간 s (사용자 실습 코드 값)
DO_CLOSE, DO_OPEN = 1, 2   # 컨트롤 박스 디지털 출력: 1번 = 닫기, 2번 = 열기 (사용자 지정)
PICK_JVEL, PICK_JACC = 20, 40  # 접근 movej 속도 deg/s, deg/s2 (속도 비율이 곱해짐)
# ────────────────────────────────


def main(args=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--here", action="store_true")
    ap.add_argument("--pick", action="store_true", help="칼 집기 순서만 실행하고 끝낸다")
    ap.add_argument("--frame", action="store_true",
                    help="FRAME_X1~3으로 사용자 좌표계를 등록하고 끌기(dx, dy)를 그 좌표계에서 한다")
    ap.add_argument("--no-force", action="store_true",
                    help="힘 제어를 걸지 않고 접촉(CONTACT_N)한 높이 그대로 끈다 (힘 제어 문제 해결 전 시험용)")
    ap.add_argument("--force", type=float, default=5.0, help="누르는 힘 N")
    ap.add_argument("--speed", type=float, default=5.0, help="자르는 속도 mm/s (속도 비율이 곱해짐)")
    ap.add_argument("--dx", type=float, default=100.0)
    ap.add_argument("--dy", type=float, default=0.0)
    ap.add_argument("--passes", type=int, default=1)
    ap.add_argument("--offsets", default="0",
                    help="여러 줄: 줄마다 P_START에서 옮길 거리 mm, 쉼표로 구분 (예: 0,50,100). 긋는 방향은 모든 줄이 같다")
    ap.add_argument("--offset-axis", default="x", choices=["x", "y"],
                    help="--offsets를 옮기는 축 (cut_ref 기준). y+로 그을 때는 x")
    ap.add_argument("--air", action="store_true",
                    help="공중 예행: 접촉 찾기(하강)를 하지 않고 P_START 높이 그대로 같은 경로를 따라간다. 힘 제어도 안 건다")
    ap.add_argument("--overrun", type=float, default=OVERRUN,
                    help="끝점 연장 mm: 끌기(dx, dy)를 같은 방향으로 이만큼 더 간다 (기본 positions.OVERRUN, 0~OVERRUN_MAX)")
    ap.add_argument("--note", default="")
    ap.add_argument("--op-speed", type=int, default=35, choices=range(1, 101), metavar="1~100",
                    help="작업(접촉 찾기·끌기) 때 change_operation_speed %% (기본 35, 사용자 규칙 2026-12-12)")
    ap.add_argument("--move-speed", type=int, default=50, choices=range(1, 101), metavar="1~100",
                    help="일반 이동(시작점·줄 옮기기·들어 올리기·칼 집기) 때 change_operation_speed %% (기본 50)")
    a = ap.parse_args()
    offs = [float(v) for v in a.offsets.split(",")]
    if a.air:
        a.no_force = True
    if not 0 <= a.overrun <= OVERRUN_MAX:
        print(f"끝점 연장 {a.overrun:g}mm가 0~{OVERRUN_MAX:g} 밖 -> 종료")
        return
    L = math.hypot(a.dx, a.dy)
    cdx, cdy = (a.dx * (L + a.overrun) / L, a.dy * (L + a.overrun) / L) if L > 0 else (0.0, 0.0)   # 연장한 끌기 벡터 (cut_ref)

    rclpy.init(args=args)
    node = rclpy.create_node("cut_force_dsr", namespace=ROBOT_ID)
    DR_init.__dsr__node = node

    try:
        from DSR_ROBOT2 import (
            set_tool, set_tcp, get_tool, get_tcp, change_operation_speed,
            get_current_posx, get_tool_force, fkin, ikin,
            task_compliance_ctrl, set_desired_force, check_force_condition,
            release_force, release_compliance_ctrl,
            movel, amovel, movej, check_motion, wait, set_digital_output, ON, OFF,
            set_user_cart_coord, coord_transform,
            DR_BASE, DR_AXIS_X, DR_AXIS_Y, DR_AXIS_Z, DR_MV_MOD_REL, DR_FC_MOD_ABS,
        )
        from DR_common2 import posx, posj
    except ImportError as e:
        node.get_logger().info(f"Error importing DSR_ROBOT2 : {e}")
        rclpy.shutdown()
        return

    stop_cli = node.create_client(MoveStop, "dsr_controller2/motion/move_stop")   # DRL 함수 없음 (승인됨)

    # 서비스 연결 대기 (연결 전 요청이 유실되어 영원히 멈추는 문제 방지)
    import DSR_ROBOT2 as dr
    for cli in (dr._ros2_set_current_tool, dr._ros2_set_current_tcp,
                dr._ros2_get_current_tool, dr._ros2_get_current_tcp,
                dr._ros2_change_operation_speed,
                dr._ros2_get_current_posx, dr._ros2_get_tool_force, dr._ros2_fkin, dr._ros2_ikin,
                dr._ros2_task_compliance_ctrl, dr._ros2_set_desired_force,
                dr._ros2_check_force_condition, dr._ros2_release_force,
                dr._ros2_release_compliance_ctrl,
                dr._ros2_movel, dr._ros2_movej, dr._ros2_check_motion,
                dr._ros2_set_digital_output, dr._ros2_set_user_cart_coord2, dr._ros2_coord_transform,
                stop_cli):
        while not cli.wait_for_service(timeout_sec=2.0):
            node.get_logger().info(f"waiting for {cli.srv_name} ...")
    node.get_logger().info("로봇 서비스 연결 완료")

    try:
        # 공구·TCP: set이 -1이면(autonomous 모드) 현재 이름이 맞는지 확인하고 맞을 때만 진행
        r_tool, r_tcp = set_tool(TOOL_NAME), set_tcp(TCP_NAME)
        cur_tool, cur_tcp = get_tool(), get_tcp()
        print(f"set_tool={r_tool}, set_tcp={r_tcp} / 현재 공구={cur_tool!r}, TCP={cur_tcp!r}")
        if cur_tool != TOOL_NAME or cur_tcp != TCP_NAME:
            print(f"공구/TCP가 {TOOL_NAME!r}/{TCP_NAME!r}가 아님 -> 종료 (TP에서 선택)")
            return

        if a.here:
            p, sol = get_current_posx(DR_BASE)
            print("P_START = [" + ", ".join(f"{v:.2f}" for v in p) + "]")
            return

        if a.pick:
            r = change_operation_speed(a.move_speed)
            print(f"change_operation_speed({a.move_speed}) [이동] = {r}")
            if r != 0:
                print("속도 비율 설정 실패 -> 종료")
                return
            # 1) 그리퍼 열기: 1번 OFF, 2번 ON
            r1, r2 = set_digital_output(DO_CLOSE, OFF), set_digital_output(DO_OPEN, ON)
            print(f"  열기 set_digital_output({DO_CLOSE},OFF)={r1}, ({DO_OPEN},ON)={r2}")
            if r1 != 0 or r2 != 0:
                print("그리퍼 열기 실패 -> 종료")
                return
            wait(GRIP_WAIT)
            # 2) 접근 위치 = 집는 위치의 PICK_DROP mm 위 (fkin → z + PICK_DROP → ikin, DRL) -> 3) 수직 하강
            pk = fkin(posj(P_TOOL_PICK_J), DR_BASE)
            if isinstance(pk, int):
                print("fkin 실패 -> 종료")
                return
            ap = ikin(posx([pk[0], pk[1], pk[2] + PICK_DROP, pk[3], pk[4], pk[5]]), PICK_SOL, DR_BASE)
            if isinstance(ap, int):
                print("ikin 실패 -> 종료")
                return
            print(f"  집는 위치 fkin = {[round(v, 2) for v in pk]}")
            print(f"  접근 위치(z +{PICK_DROP}) ikin sol {PICK_SOL} = {[round(v, 2) for v in ap]}")
            if max(abs(ap[i] - P_TOOL_PICK_J[i]) for i in range(6)) > PICK_J_TOL:
                print(f"접근 관절값이 집는 관절값과 {PICK_J_TOL}도 넘게 다름(팔 모양이 다른 해) -> 움직이지 않고 종료")
                return
            r = movej(posj(list(ap)), vel=PICK_JVEL, acc=PICK_JACC)
            print(f"  movej(접근) = {r}")
            if r != 0:
                print("접근 이동 실패 -> 종료")
                return
            r = movel(posx([0, 0, -PICK_DROP, 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
            p, sol = get_current_posx(DR_BASE)
            print(f"  movel z -{PICK_DROP} = {r}, 도착 {[round(v, 2) for v in p]}, 힘 {get_tool_force(DR_BASE)}")
            if r != 0:
                print("하강 실패 -> 그리퍼를 닫지 않고 종료 (TP에서 확인)")
                return
            # 4) 그리퍼 닫기: 2번 OFF, 1번 ON
            r2, r1 = set_digital_output(DO_OPEN, OFF), set_digital_output(DO_CLOSE, ON)
            print(f"  닫기 set_digital_output({DO_OPEN},OFF)={r2}, ({DO_CLOSE},ON)={r1}")
            if r1 != 0 or r2 != 0:
                print("그리퍼 닫기 실패 -> 들어 올리지 않고 종료")
                return
            wait(GRIP_WAIT)
            # 5) 수직 상승
            r = movel(posx([0, 0, PICK_DROP, 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
            print(f"  movel z +{PICK_DROP} = {r}")
            print("집기 완료" if r == 0 else "상승 실패")
            return

        r = change_operation_speed(a.move_speed)
        print(f"change_operation_speed({a.move_speed}) [이동] = {r}")
        if r != 0:
            print("속도 비율 설정 실패 -> 종료")
            return

        cut_ref = DR_BASE
        if a.frame:
            if None in (FRAME_X1, FRAME_X2, FRAME_X3):
                print("FRAME_X1~3이 비어 있음 -> --here로 세 점을 읽어 넣은 뒤 실행")
                return
            cut_ref = set_user_cart_coord(x1=posx(FRAME_X1), x2=posx(FRAME_X2), x3=posx(FRAME_X3), pos=posx(FRAME_X1))
            print(f"set_user_cart_coord = {cut_ref}")
            if cut_ref < 101:
                print("사용자 좌표계 등록 실패 -> 종료")
                return
            for nm, pt in (("X1", FRAME_X1), ("X2", FRAME_X2), ("X3", FRAME_X3)):
                print(f"  {nm} 사용자 좌표 = {coord_transform(posx(pt), DR_BASE, cut_ref)}")
            # 안전 확인: P_START는 판 위 공중이므로 사용자 좌표 z가 0보다 커야 한다.
            # 0 이하면 Z축이 뒤집혔거나 변환이 안 된 것(가상 로봇 3.0.1에서 실제로 0이 나옴) -> 사용자 좌표계로 끌면 판으로 파고들 수 있어 중단
            ps_uf = coord_transform(posx(P_START), DR_BASE, cut_ref)
            print(f"  P_START 사용자 좌표 = {ps_uf}")
            if ps_uf[2] <= 0:
                print("P_START의 사용자 좌표 z가 0 이하 -> 좌표계가 이상함, 종료")
                return

        tag = ("UF_" if a.frame else "") + ("AIR_" if a.air else "") + (f"L{len(offs)}_" if len(offs) > 1 else "") + ("NF" if a.no_force else f"F{a.force:g}") + f"_v{a.speed:g}_op{a.op_speed}_mv{a.move_speed}_ov{a.overrun:g}" + (f"_{a.note}" if a.note else "")
        out = f"cutlog_{datetime.now():%Y%m%d_%H%M%S}_{tag}.csv"
        f = open(out, "w", newline="", encoding="utf-8")
        w = csv.writer(f)
        w.writerow(["line", "offset", "pass", "phase", "t", "x", "y", "z", "rx", "ry", "rz",
                    "fx", "fy", "fz", "mx", "my", "mz", "event"])

        print(("힘 제어 없음(접촉 높이 유지)" if a.no_force else f"누르는 힘 {a.force}N") + f", 속도 {a.speed}mm/s x 작업 {a.op_speed}% (이동 {a.move_speed}%), "
              f"이동 ({a.dx}, {a.dy})mm + 끝점 연장 {a.overrun:g}mm = ({cdx:.2f}, {cdy:.2f}), {a.passes}회, 줄 {a.offset_axis} {offs}" + (" [공중 예행]" if a.air else "") + f" -> {out}")
        result = "ok"
        prev_off = None     # 앞 줄의 off (None = 첫 줄)
        for li, off, n in [(i + 1, o, k) for i, o in enumerate(offs) for k in range(1, a.passes + 1)]:
            if prev_off is None:
                # 첫 줄: P_START(공중)로 간 뒤 cut_ref 기준으로 off만큼 옮긴다 (공중 높이 그대로)
                r = movel(posx(P_START), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
                if r == 0 and off != 0:
                    r = movel(posx([off, 0, 0, 0, 0, 0] if a.offset_axis == "x" else [0, off, 0, 0, 0, 0]),
                              vel=MOVE_VEL, acc=MOVE_ACC, ref=cut_ref, mod=DR_MV_MOD_REL)
            else:
                # 다음 줄(사용자 요청 2026-12-12): P_START로 돌아가지 않는다.
                # 앞 줄 끝에서 LIFT만큼 든 높이 그대로 다음 줄 시작점 위로 바로 간 뒤(cut_ref 상대 이동), P_START 높이까지 내린다.
                #   앞 줄 끝 = 앞 줄 시작 + 연장한 (cdx, cdy) 이므로 다음 시작까지 = (off - prev_off) - (dx, dy)
                step = off - prev_off
                r = movel(posx([(step if a.offset_axis == "x" else 0) - cdx, (step if a.offset_axis == "y" else 0) - cdy, 0, 0, 0, 0]),
                          vel=MOVE_VEL, acc=MOVE_ACC, ref=cut_ref, mod=DR_MV_MOD_REL)
                if r == 0:
                    # 시작 높이는 P_START z로 (앞 줄 접촉 높이로 내려가면 칼이 판에 박힐 수 있음, 2026-12-12 수정)
                    p, sol = get_current_posx(DR_BASE)
                    r = movel(posx([0, 0, P_START[2] - p[2], 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
            prev_off = off
            if r != 0:
                print(f"  {li}번 줄 시작 위치 이동 실패(movel={r}) -> 중단")
                result = "start_move_failed"
                break
            wait(0.5)
            t0 = time.monotonic()
            p, sol = get_current_posx(DR_BASE)
            w.writerow([li, off, n, "air", round(time.monotonic() - t0, 4), *p, *get_tool_force(DR_BASE), "before_press"])
            z0 = p[2]
            result = "ok"
            try:
                # 작업 구간(접촉 찾기·끌기)은 작업 속도로
                if change_operation_speed(a.op_speed) != 0:
                    raise RuntimeError("op_speed_failed")
                # 0) --air: 내려가지 않는다 (공중 예행)
                if not a.air:
                    # 1) 접근: 위치 제어(amovel)로 Z를 MAX_DESCENT만큼 내리며 접촉(|Fz| >= CONTACT_N)을 찾는다
                    #    (Tool Weight 보정 상태에서 공중 힘 제어로는 내려가지 않아 바꿈, 2026-12-11)
                    amovel(posx([0, 0, -MAX_DESCENT, 0, 0, 0]), vel=APPROACH_VEL, acc=APPROACH_VEL * 4,
                           ref=DR_BASE, mod=DR_MV_MOD_REL)
                    wait(0.05)
                    touched = False
                    while check_motion() != 0:
                        p, sol = get_current_posx(DR_BASE)
                        w.writerow([li, off, n, "approach", round(time.monotonic() - t0, 4), *p, *get_tool_force(DR_BASE), ""])
                        if check_force_condition(DR_AXIS_Z, min=CONTACT_N, ref=DR_BASE) == 0:
                            fut = stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP))
                            rclpy.spin_until_future_complete(node, fut)
                            print(f"  접촉 -> move_stop(DR_QSTOP) success={fut.result().success if fut.result() else None}")
                            touched = True
                            break
                    while check_motion() != 0:      # 정지 완료까지 기다림 (task_compliance_ctrl은 정지 상태에서 불러야 함)
                        wait(0.01)
                    p, sol = get_current_posx(DR_BASE)
                    w.writerow([li, off, n, "approach", round(time.monotonic() - t0, 4), *p, *get_tool_force(DR_BASE),
                                "contact" if touched else "no_contact"])
                    if not touched:
                        raise RuntimeError("no_contact")

                # 2) 누르기: Z만 힘 제어, X·Y는 위치 유지 (--no-force면 건너뛰고 접촉 높이 그대로 끈다)
                if not a.no_force:
                    r = task_compliance_ctrl(stx=[3000, 3000, 3000, 200, 200, 200], time=0)
                    print(f"  task_compliance_ctrl = {r}")
                    if r != 0:
                        raise RuntimeError("compliance_rejected")
                    r = set_desired_force(fd=[0, 0, -a.force, 0, 0, 0], dir=[0, 0, 1, 0, 0, 0],
                                          time=0, mod=DR_FC_MOD_ABS)
                    print(f"  set_desired_force = {r}")
                    if r != 0:
                        raise RuntimeError("force_rejected")
                    t_press = time.monotonic()
                    while check_force_condition(DR_AXIS_Z, min=0.8 * a.force, ref=DR_BASE) != 0:
                        p, sol = get_current_posx(DR_BASE)
                        w.writerow([li, off, n, "press", round(time.monotonic() - t0, 4), *p, *get_tool_force(DR_BASE), ""])
                        if time.monotonic() - t_press > PRESS_TIMEOUT:
                            raise RuntimeError("press_timeout")
                    p, sol = get_current_posx(DR_BASE)
                    w.writerow([li, off, n, "press", round(time.monotonic() - t0, 4), *p, *get_tool_force(DR_BASE), "force_reached"])
                    wait(0.3)

                if a.dx == 0 and a.dy == 0:
                    # 끌지 않고 힘 제어만 유지하며 기록 (접촉 상태에서 힘 제어가 목표 힘을 만드는지 확인용)
                    t_hold = time.monotonic()
                    while time.monotonic() - t_hold < HOLD_TIME:
                        p, sol = get_current_posx(DR_BASE)
                        w.writerow([li, off, n, "hold", round(time.monotonic() - t0, 4), *p, *get_tool_force(DR_BASE), ""])
                    raise RuntimeError("hold_done")

                # 3) 끌기: 힘 제어를 유지한 채(--no-force면 접촉 높이 그대로) 상대 이동(비동기), 끝날 때까지 기록
                pc0, sol = get_current_posx(DR_BASE)   # 끌기 시작 위치 (끈 거리 기록용)
                amovel(posx([cdx, cdy, 0, 0, 0, 0]), vel=a.speed, acc=a.speed * 4,
                       ref=cut_ref, mod=DR_MV_MOD_REL)
                wait(0.05)
                while check_motion() != 0:
                    p, sol = get_current_posx(DR_BASE)
                    w.writerow([li, off, n, "cut", round(time.monotonic() - t0, 4), *p, *get_tool_force(DR_BASE), ""])
                    if (check_force_condition(DR_AXIS_X, min=SIDE_LIMIT, ref=DR_BASE) == 0 or
                            check_force_condition(DR_AXIS_Y, min=SIDE_LIMIT, ref=DR_BASE) == 0):
                        fut = stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP))
                        rclpy.spin_until_future_complete(node, fut)
                        print(f"  move_stop(DR_QSTOP) success={fut.result().success if fut.result() else None}")
                        raise RuntimeError("side_force_limit")
                    if check_force_condition(DR_AXIS_Z, min=Z_LIMIT, ref=DR_BASE) == 0:
                        fut = stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP))
                        rclpy.spin_until_future_complete(node, fut)
                        print(f"  move_stop(DR_QSTOP) success={fut.result().success if fut.result() else None}")
                        raise RuntimeError("z_force_limit")
                p, sol = get_current_posx(DR_BASE)
                w.writerow([li, off, n, "cut", round(time.monotonic() - t0, 4), *p, *get_tool_force(DR_BASE), "cut_end"])
                print(f"  끈 거리 {math.dist(pc0[:3], p[:3]):.2f}mm (목표 {L:g} + 연장 {a.overrun:g} = {L + a.overrun:g})")
            except RuntimeError as e:
                result = str(e)
                p, sol = get_current_posx(DR_BASE)
                w.writerow([li, off, n, "abort", round(time.monotonic() - t0, 4), *p, *get_tool_force(DR_BASE), result])
            finally:
                # 4) 어떤 경우에도 힘 제어 해제 후 들어 올리기 (--no-force는 힘 제어를 켜지 않았으므로 해제하지 않음)
                if not a.no_force:
                    r_f = release_force(time=0.3)
                    wait(0.4)
                    r_c = release_compliance_ctrl()
                    print(f"  release_force = {r_f}, release_compliance_ctrl = {r_c}")
                r_s = change_operation_speed(a.move_speed)   # 들어 올리기부터는 이동 속도
                if r_s != 0:
                    print(f"  이동 속도 복귀 실패({r_s}) -> 작업 속도로 들어 올림")
                movel(posx([0, 0, LIFT, 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
                f.flush()
            print(f"  {li}번 줄(off {off}) {n}회차: {result}")
            if result != "ok":
                break
        f.close()
        print("기록:", out)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
