"""디스커버리 서버로 로그 보기 (2026-12-18). ./safe_arm.sh logs [옵션]

디스커버리 서버(config.env DISCOVERY_SERVER)에 붙은 어느 PC에서든, 로봇 PC에서 도는 것들의 로그를 실시간으로 본다.
- /rosout: 두산 드라이버(dsr_controller2 등 ROS 노드)의 로그 + safe_arm 스크립트 출력(log_relay.py가 냄, 이름 safe_arm.*)
- /dsr01/error: 로봇 알람(알람이 날 때만 옴), /dsr01/robot_disconnection: 드라이버가 로봇 연결 끊김을 알릴 때
- (--alive) /dsr01/joint_states 수신 속도: 서비스 답이 안 올 때 "드라이버가 살아서 관절값은 내는지" 구분용

로봇 요청 줄을 막지 않게: 서비스 요청은 하나도 보내지 않는다(구독만). 관절 신호는 기본으로 안 받고(--alive일 때만,
BEST_EFFORT·depth 1이라 드라이버가 기다리지 않음). 노드 목록은 DDS가 이미 가진 정보를 읽기만 한다.

옵션
  --level=warn|error   이 수준 이상만 (기본 info = 전부, debug는 --level=debug)
  --node=글,글         이름에 이 글이 들어간 것만 (예: --node=safe_arm,dsr_controller2)
  --grep=정규식        내용으로 거르기 (예: --grep="다시 보냄|재연결|중단")
  --guard              요청 무응답 관련 줄만 (DSR_GUARD·다시 보냄·재연결·중단·GUARD_STOP·드라이버 경고 이상)
  --recent             나중에 켜도 각 노드가 가진 최근 로그(rosout 기본 1000줄·10초 등)를 먼저 받음
  --alive              관절 신호 수신 속도를 10초마다 한 줄로 (드라이버 살아 있는지)
  --nodes              지금 보이는 노드 목록만 보여 주고 끝냄
  --no-save            파일로 남기지 않음 (기본: logs/rosout_YYYYMMDD.log에 덧붙임)
Ctrl+C로 끝내면 이름·수준별 줄 수와 다시 보냄·재연결·중단 횟수를 요약한다."""
import os
import re
import sys
import time
import signal
from collections import Counter
from datetime import datetime

LEVELS = {10: "DEBUG", 20: "INFO", 30: "WARN", 40: "ERROR", 50: "FATAL"}
LEVEL_OF_NAME = {"debug": 10, "info": 20, "warn": 30, "warning": 30, "error": 40, "fatal": 50}
COLOR = {10: "\033[90m", 20: "", 30: "\033[33m", 40: "\033[31m", 50: "\033[1;31m"}
RESET = "\033[0m"
NS = os.environ.get("DSR_NS", "dsr01")
SELF = "log_view"
GUARD_RE = re.compile(r"DSR_GUARD|다시 보냄|재연결|답 없음|답이 사라짐|기다리는 중|중단|GUARD_STOP|EXIT_GUARD|LOG_RELAY|클라이언트 다시")
ALARM_LEVELS = {1: "INFO", 2: "WARN", 3: "ERROR"}
LOGS = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs"))


def parse(argv):
    o = {"level": 20, "node": [], "grep": None, "guard": False, "recent": False, "alive": False, "nodes": False, "save": True}
    for a in argv:
        k, _, v = a.partition("=")
        if k == "--level":
            if v.lower() not in LEVEL_OF_NAME:
                sys.exit(f"--level은 {', '.join(LEVEL_OF_NAME)} 중 하나")
            o["level"] = LEVEL_OF_NAME[v.lower()]
        elif k == "--node":
            o["node"] = [s for s in v.split(",") if s]
        elif k == "--grep":
            o["grep"] = re.compile(v)
        elif k in ("--guard", "--recent", "--alive", "--nodes"):
            o[k[2:]] = True
        elif k == "--no-save":
            o["save"] = False
        elif k in ("-h", "--help", "help"):
            print(__doc__); sys.exit(0)
        else:
            sys.exit(f"모르는 옵션: {a}  (./safe_arm.sh logs --help)")
    return o


def keep(o, level, name, text):
    """보여 줄 줄인지"""
    if name.endswith(SELF):
        return False
    if o["guard"]:
        if not (GUARD_RE.search(text) or (level >= 30 and "safe_arm" not in name)):
            return False
    elif level < o["level"]:
        return False
    if o["node"] and not any(n in name for n in o["node"]):
        return False
    if o["grep"] and not o["grep"].search(text):
        return False
    return True


class Viewer:
    def __init__(self, o, out=sys.stdout):
        self.o, self.out = o, out
        self.color = out.isatty()
        self.count = Counter()     # (이름, 수준) → 줄 수
        self.marks = Counter()     # 다시 보냄·재연결·중단
        self.file = None
        if o["save"]:
            os.makedirs(LOGS, exist_ok=True)
            self.path = os.path.join(LOGS, f"rosout_{datetime.now():%Y%m%d}.log")
            self.file = open(self.path, "a", buffering=1, encoding="utf-8")
        self.joints = 0
        self.joints_at = None

    def show(self, stamp, level, name, text):
        self.count[(name, LEVELS.get(level, level))] += 1
        for w in ("다시 보냄", "재연결", "중단", "GUARD_STOP", "답이 사라짐"):
            if w in text and not text.startswith("DSR_GUARD 요청"):
                self.marks[w] += 1
        if not keep(self.o, level, name, text):
            return
        t = datetime.fromtimestamp(stamp).strftime("%H:%M:%S.%f")[:-3]
        line = f"{t} {LEVELS.get(level, level):5} [{name}] {text}"
        if self.file:
            self.file.write(line + "\n")
        if self.color and COLOR.get(level):
            line = COLOR[level] + line + RESET
        print(line, file=self.out, flush=True)

    def note(self, level, tag, text):
        """이 도구가 직접 알리는 줄(관절 신호·노드 나타남/사라짐). 거르기는 수준만(--guard면 경고 이상만)"""
        if level < (30 if self.o["guard"] else self.o["level"]):
            return
        line = f"{datetime.now():%H:%M:%S.%f}"[:-3] + f" {LEVELS[level]:5} [{tag}] {text}"
        if self.file:
            self.file.write(line + "\n")
        if self.color and COLOR.get(level):
            line = COLOR[level] + line + RESET
        print(line, file=self.out, flush=True)

    # ── ROS 콜백 ──
    def on_log(self, m):
        st = m.stamp.sec + m.stamp.nanosec * 1e-9 or time.time()
        self.show(st, int(m.level), m.name, m.msg)

    def on_alarm(self, m):
        text = " / ".join(p for p in (m.msg1, m.msg2, m.msg3) if p)
        lv = {1: 20, 2: 30, 3: 40}.get(int(m.level), 40)
        self.show(time.time(), lv, f"{NS}/error", f"로봇 알람 {ALARM_LEVELS.get(int(m.level), m.level)} 그룹 {m.group} 코드 {m.code}: {text}")

    def on_disconnect(self, _m):
        self.show(time.time(), 40, f"{NS}/robot_disconnection", "드라이버가 로봇 연결 끊김을 알림")

    def on_joints(self, _m):
        self.joints += 1
        self.joints_at = time.monotonic()

    def alive_tick(self, period):
        hz = self.joints / period
        self.joints = 0
        if self.joints_at is None:
            msg, lv = f"관절 신호({NS}/joint_states) 아직 못 받음 → 드라이버가 꺼졌거나 디스커버리 서버로 안 보임", 30
        elif time.monotonic() - self.joints_at > 2:
            msg, lv = f"관절 신호 {time.monotonic() - self.joints_at:.0f}초째 끊김 → 드라이버 멈춤/네트워크 확인", 40
        else:
            msg, lv = f"관절 신호 {hz:.0f}Hz 받음 = 드라이버 살아 있음", 20
        self.note(lv, "alive", msg)

    def summary(self):
        p = self.out
        print("\n── 요약 ──", file=p)
        if not self.count:
            print("받은 로그 없음 → 디스커버리 서버 주소·ROS_DOMAIN_ID가 로봇 PC와 같은지, 스크립트가 도는지 확인", file=p)
        names = Counter()
        for (n, lv), c in self.count.items():
            names[n] += c
        for n, c in names.most_common():
            per = ", ".join(f"{lv} {self.count[(n, lv)]}" for lv in ("ERROR", "WARN", "INFO", "DEBUG", "FATAL") if self.count[(n, lv)])
            print(f"  {n}: {c}줄 ({per})", file=p)
        if self.marks:
            print("  요청 관련: " + ", ".join(f"{k} {v}번" for k, v in self.marks.items()), file=p)
        if self.file:
            print(f"  저장: {self.path}", file=p)


def show_nodes(node, wait_s=3.0):
    """DDS가 아는 노드 목록(서비스 요청 아님). 디스커버리 서버를 쓰면 ROS_SUPER_CLIENT=TRUE여야 다 보인다"""
    import rclpy
    t0 = time.monotonic()
    while time.monotonic() - t0 < wait_s:
        rclpy.spin_once(node, timeout_sec=0.1)
    names = sorted(f"{ns.rstrip('/')}/{n}" for n, ns in node.get_node_names_and_namespaces() if n != SELF)
    drv = [n for n in names if "dsr_controller" in n or "dsr_hw" in n or "controller_manager" in n]
    scripts = [n for n in names if any(k in n for k in ("line_cut", "home", "auto_process", "jig_tour", "line_follow", "place_pad", "pick_place", "material_grip", "cut_force"))]
    print(f"보이는 노드 {len(names)}개: " + (", ".join(names) if names else "없음"))
    print("  두산 드라이버: " + (", ".join(drv) if drv else "안 보임 → 드라이버가 꺼졌거나, 디스커버리 서버·도메인이 다름"))
    print("  safe_arm 스크립트: " + (", ".join(scripts) if scripts else "지금 도는 것 없음"))
    return names


def main(argv):
    o = parse(argv)
    import rclpy
    from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
    from rcl_interfaces.msg import Log
    rclpy.init()
    node = rclpy.create_node(SELF, enable_rosout=False)
    ds = os.environ.get("ROS_DISCOVERY_SERVER")
    print(f"로그 보기: ROS_DOMAIN_ID={os.environ.get('ROS_DOMAIN_ID', '0')}  디스커버리 서버={ds or '안 씀(같은 망 멀티캐스트)'}"
          f"  SUPER_CLIENT={os.environ.get('ROS_SUPER_CLIENT', '없음')}  (서비스 요청 없음, 구독만)")
    if ds and os.environ.get("ROS_SUPER_CLIENT", "").upper() != "TRUE":
        print("  ROS_SUPER_CLIENT=TRUE가 아니라 노드 목록이 덜 보일 수 있음(로그 받기에는 상관없음). ./safe_arm.sh logs로 켜면 자동으로 켬")
    names = show_nodes(node)
    if o["nodes"]:
        node.destroy_node(); rclpy.shutdown(); return 0
    v = Viewer(o)
    # 기본 VOLATILE: 어떤 발행자(rosout 기본 TRANSIENT_LOCAL 포함)와도 맞는다. --recent면 TRANSIENT_LOCAL로 최근 것까지
    qos = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=1000, reliability=ReliabilityPolicy.RELIABLE,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL if o["recent"] else DurabilityPolicy.VOLATILE)
    node.create_subscription(Log, "/rosout", v.on_log, qos)
    try:
        from dsr_msgs2.msg import RobotError, RobotDisconnection
        node.create_subscription(RobotError, f"/{NS}/error", v.on_alarm, 100)
        node.create_subscription(RobotDisconnection, f"/{NS}/robot_disconnection", v.on_disconnect, 10)
    except Exception as e:
        print(f"  dsr_msgs2를 못 불러와 로봇 알람은 안 봄 ({e!r}) → ws_dsr source 확인")
    if o["alive"]:
        from sensor_msgs.msg import JointState
        be = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=1, reliability=ReliabilityPolicy.BEST_EFFORT,
                        durability=DurabilityPolicy.VOLATILE)
        node.create_subscription(JointState, f"/{NS}/joint_states", v.on_joints, be)
        node.create_timer(10.0, lambda: v.alive_tick(10.0))
    if o["recent"] and not any("safe_arm" in n or "line_cut" in n for n in names):
        print("  (--recent: 이미 끝난 스크립트의 줄은 받을 수 없음. 끝난 것은 웹 로그 파일이나 logs/rosout_*.log를 보세요)")
    print("받는 중… (Ctrl+C로 끝내면 요약)" + (f"  저장 → {v.path}" if v.file else ""))
    stop = {"now": False}
    signal.signal(signal.SIGINT, lambda *_: stop.update(now=True))
    signal.signal(signal.SIGTERM, lambda *_: stop.update(now=True))
    last_seen = set(names)
    t_nodes = time.monotonic()
    while not stop["now"]:
        rclpy.spin_once(node, timeout_sec=0.2)
        if time.monotonic() - t_nodes > 5:   # 노드가 새로 생기거나 사라지면 한 줄 (드라이버가 죽었는지 바로 보이게)
            t_nodes = time.monotonic()
            now = {f"{ns.rstrip('/')}/{n}" for n, ns in node.get_node_names_and_namespaces() if n != SELF}
            for n in sorted(now - last_seen):
                v.note(20, "graph", f"노드 나타남: {n}")
            for n in sorted(last_seen - now):
                v.note(40 if "dsr_controller" in n else 30, "graph", f"노드 사라짐: {n}")
            last_seen = now
    v.summary()
    node.destroy_node()
    rclpy.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
