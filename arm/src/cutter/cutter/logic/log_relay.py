"""스크립트 출력(print)을 ROS /rosout에도 내보낸다 (2026-12-18, "디스커버리 서버로 로그 확인").

safe_arm 스크립트(line_cut, home, auto_process 등)는 print로만 적어서, 다른 PC에서는 그 터미널(또는 웹 로그 파일)을
열어 보지 않으면 "DSR_GUARD 다시 보냄", "중단: …" 같은 줄을 볼 수 없었다. 이 모듈은 터미널 출력은 그대로 두고,
같은 줄을 rcl_interfaces/msg/Log로 /rosout에 한 번 더 낸다. 디스커버리 서버에 붙은 어느 PC에서든
`./safe_arm.sh logs`(log_view.py)나 `ros2 topic echo /rosout`으로 드라이버 로그와 같이 볼 수 있다.

로봇 요청 줄을 막지 않게:
- 서비스 요청은 하나도 보내지 않는다. 토픽 발행만 한다(두산 드라이버는 /rosout을 구독하지 않음).
- print는 줄을 큐에 넣기만 하고 바로 돌아온다. 발행은 별도 스레드가 하고, 큐가 차면(초당 수백 줄) 줄을 버린다.
  그래서 끌기 루프가 네트워크 때문에 늦어지는 일이 없다.
- 어떤 오류가 나도 스크립트를 멈추지 않는다(조용히 꺼짐). 끄기: LOG_RELAY=0.
dsr_guard.install()에서 한 번 부른다(safety.connect/attach를 쓰는 스크립트 전부)."""
import os
import queue
import sys
import threading
import time

TOPIC = "/rosout"
QUEUE_MAX = 2000          # 이만큼 밀리면 새 줄은 버림(발행이 막혀도 print는 안 기다림)
NAME_PREFIX = "safe_arm"  # /rosout의 name = safe_arm.<노드 이름> (예: safe_arm.line_cut)

# rcl_interfaces/msg/Log 수준(byte)
DEBUG, INFO, WARN, ERROR, FATAL = 10, 20, 30, 40, 50

_q = None
_started = False
_before = []   # rclpy.shutdown 직전에 부를 것(dsr_guard 요약처럼 원래 atexit에서 찍던 줄을 shutdown 전에 찍어 내보내려고)
_dropped = 0
_sent = 0

# 줄 앞머리·낱말로 수준을 정한다(스크립트가 print만 써서). 먼저 맞는 것이 이긴다.
_ERROR_HEAD = ("중단", "GUARD_STOP", "Traceback", "ABORT", "KICKBACK", "킥백", "EXIT_GUARD", "비상")
_ERROR_WORD = ("실패 → 물리 비상정지", "Error", "Exception", "오류")
_WARN_WORD = ("답 없음", "다시 보냄", "재연결", "답이 사라짐", "기다리는 중", "ANOMALY", "경고", "실패", "주의",
              "멈춤", "건너뜀", "RETRY", "늦게")


def level_of(line, stream="out"):
    s = line.strip()
    if s.startswith("DSR_GUARD 요청"):   # 끝 요약: 다시 보냄 0번이면 INFO, 아니면 WARN
        return INFO if "다시 보냄 0번" in s and "재연결 0번" in s else WARN
    if s.startswith(_ERROR_HEAD) or any(w in s for w in _ERROR_WORD):
        return ERROR
    if any(w in s for w in _WARN_WORD):
        return WARN
    return WARN if stream == "err" else INFO


class _Tee:
    """원래 stdout/stderr에 쓰고, 끝난 줄만 큐에 넣는다"""

    def __init__(self, orig, stream):
        self._orig, self._stream, self._buf = orig, stream, ""

    def write(self, s):
        n = self._orig.write(s)
        try:
            self._buf += s
            if "\n" in self._buf:
                *lines, self._buf = self._buf.split("\n")
                for ln in lines:
                    if ln.strip():
                        _put(ln, self._stream)
            if len(self._buf) > 4000:   # 줄바꿈 없는 긴 출력
                _put(self._buf, self._stream); self._buf = ""
        except Exception:
            pass
        return n

    def flush(self):
        self._orig.flush()

    def __getattr__(self, k):
        return getattr(self._orig, k)


def _put(line, stream):
    global _dropped
    try:
        _q.put_nowait((time.time(), level_of(line, stream), line.rstrip()))
    except queue.Full:
        _dropped += 1


def _run(pub, Log, name):
    global _sent
    while True:
        t, lv, text = _q.get()
        if text is None:
            return
        try:
            m = Log()
            sec = int(t)
            m.stamp.sec, m.stamp.nanosec = sec, int((t - sec) * 1e9)
            m.level, m.name, m.msg = lv, name, text
            m.file, m.function, m.line = "", "", 0
            pub.publish(m)
            _sent += 1
        except Exception:
            pass   # 컨텍스트가 끝났거나(종료 중) 발행 실패: 터미널 출력은 이미 했으므로 버림


def start(node):
    """한 번만. 실패하면 아무 일도 안 함"""
    global _q, _started
    if _started or os.environ.get("LOG_RELAY") == "0":
        return False
    try:
        from rcl_interfaces.msg import Log
        from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
        # ROS 기본 /rosout과 같은 QoS(믿을 수 있게·늦게 붙은 쪽도 최근 것 받음). KEEP_LAST라 발행이 막히지 않는다
        qos = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=500,
                         reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        pub = node.create_publisher(Log, TOPIC, qos)
        name = f"{NAME_PREFIX}.{_node_name(node)}"
    except Exception as e:
        print(f"LOG_RELAY 꺼짐: /rosout 발행을 만들 수 없음 ({e!r})", flush=True)
        return False
    _q = queue.Queue(QUEUE_MAX)
    sys.stdout = _Tee(sys.stdout, "out")
    sys.stderr = _Tee(sys.stderr, "err")
    threading.Thread(target=_run, args=(pub, Log, name), daemon=True, name="log_relay").start()
    _started = True
    import atexit
    atexit.register(_flush_at_exit)   # dsr_guard 요약·종료 가드보다 먼저 등록 → 그것들보다 나중에 돈다(LIFO)
    _wrap_shutdown()
    _put(f"LOG_RELAY 시작: 이 스크립트 출력을 {TOPIC}에도 냄 (이름 {name}, pid {os.getpid()}, "
         f"디스커버리 서버 {os.environ.get('ROS_DISCOVERY_SERVER') or '안 씀'})", "out")
    return True


def _node_name(node):
    for k in ("get_name",):
        f = getattr(node, k, None)
        if callable(f):
            return f()
    return getattr(node, "name", "script")


def _flush_at_exit(wait_s=0.5):
    """끝날 때 남은 줄(마지막 '중단: …'·DSR_GUARD 요약)을 내보낼 시간을 조금 준다. 최대 wait_s초"""
    t0 = time.monotonic()
    while _q is not None and not _q.empty() and time.monotonic() - t0 < wait_s:
        time.sleep(0.02)


def _wrap_shutdown():
    """스크립트는 'print("중단: …"); rclpy.shutdown(); sys.exit(1)'로 끝난다. shutdown 뒤에는 발행이 안 되므로
    shutdown 직전에 남은 줄을 먼저 내보낸다(최대 0.5초)"""
    import rclpy
    orig = rclpy.shutdown
    if getattr(orig, "_log_relay", False):
        return

    def shutdown(*a, **k):
        for fn in _before:
            try:
                fn()
            except Exception:
                pass
        _flush_at_exit()
        return orig(*a, **k)
    shutdown._log_relay = True
    rclpy.shutdown = shutdown


def before_shutdown(fn):
    if _started and fn not in _before:
        _before.append(fn)


def stats():
    return {"sent": _sent, "dropped": _dropped, "on": _started}
