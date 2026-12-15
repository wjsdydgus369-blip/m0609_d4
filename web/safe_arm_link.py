"""HMI 대기열의 선 하나를 safe_arm 로봇 스크립트로 넘긴다 (2026-12-14, 김주환 쪽 로봇팔 코드 연결).

- 지금은 자르지 않는다: safe_arm의 test/line_follow.py가 지그 윗면 몇 mm 위에서 칼날을 선 방향으로 돌린 뒤 따라간다.
- 좌표: HMI 화면은 원점 = 자재 왼쪽 위 모서리, X 오른쪽, Y 아래. safe_arm 자재 좌표는 자재가 +X, -Y 쪽이라 (x, -y)로 넘긴다.
  (safe_arm이 지그 원점 + 보정값으로 바꿔 움직인다, 2026-12-15)
- 한 번에 하나만 돈다. 화면 비상정지(POST /api/estop)는 stop_script()로 이 스크립트를 끝내고 로봇에 move_stop을 보낸다.
- 기록: line_id(POST /api/batches가 준 선 번호)를 같이 받으면 cut_lines 상태를 running → completed/failed/aborted로 남긴다.
  공중 따라가기라 cut_runs(실제 재단 실행)에는 넣지 않는다 (2026-12-15, 사용자·로봇팔 결정).
"""

import os
import subprocess
import sys
import threading
from pathlib import Path

from flask import Blueprint, abort, current_app, request

import records

SAFE_ARM = Path(os.environ.get("SAFE_ARM_DIR") or Path.home() / "ws_cobot_pjt/safe_arm")
SCRIPT = SAFE_ARM / "arm/src/cutter/test/line_follow.py"
LOG_DIR = SAFE_ARM / "arm/src/cutter/logs"
FOLLOW_HEIGHT_MM = 5.0       # 지그 윗면 위 높이 (사용자 결정 2026-12-14)
TILE_MM = 150.0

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
    line_id = data.get("line_id")
    if line_id is not None and (type(line_id) is not int or line_id < 1):
        abort(400, description="line_id는 1 이상 정수여야 해요.")
    db_path = current_app.config.get("DB_PATH")
    if line_id is not None:
        with records.connect(db_path) as connection:
            row = connection.execute("SELECT x1_mm, y1_mm, x2_mm, y2_mm, status FROM cut_lines WHERE line_id = ?",
                                     (line_id,)).fetchone()
        if row is None:
            abort(404, description=f"#{line_id} 선 기록이 없어요.")
        if (row["x1_mm"], row["y1_mm"], row["x2_mm"], row["y2_mm"]) != (x1, y1, x2, y2):
            abort(400, description=f"#{line_id} 선 좌표가 저장된 값과 달라요.")
        if row["status"] != "waiting":
            abort(409, description=f"#{line_id} 선은 이미 실행했어요.")
    _start_lock.acquire()
    try:
        return _start(x1, y1, x2, y2, line_id, db_path)
    finally:
        _start_lock.release()


def _start(x1, y1, x2, y2, line_id, db_path):
    if run["process"] is not None and run["process"].poll() is None:
        abort(409, description="로봇이 이미 움직이는 중이에요.")
    if not SCRIPT.is_file():
        if line_id is not None:
            records.fail_batch_of_line(db_path, line_id, "safe_arm 로봇 스크립트를 찾지 못했어요.")
        abort(503, description="safe_arm 로봇 스크립트를 찾지 못했어요.")
    # DSR_ROBOT2 위치: ROS 환경(AMENT_PREFIX_PATH)의 dsr_common2 아래
    imp = [str(Path(p) / "lib/dsr_common2/imp") for p in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep)
           if p.endswith("dsr_common2")]
    env = dict(os.environ, WEB_DIR=str(Path(__file__).resolve().parent),
               PYTHONPATH=os.pathsep.join(imp + [os.environ.get("PYTHONPATH", "")]))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    run["log"] = LOG_DIR / f"line_follow_{os.getpid()}_{len(list(LOG_DIR.glob('line_follow_*.log'))) + 1:03d}.log"
    run["line"] = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
    run["line_id"] = line_id
    run["stopped"] = False
    with open(run["log"], "w") as log:
        process = subprocess.Popen(
            [sys.executable, "-u", str(SCRIPT), str(x1), str(-y1), str(x2), str(-y2), str(FOLLOW_HEIGHT_MM)],
            stdout=log, stderr=subprocess.STDOUT, env=env, cwd=str(LOG_DIR))
    run["process"] = process
    if line_id is not None:
        records.start_line(db_path, line_id)
        threading.Thread(target=_record_when_done, args=(process, run["log"], line_id, db_path), daemon=True).start()
    return {"started": True, "line": run["line"], "line_id": line_id}


def _record_when_done(process, log_path, line_id, db_path):
    """스크립트가 끝나면 선 상태를 남긴다: 0 → completed, 비상정지로 끝냄 → aborted, 그 밖 → failed(로그 마지막 줄)."""
    code = process.wait()
    if code == 0:
        status, message = "completed", None
    elif run["process"] is process and run["stopped"]:
        status, message = "aborted", "화면 비상정지로 멈춤"
    else:
        try:
            lines = [t for t in log_path.read_text(errors="replace").splitlines() if t.strip() and not t.startswith("_")]
        except OSError:
            lines = []
        status, message = "failed", f"종료 코드 {code}" + (f": {lines[-1].strip()}" if lines else "")
    try:
        records.finish_line(db_path, line_id, status, message)
    except Exception as error:   # 기록 실패가 서버를 멈추게 하지 않도록
        print(f"[safe_arm_link] #{line_id} 기록 실패: {error}", file=sys.stderr)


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
    lines = [t for t in run["log"].read_text(errors="replace").splitlines() if t and not t.startswith("_")]
    state = "running" if code is None else ("stopped" if run["stopped"] else ("done" if code == 0 else "failed"))
    return {"state": state, "line": run["line"], "line_id": run["line_id"], "lines": lines[-12:]}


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
