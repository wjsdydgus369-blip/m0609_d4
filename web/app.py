"""m0609_d4 웹 서버: 태블릿 HMI(작업 지시·사용 이력)와 작업 기록 API."""

import json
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
TILE_TYPES_PATH = Path(__file__).with_name("tile.json")   # 타일 종류 A~G와 자르는 선 (mm, 왼쪽 위 원점, Y ↓)
ROBOT_SIGNAL_MAX_AGE_S = 1.0   # 관절값이 이 시간(초) 안에 들어왔으면 "로봇 연결됨"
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


_blade = None


def blade():
    """칼날 방향 계산기(로봇 모델 파일을 한 번만 읽는다)."""
    global _blade
    if _blade is None:
        from blade_direction import BladeDirection
        _blade = BladeDirection()
    return _blade


def create_app():
    app = Flask(__name__)
    from safe_arm_link import bp as safe_arm_bp   # 대기열의 선을 safe_arm 로봇 스크립트로 넘김 (공중 따라가기)
    app.register_blueprint(safe_arm_bp)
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
        # 개발자 페이지 (노트북): 조그 · 시스템. 예전 작업 분석 화면을 대체했다(2026-12-14, 사용자 결정).
        return render_template("dev.html")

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

    # 로봇 연결 상태는 버튼 없이 자동: 관절값 신호를 최근 ROBOT_SIGNAL_MAX_AGE_S초 안에 받았으면 연결됨.
    # 신호를 받는다는 뜻일 뿐, 웹이 로봇을 움직일 수 있다는 뜻은 아니다.
    @app.get("/api/status")
    def robot_status():
        from robot_monitor import monitor
        monitor.ensure_started()
        age = monitor.snapshot()["joints_age_s"]
        # 작업 보내기를 붙이기 전이므로 진행 단계는 항상 준비다.
        return {"robot_connected": age is not None and age <= ROBOT_SIGNAL_MAX_AGE_S, "stage": "ready"}

    @app.get("/hmi/logs")
    def operator_logs():
        return render_template("hmi_logs.html")

    @app.get("/hmi/order")
    def order_page():
        # 랜덤 주문서: 타일 종류 A~G를 무작위 개수로 뽑아 보여주기만 한다 (저장 안 함, 로봇에 안 보냄)
        return render_template("hmi_order.html")

    @app.get("/api/tiles")
    def tile_types():
        """tile.json(타일 종류별 자르는 선) 그대로."""
        try:
            return json.loads(TILE_TYPES_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            abort(500, description="tile.json을 읽지 못했어요.")

    @app.get("/hmi/robot")
    def robot_pose_page():
        # 태블릿용 로봇 현재 자세 확인 화면 (읽기 전용)
        return render_template("hmi_robot.html")

    @app.get("/api/robot/pose")
    def robot_pose():
        """관절 6개(도)와 칼끝 위치(베이스 기준)와 수신 상태. 로봇에 명령은 보내지 않는다."""
        from robot_monitor import monitor
        monitor.ensure_started()
        snapshot = monitor.snapshot()
        # 칼날 방향(HMI 화살표): 관절 6개 순기구학으로 위에서 본 칼날 방향, 홈 = ↓ = 0도 (blade_direction.py)
        snapshot["blade_screen_deg"] = None
        snapshot["arm_points_mm"] = None   # 개발자 페이지 로봇팔 그림: 관절 1~6 원점 위치(mm, 베이스 기준)
        if snapshot["joints_deg"] and len(snapshot["joints_deg"]) == 6:
            joints = [j["deg"] for j in snapshot["joints_deg"]]
            snapshot["blade_screen_deg"] = blade().screen_rotation(joints)
            snapshot["arm_points_mm"] = blade().arm_points(joints)
        snapshot["blade_error"] = blade().error
        return snapshot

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
        """화면 비상정지: 로봇에 정지(move_stop) → 실행 중인 로봇 스크립트 끝내기 → 한 번 더 정지.
        스크립트를 끝내는 사이에 나간 동작 명령까지 멈추려고 정지를 두 번 보낸다. 물리 비상정지를 대신하지 않는다."""
        from robot_monitor import monitor
        from safe_arm_link import stop_script
        first_ok, first_error = monitor.move_stop()
        script_stopped = stop_script()
        second_ok, second_error = monitor.move_stop() if script_stopped else (first_ok, first_error)
        if not (first_ok or second_ok):
            done = " 실행 중이던 로봇 스크립트는 끝냈어요." if script_stopped else ""
            abort(503, description=f"로봇에 정지 신호를 보내지 못했어요({first_error}).{done} 물리 비상정지 버튼을 누르세요.")
        return {"robot_stopped": True, "script_stopped": script_stopped}

    @app.get("/health")
    def health():
        database().execute("SELECT 1 FROM cut_jobs LIMIT 1").fetchone()
        return {"status": "ok"}

    return app
