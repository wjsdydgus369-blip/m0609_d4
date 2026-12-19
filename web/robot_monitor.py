"""로봇 현재 자세 읽기 + 화면 비상정지.

Flask 프로세스 안에서 ROS 2 노드 하나를 백그라운드 스레드로 돌린다.
로봇에 보내는 명령은 비상정지(motion/move_stop) 하나뿐이다. 움직이는 명령은 safe_arm 로봇 스크립트가 보낸다(safe_arm_link.py).
- 관절: /dsr01/joint_states (sensor_msgs/JointState). 두산 드라이버는 라디안으로 낸다(dsr_hw_interface2.cpp deg2rad).
  같은 토픽에 발행자가 2개(로봇 100 Hz + 그리퍼 합친 10 Hz)라 joint_1~joint_6 이름으로 골라 쓴다.
- 칼끝(TCP) 위치: 위치 토픽이 없어서(실시간 토픽 꺼짐) 읽기 서비스 get_current_posx(ref=0, 베이스 기준)를
  POSE_POLL_S마다 부른다. 지금 선택된 TCP 기준 값이고, 티칭패드 BASE 화면과 같은 값이다.
- 칼끝 힘: get_tool_force(ref=0, 베이스 기준) 6축. 실제 로봇에서만 값이 의미 있다(가상 모드는 비어 있음).
- 로봇 알람: /dsr01/error(RobotError)와 /dsr01/robot_disconnection을 구독해 events 표에 robot_alarm·robot_disconnected로 남긴다.
  알람이 날 때만 오는 토픽이라 실제 알람 수신은 아직 확인 못 함(2026-12-16).
- 그리퍼: 제어기 디지털 출력 1(쥐기)·2(놓기)를 get_ctrl_box_digital_output으로 읽는다. 값 뜻은
  서비스 주석(0 = ON)과 드라이버 코드(DRFL 값을 그대로 = 보통 1 = ON)가 달라서 원래 숫자 그대로 넘긴다(실측 확인 필요).

ROS 환경(source, ROS_DOMAIN_ID, ROS_DISCOVERY_SERVER)은 서버를 띄우는 쪽(systemd 서비스)에서 정한다.
처음 /api/robot/pose를 부를 때 시작한다(테스트·ROS 없는 PC에서는 시작하지 않음).
"""

import math
import os
import threading
import time
from collections import deque

NAMESPACE = "dsr01"
JOINT_TOPIC = f"/{NAMESPACE}/joint_states"
POSX_SERVICE = f"/{NAMESPACE}/dsr_controller2/aux_control/get_current_posx"
ARM_JOINTS = [f"joint_{i}" for i in range(1, 7)]
FORCE_SERVICE = f"/{NAMESPACE}/dsr_controller2/aux_control/get_tool_force"
DO_SERVICE = f"/{NAMESPACE}/dsr_controller2/io/get_ctrl_box_digital_output"
STOP_SERVICE = f"/{NAMESPACE}/dsr_controller2/motion/move_stop"
# 그리퍼 버튼(12-16, 사용자 결정): 웹이 디지털 출력 서비스를 직접 부른다(팀 규칙 "직접 서비스는 move_stop만"의 예외, 사용자 승인).
# 닫기 = 출력 1 ON → 1초 → OFF, 열기 = 출력 2 ON → 1초 → OFF. 값 1 = ON: 드라이버가 DRFL에 그대로 넘기고
# DSR_ROBOT2도 ON = 1을 보낸다(srv 주석의 "0 : ON"은 코드와 다름). 재단 중에도 막지 않는다(사용자 결정).
SET_DO_SERVICE = f"/{NAMESPACE}/dsr_controller2/io/set_ctrl_box_digital_output"
GRIPPER_PULSE = {"close": 1, "open": 2}   # 동작 → 출력 번호
GRIPPER_ON_S = 1.0                        # ON 유지 시간(초), 사용자 2026-12-16
ERROR_TOPIC = f"/{NAMESPACE}/error"                       # dsr_msgs2/RobotError, 알람이 날 때만 (dsr_controller2.cpp)
DISCONNECT_TOPIC = f"/{NAMESPACE}/robot_disconnection"    # dsr_msgs2/RobotDisconnection(빈 메시지), 연결이 끊길 때만
ALARM_LEVELS = {1: "INFO", 2: "WARN", 3: "ERROR"}         # RobotError.msg 주석 그대로
ALARM_GROUPS = {1: "SYSTEM", 2: "MOTION", 3: "TP", 4: "INVERTER", 5: "SAFETY_CONTROLLER"}
ALARMS_KEPT = 20                                          # 화면에 보여 줄 최근 알람 수
STOP_MODE_QUICK = 1     # DR_QSTOP: Quick stop (Stop Category 2). safe_arm.sh stop·cut_force_dsr와 같은 값
GRIPPER_OUTPUTS = (1, 2)  # 디지털 출력 1 = 쥐기, 2 = 놓기 (사용자 2026-12-14)
POSE_POLL_S = 1.0        # 칼끝 위치·힘 읽기 주기(초). 서비스 응답 평균 1~3 ms (2026-12-11 측정). 12-17 로컬 시험: 0.2 → 1.0 (드라이버 요청 줄여 응답 끊김 비교)
DO_POLL_S = 1.0          # 그리퍼 출력 읽기 주기(초). 12-17 로컬 시험: 0.5 → 1.0
REQUEST_TIMEOUT_S = 2.0   # 읽기 서비스 답을 이만큼 못 받으면 버리고 다시 보냄
SIGNAL_LOST_S = 1.0       # 관절값이 이만큼 안 오면 신호 끊김(events signal_lost). 웹의 "로봇 미연결" 기준과 같음
RATE_WINDOW_S = 2.0      # 수신 주기(Hz) 계산 구간
# 12-18 태스크 간섭 줄이기 (사용자 "타스크에서 간섭 있는 거 니가 생각하는 방법으로"):
#   로봇 태스크 노드(아래 이름, 네임스페이스 /dsr01)가 ROS 그래프에 보이면 = 이 PC든 다른 PC든 로봇 작업 중.
#   그동안 이 웹의 읽기 요청(위치·힘·그리퍼 출력)을 BUSY_POLL_S마다로 줄여 드라이버를 태스크에 양보하고, 웹에서 새 작업 시작을 막는다.
TASK_NODES = {"line_cut", "auto_process", "pick_place", "material_grip", "home", "line_follow", "cut150_page",
              "place_pad", "jig_tour", "mat_frame", "rz_turn_test", "frame_x3_probe", "height_probe"}
TASK_NS = "/dsr01"
GRAPH_POLL_S = 1.0       # ROS 그래프(노드 목록) 보는 주기. 드라이버 요청이 아님(디스커버리 정보)
BUSY_POLL_S = 5.0        # 작업 중 읽기 주기(초). 평소 POSE_POLL_S·DO_POLL_S(1초)



def _remember_grip(action, source):
    """12-18 통합본 수정: 마지막 그리퍼 명령을 safe_arm logs/gripper_last.json에 적는다(cutter/logic/grip_memory.py와 같은 형식).
    팀 웹 버튼은 출력을 1초만 켜서 누른 뒤 출력이 0/0 → 로봇 태스크(auto_process·material_grip)가 이 기록으로 쥠·빈 손을 판단한다."""
    try:
        import json
        base = os.environ.get("SAFE_ARM_DIR") or os.path.join(os.path.expanduser("~"), "ws_cobot_pjt", "safe_arm")
        path = os.path.join(base, "arm", "src", "cutter", "logs", "gripper_last.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump({"action": action, "source": source, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "epoch": time.time()}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass   # 기록 실패가 그리퍼 버튼을 막지 않게. 기록이 없으면 태스크는 출력 0/0에서 움직이지 않는다

def _log_gripper(row):
    """그리퍼 버튼 기록 한 줄(JSON) → safe_arm arm/src/cutter/logs/gripper_button.log (12-19). 실패해도 버튼 동작에는 영향 없음."""
    try:
        import json
        base = os.environ.get("SAFE_ARM_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        path = os.path.join(base, "arm", "src", "cutter", "logs", "gripper_button.log")
        with open(path, "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _explain_gripper(why):
    """그리퍼 버튼 실패 이유를 사람이 할 일로 바꾼다 (12-19)."""
    if "보이지 않아요" in why or "준비되지 않았어요" in why:
        return why + " → 로봇 드라이버가 꺼져 있거나 다시 켜지는 중이에요. 화면 아래 '로봇 연결됨'이 된 뒤 다시 누르세요."
    if "거절" in why:
        return why + " → 티칭패드가 제어권을 가져갔거나(수동 모드) 알람·보호 정지 상태일 수 있어요. 티칭패드에서 제어권을 돌려주고 알람을 지운 뒤 다시 누르세요."
    if "제때 답하지" in why:
        return why + " → 드라이버가 바쁘거나 멈춘 상태예요. 잠시 뒤 다시 누르세요."
    return why


class RobotMonitor:
    def __init__(self):
        self._lock = threading.Lock()
        self._started = False
        self.error = None
        self.joints = None            # {이름: 라디안}
        self.joints_at = None         # time.monotonic()
        self.joint_times = deque()
        self.posx = None              # [x, y, z, rx, ry, rz] mm·도
        self.posx_sol = None
        self.posx_at = None
        self.posx_error = None
        self.service_ready = False
        self.force = None             # [fx, fy, fz, tx, ty, tz] N·Nm (베이스 기준)
        self.force_at = None
        self.force_ready = False
        self.outputs = {}             # {출력 번호: 원래 값}
        self.outputs_at = None
        self.outputs_ready = False
        self._stop_client = None      # motion/move_stop 클라이언트 (노드가 뜬 뒤 생김)
        self._set_do_client = None    # io/set_ctrl_box_digital_output 클라이언트 (그리퍼 버튼)
        self._gripper_lock = threading.Lock()   # 버튼을 연달아 눌러도 펄스가 겹치지 않게
        self.alarms = deque(maxlen=ALARMS_KEPT)   # 최근 알람·연결 끊김 [{at, kind, level, group, code, text}]
        self.on_event = None          # app.py가 넣는 함수(kind, reason, detail): events 표에 남긴다
        self._lost_at = None          # 관절 신호가 끊긴 것으로 기록한 때(마지막으로 받은 시각, monotonic). None = 정상
        self.task_nodes = []          # 지금 ROS 그래프에 보이는 로봇 태스크 노드 이름 (12-18)
        self.local_busy = lambda: False   # app.py가 넣는 함수: 이 웹이 띄운 작업이 도는 중인지
        self._last_read = {}          # 읽기 종류별 마지막 요청 시각 (작업 중 줄이기용)

    def ensure_started(self):
        with self._lock:
            if self._started:
                return
            self._started = True
        threading.Thread(target=self._run, name="robot-monitor", daemon=True).start()

    def _run(self):
        try:
            import rclpy
            from rclpy.executors import SingleThreadedExecutor
            from rclpy.signals import SignalHandlerOptions
            from sensor_msgs.msg import JointState
            from dsr_msgs2.msg import RobotDisconnection, RobotError
            from dsr_msgs2.srv import GetCtrlBoxDigitalOutput, GetCurrentPosx, GetToolForce, MoveStop, SetCtrlBoxDigitalOutput, GetCurrentTcp
        except ImportError as error:
            self.error = f"ROS 2 환경을 불러오지 못했어요 ({error}). 서버를 ROS 환경으로 실행해야 해요."
            return
        try:
            rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
            node = rclpy.create_node("hmi_robot_monitor")
            node.create_subscription(JointState, JOINT_TOPIC, self._on_joints, 10)
            node.create_subscription(RobotError, ERROR_TOPIC, self._on_alarm, 100)
            node.create_subscription(RobotDisconnection, DISCONNECT_TOPIC, self._on_disconnect, 10)
            client = node.create_client(GetCurrentPosx, POSX_SERVICE)
            pending = {"future": None, "at": 0.0}

            def stuck(cli, future, sent_at):
                """앞 요청이 아직 안 끝났으면 True. 단 REQUEST_TIMEOUT_S가 지나면 그 요청은 버린다(답이 사라지면 영원히 멈추던 문제, 12-16)."""
                if future is None or future.done():
                    return False
                if time.monotonic() - sent_at < REQUEST_TIMEOUT_S:
                    return True
                cli.remove_pending_request(future)
                return False

            def quiet(kind):
                """작업 중이면 BUSY_POLL_S마다 한 번만 읽는다 (True = 이번엔 건너뜀)."""
                now = time.monotonic()
                if self.busy() and now - self._last_read.get(kind, 0.0) < BUSY_POLL_S:
                    return True
                self._last_read[kind] = now
                return False

            def poll_graph():
                try:
                    names = node.get_node_names_and_namespaces()
                except Exception:
                    return
                found = sorted({n for n, ns in names if ns == TASK_NS and n in TASK_NODES})
                with self._lock:
                    self.task_nodes = found

            node.create_timer(GRAPH_POLL_S, poll_graph)

            def poll_posx():
                if quiet("posx"):
                    return
                self.service_ready = client.service_is_ready()
                if not self.service_ready or stuck(client, pending["future"], pending["at"]):
                    return
                future = client.call_async(GetCurrentPosx.Request(ref=0))
                future.add_done_callback(self._on_posx)
                pending["future"], pending["at"] = future, time.monotonic()

            node.create_timer(POSE_POLL_S, poll_posx)

            # 힘·그리퍼 출력: 앞 요청이 끝나지 않았으면 건너뛴다(서비스가 느려도 요청이 쌓이지 않게).
            force_client = node.create_client(GetToolForce, FORCE_SERVICE)
            do_client = node.create_client(GetCtrlBoxDigitalOutput, DO_SERVICE)
            busy = {"force": None, "force_at": 0.0, "do": [], "do_at": 0.0}

            def poll_force():
                if quiet("force"):
                    return
                self.force_ready = force_client.service_is_ready()
                if not self.force_ready or stuck(force_client, busy["force"], busy["force_at"]):
                    return
                busy["force"], busy["force_at"] = force_client.call_async(GetToolForce.Request(ref=0)), time.monotonic()
                busy["force"].add_done_callback(self._on_force)

            def poll_outputs():
                if quiet("do"):
                    return
                self.outputs_ready = do_client.service_is_ready()
                if not self.outputs_ready or any([stuck(do_client, f, busy["do_at"]) for f in busy["do"]]):
                    return
                busy["do"], busy["do_at"] = [], time.monotonic()
                for index in GRIPPER_OUTPUTS:
                    future = do_client.call_async(GetCtrlBoxDigitalOutput.Request(index=index))
                    future.add_done_callback(lambda f, i=index: self._on_output(i, f))
                    busy["do"].append(future)

            node.create_timer(POSE_POLL_S, poll_force)
            node.create_timer(DO_POLL_S, poll_outputs)
            node.create_timer(0.2, self._check_signal)
            self._tcp_request = GetCurrentTcp.Request   # 12-18 공구 제자리 버튼: 쥔 공구를 TCP 이름으로 보여 준다(누를 때·화면이 물을 때만 읽음)
            self._tcp_client = node.create_client(GetCurrentTcp, f"/{NAMESPACE}/dsr_controller2/tcp/get_current_tcp")
            self._stop_request = MoveStop.Request
            self._stop_client = node.create_client(MoveStop, STOP_SERVICE)
            self._set_do_request = SetCtrlBoxDigitalOutput.Request
            self._set_do_client = node.create_client(SetCtrlBoxDigitalOutput, SET_DO_SERVICE)
            executor = SingleThreadedExecutor()
            executor.add_node(node)
            executor.spin()
        except Exception as error:  # ROS 쪽 오류가 웹 서버를 멈추지 않게 한다
            self.error = f"ROS 노드 오류: {error}"

    def busy(self):
        """로봇 작업 중인지: 이 웹이 띄운 작업이 돌거나, ROS 그래프에 태스크 노드가 보이면(다른 PC·터미널 포함)."""
        try:
            local = bool(self.local_busy())
        except Exception:
            local = False
        return local or bool(self.task_nodes)

    def move_stop(self, timeout_s=2.0):
        """로봇에 정지(move_stop, Quick stop)를 보낸다. (성공 여부, 실패 이유)를 돌려준다. 다른 스레드(Flask)에서 부른다."""
        self.ensure_started()
        deadline = time.monotonic() + timeout_s
        while self._stop_client is None and self.error is None and time.monotonic() < deadline:
            time.sleep(0.05)     # 서버를 막 켰을 때: 노드가 뜰 때까지 잠깐 기다림
        client = self._stop_client
        if client is None:
            return False, self.error or "ROS 노드가 아직 준비되지 않았어요"
        if not client.wait_for_service(timeout_sec=max(0.0, deadline - time.monotonic())):
            return False, "로봇 드라이버의 정지 서비스가 보이지 않아요"
        done = threading.Event()
        future = client.call_async(self._stop_request(stop_mode=STOP_MODE_QUICK))
        future.add_done_callback(lambda _: done.set())
        if not done.wait(max(0.1, deadline - time.monotonic())):
            return False, "정지 서비스가 제때 답하지 않았어요"
        try:
            ok = bool(future.result().success)
        except Exception as error:
            return False, f"정지 서비스 오류: {error}"
        return ok, None if ok else "로봇이 정지 요청을 거절했어요"

    def current_tcp(self, timeout_s=1.5):
        """지금 TCP 이름(읽기만) → (이름 또는 None, 실패 이유). 5초 동안은 앞 값을 쓴다(요청이 쌓이지 않게)."""
        now = time.monotonic()
        cached = getattr(self, "_tcp_cache", None)
        if cached and now - cached[0] < 5.0:
            return cached[1], None
        client = getattr(self, "_tcp_client", None)
        if client is None or not client.service_is_ready():
            return None, "TCP 서비스가 아직 안 보여요"
        done = threading.Event()
        future = client.call_async(self._tcp_request())
        future.add_done_callback(lambda _: done.set())
        if not done.wait(timeout_s):
            return None, "TCP 서비스가 제때 답하지 않았어요"
        try:
            name = future.result().info
        except Exception as error:
            return None, f"TCP 서비스 오류: {error}"
        self._tcp_cache = (now, name)
        return name, None

    def _set_output(self, index, value, timeout_s):
        """디지털 출력 하나를 바꾼다. (성공 여부, 실패 이유)."""
        done = threading.Event()
        future = self._set_do_client.call_async(self._set_do_request(index=index, value=value))
        future.add_done_callback(lambda _: done.set())
        if not done.wait(timeout_s):
            return False, "출력 서비스가 제때 답하지 않았어요"
        try:
            ok = bool(future.result().success)
        except Exception as error:
            return False, f"출력 서비스 오류: {error}"
        return ok, None if ok else "로봇이 출력 변경을 거절했어요"

    def gripper(self, action, timeout_s=2.0):
        """그리퍼 버튼 (12-19 사용자 "닫기 열기 어제 오류 났잖아 이것도 수정"): 한 번 실패하면 0.5초 뒤 한 번 더 보내고,
        이유를 알기 쉽게 바꾸고, 누를 때마다 safe_arm logs/gripper_button.log에 한 줄씩 남긴다(events 표는 kind 제한이 있어 따로)(12-18까지는 실패가 기록되지 않아 원인을 못 찾음)."""
        t0 = time.monotonic()
        ok, why, busy = self._gripper_once(action, timeout_s)
        tries = 1
        if not ok and not busy:
            time.sleep(0.5)
            ok, why, busy = self._gripper_once(action, timeout_s)
            tries = 2
        if not ok and why and not busy:
            why = _explain_gripper(why)
        _log_gripper({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "action": action, "ok": ok, "tries": tries, "busy": busy,
                      "seconds": round(time.monotonic() - t0, 2), "why": why})
        return ok, why, busy

    def _gripper_once(self, action, timeout_s=2.0):
        """그리퍼 열기·닫기 한 번: 출력 ON → GRIPPER_ON_S초 → OFF. (성공 여부, 실패 이유, 바쁨 여부). Flask 스레드에서 부른다."""
        index = GRIPPER_PULSE[action]
        self.ensure_started()
        deadline = time.monotonic() + timeout_s
        while self._set_do_client is None and self.error is None and time.monotonic() < deadline:
            time.sleep(0.05)
        client = self._set_do_client
        if client is None:
            return False, self.error or "ROS 노드가 아직 준비되지 않았어요", False
        if not client.wait_for_service(timeout_sec=max(0.0, deadline - time.monotonic())):
            return False, "로봇 드라이버의 출력 서비스가 보이지 않아요", False
        if not self._gripper_lock.acquire(blocking=False):
            return False, "그리퍼 신호를 보내는 중이에요. 잠시 뒤 다시 누르세요.", True
        try:
            # 12-18 통합본 수정: 반대쪽 출력을 먼저 끈다. 로봇 태스크는 출력을 켠 채로 두므로, 안 끄면 펄스 뒤에도 반대쪽이 켜져 있어 태스크가 거꾸로 읽는다
            other = GRIPPER_PULSE["open" if action == "close" else "close"]
            o_ok, o_why = self._set_output(other, 0, timeout_s)
            if not o_ok:   # 두 출력이 같이 켜지지 않게, 반대쪽을 못 껐으면 켜지 않는다
                return False, f"출력 {other}번 끄기 실패: {o_why}", False
            ok, why = self._set_output(index, 1, timeout_s)
            if ok:
                _remember_grip(action, "팀 5055 웹 버튼")
            time.sleep(GRIPPER_ON_S if ok else 0)
            off_ok, off_why = self._set_output(index, 0, timeout_s)   # ON이 실패해도 OFF는 항상 보낸다
            if not ok:
                return False, why, False
            if not off_ok:
                return False, f"켜기는 됐는데 끄기 실패: {off_why}", False
            return True, None, False
        finally:
            self._gripper_lock.release()

    def _on_joints(self, msg):
        values = dict(zip(msg.name, msg.position))
        if not all(name in values for name in ARM_JOINTS):
            return
        now = time.monotonic()
        with self._lock:
            self.joints = {name: values[name] for name in ARM_JOINTS}
            self.joints_at = now
            lost_at, self._lost_at = self._lost_at, None
        if lost_at is not None:
            gap = now - lost_at
            self._log_event("signal_back", f"관절값 다시 옴 · {gap:.1f}초 끊김", {"gap_s": round(gap, 2)})
            self.joint_times.append(now)
            while self.joint_times and now - self.joint_times[0] > RATE_WINDOW_S:
                self.joint_times.popleft()

    def _on_alarm(self, msg):
        """로봇 알람(/dsr01/error): 받은 값 그대로 기억하고 events 표에 robot_alarm으로 남긴다."""
        text = " / ".join(part for part in (msg.msg1, msg.msg2, msg.msg3) if part)
        detail = {"level": msg.level, "level_name": ALARM_LEVELS.get(msg.level), "group": msg.group,
                  "group_name": ALARM_GROUPS.get(msg.group), "code": msg.code, "msg1": msg.msg1, "msg2": msg.msg2, "msg3": msg.msg3}
        self._remember("robot_alarm", f"{ALARM_LEVELS.get(msg.level, msg.level)} {msg.code}: {text}"[:200], detail)

    def _on_disconnect(self, _msg):
        self._remember("robot_disconnected", "드라이버가 로봇 연결 끊김을 알림", None)

    def _check_signal(self):
        """관절값을 한 번이라도 받은 뒤 SIGNAL_LOST_S 넘게 안 오면 한 번만 signal_lost로 남긴다(돌아오면 signal_back)."""
        with self._lock:
            at = self.joints_at
            if at is None or self._lost_at is not None or time.monotonic() - at <= SIGNAL_LOST_S:
                return
            self._lost_at = at
        self._log_event("signal_lost", f"관절값이 {SIGNAL_LOST_S:.0f}초 넘게 안 옴 (/dsr01/joint_states)", None)

    def _log_event(self, kind, reason, detail):
        """events 표에만 남긴다(화면의 로봇 알람 목록에는 넣지 않음)."""
        if self.on_event:
            try:
                self.on_event(kind, reason, detail)
            except Exception as error:
                self.posx_error = self.posx_error or f"이벤트 기록 실패: {error}"

    def _remember(self, kind, reason, detail):
        with self._lock:
            self.alarms.appendleft({"at": time.time(), "kind": kind, "reason": reason, "detail": detail})
        if self.on_event:
            try:
                self.on_event(kind, reason, detail)
            except Exception as error:   # 기록 실패가 ROS 노드를 멈추지 않게
                self.posx_error = self.posx_error or f"알람 기록 실패: {error}"

    def _on_posx(self, future):
        try:
            result = future.result()
        except Exception as error:
            self.posx_error = f"위치 읽기 실패: {error}"
            return
        if not result.success or not result.task_pos_info:
            self.posx_error = "로봇이 위치 읽기에 실패했다고 응답했어요."
            return
        data = list(result.task_pos_info[0].data)
        with self._lock:
            self.posx = data[:6]
            self.posx_sol = int(data[6]) if len(data) > 6 else None
            self.posx_at = time.monotonic()
            self.posx_error = None

    def _on_force(self, future):
        try:
            result = future.result()
        except Exception:
            return
        if result.success:
            with self._lock:
                self.force = list(result.tool_force)
                self.force_at = time.monotonic()

    def _on_output(self, index, future):
        try:
            result = future.result()
        except Exception:
            return
        if result.success:
            with self._lock:
                self.outputs[index] = int(result.value)
                self.outputs_at = time.monotonic()

    def snapshot(self):
        now = time.monotonic()
        with self._lock:
            joint_rate = None
            if len(self.joint_times) > 1:
                span = self.joint_times[-1] - self.joint_times[0]
                joint_rate = (len(self.joint_times) - 1) / span if span > 0 else None
            return {
                "ros_error": self.error,
                "discovery_server": os.environ.get("ROS_DISCOVERY_SERVER") or None,
                "domain_id": os.environ.get("ROS_DOMAIN_ID") or None,
                "joint_topic": JOINT_TOPIC,
                "joints_deg": None if self.joints is None else [
                    {"name": name, "deg": math.degrees(self.joints[name])} for name in ARM_JOINTS
                ],
                "joints_age_s": None if self.joints_at is None else now - self.joints_at,
                "joints_rate_hz": joint_rate,
                "posx_service": POSX_SERVICE,
                "posx_service_ready": self.service_ready,
                "posx": self.posx,
                "posx_sol": self.posx_sol,
                "posx_age_s": None if self.posx_at is None else now - self.posx_at,
                "posx_error": self.posx_error,
                "force_service": FORCE_SERVICE,
                "force_service_ready": self.force_ready,
                "force": self.force,
                "force_age_s": None if self.force_at is None else now - self.force_at,
                "do_service": DO_SERVICE,
                "do_service_ready": self.outputs_ready,
                "gripper_outputs": [{"index": i, "raw": self.outputs.get(i)} for i in GRIPPER_OUTPUTS],
                "gripper_outputs_age_s": None if self.outputs_at is None else now - self.outputs_at,
                "alarm_topics": [ERROR_TOPIC, DISCONNECT_TOPIC],
                "alarms": list(self.alarms),
                "task_nodes": list(self.task_nodes),   # 12-18: 지금 보이는 로봇 태스크 노드(다른 PC 포함)
            }


monitor = RobotMonitor()
