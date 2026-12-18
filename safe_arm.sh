#!/usr/bin/env bash
# safe_arm 통합 실행 파일. 사용법: ./safe_arm.sh <명령> [인자]
#   setup               PC가 바뀌면 먼저: 이 PC의 경로·ROS 설정을 입력받아 확인 후 config.env에 저장
#   check               ROS2·드라이버·로봇 연결 점검 (움직이지 않음)
#   driver real|virtual 두산 드라이버 실행 (real = 실제 로봇, virtual = 에뮬레이터)
#   cut x1 y1 x2 y2 [패스] [연장] [--thick=]  두 점 실제 재단 (cutter/logic/line_cut.py, 예: cut 70 0 150 -70 2 --thick=5)
#   force [옵션]        힘 측정 시험 (test/cut_force_dsr.py, 옛 좌표 주의)
#   pad  [옵션]         흡착판 집기·옮기기 시험 (test/place_pad.py)
#   tour [지그 1|2] [높이] [origin|material] [멈춤 초]  지그 좌표계 등록 + 지그 원점·자재 네 모서리 확인 (test/jig_tour.py, 예: tour 1 5 / 지그 원점만: tour 1 2.28 origin 20 / 자재 점 둘만: tour 1 2.28 material 20)
#   follow x1 y1 x2 y2 [높이] [연장]  HMI 화면 좌표(y 아래 +)로 공중 따라가기 (test/line_follow.py, y는 자재 좌표로 바꿔 넘김, 예: follow 50 0 0 100)
#   test <이름> [인자]  test 폴더의 시험 스크립트를 같은 ROS 설정(디스커버리 서버)으로 실행 (예: test rz_turn_test -30 30). 이름 없으면 목록
#   order 파일|check [--hmi] [--start=x,y,각] [--json]  여러 선의 재단 순서·방향 계산 (cutter/logic/order.py, GTSP·OR-Tools, 로봇은 안 움직임. check = 계산 확인)
#   stop                로봇 정지 (move_stop만 보냄)
#   home                홈 후퇴: 지금 자세 그대로 z를 AIR_Z까지 천천히 든 뒤 홈 자세(positions.HOME_POSJ)로 천천히 (cutter/logic/home.py, 종료 0 = 도착)
#   tune [옵션]         Optuna 재단 조건 찾기 (cutter/logic/tune.py, 로봇은 안 움직임. 예: tune --material=폼보드 --depth=3 --web-db=../web/instance/cutting.db)
#   rls [reset]         RLS 소재 확인 상태(소재별 k 추정) 보기 / 기준값으로 되돌리기 (cutter/logic/rls.py)
#   blade [new]         칼날 수명(누적 거리·마모·남은 거리) 보기 / 칼 바꾼 뒤 새 칼로 시작 (cutter/logic/blade_life.py)
#   jig x1 y1 x2 y2 [--hmi]  지그 간섭 확인: normal | plunge(양쪽 수직 내리기로 자름) | blocked (cutter/logic/jig_check.py)
#   kick-ack            킥백으로 멈춘 뒤 칼·자재·고정을 확인했다는 표시: 잠금(logs/kickback_lock.json)을 푼다 (로봇은 안 움직임)
#   logs [옵션]         디스커버리 서버로 로그 보기: 드라이버 /rosout + safe_arm 스크립트 출력 + 로봇 알람 (cutter/logic/log_view.py, 서비스 요청 없음.
#                       예: logs / logs --guard / logs --level=warn / logs --alive / logs --nodes / logs --server=172.24.0.149:11811)
#   sim-test            가짜 로봇 시험 15가지 (로봇·ROS 없이, arm/sim/README.md)
#   web [웹 폴더] [포트] 팀 웹 서버(HMI)를 이 PC의 ROS 설정으로 실행하고 태블릿 주소를 알려 줌
# PC가 바뀌어도 바로 실행되게: ROS·드라이버·웹 폴더 경로가 이 PC에 없으면 자동으로 찾아 config.env에 넣는다.
#   그래도 못 찾으면 터미널에서는 setup 입력을 바로 띄운다.
set -e
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/config.env"
CFG="$HERE/config.env"
# ── 이 PC에 맞추기 (2026-12-15): config.env의 경로가 이 PC에 없으면 찾아서 저장 ──
if [ "${1:-}" != "setup" ]; then
  if [ ! -f "$ROS_SETUP" ]; then
    F=$(ls /opt/ros/jazzy/setup.bash /opt/ros/*/setup.bash 2>/dev/null | head -1)
    if [ -n "$F" ]; then ROS_SETUP="$F"; sed -i "s|^ROS_SETUP=\"[^\"]*\"|ROS_SETUP=\"$F\"|" "$CFG"; echo "[자동] ROS_SETUP=$F (config.env에 저장)"; fi
  fi
  if [ ! -f "$WS_DSR/install/dsr_common2/lib/dsr_common2/imp/DSR_ROBOT2.py" ]; then
    for F in $(find "$HOME" -maxdepth 4 -type f -path "*/install/setup.bash" 2>/dev/null); do
      D="${F%/install/setup.bash}"
      if [ -f "$D/install/dsr_common2/lib/dsr_common2/imp/DSR_ROBOT2.py" ]; then
        WS_DSR="$D"; R="${D/#$HOME/\$HOME}"   # 홈 아래면 $HOME/... 으로 저장 (다른 계정 PC에서도 그대로)
        sed -i "s|^WS_DSR=\"[^\"]*\"|WS_DSR=\"$R\"|" "$CFG"; echo "[자동] WS_DSR=$R (config.env에 저장)"; break
      fi
    done
  fi
fi
LOGIC="$HERE/arm/src/cutter/cutter/logic"
TESTS="$HERE/arm/src/cutter/test"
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
NEED_ROS=1; case "$CMD" in setup|help|-h|order|kick-ack|tune|rls|blade|jig|sim-test) NEED_ROS=0;; esac
if [ "$NEED_ROS" = 1 ]; then
  if [ ! -f "$ROS_SETUP" ] || [ ! -f "$WS_DSR/install/setup.bash" ]; then
    echo "이 PC에서 ROS2($ROS_SETUP) 또는 두산 드라이버 빌드($WS_DSR/install)를 찾지 못함"
    if [ -t 0 ]; then echo "→ 설정 입력을 시작합니다"; "$0" setup || exit 1; exec "$0" "$CMD" "$@"; fi
    echo "→ ./safe_arm.sh setup 으로 입력"; exit 1
  fi
  set +e; source "$ROS_SETUP"; source "$WS_DSR/install/setup.bash"; set -e
  export PYTHONPATH="$WS_DSR/install/dsr_common2/lib/dsr_common2/imp:${PYTHONPATH:-}"   # DR_init, DSR_ROBOT2
fi

case "$CMD" in
  setup)
    # PC가 바뀌면 먼저 실행: 이 PC의 값을 입력받아 확인한 뒤 config.env에 저장한다 (2026-12-15)
    echo "이 PC 설정 입력 (Enter = [ ] 안의 지금 값 유지). 모두 확인된 뒤에만 config.env에 저장, 이전 파일은 config.env.bak"
    declare -A V
    for KEY in ROS_SETUP WS_DSR ROS_DOMAIN_ID RMW_IMPLEMENTATION DISCOVERY_SERVER ROBOT_IP WEB_DIR WEB_PORT; do
      CUR=$(sed -n "s/^$KEY=\"\([^\"]*\)\".*/\1/p" "$CFG")   # 파일에 적힌 그대로($HOME 포함)
      read -r -p "  $KEY [$CUR]: " NEW || NEW=""
      V[$KEY]="${NEW:-$CUR}"
    done
    BAD=0
    [ -f "${V[ROS_SETUP]}" ] || { echo "  ✗ ROS_SETUP 파일 없음: ${V[ROS_SETUP]} (ROS2 Jazzy 설치 필요)"; BAD=1; }
    WSX="${V[WS_DSR]/#\$HOME/$HOME}"
    [ -f "$WSX/install/dsr_common2/lib/dsr_common2/imp/DSR_ROBOT2.py" ] || { echo "  ✗ WS_DSR에 두산 드라이버 빌드 없음: $WSX/install"; BAD=1; }
    [ -z "${V[WEB_DIR]}" ] || [ -f "${V[WEB_DIR]/#\$HOME/$HOME}/safe_arm_link.py" ] || { echo "  ✗ WEB_DIR에 safe_arm_link.py 없음: ${V[WEB_DIR]} (비우면 자동으로 찾음)"; BAD=1; }
    [[ "${V[WEB_PORT]}" =~ ^[0-9]+$ ]] || { echo "  ✗ WEB_PORT가 숫자가 아님: ${V[WEB_PORT]}"; BAD=1; }
    [[ "${V[ROS_DOMAIN_ID]}" =~ ^[0-9]+$ ]] || { echo "  ✗ ROS_DOMAIN_ID가 숫자가 아님: ${V[ROS_DOMAIN_ID]}"; BAD=1; }
    [ -z "${V[DISCOVERY_SERVER]}" ] || [[ "${V[DISCOVERY_SERVER]}" =~ ^[0-9.]+:[0-9]+$ ]] || { echo "  ✗ DISCOVERY_SERVER 형식은 IP:포트 (비우면 안 씀): ${V[DISCOVERY_SERVER]}"; BAD=1; }
    if [ "$BAD" = 1 ]; then echo "저장하지 않음 → 고친 뒤 다시 ./safe_arm.sh setup"; exit 1; fi
    cp "$HERE/config.env" "$HERE/config.env.bak"
    for KEY in "${!V[@]}"; do
      ESC=$(printf '%s' "${V[$KEY]}" | sed 's/[&|\\]/\\&/g')
      sed -i "s|^$KEY=\"[^\"]*\"|$KEY=\"$ESC\"|" "$HERE/config.env"
    done
    mkdir -p "$LOGS" "$HERE/logs"
    echo "  ✓ 저장: $HERE/config.env"
    if [ -n "${V[DISCOVERY_SERVER]}" ]; then
      ping -c 2 -W 1 -q "${V[DISCOVERY_SERVER]%%:*}" >/dev/null 2>&1 && echo "  ✓ 디스커버리 서버 PC 응답 있음" || echo "  ✗ 디스커버리 서버 PC 응답 없음 (같은 망인지, 주소가 맞는지 확인)"
    fi
    echo "다음: ./safe_arm.sh check (로봇 응답 확인, 움직이지 않음)" ;;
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
  cut)  cd "$LOGS"; exec python3 -u "$LOGIC/line_cut.py" "$@" ;;
  turn-teach) cd "$LOGS"; exec python3 -u "$TESTS/turn_teach.py" "$@" ;;
  corner-tune) cd "$LOGS"; exec python3 -u "$TESTS/corner_tune.py" "$@" ;;   # 12-18 꺾인 점 마무리 조건 Optuna: next → 자르기 → tell(잰 값) → 데이터셋   # 12-18 180도 돌린 칼끝 어긋남: go(움직임) → 직접 교시 → read(읽기만)
  home) cd "$LOGS"; exec python3 -u "$LOGIC/home.py" "$@" ;;
  force) cd "$LOGS"; exec python3 -u "$TESTS/cut_force_dsr.py" "$@" ;;
  pad)  cd "$LOGS"; exec python3 -u "$TESTS/place_pad.py" "$@" ;;
  tour) cd "$LOGS"; exec python3 -u "$TESTS/jig_tour.py" "$@" ;;
  follow)
    [ $# -ge 4 ] || { echo "사용: ./safe_arm.sh follow x1 y1 x2 y2 [높이] [연장] [--material=이름]  (HMI 화면 좌표, mm)"; exit 1; }
    Y1=$(awk -v v="$2" 'BEGIN{print -v}'); Y2=$(awk -v v="$4" 'BEGIN{print -v}')
    echo "HMI ($1,$2)→($3,$4) = 자재 ($1,$Y1)→($3,$Y2)"
    cd "$LOGS"; exec python3 -u "$TESTS/line_follow.py" "$1" "$Y1" "$3" "$Y2" "${@:5}" ;;
  test)
    N="${1:-}"; N="${N%.py}"
    if [ -z "$N" ] || [ ! -f "$TESTS/$N.py" ]; then echo "test 폴더 시험 스크립트:"; ls "$TESTS" | sed -n 's/\.py$//p' | grep -v "^test_" | sed 's/^/  /'; exit 1; fi
    shift; cd "$LOGS"; exec python3 -u "$TESTS/$N.py" "$@" ;;
  order)
    PY="$HERE/.venv_order/bin/python"; [ -x "$PY" ] || PY=python3   # OR-Tools는 가상환경에만 있음(시스템 numpy를 안 건드리려고). 없으면 최근접 이웃+2-opt만 씀
    if [ "${1:-}" = "check" ]; then exec env -u PYTHONPATH "$PY" -u "$TESTS/order_check.py"; fi
    exec env -u PYTHONPATH "$PY" -u "$LOGIC/order.py" "$@" ;;
  tune)
    # Optuna 재단 조건 찾기 (2026-12-17): 측정 기록(logs/cut_log.db)만 읽음. optuna가 .venv_order 또는 시스템에 있으면 씀, 없으면 격자 계산
    PY="$HERE/.venv_order/bin/python"; [ -x "$PY" ] && "$PY" -c "import optuna" 2>/dev/null || PY=python3
    exec env -u PYTHONPATH "$PY" -u "$LOGIC/tune.py" "$@" ;;
  rls)
    # RLS 소재 확인 상태 보기 / 기준값으로 되돌리기: ./safe_arm.sh rls [reset]
    exec python3 -u "$LOGIC/rls.py" "$@" ;;
  blade)
    # 칼날 수명 보기 / 칼 교체: ./safe_arm.sh blade [new]   (기록으로 다시 계산: blade replay <cut_log.db>)
    exec python3 -u "$LOGIC/blade_life.py" "$@" ;;
  jig)
    # 지그 간섭 확인: ./safe_arm.sh jig x1 y1 x2 y2 [--hmi] → normal | plunge(양쪽 수직 내리기) | blocked
    exec python3 -u "$LOGIC/jig_check.py" "$@" ;;
  logs)
    # 로그 보기 (2026-12-18): 구독만 하고 서비스 요청은 안 보냄 → 로봇 요청 줄에 끼어들지 않음. 다른 PC에서도 config.env의 서버로 봄
    A=(); for X in "$@"; do case "$X" in --server=*) export ROS_DISCOVERY_SERVER="${X#--server=}" ROS_SUPER_CLIENT=TRUE;; *) A+=("$X");; esac; done
    cd "$LOGS" 2>/dev/null || true
    exec python3 -u "$LOGIC/log_view.py" "${A[@]}" ;;
  sim-test)
    # 가짜 로봇 시험 (2026-12-18): 로봇·ROS 없이 스크립트 흐름·요청 시간 제한·예외 처리 확인 (arm/sim/README.md)
    exec bash "$HERE/arm/sim/run_tests.sh" ;;
  kick-ack)
    F="${LOGS:?}/kickback_lock.json"
    if [ -f "$F" ]; then echo "킥백 잠금 해제: $(cat "$F")"; rm -f "$F"; else echo "킥백 잠금 없음"; fi ;;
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
  web)
    WD="${1:-${WEB_DIR:-}}"; WD="${WD/#\$HOME/$HOME}"; PORT="${2:-${WEB_PORT:-5000}}"
    if [ ! -f "$WD/safe_arm_link.py" ]; then
      WD=$(dirname "$(find "$HOME" -maxdepth 6 -name safe_arm_link.py -not -path "*/.cache/*" 2>/dev/null | head -1)" 2>/dev/null)
      [ -f "$WD/safe_arm_link.py" ] || { echo "웹 폴더(safe_arm_link.py)를 못 찾음 → ./safe_arm.sh web <폴더>"; exit 1; }
      R="${WD/#$HOME/\$HOME}"; sed -i "s|^WEB_DIR=\"[^\"]*\"|WEB_DIR=\"$R\"|" "$CFG"; echo "[자동] WEB_DIR=$R (config.env에 저장)"
    fi
    if [ -n "${DISCOVERY_SERVER:-}" ]; then
      ping -c 1 -W 1 -q "${DISCOVERY_SERVER%%:*}" >/dev/null 2>&1 && echo "디스커버리 서버 PC 응답: 있음" || echo "디스커버리 서버 PC 응답: 없음 → 같은 망인지 확인, 주소가 바뀌었으면 ./safe_arm.sh setup"
    fi
    echo "태블릿 주소 (이 PC의 지금 IP):"; for IP in $(hostname -I); do case "$IP" in 172.17.*|*:*) ;; *) echo "  http://$IP:$PORT/hmi";; esac; done
    export SAFE_ARM_DIR="$HERE"
    cd "$WD"; exec python3 -m flask --app app run --host 0.0.0.0 --port "$PORT" ;;
  *) sed -n '2,16p' "$0" ;;
esac
