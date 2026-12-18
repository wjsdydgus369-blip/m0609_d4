#!/usr/bin/env python3
"""자동 공정 — 타일 한 장 (2026-12-17 사용자): 자재 집어 지그에 놓기 → 커터칼로 → 절단 → 흡착 그리퍼로 → 조각을 쓸/버릴 자리로.
자재 집어 지그에 놓기(12-18 사용자): 흡착 그리퍼 대신 RG2 그리퍼로 세워 둔 자재를 집어 Ry 기울여 지그에 놓고 홈 = test/material_grip.py를 그대로 실행(빈 손에서, 쥔 공구는 먼저 내려놓음).
--no-supply면 자재 놓기를 빼고(사람이 지그에 올림) 절단부터. 끝날 때 쥐는 공구 = params.END_TOOL(12-17 기본 none → 흡착 그리퍼까지 내려놓고 홈으로).

모듈 (2026-12-18 test/auto_process.py를 나눔, 동작·출력 줄은 그대로):
  auto_plan.py   인자 검사 · 지그 간섭 분기(jig_check) · 빠진 좌표 · 단계 목록 (로봇 연결 전)
  auto_pieces.py 조각 나누기 · 집는 순서 (계산만)
  auto_steps.py  단계 종류별 실행 (tcp · tool · grip · cut · touch · home) + 6축 범위 맞추기
  auto_faults.py 예외 처리 규칙: 쥔 공구 판단 · 건너뛰기 규칙 · 종료 코드
  safety.py      연결 · 요청 감시(시간 제한 · 다시 보내기, 끝내 답 없으면 종료 5) · 정지 · 상승

사용: python3 auto_process.py --lines="x1,y1,x2,y2[,line_id];..." [--material=이름] [--batch=묶음] [--cut-vel=mm/s] [--check]
      [--cut-vel=mm/s]                     끌기 속도만 바꿔 line_cut.py에 그대로 넘김(웹 조건 튜닝 적용, 12-18). 범위는 params.CUT_VEL_RANGE
      [--no-supply]                        자재를 사람이 올려 둠(공급소 집기·지그 놓기 뺌)
      [--auto-plunge | --no-auto-plunge]   지그에 걸리는 선을 양쪽 수직 내리기로 자를지(기본 params.AUTO_PLUNGE). 끄면 걸리는 선이 있을 때 움직이기 전 중단
      python3 auto_process.py --probe-knife  커터칼 집는 자리 확인: (흡착 그리퍼를 쥐고 있으면 내려놓고) 빈 손으로 찍은 좌표까지 힘을 보며 내려가 멈춰 둔다
      python3 auto_process.py --grab-knife 커터칼 집기만: 빈 손일 때 커터칼 TCP로 바꾸고 보관 자리에서 집는다(흡착 그리퍼 자리로는 가지 않음). 무엇을 쥐고 있으면 움직이지 않음
      python3 auto_process.py --change     공구 바꾸기만: 쥔 공구를 그 자리에 놓고 다른 공구를 집는다(TCP도 바뀜). 빈 손이면 흡착 그리퍼를 집는다
      python3 auto_process.py --put-tool   쥔 공구를 제자리에 놓기만
      [--tool-air=mm]                      공구 단계만 도는 옵션에서: 공구 보관 자리 z를 그만큼 올려 공중에서 시험
쥔 공구: 그리퍼 출력이 열림(DO_OPEN 켜짐) = 빈 손, 닫힘(DO_CLOSE 켜짐) = 쥠 → TCP 이름으로 어느 공구인지. 그 밖은 움직이기 전 중단
  --lines : 자를 선(안 주면 positions.AUTO_LINES 고정 선), 화면 좌표(HMI·tile.json과 같음: 왼쪽 위 원점, y 아래 +). line_id가 있으면 결과 줄(LINE_RESULT)에 붙인다(웹 기록용)
  --check : 로봇에 연결하지 않고 조각 나누기·순서·빠진 좌표만 출력
순서: (쥔 공구 내려놓기) → 자재 집어 지그에 놓기 → 커터칼 집기 → 선마다 line_cut.py → 커터칼 보관·흡착 그리퍼 집기 → 조각마다 집기·놓기 → 흡착 그리퍼 보관 → 홈
종료 코드: 0 끝 / 1 움직이기 전 중단(좌표 없음 포함) / 2 움직이는 중 중단(올린 뒤) 또는 건너뛴 단계 있음 / 4 정지 실패 / 5 드라이버 답 없음 / 그 밖 = line_cut 종료 코드
웹이 읽는 줄: STAGE <이름>, LINE_START <id>, LINE_RESULT <id> <rc> <pid> <로그>, SKIP <이름>: <이유>, STOP_FAILED
"""
import os
import sys
import time
import types

import rclpy
import DR_init

DR_init.__dsr__id, DR_init.__dsr__model = "dsr01", "m0609"
LOGIC = os.path.dirname(os.path.abspath(__file__))
LOGS = os.path.join(LOGIC, "..", "..", "logs")
GRIP_SCRIPT = os.path.join(LOGIC, "..", "..", "test", "material_grip.py")
sys.path.insert(0, LOGIC)
import run_log; run_log.start("auto_process")   # 화면 출력을 logs/run_*.log로 남기고 웹 서버로 보냄(12-18). 자식(line_cut·material_grip) 출력도 여기 들어감
import auto_faults
import auto_pieces
import auto_plan
from auto_faults import Stop
from params import TCP_NAME, PAD_TCP_NAME, DO_CLOSE, DO_OPEN


def _stop(e, connected):
    """움직이기 전 중단: 이유 출력 → (연결했으면 끊고) 종료"""
    print(__doc__ if e.msg is None else e.msg)
    if connected:
        rclpy.shutdown()
    sys.exit(e.code)


# 1) 인자 읽기·검사 · 2) 조각 나누기 (로봇 연결 전)
try:
    cfg = auto_plan.options(sys.argv)
except Stop as e:
    _stop(e, False)
PIECES, KEEP = ([], []) if cfg["CHANGE_ONLY"] else auto_pieces.split(cfg["LINES"], cfg["MAT_W"], cfg["MAT_H"])
print(auto_plan.title(cfg, PIECES, KEEP))
auto_pieces.report(PIECES, KEEP)
try:
    auto_plan.jig_plan(cfg)   # 지그 간섭 분기: 선 순서를 바꿀 수 있음 (팀원 7ea7fbd)
except Stop as e:
    _stop(e, False)
MISSING = auto_plan.missing(cfg)
print(f"  빠진 좌표: {MISSING or '없음'}")
if "check" in cfg["OPT"]:
    sys.exit(0)
if MISSING:
    print(f"중단: 좌표 없음 {MISSING} → positions.py에 넣은 뒤 다시 (움직이지 않음)"); sys.exit(1)

# 3) 로봇 연결 (safety.connect가 요청 감시를 켠다 → 이후 모든 DSR_ROBOT2 요청에 시간 제한)
T0 = time.monotonic()
rclpy.init()
node = rclpy.create_node("auto_process", namespace="dsr01")
DR_init.__dsr__node = node
import DSR_ROBOT2 as dr
from DSR_ROBOT2 import get_tcp, get_tool, get_robot_state, get_digital_output
import safety
import frame
import auto_steps

safety.connect(node)
for cli in (dr._ros2_set_current_tcp, dr._ros2_get_current_tool, dr._ros2_set_current_tool, dr._ros2_get_robot_state,
            dr._ros2_get_robot_mode, dr._ros2_set_robot_mode, dr._ros2_set_digital_output, dr._ros2_get_digital_output):
    while not cli.wait_for_service(timeout_sec=2.0):
        print("waiting for", cli.srv_name)
try:
    if get_robot_state() != 1:
        raise Stop(f"중단: 로봇이 대기 상태가 아님 (robot_state {get_robot_state()})")
    TCP0 = get_tcp()
    DO_C, DO_O = get_digital_output(DO_CLOSE), get_digital_output(DO_OPEN)
    HOLD = auto_faults.held_tool(DO_C, DO_O, TCP0, TCP_NAME, PAD_TCP_NAME)
    jig = frame.register_jig()
    if jig is None:
        raise Stop("")   # register_jig가 이유를 출력함
    # 4) 단계 목록
    knife_store, pad_store = auto_plan.tool_stores(cfg)
    STEPS = auto_plan.steps(cfg, HOLD, KEEP, jig, frame.mat_to_base, GRIP_SCRIPT, knife_store, pad_store)
except Stop as e:
    if e.msg == "":
        rclpy.shutdown(); sys.exit(e.code)
    _stop(e, True)
print(f"STAGE 준비: 쥔 공구 {HOLD}(그리퍼 출력 닫기 {DO_C}/열기 {DO_O}, TCP {TCP0!r}), 단계 {len(STEPS)}개, 좌표계 ID {jig}", flush=True)

# 5) 실행: 단계마다 auto_steps.run → 실패하면 auto_faults.can_continue로 이어갈지 정함
ctx = types.SimpleNamespace(jig=jig, MAT_NAME=cfg["MAT_NAME"], OPT=cfg["OPT"], CUT_VEL_OPT=cfg["CUT_VEL_OPT"], AUTO_PLUNGE=cfg["AUTO_PLUNGE"], LOGIC=LOGIC, LOGS=LOGS,
                            STACK_Z={}, STAY=False)
result = "ok"
SKIPPED = []   # 건너뛴 단계 [(이름, 결과)] (사용자 12-17 18:2x "마지막 작업까지 무조건 이어지게")
i = 0
while i < len(STEPS):
    step = STEPS[i]
    result = auto_steps.run(step, ctx)
    if result == "ok":
        i += 1
        continue
    auto_steps.after_failure(step, result)
    st = get_robot_state()
    if not auto_faults.can_continue(step[0], result, st):
        print(f"  이어갈 수 없음: {step[1]} {result}, 로봇 상태 {st}", flush=True)
        break
    rl = safety.lift_to_air()
    print(f"SKIP {step[1]}: {result} → 올림 {rl}, 다음 단계로 이어감", flush=True)
    if rl != 0:
        result = f"{step[1]}_skip_lift_{rl}"; break
    SKIPPED.append((step[1], result))
    result, i = "ok", i + 1

# 6) 상승 (정지가 실패했으면 움직이지 않는다)
r2 = None if result == "stop_failed" or (result == "ok" and ctx.STAY) else safety.lift_to_air()
if result == "ok" and not ctx.STAY and r2 != 0:
    result = "lift_failed"
CODE = auto_faults.exit_code(result, SKIPPED)
print(f"TCP {get_tcp()!r}, 공구 {get_tool()!r}. 전체 {time.monotonic() - T0:.1f}초, " + ("끝" if result == "ok" else f"중단 ({result}, 상승 {r2})") + (f", 건너뛴 단계 {len(SKIPPED)}개: " + "; ".join(r for n, r in SKIPPED) if SKIPPED else ""))
rclpy.shutdown()
sys.exit(CODE)
