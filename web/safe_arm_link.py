"""HMI 대기열의 선 하나를 safe_arm 로봇 스크립트로 넘긴다 (2026-12-14 연결, 2026-12-16 실제 재단으로 바꿈).

- 실제 재단(사용자 결정 12-16): safe_arm cutter/logic/line_cut.py (팀원 12-16 모듈화, dev/arm 76beed0).
  `python3 -u line_cut.py x1 y1 x2 y2 --hmi [--batch=묶음번호]` — HMI 화면 좌표를 그대로 넘기고 --hmi로 스크립트가 y 부호를 바꾼다.
  같은 묶음이면 스크립트가 앞 선의 매트 높이를 다시 쓴다(logs/mat_state.json).
- 종료 코드(line_cut.py): 0 = 끝, 1 = 움직이기 전 중단(입력·연결·회전), 2 = 재단 중 중단(힘 초과·접촉 없음 등, 상승 후).
- 진행: 표준 출력의 `STAGE 준비 / 회전 / 하강 / 패스 k/P` 줄로 지금 단계를 알린다(GET 응답의 stage).
- 한 번에 하나만 돈다. 화면 비상정지(POST /api/estop)는 stop_script()로 이 스크립트를 끝내고 로봇에 move_stop을 보낸다.
  스크립트를 끝내면 상승도 하지 않으므로 칼이 그 자리에 남는다.
- 기록(12-16 재단셀 DB): line_id(= strokes.stroke_pk)를 같이 받으면 strokes 상태를 running → completed/failed/aborted로 남기고,
  끝나면 cutcell.record_run이 로그·힘 CSV로 strokes 실제 열 · stroke_passes · force_samples · anomalies를 채운다.
- 소재: 주문서에서 시작한 선이면 그 주문 소재를 --material로 넘긴다(작업 페이지는 materials.py CURRENT).
"""

import json
import os
import re
import runpy
import subprocess
import sys
import threading
from pathlib import Path

from flask import Blueprint, abort, current_app, request

import cutcell
import records
from cutcell import LOG_DIR, LOGIC_DIR

SCRIPT = LOGIC_DIR / "line_cut.py"
# 임시(사용자 결정 12-16): 작업 페이지 선은 재단 대신 공중 따라가기만 한다. 타일 감지(접촉 찾기) 없이 경로만 확인하려고.
# 팀원 test/line_follow.py = ./safe_arm.sh follow 와 같음. 높이 = 지그 윗면 위 5 mm(팀원 기본값, 판이 올려져 있으면 닿을 수 있음).
# 주문서 선은 그대로 재단. 되돌리려면 AIR_ONLY_WORK_PAGE = False 로 하고 서버를 다시 켠다.
AIR_ONLY_WORK_PAGE = False
AIR_SCRIPT = LOGIC_DIR.parent.parent / "test/line_follow.py"
AIR_HEIGHT_MM = 5.0
# 임시(사용자 결정 12-16): ↘ ↖ 대각선(화면 기준 왼쪽 위 ↔ 오른쪽 아래, 방향 둘 다)은 로봇에 보내지 않는다.
# 화면 좌표(x 오른쪽 +, y 아래 +)에서 x와 y가 같은 쪽으로 변하는 선 = (x2 - x1) * (y2 - y1) > 0. 기울기는 상관없음.
# 작업 페이지·주문서 모두(서버에서 막음). 12-17 사용자 결정으로 풂(False). 다시 막으려면 True로 하고 서버를 다시 켠다.
BLOCK_TL_BR_DIAGONAL = False
DIAGONAL_MESSAGE = "왼쪽 위 ↔ 오른쪽 아래 대각선(↘ ↖)은 지금 임시로 막혀 있어요."


def blocked_diagonal(x1, y1, x2, y2):
    """화면 좌표 선이 임시로 막은 ↘ ↖ 대각선이면 True."""
    return BLOCK_TL_BR_DIAGONAL and (x2 - x1) * (y2 - y1) > 0


TILE_MM = 150.0
STAGE = re.compile(r"^STAGE (준비|회전|하강|따라가기|패스 (\d+)/(\d+)):")

bp = Blueprint("safe_arm_link", __name__)
run = {"process": None, "log": None, "line": None, "line_id": None, "stopped": False}
_start_lock = threading.Lock()


@bp.post("/api/robot/follow-line")
def follow_line():
    data = request.get_json(silent=True) or {}
    try:
        x1, y1, x2, y2 = (float(data[k]) for k in ("x1", "y1", "x2", "y2"))
    except (KeyError, TypeError, ValueError):
        abort(400, description="x1, y1, x2, y2 숫자 네 개를 보내야 해요.")
    if not all(0 <= v <= TILE_MM for v in (x1, y1, x2, y2)) or (x1, y1) == (x2, y2):
        abort(400, description="점이 타일 밖이거나 두 점이 같아요.")
    if blocked_diagonal(x1, y1, x2, y2):
        abort(400, description=DIAGONAL_MESSAGE)
    line_id = data.get("line_id")
    if line_id is not None and (type(line_id) is not int or line_id < 1):
        abort(400, description="line_id는 1 이상 정수여야 해요.")
    db_path = current_app.config.get("DB_PATH")
    if line_id is not None:
        with records.connect(db_path) as connection:
            row = connection.execute(
                "SELECT s.batch_id, s.start_x, s.start_y, s.end_x, s.end_y, s.status, s.order_id, b.material_key "
                "FROM strokes s JOIN cut_batches b USING (batch_id) WHERE s.stroke_pk = ?", (line_id,)).fetchone()
        if row is None:
            abort(404, description=f"#{line_id} 선 기록이 없어요.")
        if (row["start_x"], -row["start_y"], row["end_x"], -row["end_y"]) != (x1, y1, x2, y2):
            abort(400, description=f"#{line_id} 선 좌표가 저장된 값과 달라요.")
        if row["status"] != "waiting":
            abort(409, description=f"#{line_id} 선은 이미 실행했어요.")
    batch_id = row["batch_id"] if line_id is not None else None
    material = row["material_key"] if line_id is not None else None
    air = AIR_ONLY_WORK_PAGE and (line_id is None or row["order_id"] is None)   # 작업 페이지 선만 공중
    _start_lock.acquire()
    try:
        return _start(x1, y1, x2, y2, line_id, batch_id, db_path, material, air)
    finally:
        _start_lock.release()


def _start(x1, y1, x2, y2, line_id, batch_id, db_path, material=None, air=False):
    if run["process"] is not None and run["process"].poll() is None:
        abort(409, description="로봇이 이미 움직이는 중이에요.")
    script = AIR_SCRIPT if air else SCRIPT
    if not script.is_file():
        if line_id is not None:
            records.fail_batch_of_line(db_path, line_id, "safe_arm 로봇 스크립트를 찾지 못했어요.")
        abort(503, description="safe_arm 로봇 스크립트를 찾지 못했어요.")
    # DSR_ROBOT2 위치: ROS 환경(AMENT_PREFIX_PATH)의 dsr_common2 아래
    imp = [str(Path(p) / "lib/dsr_common2/imp") for p in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep)
           if p.endswith("dsr_common2")]
    env = dict(os.environ, WEB_DIR=str(Path(__file__).resolve().parent),
               PYTHONPATH=os.pathsep.join(imp + [os.environ.get("PYTHONPATH", "")]))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    run["log"] = LOG_DIR / f"line_cut_web_{os.getpid()}_{len(list(LOG_DIR.glob('line_cut_web_*.log'))) + 1:03d}.log"
    run["line"] = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
    run["line_id"] = line_id
    run["stopped"] = False
    run["air"] = air
    if air:   # line_follow.py는 자재 좌표(y -)만 받는다 → safe_arm.sh follow처럼 y 부호를 바꿔 넘김
        command = [sys.executable, "-u", str(script), str(x1), str(-y1), str(x2), str(-y2), str(AIR_HEIGHT_MM)]
    else:
        command = ([sys.executable, "-u", str(script), str(x1), str(y1), str(x2), str(y2), "--hmi"]
                   + ([f"--batch={batch_id}"] if batch_id is not None else []))
    command += [f"--material={material}"] if material else []
    with open(run["log"], "w") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=str(LOG_DIR))
    run["process"] = process
    if line_id is not None:
        records.start_line(db_path, line_id)
        threading.Thread(target=_record_when_done, args=(process, run["log"], line_id, db_path, air), daemon=True).start()
    return {"started": True, "line": run["line"], "line_id": line_id, "air": air}


def read_log(path):
    try:
        return [t for t in Path(path).read_text(errors="replace").splitlines() if t.strip() and not t.startswith("_")]
    except OSError:
        return []


def current_stage(lines):
    """마지막 STAGE 줄로 지금 단계: {"name": 준비|회전|하강|패스, "pass": k, "passes": P, "text": 화면 문구}."""
    for text in reversed(lines):
        match = STAGE.match(text)
        if match:
            if match.group(2):
                k, total = int(match.group(2)), int(match.group(3))
                return {"name": "패스", "pass": k, "passes": total, "text": f"패스 {k}/{total}"}
            return {"name": match.group(1), "pass": None, "passes": None, "text": match.group(1)}
    return None


def run_summary(lines):
    """로그 전체 → 소재 설정, 매트 높이(지그 z), 패스 줄, CSV 경로, 마지막 결과 줄."""
    return cutcell.parse_output(lines)


def _record_when_done(process, log_path, line_id, db_path, air=False):
    """스크립트가 끝나면 선 상태와 재단 결과를 남긴다.
    0 → completed, 비상정지로 끝냄 → aborted, 1 → failed(시작 전), 2 → failed(재단 중), 메시지 = 로그 마지막 줄."""
    code = process.wait()
    lines = read_log(log_path)
    aborted = run["process"] is process and run["stopped"]
    if code == 0:
        status, message = "completed", None
    elif aborted:
        status, message = "aborted", "화면 비상정지로 멈춤"
    else:
        status, message = "failed", f"종료 코드 {code}" + (f": {lines[-1].strip()}" if lines else "")
    try:
        with records.connect(db_path) as connection:
            records.finish_line(connection, line_id, status, message)
            if air:   # 공중 따라가기: 재단 결과가 없으니 방식만 'air'로 (힘·패스 기록 없음)
                connection.execute("UPDATE strokes SET mode = 'air', exit_code = ? WHERE stroke_pk = ?", (code, line_id))
            else:
                cutcell.record_run(connection, line_id, code, aborted, lines, process.pid)
    except Exception as error:   # 기록 실패가 서버를 멈추게 하지 않도록 (상태만이라도 남김)
        print(f"[safe_arm_link] #{line_id} 기록 실패: {error}", file=sys.stderr)
        try:
            with records.connect(db_path) as connection:
                records.finish_line(connection, line_id, status, message)
        except Exception as again:
            print(f"[safe_arm_link] #{line_id} 상태 기록도 실패: {again}", file=sys.stderr)
    if status == "failed":   # 스크립트가 스스로 멈춤(종료 코드 1~4) → events script_abort (화면 비상정지는 따로 estop_pressed)
        try:
            records.add_event(db_path, "robot_script", "script_abort", reason=message[:200], stroke_pk=line_id,
                              detail={"exit_code": code, "script": "line_follow.py" if air else "line_cut.py"})
        except Exception as error:
            print(f"[safe_arm_link] #{line_id} 이벤트 기록 실패: {error}", file=sys.stderr)


KICK_LOCK = LOG_DIR / "kickback_lock.json"   # line_cut.py가 킥백으로 멈추면 남긴다(dev/arm 4fd5b3b). 있으면 다음 실행을 거부함


def kickback_lock():
    """킥백 잠금 상태(읽기만). 없으면 None, 있으면 {time, line, material} (못 읽으면 {raw}).
    푸는 건 사람이 칼·자재·고정을 확인한 뒤 노트북에서 ./safe_arm.sh kick-ack (사용자 결정 12-16: 웹은 보여 주기만)."""
    try:
        text = KICK_LOCK.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        return {"raw": f"잠금 파일을 읽지 못함: {error}"}
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {"raw": text.strip()}
    except ValueError:
        return {"raw": text.strip()}


def is_running():
    return run["process"] is not None and run["process"].poll() is None


def current_line_id():
    """지금 돌고 있는 선 번호 (없으면 None)."""
    return run["line_id"] if is_running() else None


@bp.get("/api/robot/follow-line")
def follow_line_status():
    if run["process"] is None:
        return {"state": "idle", "line": None, "lines": []}
    code = run["process"].poll()
    lines = read_log(run["log"])
    state = "running" if code is None else ("stopped" if run["stopped"] else ("done" if code == 0 else "failed"))
    return {"state": state, "line": run["line"], "line_id": run["line_id"], "lines": lines[-12:], "air": run.get("air", False),
            "stage": current_stage(lines), "exit_code": code}


@bp.get("/api/robot/last-run")
def last_run():
    """개발자 페이지: 마지막(또는 지금) 재단 실행의 전체 로그와 뽑은 값. 이 서버가 켜진 뒤 실행이 없으면 가장 최근 로그 파일."""
    path = run["log"]
    if path is None:
        logs = sorted(LOG_DIR.glob("line_cut_web_*.log"), key=lambda p: p.stat().st_mtime) if LOG_DIR.is_dir() else []
        path = logs[-1] if logs else None
    if path is None:
        return {"log": None, "lines": [], "summary": None, "state": "idle"}
    lines = read_log(path)
    state = ("running" if is_running() else ("stopped" if run["stopped"] else "ended")) if path == run["log"] else "ended"
    return {"log": str(path), "state": state, "line_id": run["line_id"] if path == run["log"] else None,
            "lines": lines[-200:], "stage": current_stage(lines), "summary": run_summary(lines)}


@bp.get("/api/cutting/config")
def cutting_config():
    """개발자 페이지: 재단 설정값(safe_arm materials.py · params.py · positions.py의 OVERRUN), 읽기 전용."""
    values = {}
    for name in ("materials", "params", "positions"):
        try:
            values[name] = runpy.run_path(str(LOGIC_DIR / f"{name}.py"))
        except Exception as error:
            return {"error": f"{name}.py를 읽지 못했어요: {error}", "script": str(SCRIPT)}
    materials, params, positions = values["materials"], values["params"], values["positions"]
    keys = ["TCP_NAME", "CONTACT_N", "SIDE_LIMIT", "Z_LIMIT", "APPROACH_H", "MAX_DESCENT", "APPROACH_VEL", "HINT_ABOVE",
            "HINT_DOWN_VEL", "LIFT", "AIR_Z", "MOVE_SPEED", "OP_SPEED", "CUT_OP_SPEED", "DOWN_VEL", "J6_LIMIT", "ROT_TOL"]
    return {"script": str(SCRIPT), "script_found": SCRIPT.is_file(),
            "current": materials.get("CURRENT"), "materials": materials.get("MATERIALS", {}),
            "params": [[key, params[key]] for key in keys if key in params],   # 순서 유지(JSON 객체는 키가 정렬됨)
            "overrun_mm": positions.get("OVERRUN"), "overrun_max_mm": positions.get("OVERRUN_MAX")}


def stop_script(wait_s=2.0):
    """실행 중인 로봇 스크립트를 끝낸다(다음 동작 명령을 못 보내게). 끝낸 게 있으면 True."""
    process = run["process"]
    if process is None or process.poll() is not None:
        return False
    run["stopped"] = True
    process.terminate()
    try:
        process.wait(timeout=wait_s)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    return True
