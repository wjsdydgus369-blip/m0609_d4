"""가짜 rclpy (safe_arm/arm/sim, 2026-12-18). 실제 ROS 없이 로봇 스크립트를 돌려 보는 시험용.
서비스 응답은 sim/DSR_ROBOT2.py의 가짜 로봇이 만든다. 응답 잃어버리기·늦추기는 환경 변수(sim/README.md)."""
import os
import random
import time

_ok = False
_SERVICES = {}      # 서비스 끝 이름 → 처리 함수(req) → (응답, 걸리는 초)
_PENDING = []       # [(답할 시각, future, 응답)]
_COUNT = {}         # 서비스별 보낸 횟수
_rng = random.Random(int(os.environ.get("SIM_SEED", "1")))


def _drop_rules():
    """SIM_DROP=0.02 (모든 요청 2% 잃음), SIM_DROP_FIRST=get_digital_output:2,get_robot_state:1 (그 서비스 처음 N번 잃음),
    SIM_HANG=get_tool_force (그 서비스는 늘 답 없음), SIM_LAT_MS=2 (읽기 답 지연 ms)"""
    first = {}
    for part in filter(None, os.environ.get("SIM_DROP_FIRST", "").split(",")):
        k, _, n = part.partition(":")
        first[k.strip()] = int(n or 1)
    return float(os.environ.get("SIM_DROP", "0") or 0), first, set(filter(None, os.environ.get("SIM_HANG", "").split(",")))


class Future:
    def __init__(self):
        self._done, self._result, self._exc, self._cbs = False, None, None, []

    def done(self):
        return self._done

    def result(self):
        return self._result

    def exception(self):
        return self._exc

    def set_result(self, r):
        self._result, self._done = r, True
        for cb in self._cbs:
            cb(self)

    def set_exception(self, e):
        self._exc, self._done = e, True

    def add_done_callback(self, cb):
        self._cbs.append(cb)
        if self._done:
            cb(self)


_OUT = {}


def _outage(leaf, n):
    """SIM_OUTAGE=get_tool_force:200:4 → 그 서비스 200번째 요청부터 4초 동안 모든 요청을 잃음(잠깐 끊겼다 돌아옴)"""
    spec = os.environ.get("SIM_OUTAGE", "")
    if not spec:
        return False
    name, at, sec = spec.split(":")
    if leaf != name:
        return False
    if n == int(at) and leaf not in _OUT:
        _OUT[leaf] = time.monotonic() + float(sec)
        print(f"[sim] {leaf} {sec}초 끊김 시작", flush=True)
    return leaf in _OUT and time.monotonic() < _OUT[leaf]


class Client:
    def __init__(self, srv_type, srv_name):
        self.srv_type, self.srv_name = srv_type, srv_name
        self.leaf = srv_name.rsplit("/", 1)[-1]

    def wait_for_service(self, timeout_sec=None):
        return True

    def service_is_ready(self):
        return True

    def call_async(self, req):
        fut = Future()
        drop, first, hang = _drop_rules()
        n = _COUNT.get(self.leaf, 0) + 1
        _COUNT[self.leaf] = n
        handler = _SERVICES.get(self.leaf)
        if handler is None:
            raise RuntimeError(f"[sim] 없는 서비스 {self.srv_name}")
        out = _outage(self.leaf, n)
        if out or self.leaf in hang or n <= first.get(self.leaf, 0) or (drop and _rng.random() < drop):
            # 요청이 안 간 경우와 답만 사라진 경우 둘 다 있다: SIM_DROP_KIND=request|reply|mix(기본, 반반)
            kind = os.environ.get("SIM_DROP_KIND", "mix")
            lost_reply = kind == "reply" or (kind == "mix" and _rng.random() < 0.5)
            if lost_reply:
                handler(req)
            print(f"[sim] {'답' if lost_reply else '요청'} 잃음: {self.leaf} #{n}", flush=True)
            return fut
        resp, delay = handler(req)
        _PENDING.append((time.monotonic() + delay + float(os.environ.get("SIM_LAT_MS", "1")) / 1000.0, fut, resp))
        return fut

    def remove_pending_request(self, fut):
        _PENDING[:] = [p for p in _PENDING if p[1] is not fut]


class _Logger:
    def info(self, m):
        print("[sim log]", m)
    warn = warning = error = info


class _Pub:
    """SIM_ROSOUT=파일이면 /rosout 발행을 그 파일에 한 줄씩 적는다(log_relay 시험). 컨텍스트가 끝난 뒤 발행하면 실제처럼 오류"""

    def __init__(self, topic):
        self.topic = topic

    def publish(self, m):
        if not _ok:
            raise RuntimeError("[sim] context 끝난 뒤 publish")
        path = os.environ.get("SIM_ROSOUT")
        if path and self.topic == "/rosout":
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"{m.level}\t{m.name}\t{m.msg}\n")


class Node:
    def __init__(self, name, namespace=""):
        self.name, self.namespace = name, namespace

    def create_client(self, srv_type, name, **_):
        return Client(srv_type, name)

    def create_publisher(self, msg_type, topic, *a, **k):
        return _Pub(topic)

    def get_name(self):
        return self.name

    def create_subscription(self, *a, **k):
        return None

    def create_timer(self, *a, **k):
        return None

    def get_logger(self):
        return _Logger()

    def destroy_node(self):
        pass


def init(args=None, **_):
    global _ok
    _ok = True


def ok(**_):
    return _ok


def shutdown(**_):
    global _ok
    if not _ok:
        raise RuntimeError("[sim] rclpy.shutdown을 두 번 부름")
    _ok = False


def create_node(name, namespace="", **_):
    if not _ok:
        raise RuntimeError("[sim] rclpy.init 전에 create_node")
    return Node(name, namespace)


def _pump():
    now = time.monotonic()
    due = [p for p in _PENDING if p[0] <= now]
    _PENDING[:] = [p for p in _PENDING if p[0] > now]
    for _, fut, resp in due:
        if not fut.done():
            fut.set_result(resp)


HANG_S = float(os.environ.get("SIM_HANG_S", "30"))   # 시간 제한 없이 기다리다 이만큼 지나면 "영원히 멈춤"으로 보고 시험을 끝냄


def spin_until_future_complete(node, future, executor=None, timeout_sec=None):
    if not _ok:
        raise RuntimeError("[sim] context 끝남")
    t0 = time.monotonic()
    while not future.done():
        _pump()
        if future.done():
            break
        el = time.monotonic() - t0
        if timeout_sec is not None and el >= timeout_sec:
            return
        if timeout_sec is None and el >= HANG_S:
            print(f"[sim] SIM_HANG: 시간 제한 없는 요청이 {HANG_S:g}초 동안 답을 못 받음 → 실제라면 영원히 멈춤", flush=True)
            os._exit(99)
        time.sleep(0.0005)


def spin_once(node, timeout_sec=None):
    _pump()
