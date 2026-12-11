"""M0609 작업 영역의 꼭짓점 실측, 사용자 좌표계 등록 및 TCP 직선 이동."""

import argparse
import json
import math
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile


BASE = 0
IDLE = 0
QUICK_STOP = 1
DEFAULT_SERVICE_PREFIX = "/dsr01/dsr_controller2"
DEFAULT_MARGIN = 5.0
DEFAULT_WORKSPACE_FILE = Path(__file__).resolve().with_name("m0609_workspace.json")
SERVICE_TIMEOUT = 5.0
MOTION_TIMEOUT = 120.0
PLANE_TOLERANCE = 1.0
POSITION_TOLERANCE = 0.5
ZERO = 1e-6


def subtract(a, b):
    return tuple(x - y for x, y in zip(a, b))


def cross(a, b):
    ax, ay, az = a
    bx, by, bz = b
    return ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx


def unit(vector):
    length = math.hypot(*vector)
    if not math.isfinite(length) or length <= ZERO:
        raise ValueError("P1, P2, P4는 서로 다른 비공선 점이어야 합니다.")
    return tuple(value / length for value in vector)


def edge_distance(start, end, point):
    dx, dy = subtract(end, start)
    px, py = subtract(point, start)
    return (dx * py - dy * px) / math.hypot(dx, dy)


def workspace_from_corners(corners):
    p1, p2, _, p4 = corners
    x_axis = unit(subtract(p2, p1))
    z_axis = unit(cross(x_axis, subtract(p4, p1)))
    y_axis = cross(z_axis, x_axis)
    local = tuple(
        tuple(math.sumprod(subtract(point, p1), axis) for axis in (x_axis, y_axis, z_axis))
        for point in corners
    )
    if not all(math.isfinite(value) for point in local for value in point):
        raise ValueError("사용자 좌표계로 변환한 꼭짓점이 유효하지 않습니다.")
    if abs(local[2][2]) > PLANE_TOLERANCE:
        raise ValueError(f"P3가 작업 평면에서 {PLANE_TOLERANCE:g} mm 넘게 벗어났습니다.")

    polygon = tuple(point[:2] for point in local)
    edges = tuple(zip(polygon, polygon[1:] + polygon[:1]))
    for index, (start, end) in enumerate(edges):
        opposite = polygon[(index + 2) % 4], polygon[(index + 3) % 4]
        if math.dist(start, end) <= ZERO or any(
            edge_distance(start, end, point) <= ZERO for point in opposite
        ):
            raise ValueError("꼭짓점 네 개를 볼록사각형의 둘레 순서대로 입력하세요.")
    return local, edges


def in_workspace(point, edges, z_range, margin):
    x, y, z = point
    # 볼록 영역에서는 양 끝점이 내부인 직선 전체가 내부에 놓입니다.
    return z_range[0] <= z <= z_range[1] and all(
        edge_distance(start, end, (x, y)) >= margin for start, end in edges
    )


def call_service(node, client, request, timeout=SERVICE_TIMEOUT):
    import rclpy

    try:
        future = client.call_async(request)
        try:
            rclpy.spin_until_future_complete(node, future, timeout_sec=timeout)
        finally:
            if not future.done():
                future.cancel()
                client.remove_pending_request(future)
        if future.cancelled():
            raise TimeoutError(f"{client.service_name} 응답 시간 초과 ({timeout:g}초)")
        response = future.result()
    except TimeoutError:
        raise
    except Exception as error:
        raise RuntimeError(f"{client.service_name} 호출 실패: {error}") from error
    if response is None or not response.success:
        raise RuntimeError(f"{client.service_name} 서비스가 요청을 거부했습니다.")
    return response


def wait_for_services(*clients):
    for client in clients:
        if not client.wait_for_service(timeout_sec=SERVICE_TIMEOUT):
            raise RuntimeError(f"서비스를 찾을 수 없습니다: {client.service_name}")


def read_pose(node, client, ref):
    from dsr_msgs2.srv import GetCurrentPosx

    rows = call_service(node, client, GetCurrentPosx.Request(ref=ref)).task_pos_info
    pose = tuple(rows[0].data[:6]) if rows else ()
    if len(pose) != 6 or not all(map(math.isfinite, pose)):
        raise RuntimeError("제어기에서 유효한 현재 TCP 좌표를 받지 못했습니다.")
    return pose


def save_workspace(path, data):
    # 네 점을 모두 기록한 파일로 교체해 도중에 중단되더라도 이전 실측값을 보존합니다.
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=f".{path.name}.", delete=False) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(data, temporary, ensure_ascii=False, allow_nan=False, indent=2)
            temporary.write("\n")
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def load_workspace(path):
    try:
        # 파일에서 정수로 표기된 좌표도 DSR float64 요청에 전달할 수 있게 읽습니다.
        data = json.loads(path.read_text(encoding="utf-8"), parse_int=float)
    except FileNotFoundError as error:
        raise ValueError(f"저장된 작업 영역이 없습니다: {path}. 먼저 --teach로 네 점을 실측하세요.") from error
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"작업 영역 파일을 읽을 수 없습니다: {path} ({error})") from error

    def numeric_row(row, length):
        return isinstance(row, list) and len(row) == length and all(
            type(value) is float and math.isfinite(value) for value in row
        )

    if isinstance(data, dict):
        points = data.get("corners")
        z_range = data.get("z_range")
        margin = data.get("margin")
        if (
            type(data.get("ref")) is float and data["ref"] == BASE
            and isinstance(points, list) and len(points) == 4
            and all(numeric_row(point, 3) for point in points)
            and isinstance(data.get("tcp"), str)
            and isinstance(data.get("service_prefix"), str) and data["service_prefix"]
            and numeric_row([margin], 1) and margin >= 0
            and (z_range is None or (numeric_row(z_range, 2) and z_range[0] < z_range[1]))
        ):
            return data
    raise ValueError(f"작업 영역의 베이스 좌표나 실측 설정이 올바르지 않습니다: {path}")


def teach_corners(node, args):
    from dsr_msgs2.srv import GetCurrentPosx, GetCurrentTcp

    prefix = args.service_prefix.rstrip("/")
    position = node.create_client(GetCurrentPosx, f"{prefix}/aux_control/get_current_posx")
    tcp = node.create_client(GetCurrentTcp, f"{prefix}/tcp/get_current_tcp")
    wait_for_services(position, tcp)

    expected_tcp = args.tcp
    corners = ()
    print("P1은 원점, P1→P2는 +X입니다. P1→P2→P3→P4를 작업면 둘레 순서로 측정하세요.")
    for index in range(1, 5):
        input(f"그리퍼 TCP를 P{index}에 놓고 정지한 뒤 Enter를 누르세요. ")
        active_tcp = call_service(node, tcp, GetCurrentTcp.Request()).info
        if expected_tcp is None:
            expected_tcp = active_tcp
        if active_tcp != expected_tcp:
            raise RuntimeError(f"활성 TCP {active_tcp!r}가 실측에 사용할 TCP {expected_tcp!r}와 다릅니다.")
        point = read_pose(node, position, BASE)[:3]
        corners += (point,)
        print(f"P{index} 베이스 좌표 [mm] {point}", flush=True)

    workspace_from_corners(corners)
    save_workspace(args.workspace_file, {
        "ref": BASE,
        "corners": corners,
        "tcp": expected_tcp,
        "service_prefix": args.service_prefix,
        "z_range": args.z_range,
        "margin": args.margin,
    })
    print(f"꼭짓점 네 곳을 저장했습니다: {args.workspace_file}")


def interactive_targets():
    while True:
        try:
            command = input("사용자 좌표 X Y Z [mm] (종료: q) > ").strip()
        except EOFError:
            return
        if command.lower() == "q":
            return
        try:
            target = tuple(map(float, command.split()))
            if len(target) != 3 or not all(map(math.isfinite, target)):
                raise ValueError
        except ValueError:
            print("유한한 숫자 세 개를 공백으로 구분해 입력하세요.", file=sys.stderr)
            continue
        yield target


def register_workspace(node, args, local_corners):
    from dsr_msgs2.srv import CoordTransform, SetUserCartCoord2

    prefix = args.service_prefix.rstrip("/")
    set_frame = node.create_client(SetUserCartCoord2, f"{prefix}/force/set_user_cart_coord2")
    transform = node.create_client(CoordTransform, f"{prefix}/force/coord_transform")
    wait_for_services(set_frame, transform)

    # 두산 서비스는 P1, P2, P4로 축을 정하고 P1을 원점으로 등록합니다.
    p1, p2, _, p4 = ([*point, 0.0, 0.0, 0.0] for point in args.corner)
    ref = call_service(
        node, set_frame, SetUserCartCoord2.Request(x1=p1, x2=p2, x3=p4, pos=p1, ref=BASE)
    ).id
    # 설치된 ROS 2 인터페이스의 좌표계 ID는 부호 있는 8비트 값입니다.
    if not 101 <= ref <= 127:
        raise RuntimeError(f"제어기가 사용할 수 있는 사용자 좌표계 ID를 반환하지 않았습니다: {ref}")

    for point, expected in zip(args.corner, local_corners):
        request = CoordTransform.Request(pos_in=[*point, 0.0, 0.0, 0.0], ref_in=BASE, ref_out=ref)
        measured = call_service(node, transform, request).conv_posx[:3]
        if not all(map(math.isfinite, measured)) or math.dist(measured, expected) > POSITION_TOLERANCE:
            raise RuntimeError("제어기의 좌표 변환 결과가 입력한 작업 영역과 일치하지 않습니다.")
    return ref


def execute_moves(node, args, local_corners, edges):
    from dsr_msgs2.srv import CheckMotion, GetCurrentPosx, GetCurrentTcp, MoveLine, MoveStop

    prefix = args.service_prefix.rstrip("/")
    position = node.create_client(GetCurrentPosx, f"{prefix}/aux_control/get_current_posx")
    tcp = node.create_client(GetCurrentTcp, f"{prefix}/tcp/get_current_tcp")
    status = node.create_client(CheckMotion, f"{prefix}/motion/check_motion")
    move = node.create_client(MoveLine, f"{prefix}/motion/move_line")
    stop = node.create_client(MoveStop, f"{prefix}/motion/move_stop")
    wait_for_services(position, tcp, status, move, stop)

    def check_ready():
        if call_service(node, status, CheckMotion.Request()).status != IDLE:
            raise RuntimeError("로봇이 정지한 상태에서 실행하세요.")
        active_tcp = call_service(node, tcp, GetCurrentTcp.Request()).info
        if active_tcp != args.tcp:
            raise RuntimeError(f"활성 TCP {active_tcp!r}가 지정한 TCP {args.tcp!r}와 다릅니다.")

    check_ready()
    ref = register_workspace(node, args, local_corners)
    print(f"사용자 좌표계 ID {ref}, 활성 TCP {args.tcp}", flush=True)
    for target in args.target or interactive_targets():
        if not in_workspace(target, edges, args.z_range, args.margin):
            print(f"목표 {target}는 작업 영역 밖입니다.", file=sys.stderr)
            continue
        check_ready()
        current = read_pose(node, position, ref)
        if not in_workspace(current[:3], edges, args.z_range, args.margin):
            raise RuntimeError("현재 TCP가 작업 영역 밖에 있습니다. 영역 안에서 다시 시작하세요.")
        request = MoveLine.Request(
            pos=[*target, *current[3:]], vel=[25.0, 20.0], acc=[50.0, 40.0],
            time=0.0, radius=0.0, ref=ref, mode=0, blend_type=0, sync_type=0,
        )
        try:
            call_service(node, move, request, MOTION_TIMEOUT)
        except (KeyboardInterrupt, TimeoutError, RuntimeError):
            try:
                call_service(node, stop, MoveStop.Request(stop_mode=QUICK_STOP))
            except Exception as error:
                print(f"정지 서비스 확인 실패: {error}", file=sys.stderr)
            raise
        reached = read_pose(node, position, ref)[:3]
        if not in_workspace(reached, edges, args.z_range, args.margin) or (
            math.dist(reached, target) > POSITION_TOLERANCE
        ):
            raise RuntimeError(f"이동 후 TCP {reached}가 목표 허용 범위를 벗어났습니다.")
        print(f"TCP 도착 {reached} mm", flush=True)


def main(default_workspace_file=DEFAULT_WORKSPACE_FILE):
    parser = argparse.ArgumentParser(description=__doc__)
    corners = parser.add_mutually_exclusive_group()
    corners.add_argument("--teach", action="store_true", help="그리퍼 TCP를 놓은 꼭짓점 네 곳을 실측")
    corners.add_argument("--corner", action="append", nargs=3, type=float, metavar=("X", "Y", "Z"),
                         help="베이스 기준 꼭짓점[mm]. 생략하면 저장 파일에서 읽음")
    parser.add_argument("--workspace-file", type=Path, default=default_workspace_file,
                        help=f"실측 JSON 파일 경로. 기본값은 {default_workspace_file}")
    parser.add_argument("--z-range", nargs=2, type=float, metavar=("MIN", "MAX"),
                        help="사용자 좌표계 기준 높이 범위[mm]")
    parser.add_argument("--margin", type=float, help="XY 경계에서 확보할 거리[mm]. 기본값 5")
    parser.add_argument("--target", action="append", nargs=3, type=float, metavar=("X", "Y", "Z"),
                        help="사용자 좌표계 목표[mm]. 생략하고 실행하면 대화형으로 입력")
    parser.add_argument("--service-prefix", help="M0609 DSR 서비스 접두사")
    parser.add_argument("--tcp", help="꼭짓점 실측에 사용한 활성 그리퍼 TCP 이름")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--register", action="store_true", help="두산 제어기에 사용자 좌표계 등록")
    mode.add_argument("--execute", action="store_true", help="서비스를 연결하고 이동 실행")
    args = parser.parse_args()

    if args.teach and (args.register or args.execute or args.target):
        parser.error("--teach는 --register, --execute, --target과 함께 사용할 수 없습니다.")
    if args.register and args.target:
        parser.error("--register는 --target과 함께 사용할 수 없습니다.")
    if args.corner is not None and len(args.corner) != 4:
        parser.error("--corner를 둘레 순서로 네 번 지정하세요.")

    try:
        saved = load_workspace(args.workspace_file) if not args.teach and args.corner is None else {}
        if saved:
            args.corner = saved["corners"]
            if args.execute and args.tcp and saved["tcp"] and args.tcp != saved["tcp"]:
                parser.error("--tcp가 실측 파일의 TCP와 다릅니다. 해당 TCP로 다시 --teach 하세요.")
        args.tcp = args.tcp or saved.get("tcp")
        args.service_prefix = args.service_prefix or saved.get("service_prefix", DEFAULT_SERVICE_PREFIX)
        args.z_range = args.z_range if args.z_range is not None else saved.get("z_range")
        if args.margin is None:
            args.margin = saved.get("margin", DEFAULT_MARGIN)

        coordinates = (*(args.corner or ()), *(args.target or ()), args.z_range or (), (args.margin,))
        if not all(math.isfinite(value) for point in coordinates for value in point):
            parser.error("모든 좌표와 경계값은 유한한 숫자여야 합니다.")
        if (args.z_range and args.z_range[0] >= args.z_range[1]) or args.margin < 0:
            parser.error("Z 최솟값은 최댓값보다 작아야 하며, 여유 거리는 0 이상이어야 합니다.")
        if (args.execute or args.target) and args.z_range is None:
            parser.error("목표 검사와 이동에는 --z-range MIN MAX가 필요합니다.")
        if args.execute and not args.tcp:
            parser.error("--execute에는 꼭짓점 실측에 사용한 --tcp 이름이 필요합니다.")

        if not args.teach:
            local_corners, edges = workspace_from_corners(args.corner)
            for target in args.target or ():
                if not in_workspace(target, edges, args.z_range, args.margin):
                    raise ValueError(f"목표 {target}는 작업 영역 밖입니다.")
            if not (args.register or args.execute):
                print("사용자 좌표계의 꼭짓점 [mm]")
                for index, point in enumerate(local_corners, start=1):
                    print(f"P{index} ({', '.join(f'{value:.3f}' for value in point)})")
                return 0

        import rclpy
        from rclpy.signals import SignalHandlerOptions

        rclpy.init(args=[], signal_handler_options=SignalHandlerOptions.NO)
        try:
            node = rclpy.create_node("m0609_workspace")
            try:
                if args.teach:
                    teach_corners(node, args)
                elif args.register:
                    ref = register_workspace(node, args, local_corners)
                    print(f"사용자 좌표계 ID {ref}를 등록하고 네 꼭짓점의 변환을 확인했습니다.")
                else:
                    execute_moves(node, args, local_corners, edges)
            finally:
                node.destroy_node()
        finally:
            rclpy.try_shutdown()
    except KeyboardInterrupt:
        print("입력을 종료했습니다.", file=sys.stderr)
        return 130
    except EOFError:
        print("꼭짓점 네 곳을 모두 실측하기 전에 입력이 종료되었습니다.", file=sys.stderr)
        return 1
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 1
    return 0


def ros_main():
    # 설치된 코드와 별개로 사용자 쓰기 권한이 있는 위치에 실측값을 저장합니다.
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not config_home.is_absolute():
        config_home = Path.home() / ".config"
    return main(config_home / "m0609_workspace" / DEFAULT_WORKSPACE_FILE.name)


if __name__ == "__main__":
    sys.exit(main())
