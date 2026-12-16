"""로봇 상태 페이지 3D 그림에 필요한 값. 로봇에 명령은 보내지 않는다.

- 로봇 모양: 두산 공식 ROS 패키지 dsr_description2 (Apache 2.0)의 m0609.urdf + meshes/m0609_white/*.dae.
  ROS 환경(AMENT_PREFIX_PATH)에 설치된 파일을 그대로 읽어 보낸다(복사하지 않음).
- 칼끝(TCP knife_tmp): 플랜지(link_6) 기준 (1.5, -10.5, 211.2) mm, 자세는 플랜지와 같음.
  팀원 positions.py에 관절값과 TP 위치가 같이 적힌 두 점(JIG_CENTER 공중, JIG2 공중)에서
  순기구학으로 거꾸로 계산했고 두 점이 0.5 mm 안에서 맞았다 (2026-12-15). TP 등록값은 아니다.
- 지그·자재 위치: safe_arm의 positions.py(팀원 값)를 그때그때 읽는다. 여기에 숫자를 복사해 두지 않는다.
- 좌표축 표시: TCP 축 = 플랜지 축(위 두 점에서 TP A·B·C와 플랜지 자세가 같았음), 지그 사용자 좌표계 = set_user_cart_coord와 같은 계산.
"""

import os
import re
import runpy
import xml.etree.ElementTree as ET
from pathlib import Path

from blade_direction import find_urdf

MESH_DIR_RELATIVE = Path("share/dsr_description2/meshes/m0609_white")
MESH_NAME = re.compile(r"MF0609_\d_\d\.dae")
TCP_IN_FLANGE_MM = [1.5, -10.5, 211.2]
SAFE_ARM = Path(os.environ.get("SAFE_ARM_DIR") or Path.home() / "ws_cobot_pjt/safe_arm")
POSITIONS = SAFE_ARM / "arm/src/cutter/cutter/logic/positions.py"


def mesh_dir():
    for prefix in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep):
        if prefix and (Path(prefix) / MESH_DIR_RELATIVE).is_dir():
            return Path(prefix) / MESH_DIR_RELATIVE
    return None


def _numbers(text, default="0 0 0"):
    return [float(v) for v in (text or default).split()]


def load_model():
    """링크별 모양 파일과 관절(부모 기준 위치 m, rpy, 회전축). 찾지 못하면 오류 문구."""
    path = find_urdf()
    if path is None or mesh_dir() is None:
        return {"error": "로봇 모델(dsr_description2)을 찾지 못했어요. 서버를 ROS 환경(ws_dsr)으로 실행해야 해요."}
    root = ET.parse(path).getroot()
    links = {}
    for link in root.findall("link"):
        meshes = []
        for visual in link.findall("visual"):
            mesh = visual.find("geometry/mesh")
            if mesh is None or "m0609_white/" not in mesh.get("filename", ""):
                continue
            origin = visual.find("origin")
            meshes.append({
                "file": mesh.get("filename").rsplit("/", 1)[1],
                "scale": _numbers(mesh.get("scale"), "1 1 1"),
                "xyz": _numbers(origin.get("xyz") if origin is not None else None),
                "rpy": _numbers(origin.get("rpy") if origin is not None else None),
            })
        links[link.get("name")] = meshes
    joints = []
    for i in range(1, 7):
        joint = root.find(f"joint[@name='joint_{i}']")
        origin = joint.find("origin")
        joints.append({
            "name": joint.get("name"),
            "parent": joint.find("parent").get("link"),
            "child": joint.find("child").get("link"),
            "xyz": _numbers(origin.get("xyz")),
            "rpy": _numbers(origin.get("rpy")),
            "axis": _numbers(joint.find("axis").get("xyz")),
        })
    return {"base_link": "base_link", "links": links, "joints": joints, "tcp_in_flange_mm": TCP_IN_FLANGE_MM}


def _unit(v):
    norm = sum(c * c for c in v) ** 0.5
    return [c / norm for c in v]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def user_frame_axes(x1, x2, x3):
    """두산 set_user_cart_coord(x1, x2, x3, pos)와 같은 방식: X = x1→x2, Z = X × (x1→x3), Y = Z × X."""
    ax = _unit([x2[i] - x1[i] for i in range(3)])
    az = _unit(_cross(ax, [x3[i] - x1[i] for i in range(3)]))
    return ax, _cross(az, ax), az


def load_jig():
    """지그1 위 자재(150 × 150) 자리. TP BASE 기준 mm. 읽지 못하면 None과 이유."""
    try:
        values = runpy.run_path(str(POSITIONS))
        return {
            "material_point": values["MATERIAL_POINT"][:3],   # 자재 왼쪽 위 모서리 (HMI 원점)
            "axis_angle_rad": values["PHI"],                 # 지그 X축이 베이스 X축에서 돈 각도
            "size_mm": values["MATERIAL"],
            "z_mm": values["JIG_Z"],
            # 재단 스크립트(line_follow.py, jig_tour.py)가 등록하는 지그1 사용자 좌표계: 원점 JIG1_ORIGIN, 축 JIG_FRAME_X1~3
            "frame": dict(zip(("x_axis", "y_axis", "z_axis"),
                              user_frame_axes(values["JIG_FRAME_X1"][:3], values["JIG_FRAME_X2"][:3], values["JIG_FRAME_X3"][:3])),
                          origin=values["JIG1_ORIGIN"][:3]),
            "source": str(POSITIONS),
        }, None
    except (OSError, KeyError, SyntaxError, TypeError) as error:
        return None, f"지그 위치(positions.py)를 읽지 못했어요: {error}"
