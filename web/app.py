"""m0609_d4 웹 서버: 태블릿 HMI(작업 지시·사용 이력)와 작업 기록 API."""

import json
import math
import os
from pathlib import Path
import sqlite3
from datetime import datetime

import time

from flask import Flask, Response, abort, g, render_template, request, send_from_directory
from werkzeug.exceptions import HTTPException


LINE_STATUSES = ("waiting", "running", "completed", "failed", "aborted")
TILE_TYPES = ("A", "B", "C", "D", "E", "F", "G")
ORDER_PER_TYPE_MAX, ORDER_TOTAL_MIN, ORDER_TOTAL_MAX = 5, 2, 8   # 주문서 규칙 (사용자 결정)
BATCH_LINES_MAX = 100

# 작업 공간 = 15cm 정사각형 바닥 타일 (2026-12-14 시나리오 변경). 시작점은 지그 원점(화면 왼쪽 위 모서리)이다.
# 변수 이름은 DB 열(board_width_mm 등)과 맞추려고 그대로 둔다.
BOARD_WIDTH_MM = 150.0
BOARD_HEIGHT_MM = 150.0
TILE_TYPES_PATH = Path(__file__).with_name("tile.json")   # 타일 종류 A~G와 자르는 선 (mm, 왼쪽 위 원점, Y ↓)
ROBOT_SIGNAL_MAX_AGE_S = 1.0   # 관절값이 이 시간(초) 안에 들어왔으면 "로봇 연결됨"

CUT_RESULTS = ("full", "partial", "none")
MEMO_MAX = 500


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


def replace_old_tables(connection, backup_dir):
    """옛 표 cut_jobs(간격·등분 모드)와 그 측정값 표를 새 구조(묶음·선)로 바꾼다 (2026-12-15, 사용자 결정).

    지우기 전에 DB 전체를 backup_dir에 백업한다. 옛 cut_measurements는 job_id 열로 알아본다.
    """
    has_jobs = connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'cut_jobs'").fetchone()
    old_measure = any(row[1] == "job_id" for row in connection.execute("PRAGMA table_info(cut_measurements)"))
    if not has_jobs and not old_measure:
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"cutting-before-new-schema-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
    with sqlite3.connect(backup_path) as backup:
        connection.backup(backup)
    backup.close()
    with connection:
        connection.execute("DROP TABLE IF EXISTS cut_measurements")
        connection.execute("DROP TABLE IF EXISTS cut_jobs")
    return backup_path


def coord_value(value, field):
    number = number_value(value, field)
    if not 0 <= number <= BOARD_WIDTH_MM:
        abort(400, description=f"{field}는 0~{BOARD_WIDTH_MM:g} mm 사이여야 해요.")
    return number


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


_blade = None


def blade():
    """칼날 방향 계산기(로봇 모델 파일을 한 번만 읽는다)."""
    global _blade
    if _blade is None:
        from blade_direction import BladeDirection
        _blade = BladeDirection()
    return _blade

JOINT_STREAM_HZ = 20   # 로봇 상태 페이지 3D 그림 갱신 (관절 토픽은 약 110 Hz로 들어옴)

def create_app():
    app = Flask(__name__)
    from safe_arm_link import bp as safe_arm_bp   # 대기열의 선을 safe_arm 로봇 스크립트로 넘김 (공중 따라가기)
    app.register_blueprint(safe_arm_bp)
    db_path = Path(os.environ.get("CUTTING_DB_PATH") or Path(app.instance_path) / "cutting.db")
    app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
    db_path.parent.mkdir(parents=True, exist_ok=True)
    app.config["DB_PATH"] = str(db_path)   # safe_arm_link(로봇 스크립트 지켜보기)도 같은 DB에 쓴다

    def database():
        if "db" not in g:
            g.db = sqlite3.connect(db_path, timeout=5)
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    @app.teardown_appcontext
    def close_database(_error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    with app.app_context():
        schema = Path(app.root_path) / "schema.sql"
        replace_old_tables(database(), db_path.parent / "backups")
        database().executescript(schema.read_text(encoding="utf-8"))
        import records
        records.fail_unfinished(str(db_path))   # 전에 "작업 중"이던 선은 결과를 모름 → 실패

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

    def line_or_404(connection, line_id):
        row = connection.execute("SELECT * FROM cut_lines WHERE line_id = ?", (line_id,)).fetchone()
        if row is None:
            abort(404, description=f"#{line_id} 선 기록이 없어요.")
        return row

    def measurable(connection, line_id):
        # 사람이 잴 수 있는 선 = 로봇이 실제로 자른 실행(cut_runs)이 끝난 선. 공중 따라가기는 cut_runs에 안 들어간다.
        return connection.execute("SELECT 1 FROM cut_runs WHERE line_id = ? LIMIT 1", (line_id,)).fetchone() is not None

    @app.post("/api/batches")
    def create_batch():
        """HMI "작업 시작": 대기열을 묶음 1개 + 선 N개로 저장하고 선 번호를 돌려준다.
        받는 값: {lines: [{x1, y1, x2, y2}, ...]} (화면 좌표 mm). 지그 좌표는 지금 규칙 (x, -y)로 같이 남긴다."""
        data = request.get_json(silent=True)
        lines = data.get("lines") if isinstance(data, dict) else None
        if not isinstance(lines, list) or not 1 <= len(lines) <= BATCH_LINES_MAX:
            abort(400, description=f"선을 1~{BATCH_LINES_MAX}개 보내야 해요.")
        points = []
        for number, line in enumerate(lines, 1):
            if not isinstance(line, dict) or set(line) - {"x1", "y1", "x2", "y2"} or len(line) != 4:
                abort(400, description=f"{number}번 선: x1, y1, x2, y2만 보내야 해요.")
            x1, y1, x2, y2 = (coord_value(line[key], f"{number}번 선 {key}") for key in ("x1", "y1", "x2", "y2"))
            if (x1, y1) == (x2, y2):
                abort(400, description=f"{number}번 선: 두 점이 같아요.")
            points.append((x1, y1, x2, y2))
        with database() as connection:
            batch_id = connection.execute(
                "INSERT INTO cut_batches (board_width_mm, board_height_mm, status) VALUES (?, ?, 'queued')",
                (BOARD_WIDTH_MM, BOARD_HEIGHT_MM)).lastrowid
            saved = []
            for seq, (x1, y1, x2, y2) in enumerate(points, 1):
                line_id = connection.execute(
                    "INSERT INTO cut_lines (batch_id, seq, x1_mm, y1_mm, x2_mm, y2_mm, jig_x1_mm, jig_y1_mm, jig_x2_mm, jig_y2_mm) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (batch_id, seq, x1, y1, x2, y2, x1, -y1, x2, -y2)).lastrowid
                saved.append({"line_id": line_id, "seq": seq})
        return {"batch_id": batch_id, "lines": saved}, 201

    @app.get("/api/lines/<int:line_id>")
    def line_detail(line_id):
        connection = database()
        row = line_or_404(connection, line_id)
        measurement = connection.execute(
            "SELECT cut_result, depth_mm, memo, measured_at, updated_at FROM cut_measurements WHERE line_id = ?", (line_id,)
        ).fetchone()
        return {**dict(row), "measurable": measurable(connection, line_id),
                "measurement": dict(measurement) if measurement else None}

    @app.put("/api/lines/<int:line_id>/measurement")
    def save_measurement(line_id):
        """사람이 잰 절단 결과 저장. 처음이면 새로 넣고, 있으면 고치고 updated_at을 바꾼다."""
        cut_result, depth, memo = validate_measurement(request.get_json(silent=True))
        with database() as connection:
            line_or_404(connection, line_id)
            if not measurable(connection, line_id):
                abort(409, description="로봇이 실제로 자른 선만 측정값을 넣을 수 있어요(공중 따라가기는 안 돼요).")
            connection.execute(
                "INSERT INTO cut_measurements (line_id, cut_result, depth_mm, memo) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(line_id) DO UPDATE SET cut_result = excluded.cut_result, depth_mm = excluded.depth_mm, "
                "memo = excluded.memo, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
                (line_id, cut_result, depth, memo),
            )
            saved = connection.execute(
                "SELECT cut_result, depth_mm, memo, measured_at, updated_at FROM cut_measurements WHERE line_id = ?", (line_id,)
            ).fetchone()
        return dict(saved)

    @app.post("/api/orders")
    def create_order():
        """주문서 "확인": {counts: {A: n, ...}} (모양마다 0~5, 전체 2~8). 주문번호를 붙이고 그때 tile.json 선을 같이 남긴다."""
        data = request.get_json(silent=True)
        counts = data.get("counts") if isinstance(data, dict) else None
        if not isinstance(counts, dict) or set(counts) - set(TILE_TYPES):
            abort(400, description="counts에는 모양 A~G만 넣을 수 있어요.")
        if any(type(n) is not int or not 0 <= n <= ORDER_PER_TYPE_MAX for n in counts.values()):
            abort(400, description=f"모양마다 0~{ORDER_PER_TYPE_MAX}개여야 해요.")
        total = sum(counts.values())
        if not ORDER_TOTAL_MIN <= total <= ORDER_TOTAL_MAX:
            abort(400, description=f"전체 {ORDER_TOTAL_MIN}~{ORDER_TOTAL_MAX}장이어야 해요.")
        try:
            types = json.loads(TILE_TYPES_PATH.read_text(encoding="utf-8"))["types"]
        except (OSError, ValueError, KeyError):
            abort(500, description="tile.json을 읽지 못했어요.")
        with database() as connection:
            order_id = connection.execute("INSERT INTO orders (total_tiles) VALUES (?)", (total,)).lastrowid
            for tile_type in TILE_TYPES:
                if counts.get(tile_type):
                    connection.execute(
                        "INSERT INTO order_items (order_id, tile_type, count, cuts_json) VALUES (?, ?, ?, ?)",
                        (order_id, tile_type, counts[tile_type], json.dumps(types[tile_type]["cuts"])))
            row = connection.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        return dict(row), 201

    @app.get("/api/orders/<int:order_id>")
    def order_detail(order_id):
        connection = database()
        row = connection.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if row is None:
            abort(404, description=f"#{order_id} 주문이 없어요.")
        items = connection.execute("SELECT tile_type, count FROM order_items WHERE order_id = ? ORDER BY tile_type",
                                   (order_id,)).fetchall()
        return {**dict(row), "items": [dict(item) for item in items]}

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

    @app.get("/api/lines")
    def list_lines():
        """선 기록 최신순 목록(로그 페이지). status(결과)와 line_id(번호, 정확히 일치)로 거를 수 있다."""
        try:
            limit = int(request.args.get("limit", 50))
            offset = int(request.args.get("offset", 0))
            line_id = request.args.get("line_id")
            line_id = None if line_id in (None, "") else int(line_id)
        except ValueError:
            abort(400, description="limit, offset, line_id는 정수여야 해요.")
        if not 1 <= limit <= 200 or not 0 <= offset <= 2**63 - 1:
            abort(400, description="limit은 1~200, offset은 0 이상이어야 해요.")
        status = request.args.get("status") or None
        if status is not None and status not in LINE_STATUSES:
            abort(400, description="status가 올바르지 않아요.")
        where, params = [], []
        if status:
            where.append("status = ?")
            params.append(status)
        if line_id is not None:
            if not 0 <= line_id <= 2**63 - 1:
                abort(400, description="번호가 올바르지 않아요.")
            where.append("line_id = ?")
            params.append(line_id)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        connection = database()
        rows = connection.execute(
            "SELECT line_id, batch_id, seq, x1_mm, y1_mm, x2_mm, y2_mm, status, message, created_at, started_at, ended_at "
            f"FROM cut_lines{clause} ORDER BY line_id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
        total = connection.execute(f"SELECT count(*) FROM cut_lines{clause}", params).fetchone()[0]
        return {"lines": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}

    @app.post("/api/logs/reset")
    def reset_logs():
        """작업 기록 전체 삭제(묶음·선·실행·샘플·옮기기·측정·이벤트). 주문서와 보정값은 남긴다.
        지우기 전에 DB 전체를 instance/backups/에 날짜·시각 이름으로 백업한다."""
        if request.get_json(silent=True) != {"confirm": True}:
            abort(400, description="초기화하려면 confirm: true를 보내야 해요.")
        from safe_arm_link import is_running
        if is_running():
            abort(409, description="로봇이 움직이는 중에는 기록을 지울 수 없어요.")
        backup_dir = db_path.parent / "backups"   # DB 파일 옆 backups/ (기본: instance/backups)
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_path = backup_dir / f"cutting-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.db"
        connection = database()
        with sqlite3.connect(backup_path) as backup:
            connection.backup(backup)
        backup.close()
        with connection:
            deleted = connection.execute("SELECT count(*) FROM cut_lines").fetchone()[0]
            connection.execute("DELETE FROM events")
            connection.execute("DELETE FROM cut_batches")   # 선·실행·샘플·옮기기·측정은 따라 지워진다(ON DELETE CASCADE)
            connection.execute("DELETE FROM sqlite_sequence WHERE name IN "
                               "('cut_batches', 'cut_lines', 'cut_runs', 'transfers', 'events')")
    # ── 로봇 상태 페이지 3D 그림 (읽기 전용) ──
    @app.get("/api/robot/model")
    def robot_model_info():
        """3D 그림용 로봇 모양·관절 구조(m0609.urdf), 칼끝 위치, 지그 자리(positions.py)."""
        import robot_model
        model = robot_model.load_model()
        model["jig"], model["jig_error"] = robot_model.load_jig()
        return model

    @app.get("/robot-model/mesh/<name>")
    def robot_mesh(name):
        """두산 공식 로봇 모양 파일(.dae). 이름 규칙에 맞는 것만 보낸다."""
        import robot_model
        folder = robot_model.mesh_dir()
        if folder is None or not robot_model.MESH_NAME.fullmatch(name):
            abort(404)
        response = send_from_directory(folder, name, mimetype="model/vnd.collada+xml")
        response.cache_control.max_age = 86400
        return response

    @app.get("/api/robot/joints/stream")
    def robot_joint_stream():
        """관절 6개(도)를 초당 JOINT_STREAM_HZ번 계속 보낸다(SSE). 연결 하나는 최대 5분, 끊기면 브라우저가 다시 붙는다."""
        from robot_monitor import monitor
        monitor.ensure_started()

        def events():
            deadline = time.monotonic() + 300
            while time.monotonic() < deadline:
                snapshot = monitor.snapshot()
                joints = snapshot["joints_deg"]
                data = {"deg": [round(j["deg"], 3) for j in joints] if joints else None,
                        "age_s": snapshot["joints_age_s"]}
                yield f"data: {json.dumps(data)}\n\n"
                time.sleep(1 / JOINT_STREAM_HZ)

        return Response(events(), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

        return {"deleted": deleted, "backup": backup_path.name}

    @app.post("/api/estop")
    def emergency_stop():
        """화면 비상정지: 로봇에 정지(move_stop) → 실행 중인 로봇 스크립트 끝내기 → 한 번 더 정지.
        스크립트를 끝내는 사이에 나간 동작 명령까지 멈추려고 정지를 두 번 보낸다. 물리 비상정지를 대신하지 않는다."""
        from robot_monitor import monitor
        from safe_arm_link import current_line_id, stop_script
        import records
        line_id = current_line_id()   # 끝내기 전에 어느 선이 돌고 있었는지 기억
        first_ok, first_error = monitor.move_stop()
        script_stopped = stop_script()   # 진행 중이던 선은 지켜보는 스레드가 aborted로 기록한다
        second_ok, second_error = monitor.move_stop() if script_stopped else (first_ok, first_error)
        records.add_event(app.config["DB_PATH"], "web", "estop_pressed", reason="operator",
                          success=first_ok or second_ok, line_id=line_id,
                          detail={"script_stopped": script_stopped, "error": None if (first_ok or second_ok) else first_error})
        if not (first_ok or second_ok):
            done = " 실행 중이던 로봇 스크립트는 끝냈어요." if script_stopped else ""
            abort(503, description=f"로봇에 정지 신호를 보내지 못했어요({first_error}).{done} 물리 비상정지 버튼을 누르세요.")
        return {"robot_stopped": True, "script_stopped": script_stopped}

    @app.get("/health")
    def health():
        database().execute("SELECT 1 FROM cut_lines LIMIT 1").fetchone()
        return {"status": "ok"}

    return app
