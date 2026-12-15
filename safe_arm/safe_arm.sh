#!/usr/bin/env bash
# safe_arm 통합 실행 파일. 사용법: ./safe_arm.sh <명령> [인자]
#   setup               ROS2·드라이버 점검, 기록 폴더 생성
#   check               ROS2·드라이버·로봇 연결 점검 (움직이지 않음)
#   driver real|virtual 두산 드라이버 실행 (real = 실제 로봇, virtual = 에뮬레이터)
#   cut  [옵션]         절단      (logic/cut_force_dsr.py, 예: cut --frame --no-force --dx 0 --dy 150)
#   pad  [옵션]         흡착판 집기·옮기기 (logic/place_pad.py)
#   tour [지그 1|2] [높이]  지그 좌표계 등록 + 자재 네 모서리 확인 (test/jig_tour.py, 예: tour 1 5)
#   stop                로봇 정지 (move_stop만 보냄)
set -e
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/config.env"
LOGIC="$HERE/arm/src/cutter/cutter/logic"
LOGS="$HERE/arm/src/cutter/logs"
CMD="${1:-help}"; shift || true

# 공통 ROS 환경: 디스커버리 서버는 config.env의 DISCOVERY_SERVER를 따른다.
#   비어 있으면 ~/.bashrc의 설정을 지운다 (서버가 꺼져 있으면 서비스가 안 보이므로)
#   값이 있으면 그 서버를 쓴다. ROS_SUPER_CLIENT=TRUE는 ros2 명령이 다른 노드 목록을 보려면 필요
if [ -n "${DISCOVERY_SERVER:-}" ]; then
  export ROS_DISCOVERY_SERVER="$DISCOVERY_SERVER" ROS_SUPER_CLIENT=TRUE
else
  unset ROS_DISCOVERY_SERVER ROS_SUPER_CLIENT
fi
export ROS_DOMAIN_ID RMW_IMPLEMENTATION
NEED_ROS=1; case "$CMD" in setup|help|-h) NEED_ROS=0;; esac
if [ "$NEED_ROS" = 1 ]; then
  [ -f "$ROS_SETUP" ] || { echo "ROS2가 없음: $ROS_SETUP (config.env 확인)"; exit 1; }
  [ -f "$WS_DSR/install/setup.bash" ] || { echo "두산 드라이버 빌드가 없음: $WS_DSR/install (config.env 확인)"; exit 1; }
  set +e; source "$ROS_SETUP"; source "$WS_DSR/install/setup.bash"; set -e
  export PYTHONPATH="$WS_DSR/install/dsr_common2/lib/dsr_common2/imp:${PYTHONPATH:-}"   # DR_init, DSR_ROBOT2
fi

case "$CMD" in
  setup)
    echo "[1/2] ROS2: $( [ -f "$ROS_SETUP" ] && echo 있음 || echo '없음 → ROS2 Jazzy 설치 필요' )"
    echo "[2/2] 두산 드라이버: $( [ -f "$WS_DSR/install/setup.bash" ] && echo 있음 || echo '없음 → README의 드라이버 설치 참고' )"
    mkdir -p "$LOGS" "$HERE/logs"; echo "완료" ;;
  check)
    echo "ROS_DOMAIN_ID=$ROS_DOMAIN_ID  RMW=$RMW_IMPLEMENTATION  WS_DSR=$WS_DSR  디스커버리 서버=${ROS_DISCOVERY_SERVER:-안 씀}"
    [ -f "$WS_DSR/install/dsr_common2/lib/dsr_common2/imp/DSR_ROBOT2.py" ] && echo "DSR_ROBOT2: 있음" || echo "DSR_ROBOT2: 없음 (WS_DSR 확인)"
    if ps -eo args | grep -q "[r]os2_control_node"; then echo "드라이버 프로세스: 이 PC에서 실행 중"
    elif [ -n "${DISCOVERY_SERVER:-}" ]; then echo "드라이버 프로세스: 이 PC에는 없음 → 서버를 통해 다른 PC의 드라이버를 찾음"
    else echo "드라이버 프로세스: 없음 → ./safe_arm.sh driver real"; exit 0; fi
    timeout 20 python3 - 2>/dev/null <<'PY' || echo "로봇 응답: 없음 (20초)"
import rclpy, DR_init
DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
rclpy.init(); n = rclpy.create_node("safe_arm_check", namespace="dsr01"); DR_init.__dsr__node = n
import DSR_ROBOT2 as dr
for c in (dr._ros2_get_robot_state, dr._ros2_get_current_posx, dr._ros2_get_current_tool, dr._ros2_get_current_tcp):
    while not c.wait_for_service(timeout_sec=2.0): print("  서비스 대기:", c.srv_name)
p, _ = dr.get_current_posx(dr.DR_BASE)
print("로봇 응답: 됨 · 상태", dr.get_robot_state(), "· 공구", dr.get_tool(), "· TCP", dr.get_tcp(), "· 위치", [round(v, 2) for v in p])
rclpy.shutdown()
PY
    ;;
  driver)
    MODE="${1:-real}"
    if [ "$MODE" = "real" ]; then H="$ROBOT_IP"; else H="127.0.0.1"; fi
    exec ros2 launch m0609_rg2_bringup bringup.launch.py mode:="$MODE" host:="$H" port:="$ROBOT_PORT" model:="$ROBOT_MODEL" ;;
  cut)  cd "$LOGS"; exec python3 -u "$LOGIC/cut_force_dsr.py" "$@" ;;
  pad)  cd "$LOGS"; exec python3 -u "$LOGIC/place_pad.py" "$@" ;;
  tour) cd "$LOGS"; exec python3 -u "$LOGIC/../../test/jig_tour.py" "$@" ;;
  stop)
    timeout 10 python3 - <<'PY'
import rclpy
from dsr_msgs2.srv import MoveStop
rclpy.init(); n = rclpy.create_node("safe_arm_stop", namespace="dsr01")
c = n.create_client(MoveStop, "dsr_controller2/motion/move_stop"); c.wait_for_service(timeout_sec=3.0)
f = c.call_async(MoveStop.Request(stop_mode=1)); rclpy.spin_until_future_complete(n, f, timeout_sec=3.0)
print("move_stop:", f.result())
PY
    ;;
  *) sed -n '2,9p' "$0" ;;
esac
