"""연결 확인·정지·상승. 정지는 DSR_ROBOT2에 함수가 없어 move_stop 서비스를 직접 부른다(사용자 승인).
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다."""
import os
import sys
import signal
import atexit
import rclpy
from dsr_msgs2.srv import MoveStop, GetRobotState
import DSR_ROBOT2 as dr
import dsr_guard
from DSR_ROBOT2 import get_tcp, get_current_posx, change_operation_speed, movel, wait, DR_BASE, DR_MV_MOD_REL
from DR_common2 import posx
from params import TCP_NAME, DR_QSTOP, AIR_Z, MOVE_SPEED, MOVE_VEL, MOVE_ACC, STOP_TRIES, STOP_WAIT, FIRST_CALL_WAIT_S, FIRST_CALL_TIMEOUT_S, FIRST_CALL_TRIES

_node = None
_stop_cli = None


def attach(node):
    """정지 클라이언트·요청 시간 제한·종료 보호만 건다(서비스 기다리기 없음). home.py처럼 connect를 안 쓰는 스크립트용"""
    global _node, _stop_cli
    if _node is node:
        return
    _node = node
    _stop_cli = node.create_client(MoveStop, "dsr_controller2/motion/move_stop")
    dsr_guard.STOP_FN = quick_stop
    dsr_guard.install(node, dr)   # 12-18: 모든 DSR 요청에 시간 제한·다시 보내기 (끝내 답이 없으면 정지 후 종료 6)
    install_exit_guard()          # 12-18: 예외·Ctrl+C·SIGTERM으로 끝나면 정지·순응 해제


def watch(node):
    """팀 dev/arm 86da278(12-18 12:58)의 safety.watch와 같은 이름. 같은 일(모든 DSR 요청에 시간 제한)을 dsr_guard 하나로 한다.
    합치면서 dsr_guard를 남긴 까닭(두 개를 같이 걸면 요청이 두 번 감싸짐):
      - 끌기·접촉 찾기(amovel) 중 읽기 답을 0.15초×6만 기다림(86da278은 5초×3 = 최대 15초 동안 힘 감시 없이 칼이 감. 접촉 찾기 3.5mm/s면 50mm)
      - 동기 이동 답이 사라지면 멈춤만이 아니라 지금 위치를 목표·보낸 자리와 비교(안 들어간 이동을 '도착'으로 보지 않음)
      - Ctrl+C·SIGTERM·예외로 끝날 때 정지·순응 해제(install_exit_guard)
    86da278에서 살린 것: 첫 요청도 감시를 거친다(connect 끝의 첫 요청), 끝내 답이 없으면 정지 후 종료(여기서는 6, 86da278은 5 = 첫 요청 무응답과 겹쳐 6으로 나눔)"""
    attach(node)


def connect(node):
    """move_stop 클라이언트를 만들고 쓰는 서비스가 모두 뜰 때까지 기다린다"""
    attach(node)
    for cli in (dr._ros2_get_current_tcp, dr._ros2_get_current_posx, dr._ros2_get_current_posj, dr._ros2_set_user_cart_coord2,
                dr._ros2_coord_transform, dr._ros2_fkin, dr._ros2_change_operation_speed, dr._ros2_movel,
                dr._ros2_check_motion, dr._ros2_check_force_condition, dr._ros2_get_tool_force, _stop_cli):
        while not cli.wait_for_service(timeout_sec=2.0):
            print("waiting for", cli.srv_name)
    # 서비스가 보여도 바로 보낸 첫 요청의 답이 가끔 안 온다(12-17 측정) → 드라이버 쪽이 이 프로그램을 알 때까지 기다린 뒤 첫 요청
    wait(FIRST_CALL_WAIT_S)
    # 12-18 사용자 승인: DSR_ROBOT2 함수는 답이 올 때까지 끝없이 기다린다(12:07 자동 공정 뒤 첫 절단이 get_robot_state에서 40초 멈춤)
    # → 첫 요청만 서비스를 직접 불러 FIRST_CALL_TIMEOUT_S초씩 기다리고, 답이 없으면 다시 보낸다. 끝내 없으면 움직이지 않고 끝낸다
    for k in range(FIRST_CALL_TRIES):
        fut = dr._ros2_get_robot_state.call_async(GetRobotState.Request())
        rclpy.spin_until_future_complete(node, fut, timeout_sec=FIRST_CALL_TIMEOUT_S)
        if fut.done() and fut.result() is not None:
            if k:
                print(f"  첫 요청 {k + 1}번째에 답 받음 (로봇 상태 {fut.result().robot_state})", flush=True)
            _reset_compliance()
            return
        print(f"  첫 요청(로봇 상태 읽기) 답 없음 {k + 1}/{FIRST_CALL_TRIES} ({FIRST_CALL_TIMEOUT_S:g}초) → 다시 보냄", flush=True)
    print("중단: 드라이버가 답하지 않음 → 움직이지 않고 끝냄. 다시 실행하거나 드라이버를 확인", flush=True)
    raise SystemExit(5)


def tcp_ok():
    """TP에서 선택된 TCP가 칼(TCP_NAME)인지"""
    return get_tcp() == TCP_NAME


def _reset_compliance():
    """시작할 때 한 번: 앞 스크립트가 순응 제어를 켠 채 죽었으면 푼다(켜져 있지 않을 때 불러도 상태는 그대로).
    COMPLIANCE_RESET=0이면 하지 않음"""
    if os.environ.get("COMPLIANCE_RESET") == "0":
        return
    try:
        r = dr.release_compliance_ctrl()
        if r not in (0, None):
            print(f"  시작 순응 해제 결과 {r} (켜져 있지 않았으면 무시)", flush=True)
    except Exception as e:
        print(f"  시작 순응 해제 건너뜀: {e!r}", flush=True)


def quick_stop():
    """진행 중인 amovel을 Quick stop으로 멈춘다 → 성공 True. STOP_WAIT초 안에 성공 응답이 없으면 STOP_TRIES번까지 다시 보내고,
    그래도 안 되면 새 노드로 한 번 더(12-18). 끝내 실패면 False → 부른 쪽은 더 움직이지 않고 끝낸다(line_cut 종료 4)"""
    for _ in range(STOP_TRIES):
        fut = _stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP))
        rclpy.spin_until_future_complete(_node, fut, timeout_sec=STOP_WAIT)
        if fut.done() and fut.result() is not None and fut.result().success:
            return True
        try:
            _stop_cli.remove_pending_request(fut)
        except Exception:
            pass
    if _stop_fresh():
        print("  move_stop: 새 노드로 보내 성공", flush=True)
        return True
    print("STOP_FAILED: move_stop 응답 없음 또는 실패 → 물리 비상정지를 누르세요", flush=True)
    return False


def _stop_fresh():
    """이 노드의 요청 길이 막혔을 때: 새 노드·새 클라이언트로 move_stop 한 번 (서비스 찾기 2초 + 답 2초)"""
    try:
        n = rclpy.create_node(f"stop_{os.getpid()}", namespace="dsr01")
        c = n.create_client(MoveStop, "dsr_controller2/motion/move_stop")
        if not c.wait_for_service(timeout_sec=2.0):
            return False
        fut = c.call_async(MoveStop.Request(stop_mode=DR_QSTOP))
        rclpy.spin_until_future_complete(n, fut, timeout_sec=2.0)
        ok = fut.done() and fut.result() is not None and fut.result().success
        n.destroy_node()
        return ok
    except Exception as e:
        print(f"  새 노드 move_stop 실패: {e!r}", flush=True)
        return False


# ── 스크립트가 죽어도 로봇이 서게 (2026-12-18, 넣어야할_기능_목록 2·3) ──
# amovel(끌기·접촉 찾기)은 비동기라 파이썬이 예외·Ctrl+C·SIGTERM으로 끝나면 로봇은 남은 목표까지 간다(힘 감시는 꺼진 채).
# → 신호는 SystemExit으로 바꿔 스택을 풀고, 끝날 때(atexit) 정상 종료가 아니면 move_stop + 순응 해제.
_EXIT = {"armed": False, "why": None}


def _on_signal(sig, _frame):
    _EXIT["why"] = f"신호 {signal.Signals(sig).name}"
    print(f"GUARD {signal.Signals(sig).name} 받음 → 정지하고 끝냄", flush=True)
    raise SystemExit(130 if sig == signal.SIGINT else 143)


def _on_exception(tp, val, tb):
    _EXIT["why"] = f"예외 {tp.__name__}"
    sys.__excepthook__(tp, val, tb)


def _at_exit():
    """정상으로 끝나면(스크립트가 rclpy.shutdown을 부름) 아무것도 안 한다. 신호·예외·드라이버 무응답이면 정지 + 순응 해제"""
    if not _EXIT["armed"] or not rclpy.ok():
        return
    why = _EXIT["why"]
    if why is None:   # sys.exit(n)으로 끝났는데 rclpy.shutdown 전 = 중간에 끝냄. 움직이는 중일 때만 세운다
        try:
            moving = dr.check_motion() != 0
        except BaseException:
            moving = True
        if not moving:
            return
        why = "움직이는 중에 끝남"
    dsr_guard.emergency(why)
    try:
        rclpy.shutdown()
    except Exception:
        pass


def install_exit_guard():
    """connect에서 한 번. 끄려면 EXIT_GUARD=0"""
    if _EXIT["armed"] or os.environ.get("EXIT_GUARD") == "0":
        return
    _EXIT["armed"] = True
    signal.signal(signal.SIGINT, _on_signal)    # rclpy의 신호 처리 대신(그건 컨텍스트를 먼저 끊어 move_stop을 못 보냄)
    signal.signal(signal.SIGTERM, _on_signal)   # 웹 비상정지·건너뛰기의 _kill_group이 먼저 보내는 신호
    sys.excepthook = _on_exception
    atexit.register(_at_exit)


def lift_to_air(slow_mm=0.0):
    """자세는 그대로 두고 베이스 z AIR_Z까지 올린다 → movel 결과(0 = 성공).
    slow_mm > 0이면 처음 그만큼은 params.EXIT_VEL로 천천히(칼을 자재에서 뺄 때 판이 들리지 않게, 12-18)"""
    change_operation_speed(MOVE_SPEED)
    p, _ = get_current_posx(DR_BASE)
    if slow_mm > 0:
        import params as _pm
        _d = min(slow_mm, max(AIR_Z - p[2], 0))
        if _d > 0:
            r = movel(posx([0, 0, _d, 0, 0, 0]), vel=_pm.EXIT_VEL, acc=_pm.EXIT_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
            if r != 0:
                return r
            p, _ = get_current_posx(DR_BASE)
    return movel(posx([0, 0, max(AIR_Z - p[2], 0), 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
