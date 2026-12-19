"""두산 드라이버 요청 시간 제한 (2026-12-18, "두산 로봇에서 요청이 자꾸 안 오는 문제").

DSR_ROBOT2의 함수는 모두 `client.call_async(req)` 뒤 `rclpy.spin_until_future_complete(node, future)`를
시간 제한 없이 부른다(DSR_ROBOT2.py 242곳). 답이 한 번 사라지면 스크립트가 그 자리에서 끝없이 멈춘다
(12-18 12:07 첫 요청 40초, 12:20 get_digital_output에서 멈춤). 끌기(amovel) 중이면 로봇은 계속 가는데
힘 감시가 멈춘 상태가 된다.

install(node, dr)을 한 번 부르면:
  - DSR_ROBOT2가 만든 모든 서비스 클라이언트의 call_async가 (클라이언트, 요청)을 기억하고,
  - 시간 제한 없이 부른 spin_until_future_complete만 아래 규칙으로 바꾼다
    (timeout_sec를 직접 준 호출 = 우리 코드의 직접 호출은 그대로 둔다).
      읽기(get_·check_·fkin 등):   READ_TIMEOUT_S씩 기다리고 READ_TRIES번까지 같은 요청을 다시 보냄.
                                   비동기 이동(끌기·접촉 찾기) 중에는 MOVING_READ_TIMEOUT_S씩(0.15초 × 6 = 최대 0.9초):
                                   그동안 칼이 감시 없이 가므로(접촉 찾기 3.5mm/s면 0.5mm) 짧게 본다
      설정(set_·change_·순응 등):  SET_TIMEOUT_S씩, SET_TRIES번까지 다시 보냄 (같은 값을 다시 쓰는 것이라 두 번 들어가도 같음)
      동기 이동(movel·movej 등):   다시 보내지 않음(두 번 움직일 수 있음). 3초마다 로봇에게 직접 물어(check_motion·지금 위치)
                                   멈춰 있고 목표에 와 있으면 "이동 끝"으로, 보내기 전 자리 그대로(요청이 안 들어감)면 한 번만 다시,
                                   가다가 멈췄으면 "실패(-1)"로 돌려준다(정지 명령을 받은 것일 수 있어 다시 보내지 않음).
                                   드라이버가 바빠 그 물음에도 답이 없으면 MOTION_TIMEOUT_S까지 기다림(10초마다 알림)
      비동기 이동(amovel 등):      ASYNC_TIMEOUT_S 뒤 로봇에게 물어 움직이는 중이거나 목표에 와 있으면 받아들여진 것으로,
                                   보내기 전 자리 그대로면(요청이 안 들어감) 한 번만 다시 보냄
  - 12-18 저녁(사용자 "무조건 움직이게"): 위 횟수를 다 써도 끝내지 않는다. 클라이언트를 새로 만들어(재연결) DSR_RECOVER_S(180초)까지 다시 보낸다.
    끌기·접촉 찾기 중 읽기가 끊기면 먼저 move_stop으로 칼을 세우고(감시 없이 가지 않게), 답이 돌아오면 cut_pass가 그 자리에서 이어 끈다.
    이동 답이 사라지고 로봇이 가다가 대기 상태(1)로 멈춰 있으면 목표(절대 좌표)로 DSR_MOTION_RESEND번까지 다시 보낸다(보호 정지 등이면 실패).
  - 그래도(3분) 답이 없으면 move_stop(Quick stop, 드라이버의 따로 된 콜백 그룹이라 다른 요청이 막혀도 받음)을 보내고
    순응 제어를 풀어 본 뒤 종료 코드 6으로 끝낸다. 마지막 줄 = "중단: 드라이버가 …에 답하지 않음"(웹이 그대로 보여 줌).
다시 보낸 횟수는 끝날 때 "DSR_GUARD …" 한 줄로 남는다(로그에서 grep).
끄려면 환경 변수 DSR_GUARD=0 (예전처럼 끝없이 기다림)."""
import math
import os
import time
import atexit
import rclpy
from params import (DSR_READ_TIMEOUT_S, DSR_READ_TRIES, DSR_MOVING_READ_TIMEOUT_S, DSR_MOVING_READ_TRIES, DSR_SET_TIMEOUT_S, DSR_SET_TRIES, DSR_MOTION_TIMEOUT_S,
                    DSR_ASYNC_TIMEOUT_S, DR_QSTOP, STOP_TRIES, STOP_WAIT, DSR_RECOVER_S, DSR_MOTION_RESEND)
import copy
MOTION_PROBE_S = 3.0   # 동기 이동 답을 기다리는 중 이만큼마다 로봇에게 직접 물어 본다(check_motion + 지금 위치)

EXIT_NO_ANSWER = 6
_orig_spin = None
_node = None
_meta = {}          # id(future) → (client, request, 서비스 이름, 종류)
_stats = {"calls": 0, "resent": 0, "late": 0, "worst_s": 0.0, "worst_srv": ""}
_fatal = False
_stop_cli = None
_dr = None          # DSR_ROBOT2 모듈 (확인용 읽기)
STOP_FN = None      # safety.connect가 safety.quick_stop을 넣는다(다시 보내기 + 새 노드로 한 번 더). 없으면 아래 quick_stop
MOTION_SRV = ("move_joint", "move_line", "move_jointx", "move_circle", "move_spline_joint", "move_spline_task",
              "move_blending", "move_spiral", "move_periodic", "move_wait", "move_home", "jog", "jog_multi")


def kind_of(srv_name, req):
    """서비스 이름·요청으로 종류: "read", "set", "motion", "async" """
    leaf = srv_name.rsplit("/", 1)[-1]
    if leaf in MOTION_SRV:
        return "async" if getattr(req, "sync_type", 0) == 1 else "motion"
    if leaf.startswith(("get_", "check_", "is_")) or leaf in ("fkin", "ikin", "trans", "coord_transform"):
        return "read"
    return "set"


def _limits(kind, req):
    """(한 번 기다리는 초, 보내는 횟수)"""
    if kind == "read":   # 비동기 이동(끌기·접촉 찾기) 중이면 짧게: 힘 감시가 비는 시간 = 그동안 칼이 감시 없이 가는 거리
        return (DSR_MOVING_READ_TIMEOUT_S, DSR_MOVING_READ_TRIES) if _moving[0] else (DSR_READ_TIMEOUT_S, DSR_READ_TRIES)
    if kind == "set":
        return DSR_SET_TIMEOUT_S, DSR_SET_TRIES
    if kind == "async":   # DSR_ASYNC_TIMEOUT_S 뒤 첫 확인, 그 뒤 MOTION_PROBE_S마다 두 번 더
        return DSR_ASYNC_TIMEOUT_S + 2 * MOTION_PROBE_S + 0.5, 1
    t = float(getattr(req, "time", 0.0) or 0.0)   # 시간을 준 이동이면 그 시간 + 30초
    return (max(DSR_MOTION_TIMEOUT_S, t + 30.0) if t > 0 else DSR_MOTION_TIMEOUT_S), 1


class _NoAnswer(Exception):
    pass


_moving = [False]   # 비동기 이동을 보냈고 아직 check_motion이 0(멈춤)을 돌려주지 않음
_interrupted = [False]   # 끌기·접촉 찾기 중 읽기 답이 끊겨 칼을 세웠음(take_interrupted로 cut_pass가 확인하고 이어 끈다)
_soft = [0]   # > 0: 확인용 읽기(이동 답이 사라졌는지 볼 때) — 답이 없으면 정지하지 않고 _NoAnswer


def _soft_read(fn, *a):
    """확인용 읽기: 한 번 0.5초만 기다리고, 답이 없으면 None (정지·종료하지 않음)"""
    _soft[0] += 1
    try:
        return fn(*a)
    except _NoAnswer:
        return None
    finally:
        _soft[0] -= 1


def _wrap_client(cli):
    if getattr(cli, "_guard_wrapped", False):
        return
    orig = cli.call_async

    def call_async(req, _orig=orig, _cli=cli):
        kind = kind_of(_cli.srv_name, req)
        start = None
        if kind in ("motion", "async") and _dr is not None and not _soft[0] and not _fatal:   # 보내기 전 위치: 상대 이동의 목표, 답이 사라졌을 때 "안 움직였나" 판단
            leaf = _cli.srv_name.rsplit("/", 1)[-1]
            if leaf == "move_line" and getattr(req, "ref", 0) == 0:
                r = _soft_read(_dr.get_current_posx, 0)
                start = list(r[0]) if r and r[0] is not None else None
            elif leaf == "move_joint":
                r = _soft_read(_dr.get_current_posj)
                start = list(r) if r is not None else None
        fut = _orig(req)
        _meta[id(fut)] = (_cli, req, _cli.srv_name, kind, _orig, start)
        return fut
    cli.call_async = call_async
    cli._guard_wrapped = True


def _drop(cli, fut):
    try:
        cli.remove_pending_request(fut)
    except Exception:
        pass


def _target(leaf, req, start):
    """이동 목표 (베이스 posx 또는 관절) — 모르면 None"""
    pos = [float(v) for v in getattr(req, "pos", [])][:6]
    if len(pos) != 6:
        return None
    if leaf == "move_line" and getattr(req, "ref", 0) != 0:
        return None
    if getattr(req, "mode", 0) == 1:
        return None if start is None else [a + b for a, b in zip(start, pos)]
    return pos


def _near(leaf, a, b, tol):
    if leaf == "move_line":
        return math.dist(a[:3], b[:3]) <= tol and all(abs(((x - y) + 180) % 360 - 180) <= tol for x, y in zip(a[3:], b[3:]))
    return all(abs(x - y) <= tol / 2 for x, y in zip(a, b))


def _where(leaf, tgt, start):
    """멈춰 있는 로봇이 어디 있나 → "target"(목표 도착) / "start"(전혀 안 움직임) / "between" / None(모름)"""
    if _dr is None or leaf not in ("move_line", "move_joint"):
        return None
    if leaf == "move_line":
        r = _soft_read(_dr.get_current_posx, 0)
        now = list(r[0]) if r and r[0] is not None else None
    else:
        r = _soft_read(_dr.get_current_posj)
        now = list(r) if r is not None else None
    if now is None:
        return None
    if tgt is not None and _near(leaf, now, tgt, 1.0):
        return "target"
    if start is not None and _near(leaf, now, start, 0.5):
        return "start"
    return "between" if tgt is not None else None


def _fake(cli, success):
    """답이 사라진 이동 요청의 결과를 만든다(로봇 상태를 보고 판단한 뒤)"""
    r = cli.srv_type.Response()
    try:
        r.success = success
    except Exception:
        pass
    return r


def _motion_lost(cli, req, leaf, kind, start):
    """이동 요청 답이 늦음: 로봇에게 직접 물어 본다 → ("ok"|"fail"|"resend"|"wait")"""
    st = _soft_read(_dr.check_motion) if _dr is not None else None
    if st is None or st == -1:
        return "wait"                      # 드라이버가 바쁨(동기 이동 중이면 다른 요청도 기다림) → 더 기다림
    if st != 0:
        return "ok" if kind == "async" else "wait"   # 움직이는 중: 비동기면 받아들여진 것
    at = _where(leaf, _target(leaf, req, start), start)   # 멈춰 있음
    if at == "target":
        return "ok"
    if at == "start":   # 전혀 안 움직임 = 요청이 안 들어감. 대기 상태(보호 정지·비상정지 아님)일 때만 한 번 다시
        rs = _soft_read(_dr.get_robot_state)
        return "resend" if rs == 1 else "fail"
    if at == "between":   # 가다가 멈춤: 대기 상태(1)면 목표로 다시(12-18 "무조건 움직이게"), 보호 정지 등이면 실패(-1)
        rs = _soft_read(_dr.get_robot_state)
        return "resend_abs" if rs == 1 else "fail"
    return "wait"


def _spin(node, future, executor=None, timeout_sec=None):
    meta = _meta.pop(id(future), None)
    if timeout_sec is not None or meta is None:   # 우리 코드가 직접 시간 제한을 준 호출, 또는 DSR 밖 요청
        return _orig_spin(node, future, executor=executor, timeout_sec=timeout_sec)
    cli, req, name, kind, call, start = meta
    leaf = name.rsplit("/", 1)[-1]
    each, tries = _limits(kind, req)
    if _soft[0]:
        each, tries = DSR_READ_TIMEOUT_S, 1
    if _fatal:   # 정지 처리 중의 정리 요청(순응 해제 등): 짧게 한 번만
        each, tries = min(each, 1.0), 1
    _stats["calls"] += 1
    t0 = time.monotonic()
    cur = future
    resent_motion = False
    resent_abs = 0
    recovering = False
    n = 0
    while True:
        sent = time.monotonic()
        # 0.5초씩 나눠 기다린다: 그 사이 Ctrl+C·SIGTERM(파이썬 신호 처리)이 바로 들어오게.
        # 동기 이동은 10초마다 알리고, PROBE_S마다 로봇에게 직접 물어 답이 사라졌는지 본다
        say, probe = sent + 10.0, sent + (DSR_ASYNC_TIMEOUT_S if kind == "async" else MOTION_PROBE_S)
        verdict = None
        while not cur.done() and time.monotonic() - sent < each:
            _orig_spin(node, cur, executor=executor, timeout_sec=min(0.5, max(0.01, each - (time.monotonic() - sent))))
            if cur.done() or kind not in ("motion", "async") or _soft[0] or _fatal:
                continue
            now = time.monotonic()
            if kind == "motion" and now >= say:
                say += 10.0
                print(f"  … 드라이버 {leaf} 답 기다리는 중 {now - sent:.0f}초 (한도 {each:g}초)", flush=True)
            if now >= probe:
                probe = now + MOTION_PROBE_S
                verdict = _motion_lost(cli, req, leaf, kind, start)
                if verdict != "wait":
                    break
        if cur.done():
            if kind == "async":
                _moving[0] = True
            elif leaf == "check_motion" and getattr(cur.result(), "status", 1) == 0:
                _moving[0] = False
            dt = time.monotonic() - t0
            if dt > _stats["worst_s"]:
                _stats["worst_s"], _stats["worst_srv"] = dt, name
            if n:
                _stats["late"] += 1
                print(f"  드라이버 {leaf}: {n + 1}번째 보낸 요청에 답 받음 ({dt:.1f}초)", flush=True)
            if cur is not future:
                exc = cur.exception()
                if exc is not None:
                    future.set_exception(exc)
                else:
                    future.set_result(cur.result())
            return
        if verdict in ("ok", "fail"):   # 이동 답이 사라졌지만 로봇 상태로 결과를 앎
            if kind == "async" and verdict == "ok":
                _moving[0] = True
            _drop(cli, cur)
            _stats["late"] += 1
            print(f"  드라이버 {leaf} 답이 사라짐 → 로봇 상태로 판단: {'이동 끝(목표 도착)' if verdict == 'ok' else '가다가 멈춤·대기 상태 아님 → 실패(-1)로 돌려줌'}", flush=True)
            future.set_result(_fake(cli, verdict == "ok"))
            return
        if verdict == "resend_abs":
            tgt = _target(leaf, req, start)
            if tgt is None or resent_abs >= DSR_MOTION_RESEND:
                verdict = "fail"
            else:
                _drop(cli, cur)
                resent_abs += 1
                _stats["resent"] += 1
                req = copy.deepcopy(req)
                req.pos = [float(v) for v in tgt] + list(req.pos)[6:]
                req.mode = 0
                print(f"  드라이버 {leaf}: 답이 사라졌고 로봇이 가다가 멈춤(대기 상태) → 목표 {[round(v, 2) for v in tgt]}로 다시 보냄 ({resent_abs}/{DSR_MOTION_RESEND})", flush=True)
                cur = call(req)
                continue
        if verdict == "fail":
            _drop(cli, cur)
            _stats["late"] += 1
            print(f"  드라이버 {leaf} 답이 사라짐 → 로봇 상태로 판단: 가다가 멈춤·대기 상태 아님 → 실패(-1)로 돌려줌", flush=True)
            future.set_result(_fake(cli, False))
            return
        if verdict == "resend" and not resent_motion:
            _drop(cli, cur)
            resent_motion = True
            _stats["resent"] += 1
            print(f"  드라이버 {leaf}: 로봇이 보내기 전 자리에 그대로(대기 상태) = 요청이 안 들어감 → 한 번 다시 보냄", flush=True)
            cur = call(req)
            continue
        _drop(cli, cur)
        n += 1
        if n < tries:
            _stats["resent"] += 1
            print(f"  드라이버 {leaf} 답 없음 {each:g}초 ({n}/{tries}) → 같은 요청 다시 보냄", flush=True)
            cur = call(req)
            continue
        if _soft[0] or _fatal or DSR_RECOVER_S <= 0:
            break
        # 12-18 "무조건 움직이게": 횟수를 다 써도 끝내지 않는다. 감시 없이 칼이 가는 중이면 먼저 세우고, 클라이언트를 새로 만들어 계속 다시 보냄
        if not recovering:
            recovering = True
            t_rec = time.monotonic()
            if _moving[0] and kind == "read":
                ok = (STOP_FN or quick_stop)()
                _moving[0] = False
                _interrupted[0] = True
                print(f"  드라이버 {leaf} 답 없음(이동 중) → 칼이 감시 없이 가지 않게 세움(move_stop {'성공' if ok else '실패'}), 답이 오면 그 자리에서 이어 감", flush=True)
                if not ok:
                    break
            print(f"  드라이버 {leaf} 답 없음 {time.monotonic() - t0:.1f}초 → 끝내지 않고 재연결하며 최대 {DSR_RECOVER_S:g}초 다시 보냄", flush=True)
        if time.monotonic() - t_rec > DSR_RECOVER_S:
            break
        cli, call = _reconnect(cli)
        if kind in ("motion", "async"):   # 이동은 무작정 다시 보내지 않는다: 로봇에게 물어 끝났나·안 움직였나·가다가 멈췄나를 본 뒤
            v = _probe_until(cli, req, leaf, kind, start, t_rec)
            if v == "ok":
                _stats["late"] += 1
                print(f"  드라이버 {leaf}: 재연결 뒤 확인 = 이동 끝(목표 도착)", flush=True)
                future.set_result(_fake(cli, True))
                return
            tgt = _target(leaf, req, start)
            if v in ("resend", "resend_abs") and resent_abs < DSR_MOTION_RESEND and (v == "resend" or tgt is not None):
                resent_abs += 1
                _stats["resent"] += 1
                if v == "resend_abs":
                    req = copy.deepcopy(req)
                    req.pos = [float(x) for x in tgt] + list(req.pos)[6:]
                    req.mode = 0
                print(f"  드라이버 {leaf}: 재연결 뒤 다시 보냄 ({'보내기 전 자리 그대로' if v == 'resend' else '가다가 멈춤 → 목표 절대 좌표로'}, {resent_abs}/{DSR_MOTION_RESEND})", flush=True)
                cur = call(req)
                each = _limits(kind, req)[0]
                continue
            if v == "fail" or v in ("resend", "resend_abs"):
                _stats["late"] += 1
                print(f"  드라이버 {leaf}: 재연결 뒤 확인 = 가다가 멈춤·대기 상태 아님 → 실패(-1)로 돌려줌", flush=True)
                future.set_result(_fake(cli, False))
                return
            break   # 확인 읽기도 DSR_RECOVER_S 동안 답 없음 = 드라이버가 죽음
        _stats["resent"] += 1
        each = min(max(each, 1.0) * 1.5, 5.0)
        cur = call(req)
        continue
    if _soft[0]:
        raise _NoAnswer(leaf)
    if _fatal:
        return   # 정리 중: 결과 없이 돌아감(DSR 함수는 -1 또는 None)
    no_answer(name, time.monotonic() - t0, kind)


def _probe_until(cli, req, leaf, kind, start, t_rec):
    """이동 답이 끝내 안 옴: 재연결한 뒤 로봇 상태를 MOTION_PROBE_S마다 물어 판단이 날 때까지(최대 DSR_RECOVER_S)"""
    while time.monotonic() - t_rec <= DSR_RECOVER_S:
        v = _motion_lost(cli, req, leaf, kind, start)
        if v != "wait":
            return v
        print(f"  … 드라이버 {leaf} 확인 기다리는 중 {time.monotonic() - t_rec:.0f}초 (한도 {DSR_RECOVER_S:g}초)", flush=True)
        t = time.monotonic()
        while time.monotonic() - t < MOTION_PROBE_S:
            time.sleep(0.1)
    return "wait"


def _reconnect(cli):
    """같은 서비스로 클라이언트를 새로 만들어 DSR_ROBOT2에 바꿔 넣는다 → (새 클라이언트, 보내는 함수)"""
    try:
        new = _node.create_client(cli.srv_type, cli.srv_name)
        try:
            new.wait_for_service(timeout_sec=1.0)
        except Exception:
            pass
        raw = new.call_async
        _wrap_client(new)
        for k, v in list(vars(_dr).items()):
            if v is cli:
                setattr(_dr, k, new)
        try:
            _node.destroy_client(cli)
        except Exception:
            pass
        _stats["reconnect"] = _stats.get("reconnect", 0) + 1
        print(f"  드라이버 {cli.srv_name.rsplit('/', 1)[-1]} 클라이언트 다시 만듦(재연결 {_stats['reconnect']}번)", flush=True)
        return new, raw
    except Exception as e:
        print(f"  재연결 실패: {e!r}", flush=True)
        return cli, (lambda r, _c=cli: type(_c).call_async(_c, r))


def take_interrupted():
    """끌기 중 답이 끊겨 칼을 세운 일이 있었으면 True (한 번 읽으면 지움)"""
    v, _interrupted[0] = _interrupted[0], False
    return v


def quick_stop():
    """move_stop(Quick stop)을 STOP_TRIES번까지. 성공 True"""
    if _stop_cli is None:
        return False
    from dsr_msgs2.srv import MoveStop
    for _ in range(STOP_TRIES):
        fut = _stop_cli.call_async(MoveStop.Request(stop_mode=DR_QSTOP))
        _orig_spin(_node, fut, timeout_sec=STOP_WAIT)
        if fut.done() and fut.result() is not None and fut.result().success:
            return True
        _drop(_stop_cli, fut)
    return False


def emergency(reason):
    """정지 + 순응 해제(가능하면). 더 움직이지 않는다. 몇 번 불러도 됨"""
    global _fatal
    first = not _fatal
    _fatal = True
    if not first:
        return
    try:
        ok = (STOP_FN or quick_stop)()
    except BaseException as e:
        print(f"  정지 요청 오류: {e!r}", flush=True)
        ok = False
    print(f"GUARD_STOP {reason}: move_stop {'성공' if ok else '실패 → 물리 비상정지를 누르세요'}", flush=True)
    try:
        import DSR_ROBOT2
        DSR_ROBOT2.release_compliance_ctrl()   # 켜져 있지 않아도 해는 없음(답이 없으면 1초 뒤 넘어감)
    except Exception:
        pass


def no_answer(name, waited, kind):
    """끝내 답이 없음 → 정지·순응 해제 뒤 종료 코드 6"""
    leaf = name.rsplit("/", 1)[-1]
    emergency(f"드라이버 무응답 {leaf}")
    _report()
    print(f"중단: 드라이버가 {leaf} 요청에 {waited:.0f}초 동안 답하지 않음({kind}) → 정지하고 끝냄. 드라이버·네트워크 확인 뒤 홈 후퇴부터", flush=True)
    raise SystemExit(EXIT_NO_ANSWER)


def _report():
    if _stats["calls"] and not _stats.get("reported"):
        _stats["reported"] = True
        print(f"DSR_GUARD 요청 {_stats['calls']}번, 다시 보냄 {_stats['resent']}번(늦게 받음 {_stats['late']}번), "
              f"가장 오래 {_stats['worst_s']:.2f}초 {_stats['worst_srv'].rsplit('/', 1)[-1]}, 재연결 {_stats.get('reconnect', 0)}번", flush=True)


def install(node, dr):
    """DSR_ROBOT2를 불러온 뒤 한 번. 다시 불러도 됨"""
    global _orig_spin, _node, _stop_cli, _dr
    try:   # 12-18: 출력 줄을 /rosout에도 냄(다른 PC에서 ./safe_arm.sh logs로 봄). 토픽 발행만, 서비스 요청 없음. 끄기 LOG_RELAY=0
        import log_relay
        log_relay.start(node)
        log_relay.before_shutdown(_report)   # 끝 요약 줄도 /rosout에 (shutdown 뒤에는 못 냄)
    except Exception:
        pass
    if os.environ.get("DSR_GUARD") == "0":
        print("DSR_GUARD 꺼짐(DSR_GUARD=0): 드라이버 답을 끝없이 기다림")
        return
    _node, _dr = node, dr
    if _stop_cli is None:
        from dsr_msgs2.srv import MoveStop
        _stop_cli = node.create_client(MoveStop, "dsr_controller2/motion/move_stop")
    for v in list(vars(dr).values()):
        if hasattr(v, "call_async") and hasattr(v, "srv_name"):
            _wrap_client(v)
    if _orig_spin is None:
        _orig_spin = rclpy.spin_until_future_complete
        rclpy.spin_until_future_complete = _spin
        atexit.register(_report)


def installed():
    return _orig_spin is not None
