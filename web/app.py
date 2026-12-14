"""m0609_d4 웹 서버: 태블릿 HMI(작업 지시·사용 이력)와 작업 기록 API."""

import math
import os
from pathlib import Path
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import Flask, abort, g, jsonify, render_template, request
from werkzeug.exceptions import HTTPException


JOB_STATUSES = ("not_sent", "running", "completed", "failed", "aborted")

# 작업 공간 = 15cm 정사각형 바닥 타일 (2026-12-14 시나리오 변경). 시작점은 지그 원점(화면 왼쪽 위 모서리)이다.
# 변수 이름은 DB 열(board_width_mm 등)과 맞추려고 그대로 둔다.
BOARD_WIDTH_MM = 150.0
BOARD_HEIGHT_MM = 150.0
ROBOT_NOT_CONNECTED = "로봇이 아직 연결되지 않아 작업을 보내지 못했어요. 입력값은 기록했어요."
DISCONNECTED_DURING_JOB = "작업 중 로봇 연결을 해제해 작업을 중단했어요."
KST = ZoneInfo("Asia/Seoul")
# 사람이 절단 결과를 잴 수 있는 작업 = 로봇이 실제로 움직이고 끝난 작업
MEASURABLE_STATUSES = ("completed", "failed", "aborted")
CUT_RESULTS = ("full", "partial", "none")
MEMO_MAX = 500
ANALYSIS_PERIODS = {"today": 1, "7d": 7, "30d": 30, "all": None}


def number_value(value, field):
    if type(value) not in (int, float):
        abort(400, description=f"{field}에는 숫자를 넣어야 해요.")
    try:
        number = float(value)
    except OverflowError:
        abort(400, description=f"{field} 값이 너무 커요.")
    if not math.isfinite(number):
        abort(400, description=f"{field}에는 올바른 숫자를 넣어야 해요.")
    return number


def count_value(value, field):
    if type(value) is not int or value < 0:
        abort(400, description=f"{field} 횟수는 0 이상의 정수여야 해요.")
    return value


def validate_job(data):
    """작업 지시를 검사해 (모드, 방향별 선 개수·간격)으로 바꾼다.

    간격 기준: 횟수 × 간격이 작업 공간을 넘으면 거부한다. 마지막 선이 타일 끝에 딱 맞는 것까지 허용한다.
    등분 기준: N등분이면 타일 안쪽에 선 N-1개를 길이/N 간격으로 긋는다(끝선 없음). N은 1 이상, 1이면 안 자른다.
    가로 컷(═)은 타일 세로 길이, 세로 컷(║)은 타일 가로 길이 기준이다.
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


def validate_measurement(data):
    if not isinstance(data, dict) or set(data) - {"cut_result", "depth_mm", "memo"}:
        abort(400, description="cut_result, depth_mm, memo만 보낼 수 있어요.")
    if data.get("cut_result") not in CUT_RESULTS:
        abort(400, description="잘린 정도는 완전 분리, 일부 잘림, 안 잘림 중 하나를 골라야 해요.")
    if "depth_mm" not in data:
        abort(400, description="깊이(mm)를 입력해야 해요.")
    depth = number_value(data["depth_mm"], "깊이")
    if depth < 0:
        abort(400, description="깊이는 0 이상이어야 해요.")
    memo = data.get("memo")
    if memo is not None and not isinstance(memo, str):
        abort(400, description="메모는 글자여야 해요.")
    memo = (memo or "").strip() or None
    if memo and len(memo) > MEMO_MAX:
        abort(400, description=f"메모는 {MEMO_MAX}자까지 쓸 수 있어요.")
    return data["cut_result"], depth, memo


def utc_iso(moment):
    """DB created_at과 같은 꼴(UTC, 밀리초, Z)이라 문자열 비교로 기간을 거를 수 있다."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def kst_date(created_at):
    return datetime.fromisoformat(created_at.replace("Z", "+00:00")).astimezone(KST).date()


def period_start(period):
    """기간 시작 시각(UTC 문자열). 오늘·7일·30일은 한국 날짜 기준 자정부터, 전체는 None."""
    if period not in ANALYSIS_PERIODS:
        abort(400, description="기간은 today, 7d, 30d, all 중 하나여야 해요.")
    days = ANALYSIS_PERIODS[period]
    if days is None:
        return None
    today = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0)
    return utc_iso(today - timedelta(days=days - 1))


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

    @app.get("/")
    @app.get("/hmi")
    def hmi_page():
        return render_template("hmi.html")

    @app.get("/analysis")
    def analysis_page():
        # 유지보수용 작업 분석 화면 (노트북). 로봇팔 분석은 로봇 데이터 연결 후 추가한다.
        return render_template("analysis.html")

    @app.get("/api/analysis/jobs")
    def analysis_jobs():
        """기간 안 작업의 결과별 개수, 날짜별(한국 날짜) 결과 개수, 실패·중단 작업 목록."""
        period = request.args.get("period", "7d")
        start = period_start(period)
        clause, params = ("WHERE created_at >= ?", [start]) if start else ("", [])
        connection = database()
        rows = connection.execute(
            f"SELECT created_at, status FROM cut_jobs {clause} ORDER BY created_at", params
        ).fetchall()
        summary = {status: 0 for status in JOB_STATUSES}
        by_day = {}
        for row in rows:
            summary[row["status"]] += 1
            day = kst_date(row["created_at"])
            by_day.setdefault(day, {status: 0 for status in JOB_STATUSES})[row["status"]] += 1
        # 작업이 없던 날도 0으로 채워 날짜 축이 끊기지 않게 한다.
        today = datetime.now(KST).date()
        if start:
            first = today - timedelta(days=ANALYSIS_PERIODS[period] - 1)
        else:
            first = min(by_day, default=today)
        daily = []
        day = first
        while day <= max(today, max(by_day, default=today)):
            daily.append({"date": day.isoformat(), **by_day.get(day, {status: 0 for status in JOB_STATUSES})})
            day += timedelta(days=1)
        unmeasured = connection.execute(
            "SELECT job_id, created_at, mode, h_count, h_spacing_mm, v_count, v_spacing_mm, status, message "
            f"FROM cut_jobs {clause}{' AND' if clause else 'WHERE'} status IN ('completed', 'failed', 'aborted') "
            "AND job_id NOT IN (SELECT job_id FROM cut_measurements) ORDER BY job_id DESC LIMIT 200",
            params,
        ).fetchall()
        measured = connection.execute(
            "SELECT m.cut_result, count(*) AS n FROM cut_measurements m JOIN cut_jobs j USING (job_id) "
            f"{clause.replace('created_at', 'j.created_at')} GROUP BY m.cut_result",
            params,
        ).fetchall()
        problems = connection.execute(
            "SELECT job_id, created_at, mode, h_count, h_spacing_mm, v_count, v_spacing_mm, status, message "
            f"FROM cut_jobs {clause}{' AND' if clause else 'WHERE'} status IN ('failed', 'aborted') "
            "ORDER BY job_id DESC LIMIT 200",
            params,
        ).fetchall()
        return {
            "period": period,
            "total": len(rows),
            "summary": summary,
            "daily": daily,
            "problems": [dict(row) for row in problems],
            "unmeasured": [dict(row) for row in unmeasured],
            "cut_results": {result: 0 for result in CUT_RESULTS} | {row["cut_result"]: row["n"] for row in measured},
        }

    @app.get("/api/jobs/<int:job_id>")
    def job_detail(job_id):
        connection = database()
        row = connection.execute("SELECT * FROM cut_jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            abort(404, description=f"#{job_id} 작업 기록이 없어요.")
        measurement = connection.execute(
            "SELECT cut_result, depth_mm, memo, measured_at, updated_at FROM cut_measurements WHERE job_id = ?", (job_id,)
        ).fetchone()
        return {**dict(row), "measurable": row["status"] in MEASURABLE_STATUSES,
                "measurement": dict(measurement) if measurement else None}

    @app.put("/api/jobs/<int:job_id>/measurement")
    def save_measurement(job_id):
        """사람이 잰 절단 결과 저장. 처음이면 새로 넣고, 있으면 고치고 updated_at을 바꾼다."""
        cut_result, depth, memo = validate_measurement(request.get_json(silent=True))
        with database() as connection:
            row = connection.execute("SELECT status FROM cut_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                abort(404, description=f"#{job_id} 작업 기록이 없어요.")
            if row["status"] not in MEASURABLE_STATUSES:
                abort(409, description="로봇이 실제로 움직인 작업(성공·실패·중단)만 측정값을 넣을 수 있어요.")
            connection.execute(
                "INSERT INTO cut_measurements (job_id, cut_result, depth_mm, memo) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(job_id) DO UPDATE SET cut_result = excluded.cut_result, depth_mm = excluded.depth_mm, "
                "memo = excluded.memo, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
                (job_id, cut_result, depth, memo),
            )
            saved = connection.execute(
                "SELECT cut_result, depth_mm, memo, measured_at, updated_at FROM cut_measurements WHERE job_id = ?", (job_id,)
            ).fetchone()
        return dict(saved)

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

    @app.get("/hmi/robot")
    def robot_pose_page():
        # 태블릿용 로봇 현재 자세 확인 화면 (읽기 전용)
        return render_template("hmi_robot.html")

    @app.get("/api/robot/pose")
    def robot_pose():
        """관절 6개(도)와 칼끝 위치(베이스 기준)와 수신 상태. 로봇에 명령은 보내지 않는다."""
        from robot_monitor import monitor
        monitor.ensure_started()
        return monitor.snapshot()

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
            connection.execute("DELETE FROM cut_measurements")
            deleted = connection.execute("DELETE FROM cut_jobs").rowcount
            connection.execute("DELETE FROM sqlite_sequence WHERE name = 'cut_jobs'")
        return {"deleted": deleted, "backup": backup_path.name}

    @app.post("/api/estop")
    def emergency_stop():
        abort(503, description="로봇이 연결되지 않아 비상정지 신호를 보내지 못했어요. 물리 비상정지 버튼을 누르세요.")

    @app.get("/health")
    def health():
        database().execute("SELECT 1 FROM cut_jobs LIMIT 1").fetchone()
        return {"status": "ok"}

    return app
