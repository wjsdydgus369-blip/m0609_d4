"""Flask API for collecting one SQLite row per robot cutting run."""

import json
import math
import os
from pathlib import Path
import re
import sqlite3
from datetime import datetime

from flask import Flask, abort, g, jsonify, render_template, request, url_for
from werkzeug.exceptions import HTTPException


TEXT_FIELDS = ("started_at", "material", "fixture_id", "tool_tcp", "path_id", "failure_reason")
NUMBER_FIELDS = (
    "thickness_mm", "cut_speed_mm_s", "contact_z_mm", "probe_baseline_force_n",
    "probe_peak_delta_force_n", "cut_peak_force_n", "cut_duration_s",
)
NONNEGATIVE_FIELDS = {
    "thickness_mm", "cut_speed_mm_s", "probe_peak_delta_force_n", "cut_duration_s",
}
SUMMARY_COLUMNS = (
    "run_id, created_at, started_at, sample_id, material, thickness_mm, fixture_id, "
    "tool_tcp, path_id, cut_speed_mm_s, contact_z_mm, probe_baseline_force_n, "
    "probe_peak_delta_force_n, cut_peak_force_n, cut_duration_s, status, failure_reason, "
    "inspection_result"
)
RUN_ID_PATTERN = re.compile(r"[a-zA-Z0-9_-]{1,80}")
JOB_STATUSES = ("not_sent", "running", "completed", "failed", "aborted")

# 작업 공간(보드) 크기. 임시 값이며 확정되면 바꾼다. 시작점은 왼쪽 위 모서리다.
BOARD_WIDTH_MM = 300.0
BOARD_HEIGHT_MM = 200.0
ROBOT_NOT_CONNECTED = "로봇이 아직 연결되지 않아 작업을 보내지 못했어요. 입력값은 기록했어요."
DISCONNECTED_DURING_JOB = "작업 중 로봇 연결을 해제해 작업을 중단했어요."


def text_value(value, field, *, required=False):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > 240:
        abort(400, description=f"{field} must be a non-empty string of up to 240 characters.")
    return value.strip()


def number_value(value, field, *, nonnegative=False):
    if type(value) not in (int, float):
        abort(400, description=f"{field} must be a finite number.")
    try:
        number = float(value)
    except OverflowError:
        abort(400, description=f"{field} must be a finite number.")
    if not math.isfinite(number) or (nonnegative and number < 0):
        requirement = "a non-negative finite number" if nonnegative else "a finite number"
        abort(400, description=f"{field} must be {requirement}.")
    return number


def validate_trace(value, status):
    phases = ("probe", "cut")
    if not isinstance(value, dict) or value.keys() - set(phases):
        abort(400, description="trace must be an object with probe and cut arrays.")
    trace = {}
    for phase in phases:
        points = value.get(phase, [])
        if not isinstance(points, list) or (status == "completed" and not points):
            abort(400, description=f"trace.{phase} must be an array; completed runs need points in both phases.")
        last_time = -1.0
        trace[phase] = []
        for index, point in enumerate(points):
            label = f"trace.{phase}[{index}]"
            if not isinstance(point, list) or len(point) != 3:
                abort(400, description=f"{label} must be [elapsed_s, displacement_mm, force_n].")
            elapsed = number_value(point[0], f"{label}.elapsed_s", nonnegative=True)
            if elapsed < last_time:
                abort(400, description=f"{label} is out of time order.")
            displacement = number_value(point[1], f"{label}.displacement_mm")
            force = number_value(point[2], f"{label}.force_n")
            trace[phase].append([elapsed, displacement, force])
            last_time = elapsed
    return trace


def validate_run(data):
    if not isinstance(data, dict):
        abort(400, description="Send a JSON object.")
    unknown = data.keys() - {"sample_id", "status", "trace", *TEXT_FIELDS, *NUMBER_FIELDS}
    if unknown:
        abort(400, description=f"Unknown fields: {', '.join(sorted(unknown))}.")
    status = data.get("status")
    if status not in ("completed", "aborted"):
        abort(400, description="status must be completed or aborted.")
    run = {"sample_id": text_value(data.get("sample_id"), "sample_id", required=True), "status": status}
    for field in TEXT_FIELDS:
        run[field] = text_value(data.get(field), field, required=field == "failure_reason" and status == "aborted")
    for field in NUMBER_FIELDS:
        value = data.get(field)
        run[field] = None if value is None else number_value(value, field, nonnegative=field in NONNEGATIVE_FIELDS)
    trace = validate_trace(data.get("trace", {}), status)
    run["trace_json"] = json.dumps(trace, allow_nan=False, separators=(",", ":"))
    return run


def count_value(value, field):
    if type(value) is not int or value < 0:
        abort(400, description=f"{field} 횟수는 0 이상의 정수여야 해요.")
    return value


def validate_job(data):
    """작업 지시를 검사해 (모드, 방향별 선 개수·간격)으로 바꾼다.

    간격 기준: 횟수 × 간격이 작업 공간을 넘으면 거부한다. 마지막 선이 보드 끝에 딱 맞는 것까지 허용한다.
    등분 기준: N등분이면 보드 안쪽에 선 N-1개를 길이/N 간격으로 긋는다(끝선 없음). N은 1 이상, 1이면 안 자른다.
    가로 컷(═)은 보드 세로 길이, 세로 컷(║)은 보드 가로 길이 기준이다.
    """
    if not isinstance(data, dict) or data.get("mode") not in ("spacing", "equal"):
        abort(400, description="mode는 spacing 또는 equal이어야 해요.")
    if data["mode"] == "equal":
        if data.keys() != {"mode", "h_divisions", "v_divisions"}:
            abort(400, description="등분 기준은 mode, h_divisions, v_divisions 세 값을 보내야 해요.")
        job = {"mode": "equal"}
        for axis, label, length in (("h", "가로", BOARD_HEIGHT_MM), ("v", "세로", BOARD_WIDTH_MM)):
            divisions = data[f"{axis}_divisions"]
            if type(divisions) is not int or divisions < 1:
                abort(400, description=f"{label} 등분 수는 1 이상의 정수여야 해요.")
            job[f"{axis}_count"] = divisions - 1
            job[f"{axis}_spacing_mm"] = length / divisions if divisions > 1 else None
        if job["h_count"] + job["v_count"] == 0:
            abort(400, description="가로나 세로 중 하나는 2등분 이상이어야 해요.")
        return job
    if data.keys() != {"mode", "h_count", "h_spacing_mm", "v_count", "v_spacing_mm"}:
        abort(400, description="간격 기준은 mode, h_count, h_spacing_mm, v_count, v_spacing_mm 다섯 값을 보내야 해요.")
    job = {"mode": "spacing"}
    for axis, label, length in (("h", "가로", BOARD_HEIGHT_MM), ("v", "세로", BOARD_WIDTH_MM)):
        count = count_value(data[f"{axis}_count"], label)
        spacing = data[f"{axis}_spacing_mm"]
        if count == 0:
            spacing = None if spacing is None else number_value(spacing, f"{label} 간격")
        else:
            if spacing is None:
                abort(400, description=f"{label} 간격을 입력해야 해요.")
            spacing = number_value(spacing, f"{label} 간격")
            if spacing <= 0:
                abort(400, description=f"{label} 간격은 0보다 커야 해요.")
            if count * spacing > length + 1e-9:
                abort(400, description=(
                    f"{label} {spacing:g}mm × {count}번 = {count * spacing:g}mm로 "
                    f"작업 공간({length:g}mm)을 넘어요. 신호를 보내지 않았어요."
                ))
        job[f"{axis}_count"] = count
        job[f"{axis}_spacing_mm"] = spacing if count else None
    if job["h_count"] + job["v_count"] == 0:
        abort(400, description="가로나 세로 중 하나는 1번 이상 잘라야 해요.")
    return job


def migrate_cut_jobs(connection):
    """옛 cut_jobs(CHECK 제약에 등분 모드나 실패 상태가 없음)를 기존 기록을 유지한 채 새 구조로 옮긴다.

    SQLite는 CHECK 제약을 바꿀 수 없어서 테이블을 새로 만들고 기록을 복사한다.
    """
    row = connection.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'cut_jobs'").fetchone()
    if row is None or ("'equal'" in row[0] and "'failed'" in row[0]):
        return
    with connection:
        connection.execute("ALTER TABLE cut_jobs RENAME TO cut_jobs_old")
        schema = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
        connection.execute(schema[schema.index("CREATE TABLE IF NOT EXISTS cut_jobs"):].strip().rstrip(";"))
        connection.execute("INSERT INTO cut_jobs SELECT * FROM cut_jobs_old")
        connection.execute("DROP TABLE cut_jobs_old")


def run_details(row):
    details = dict(row)
    details["trace"] = json.loads(details.pop("trace_json"))
    return details


def create_app():
    app = Flask(__name__)
    db_path = Path(os.environ.get("CUTTING_DB_PATH") or Path(app.instance_path) / "cutting.db")
    app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
    db_path.parent.mkdir(parents=True, exist_ok=True)

    def database():
        if "db" not in g:
            g.db = sqlite3.connect(db_path, timeout=5)
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_database(_error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    with app.app_context():
        schema = Path(app.root_path) / "schema.sql"
        migrate_cut_jobs(database())
        database().executescript(schema.read_text(encoding="utf-8"))

    @app.errorhandler(HTTPException)
    def json_error(error):
        response = error.get_response()
        response.set_data(app.json.dumps({"error": error.description}))
        response.content_type = "application/json"
        return response

    def find_run(run_id):
        row = database().execute("SELECT * FROM cut_runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            abort(404, description="Run not found.")
        return row

    @app.get("/")
    @app.get("/hmi")
    def operator_monitor():
        return render_template("hmi.html")

    @app.get("/analysis")
    def analysis_monitor():
        return render_template("monitor.html")

    @app.get("/api/hmi/config")
    def hmi_config():
        return {"board_width_mm": BOARD_WIDTH_MM, "board_height_mm": BOARD_HEIGHT_MM}

    # 로봇 연결 상태. ROS 2 연결 기능을 붙이기 전이라 항상 미연결이다.
    robot = {"connected": False}

    @app.get("/api/status")
    def robot_status():
        # ROS 2 연결 전이므로 진행 단계는 항상 준비다.
        return {"robot_connected": robot["connected"], "stage": "ready"}

    @app.post("/api/robot/connect")
    def robot_connect():
        # TODO(ROS): 이 노트북의 ROS 2 노드로 discovery server에 붙고 로봇 응답을 확인한 뒤 connected = True.
        abort(503, description="로봇 연결 기능은 아직 준비 전이에요. ROS 토픽이 정해지면 연결할 수 있어요.")

    @app.post("/api/robot/disconnect")
    def robot_disconnect():
        """연결 해제. 진행 중인 작업이 있으면 중단시키고 그 작업을 실패로 기록한다."""
        # TODO(ROS): 진행 중인 작업이 있으면 로봇에 정지 신호를 보낸 뒤 ROS 노드를 내린다.
        with database() as connection:
            failed = connection.execute(
                "UPDATE cut_jobs SET status = 'failed', message = ? WHERE status = 'running'",
                (DISCONNECTED_DURING_JOB,),
            ).rowcount
        robot["connected"] = False
        return {"robot_connected": False, "failed_jobs": failed}

    @app.post("/api/jobs")
    def create_job():
        job = validate_job(request.get_json(silent=True))
        with database() as connection:
            cursor = connection.execute(
                "INSERT INTO cut_jobs (mode, board_width_mm, board_height_mm, h_count, h_spacing_mm, "
                "v_count, v_spacing_mm, status, message) VALUES (?, ?, ?, ?, ?, ?, ?, 'not_sent', ?)",
                (job["mode"], BOARD_WIDTH_MM, BOARD_HEIGHT_MM, job["h_count"], job["h_spacing_mm"],
                 job["v_count"], job["v_spacing_mm"], ROBOT_NOT_CONNECTED),
            )
            row = connection.execute("SELECT * FROM cut_jobs WHERE job_id = ?", (cursor.lastrowid,)).fetchone()
        response = jsonify(dict(row))
        response.status_code = 201
        return response

    @app.get("/hmi/logs")
    def operator_logs():
        return render_template("hmi_logs.html")

    @app.get("/api/jobs")
    def list_jobs():
        """작업 기록 최신순 목록. status(결과)와 job_id(번호, 정확히 일치)로 거를 수 있다."""
        try:
            limit = int(request.args.get("limit", 50))
            offset = int(request.args.get("offset", 0))
            job_id = request.args.get("job_id")
            job_id = None if job_id in (None, "") else int(job_id)
        except ValueError:
            abort(400, description="limit, offset, job_id는 정수여야 해요.")
        if not 1 <= limit <= 200 or not 0 <= offset <= 2**63 - 1:
            abort(400, description="limit은 1~200, offset은 0 이상이어야 해요.")
        status = request.args.get("status") or None
        if status is not None and status not in JOB_STATUSES:
            abort(400, description="status가 올바르지 않아요.")
        where, params = [], []
        if status:
            where.append("status = ?")
            params.append(status)
        if job_id is not None:
            if not 0 <= job_id <= 2**63 - 1:
                abort(400, description="번호가 올바르지 않아요.")
            where.append("job_id = ?")
            params.append(job_id)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        connection = database()
        rows = connection.execute(
            "SELECT job_id, created_at, mode, h_count, h_spacing_mm, v_count, v_spacing_mm, status "
            f"FROM cut_jobs{clause} ORDER BY job_id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
        total = connection.execute(f"SELECT count(*) FROM cut_jobs{clause}", params).fetchone()[0]
        return {"jobs": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}

    @app.post("/api/jobs/reset")
    def reset_jobs():
        """작업 기록 전체 삭제. 지우기 전에 DB 전체를 instance/backups/에 날짜·시각 이름으로 백업한다."""
        if request.get_json(silent=True) != {"confirm": True}:
            abort(400, description="초기화하려면 confirm: true를 보내야 해요.")
        backup_dir = Path(app.instance_path) / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / f"cutting-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.db"
        connection = database()
        with sqlite3.connect(backup_path) as backup:
            connection.backup(backup)
        backup.close()
        with connection:
            deleted = connection.execute("DELETE FROM cut_jobs").rowcount
            connection.execute("DELETE FROM sqlite_sequence WHERE name = 'cut_jobs'")
        return {"deleted": deleted, "backup": backup_path.name}

    @app.post("/api/estop")
    def emergency_stop():
        abort(503, description="로봇이 연결되지 않아 비상정지 신호를 보내지 못했어요. 물리 비상정지 버튼을 누르세요.")

    @app.get("/health")
    def health():
        database().execute("SELECT 1 FROM cut_runs LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.put("/api/runs/<run_id>")
    def save_run(run_id):
        if not RUN_ID_PATTERN.fullmatch(run_id):
            abort(400, description="Run ID must use 1–80 letters, digits, hyphens or underscores.")
        run = validate_run(request.get_json())
        fields = ", ".join(run)
        placeholders = ", ".join("?" for _ in run)
        with database() as connection:
            inserted = connection.execute(
                f"INSERT INTO cut_runs (run_id, {fields}) VALUES (?, {placeholders}) "
                "ON CONFLICT(run_id) DO NOTHING",
                (run_id, *run.values()),
            ).rowcount
            row = find_run(run_id)
            if not inserted and any(row[field] != value for field, value in run.items()):
                abort(409, description="This run ID already has different measurement data.")
        response = jsonify(run_details(row))
        response.status_code = 201 if inserted else 200
        response.headers["Location"] = url_for("get_run", run_id=run_id)
        return response

    @app.get("/api/runs")
    def list_runs():
        try:
            limit = int(request.args.get("limit", 50))
            offset = int(request.args.get("offset", 0))
        except ValueError:
            abort(400, description="limit and offset must be integers.")
        if not 1 <= limit <= 200 or not 0 <= offset <= 2**63 - 1:
            abort(400, description="Use limit between 1 and 200 and a valid non-negative offset.")
        rows = database().execute(
            f"SELECT {SUMMARY_COLUMNS} FROM cut_runs ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return {"runs": [dict(row) for row in rows], "limit": limit, "offset": offset}

    @app.get("/api/runs/<run_id>")
    def get_run(run_id):
        return run_details(find_run(run_id))

    @app.patch("/api/runs/<run_id>/inspection")
    def set_inspection(run_id):
        data = request.get_json()
        if (
            not isinstance(data, dict) or data.keys() != {"inspection_result"}
            or data["inspection_result"] not in ("pending", "complete", "incomplete", "unknown")
        ):
            abort(400, description="Send inspection_result as pending, complete, incomplete or unknown.")
        with database() as connection:
            updated = connection.execute(
                "UPDATE cut_runs SET inspection_result = ? WHERE run_id = ?",
                (data["inspection_result"], run_id),
            ).rowcount
            if not updated:
                abort(404, description="Run not found.")
            row = find_run(run_id)
        return run_details(row)

    return app
