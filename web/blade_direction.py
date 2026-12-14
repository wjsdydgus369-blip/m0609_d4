"""칼날 방향(위에서 내려다본 방향)을 관절 6개로 계산한다. 로봇에 명령은 보내지 않는다.

- 칼날 방향은 J6 하나가 아니라 관절 전체로 정해진다(좌표가 바뀌어 J1이 돌면 로봇은 J6를 반대로 돌려 맞춘다).
  그래서 두산 로봇 모델(dsr_description2/urdf/m0609.urdf)의 관절 원점·축으로 순기구학을 계산한다.
- 기준: 홈 자세(0, 0, 90, 0, 90, 0도)에서 칼날이 타일 화면 ↓ 방향이다(사용자 확인 2026-12-14).
  지금 자세의 공구 x축을 위에서 본 방향이 홈 때보다 얼마나 돌았는지로 화면 화살표 각도를 낸다.
- 화면은 타일을 위에서 본 그림(거울상 아님)이라 위에서 본 회전 = 화면 회전이다.
"""

import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path

URDF_RELATIVE = Path("share/dsr_description2/urdf/m0609.urdf")
HOME_DEG = (0.0, 0.0, 90.0, 0.0, 90.0, 0.0)
# 칼날이 거의 수평이면(공구 z축이 아래를 안 보면) 위에서 본 방향이 의미 없어서 계산하지 않는다.
MIN_DOWNWARD = 0.7   # 공구 z축의 아래 방향 성분 (cos 45°)


def _matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _rpy(roll, pitch, yaw):
    cr, sr = math.cos(roll), math.sin(roll)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cy, sy = math.cos(yaw), math.sin(yaw)
    return [[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
            [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
            [-sp, cp * sr, cp * cr]]


def _axis_angle(axis, angle):
    norm = math.sqrt(sum(v * v for v in axis))
    x, y, z = (v / norm for v in axis)
    c, s, t = math.cos(angle), math.sin(angle), 1 - math.cos(angle)
    return [[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c]]


def find_urdf():
    """ROS 환경(AMENT_PREFIX_PATH)에서 설치된 m0609.urdf를 찾는다. 없으면 None."""
    for prefix in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep):
        if prefix and (Path(prefix) / URDF_RELATIVE).is_file():
            return Path(prefix) / URDF_RELATIVE
    return None


def load_chain(path):
    """joint_1~6의 (원점 회전, 회전축, 원점 위치 m) 목록."""
    joints = {joint.get("name"): joint for joint in ET.parse(path).getroot().findall("joint")}
    chain = []
    for i in range(1, 7):
        joint = joints[f"joint_{i}"]
        rpy = [float(v) for v in joint.find("origin").get("rpy", "0 0 0").split()]
        axis = [float(v) for v in joint.find("axis").get("xyz").split()]
        xyz = [float(v) for v in joint.find("origin").get("xyz", "0 0 0").split()]
        chain.append((_rpy(*rpy), axis, xyz))
    return chain


def tool_rotation(chain, joints_deg):
    rotation = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    for (origin, axis, _), deg in zip(chain, joints_deg):
        rotation = _matmul(_matmul(rotation, origin), _axis_angle(axis, math.radians(deg)))
    return rotation


def joint_points_mm(chain, joints_deg):
    """베이스 기준 관절 1~6 원점 위치(mm) 6개. 마지막(관절 6)이 플랜지 쪽이다. 화면 로봇팔 그림용."""
    rotation = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    position = [0.0, 0.0, 0.0]
    points = []
    for (origin, axis, xyz), deg in zip(chain, joints_deg):
        position = [position[i] + sum(rotation[i][k] * xyz[k] for k in range(3)) for i in range(3)]
        points.append([round(v * 1000, 1) for v in position])
        rotation = _matmul(_matmul(rotation, origin), _axis_angle(axis, math.radians(deg)))
    return points


def top_view_yaw(chain, joints_deg):
    """공구 x축을 위에서 본 각도(월드 +Z 기준 반시계 +, 도). 칼날이 아래를 안 보면 None."""
    r = tool_rotation(chain, joints_deg)
    if -r[2][2] < MIN_DOWNWARD:
        return None
    return math.degrees(math.atan2(r[1][0], r[0][0]))


def wrap180(deg):
    return (deg + 180.0) % 360.0 - 180.0


class BladeDirection:
    def __init__(self, urdf_path=None):
        path = urdf_path or find_urdf()
        self.error = None if path else "로봇 모델(m0609.urdf)을 찾지 못했어요. ROS 환경(ws_dsr)을 불러왔는지 확인하세요."
        self.chain = load_chain(path) if path else None
        self.home_yaw = top_view_yaw(self.chain, HOME_DEG) if self.chain else None

    def screen_rotation(self, joints_deg):
        """화면 화살표 회전각(도, ↓가 0, 화면 시계 방향 +). 계산할 수 없으면 None.

        위에서 볼 때 반시계(+) 회전은 화면에서도 반시계라서 SVG rotate(시계 +)로는 부호를 뒤집는다.
        """
        if self.chain is None or self.home_yaw is None or len(joints_deg) != 6:
            return None
        yaw = top_view_yaw(self.chain, joints_deg)
        return None if yaw is None else -wrap180(yaw - self.home_yaw)

    def arm_points(self, joints_deg):
        """관절 원점 위치(mm, 베이스 기준) 6개. 계산할 수 없으면 None."""
        if self.chain is None or len(joints_deg) != 6:
            return None
        return joint_points_mm(self.chain, joints_deg)
