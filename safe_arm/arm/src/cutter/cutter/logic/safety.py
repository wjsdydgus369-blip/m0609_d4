"""연결 확인·정지·상승. 정지는 DSR_ROBOT2에 함수가 없어 move_stop 서비스를 직접 부른다(사용자 승인).
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다."""
import rclpy
import types
from dsr_msgs2.srv import MoveStop, GetRobotState, CheckMotion
import DSR_ROBOT2 as dr
from DSR_ROBOT2 import get_tcp, get_current_posx, change_operation_speed, movel, wait, DR_BASE, DR_MV_MOD_REL
from DR_common2 import posx
from params import TCP_NAME, DR_QSTOP, AIR_Z, MOVE_SPEED, MOVE_VEL, MOVE_ACC, STOP_TRIES, STOP_WAIT, FIRST_CALL_WAIT_S, REQ_TIMEOUT_S, REQ_TRIES, MOVE_CHECK_S, MOVE_IDLE_CHECKS

_node = None
_stop_cli = None


def connect(node):
    """move_stop 클라이언트를 만들고 쓰는 서비스가 모두 뜰 때까지 기다린다"""
    watch(node)
    for cli in (dr._ros2_get_current_tcp, dr._ros2_get_current_posx, dr._ros2_get_current_posj, dr._ros2_set_user_cart_coord2,
                dr._ros2_coord_transform, dr._ros2_fkin, dr._ros2_change_operation_speed, dr._ros2_movel,
                dr._ros2_check_motion, dr._ros2_check_force_condition, dr._ros2_get_tool_force, _stop_cli):
        while not cli.wait_for_service(timeout_sec=2.0):
            print("waiting for", cli.srv_name)
    # 서비스가 보여도 바로 보낸 첫 요청의 답이 가끔 안 온다(12-17 측정) → 드라이버 쪽이 이 프로그램을 알 때까지 기다린 뒤 첫 요청
    wait(FIRST_CALL_WAIT_S)
    # 12-18: 첫 요청도 요청 감시(watch)를 거친다 → 답이 없으면 다시 보내고, 끝내 없으면 움직이지 않은 채 종료 5
    dr.get_robot_state()


# ---- 요청 감시 (12-18 사용자 지시: 팀원 웹 robot_monitor.py가 보내고 받는 방식을 자동 공정 전체에 적용, 우리 것과 병합) ----
# 웹 방식: 서비스가 보이는지 확인 → 보냄 → REQUEST_TIMEOUT_S 안에 답이 없으면 그 요청을 버리고(remove_pending_request) 다시 보냄.
# 우리 것: quick_stop(3번×1초), 첫 요청 시간 제한(12-18) → 첫 요청 제한은 아래로 합침(connect에서 dr.get_robot_state()).
# DSR_ROBOT2 함수는 모두 "_ros2_<이름>.call_async(req) → rclpy.spin_until_future_complete(g_node, future)" 순서로 부르고
# rclpy는 이 한 곳에만 쓴다(241곳, grep). 그래서 DSR_ROBOT2 안의 rclpy만 아래 _spin으로 바꾸면 우리 코드의 DRL 호출은 그대로 두고
# 모든 요청(읽기·쓰기·설정·이동)에 시간 제한이 걸린다.
#  - 읽기·쓰기·설정, 바로 답이 오는 이동(amovel 등): REQ_TIMEOUT_S마다 다시 보냄, REQ_TRIES번.
#    단 이동은 다시 보내기 전에 check_motion: 움직이는 중이면 명령이 들어간 것 → 성공으로 보고 진행. 멈춰 있어도 상대 이동(mod=1)은 두 번 움직일 수 있어 다시 보내지 않음.
#  - 끝나야 답이 오는 이동(movel·movej·mwait 동기): 다시 보내지 않음. MOVE_CHECK_S마다 check_motion, 멈춤이 MOVE_IDLE_CHECKS번 이어지면
#    상태 1(대기)이면 도착으로 보고 진행, 아니면 실패(-1)로 넘김.
#  - 끝내 답이 없으면: 정지(quick_stop) 뒤 종료 5. 늦게 온 옛 답은 버린다.
_sent = {}


def watch(node):
    """DSR_ROBOT2의 모든 요청에 시간 제한·다시 보내기를 건다. 여러 번 불러도 한 번만 건다"""
    global _node, _stop_cli
    _node = node
    if _stop_cli is None:
        _stop_cli = node.create_client(MoveStop, "dsr_controller2/motion/move_stop")
    if isinstance(dr.rclpy, types.SimpleNamespace):
        return
    for cli in [v for k, v in vars(dr).items() if k.startswith("_ros2_") and hasattr(v, "call_async")]:
        cli._orig_call_async = cli.call_async
        cli.call_async = (lambda c: (lambda req: _sent.setdefault(id(f := c._orig_call_async(req)), (c, req, f)) and f))(cli)
    dr.rclpy = types.SimpleNamespace(spin_until_future_complete=_spin)


def _ask(cli, req, timeout=REQ_TIMEOUT_S):
    """감시용 요청 한 번(다시 보내지 않음): 답 또는 None"""
    f = getattr(cli, "_orig_call_async", cli.call_async)(req)
    rclpy.spin_until_future_complete(_node, f, timeout_sec=timeout)
    if f.done():
        return f.result()
    cli.remove_pending_request(f)
    return None


def _spin(node, fut, timeout_sec=None):
    """DSR_ROBOT2가 부르는 spin_until_future_complete 대신. fut에 답(또는 None = 실패 -1)을 채운다"""
    cli, req, _ = _sent.pop(id(fut), (None, None, None))
    if cli is None:
        return rclpy.spin_until_future_complete(node, fut, timeout_sec=timeout_sec)
    kind, name = type(req).__name__, cli.srv_name.rsplit("/", 1)[-1]
    move = kind.startswith("Move") and not kind.startswith(("MoveStop", "MovePause", "MoveResume"))
    if move and getattr(req, "sync_type", 0) == 0:
        idle = 0
        while True:
            rclpy.spin_until_future_complete(node, fut, timeout_sec=MOVE_CHECK_S)
            if fut.done():
                return
            m = _ask(dr._ros2_check_motion, CheckMotion.Request())
            idle = idle + 1 if (m is not None and m.status == 0) else 0
            if idle >= MOVE_IDLE_CHECKS:
                cli.remove_pending_request(fut)
                rs = _ask(dr._ros2_get_robot_state, GetRobotState.Request())
                ok = rs is not None and rs.robot_state == 1
                print(f"  [요청감시] {name} 답 없음, 로봇 멈춤 {idle}번 확인, 상태 {rs.robot_state if rs else '?'} → {'도착으로 보고 진행' if ok else '실패(-1)로 넘김'}", flush=True)
                fut.set_result(cli.srv_type.Response(success=True) if ok else None)
                return
    cur = fut
    for k in range(REQ_TRIES):
        rclpy.spin_until_future_complete(node, cur, timeout_sec=REQ_TIMEOUT_S)
        if cur.done():
            if cur is not fut:
                fut.set_result(cur.result())
                print(f"  [요청감시] {name} {k + 1}번째에 답 받음", flush=True)
            return
        cli.remove_pending_request(cur)
        if move:
            m = _ask(dr._ros2_check_motion, CheckMotion.Request())
            if m is not None and m.status != 0:
                print(f"  [요청감시] {name} 답 없음, 로봇이 움직이는 중 → 명령 들어감으로 보고 진행", flush=True)
                fut.set_result(cli.srv_type.Response(success=True))
                return
            if getattr(req, "mode", 0) != 0:
                print(f"  [요청감시] {name}(상대 이동) 답 없음, 로봇 멈춤 → 두 번 움직일 수 있어 다시 보내지 않음", flush=True)
                break
        print(f"  [요청감시] {name} 답 없음 {k + 1}/{REQ_TRIES} ({REQ_TIMEOUT_S:g}초) → 버리고 다시 보냄", flush=True)
        if cli.wait_for_service(timeout_sec=REQ_TIMEOUT_S):
            cur = cli._orig_call_async(req)
    print(f"중단: 드라이버가 {name} 요청에 끝내 답하지 않음 → 정지 후 종료. 다시 실행하거나 드라이버를 확인", flush=True)
    quick_stop()
    raise SystemExit(5)


def tcp_ok():
    """TP에서 선택된 TCP가 칼(TCP_NAME)인지"""
    return get_tcp() == TCP_NAME


def quick_stop():
    """진행 중인 amovel을 Quick stop으로 멈춘다 → 성공 True. STOP_WAIT초 안에 성공 응답이 없으면 STOP_TRIES번까지 다시 보내고, 끝내 실패면 False"""
    for _ in range(STOP_TRIES):
        fut = _stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP))
        rclpy.spin_until_future_complete(_node, fut, timeout_sec=STOP_WAIT)
        if fut.done() and fut.result() is not None and fut.result().success:
            return True
    print("STOP_FAILED: move_stop 응답 없음 또는 실패 → 물리 비상정지를 누르세요")
    return False


def lift_to_air():
    """자세는 그대로 두고 베이스 z AIR_Z까지 올린다 → movel 결과(0 = 성공)"""
    change_operation_speed(MOVE_SPEED)
    p, _ = get_current_posx(DR_BASE)
    return movel(posx([0, 0, max(AIR_Z - p[2], 0), 0, 0, 0]), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE, mod=DR_MV_MOD_REL)
