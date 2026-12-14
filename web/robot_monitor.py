"""로봇 현재 자세 읽기 (읽기 전용).

Flask 프로세스 안에서 ROS 2 노드 하나를 백그라운드 스레드로 돌린다. 로봇에 명령은 보내지 않는다.
- 관절: /dsr01/joint_states (sensor_msgs/JointState). 두산 드라이버는 라디안으로 낸다(dsr_hw_interface2.cpp deg2rad).
  같은 토픽에 발행자가 2개(로봇 100 Hz + 그리퍼 합친 10 Hz)라 joint_1~joint_6 이름으로 골라 쓴다.
- 칼끝(TCP) 위치: 위치 토픽이 없어서(실시간 토픽 꺼짐) 읽기 서비스 get_current_posx(ref=0, 베이스 기준)를
  POSE_POLL_S마다 부른다. 지금 선택된 TCP 기준 값이고, 티칭패드 BASE 화면과 같은 값이다.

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
POSE_POLL_S = 0.2        # 칼끝 위치 읽기 주기(초). 서비스 응답 평균 3 ms (2026-12-11 측정)
RATE_WINDOW_S = 2.0      # 수신 주기(Hz) 계산 구간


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
            from dsr_msgs2.srv import GetCurrentPosx
        except ImportError as error:
            self.error = f"ROS 2 환경을 불러오지 못했어요 ({error}). 서버를 ROS 환경으로 실행해야 해요."
            return
        try:
            rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
            node = rclpy.create_node("hmi_robot_monitor")
            node.create_subscription(JointState, JOINT_TOPIC, self._on_joints, 10)
            client = node.create_client(GetCurrentPosx, POSX_SERVICE)
            pending = {"future": None}

            def poll_posx():
                self.service_ready = client.service_is_ready()
                if not self.service_ready or (pending["future"] and not pending["future"].done()):
                    return
                future = client.call_async(GetCurrentPosx.Request(ref=0))
                future.add_done_callback(self._on_posx)
                pending["future"] = future

            node.create_timer(POSE_POLL_S, poll_posx)
            executor = SingleThreadedExecutor()
            executor.add_node(node)
            executor.spin()
        except Exception as error:  # ROS 쪽 오류가 웹 서버를 멈추지 않게 한다
            self.error = f"ROS 노드 오류: {error}"

    def _on_joints(self, msg):
        values = dict(zip(msg.name, msg.position))
        if not all(name in values for name in ARM_JOINTS):
            return
        now = time.monotonic()
        with self._lock:
            self.joints = {name: values[name] for name in ARM_JOINTS}
            self.joints_at = now
            self.joint_times.append(now)
            while self.joint_times and now - self.joint_times[0] > RATE_WINDOW_S:
                self.joint_times.popleft()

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
            }


monitor = RobotMonitor()
