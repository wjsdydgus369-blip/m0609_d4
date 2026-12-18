"""m0609_d4 웹 서버: 태블릿 HMI(작업 지시·사용 이력)와 작업 기록 API."""

import json
import math
import os
from pathlib import Path
import sqlite3
from datetime import datetime

import time

import cutcell
import records
import safe_arm_link
from flask import Flask, Response, abort, g, render_template, request, send_from_directory
from werkzeug.exceptions import HTTPException


LINE_STATUSES = ("waiting", "running", "completed", "failed", "aborted")
PLAN_PIECES_MAX = 400   # 주문(시공 계획): 장 수 제한은 없음(12-17). 잘못 보낸 요청만 막는 상한
PIECE_NAME_MAX = 40
BATCH_LINES_MAX = 100

# 작업 공간 = 15cm 정사각형 바닥 타일 (2026-12-14 시나리오 변경). 시작점은 지그 원점(화면 왼쪽 위 모서리)이다.
# 변수 이름은 DB 열(board_width_mm 등)과 맞추려고 그대로 둔다.
BOARD_WIDTH_MM = 150.0
BOARD_HEIGHT_MM = 150.0

MEMO_MAX = 500
NAME_MAX = 40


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


_blade = None
JOINT_STREAM_HZ = 20   # 로봇 상태 페이지 3D 그림 갱신 (관절 토픽은 약 110 Hz로 들어옴)


def blade():
    """칼날 방향 계산기(로봇 모델 파일을 한 번만 읽는다)."""
    global _blade
    if _blade is None:
        from blade_direction import BladeDirection
        _blade = BladeDirection()
    return _blade


# ── 조건별 비교 (12-16, 데이터 분석): 실제 재단(mode cut)으로 끝난 선만 센다. 공중 따라가기 기록은 뺀다. ──
DIRECTIONS = ["→", "↘", "↓", "↙", "←", "↖", "↑", "↗"]   # 화면 기준(Y 아래로 +), 45°씩, → = 0°


def line_direction(x1, y1, x2, y2):
    """화면 좌표 선의 방향 화살표 (8방향 중 가장 가까운 것)."""
    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
    return DIRECTIONS[round(angle / 45) % 8]


def compare_conditions(connection, lines, start, today):
    """① 방향별 성공률과 힘 ② 로봇 관통 판정과 사람 확인이 맞는 비율 (기간 = 데이터 분석 기간)."""
    finished = [line for line in lines if line["mode"] == "cut" and line["status"] in ("completed", "failed", "aborted")]
    forces = {}
    ids = [line["line_id"] for line in finished]
    for i in range(0, len(ids), 500):   # SQLite 변수 개수 제한
        chunk = ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        for row in connection.execute(
                f"""SELECT stroke_pk, max(lat_max) AS side_max, avg(abs(resist_mean)) AS along_mean
                    FROM stroke_passes WHERE stroke_pk IN ({marks}) GROUP BY stroke_pk""", chunk):
            forces[row["stroke_pk"]] = row
    groups = {name: {"dir": name, "tries": 0, "completed": 0, "failed": 0, "aborted": 0, "_side": [], "_along": []}
              for name in DIRECTIONS}
    for line in finished:
        group = groups[line_direction(line["x1_mm"], line["y1_mm"], line["x2_mm"], line["y2_mm"])]
        group["tries"] += 1
        group[line["status"]] += 1
        force = forces.get(line["line_id"])
        if force and force["side_max"] is not None:
            group["_side"].append(force["side_max"])
        if force and force["along_mean"] is not None:
            group["_along"].append(force["along_mean"])
    directions = []
    for name in DIRECTIONS:
        group = groups[name]
        side, along = group.pop("_side"), group.pop("_along")
        directions.append({**group, "success_rate": group["completed"] / group["tries"] if group["tries"] else None,
                           "side_max_mean_n": sum(side) / len(side) if side else None,
                           "along_mean_n": sum(along) / len(along) if along else None, "force_lines": len(side)})

    # 타일 하나 = 사람 확인 1개. 로봇 판정 = 그 타일의 마지막 완료 묶음 선이 모두 관통(1)이면 관통,
    # 하나라도 0이면 덜 잘림, 판정 없는 선이 있으면 모름 (주문서 ③ 결과 창의 "로봇 관통 판정"과 같은 규칙)
    tiles = connection.execute(
        """SELECT p.order_id, p.sheet_no, p.through_checked AS human,
                  (SELECT CASE WHEN count(*) > 0 AND count(s.through_auto) = count(*) THEN min(s.through_auto) END
                   FROM strokes s WHERE s.batch_id = (SELECT max(batch_id) FROM cut_batches x WHERE x.order_id = p.order_id
                                                      AND x.sheet_no = p.sheet_no AND x.status = 'completed')) AS robot
           FROM parts p
           WHERE p.through_checked IS NOT NULL AND date(p.checked_at, '+9 hours') BETWEEN ? AND ?
           ORDER BY p.checked_at DESC""", (start, today)).fetchall()
    table = {"yes_yes": 0, "yes_no": 0, "no_yes": 0, "no_no": 0, "unknown": 0}   # 로봇_사람
    mismatches = []
    for tile in tiles:
        if tile["robot"] is None:
            table["unknown"] += 1
            continue
        key = ("yes" if tile["robot"] else "no") + "_" + ("yes" if tile["human"] else "no")
        table[key] += 1
        if key in ("yes_no", "no_yes"):
            mismatches.append({"order_id": tile["order_id"], "tile_no": tile["sheet_no"],
                               "robot": bool(tile["robot"]), "human": bool(tile["human"])})
    judged = table["yes_yes"] + table["yes_no"] + table["no_yes"] + table["no_no"]
    return {
        "cut_lines": len(finished),
        "materials": material_speeds(connection, ids),
        "blade": blade_wear(connection),
        "mat_z": mat_heights(connection, ids),
        "map": [{"line": [line["x1_mm"], line["y1_mm"], line["x2_mm"], line["y2_mm"]], "status": line["status"],
                 "line_id": line["line_id"]} for line in finished[:300]],
        "directions": directions,
        "through": {**table, "judged": judged,
                    "agreement": (table["yes_yes"] + table["no_no"]) / judged if judged else None,
                    "mismatches": mismatches[:50]},
    }


def _chunks(ids, size=500):
    for i in range(0, len(ids), size):
        chunk = ids[i:i + size]
        yield chunk, ",".join("?" * len(chunk))


def _avg(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def material_speeds(connection, ids):
    """소재 · 설정 속도 · 패스 수 묶음마다: 성공률, 관통률, 실제 끌기 속도, 시간, 힘, 사람 결과(품질 · 밀림)."""
    strokes, speeds, forces = {}, {}, {}
    for chunk, marks in _chunks(ids):
        for row in connection.execute(
                f"""SELECT stroke_pk, batch_id, order_id, sheet_no, status, material_key, cut_speed_mm_s, planned_passes,
                           through_auto, actual_time_s, est_time_s FROM strokes WHERE stroke_pk IN ({marks})""", chunk):
            strokes[row["stroke_pk"]] = row
        # 실제 끌기 속도 = 그 패스에서 끈 거리(force_samples dist_mm 최대) ÷ 그 패스 끌기 시간(stroke_passes duration_s)
        for row in connection.execute(
                f"""SELECT f.stroke_pk, f.pass_no, max(f.dist_mm) AS dist, p.duration_s
                    FROM force_samples f JOIN stroke_passes p ON p.stroke_pk = f.stroke_pk AND p.pass_no = f.pass_no
                    WHERE f.stroke_pk IN ({marks}) AND f.phase = 'cut' AND f.dist_mm IS NOT NULL
                    GROUP BY f.stroke_pk, f.pass_no""", chunk):
            if row["dist"] and row["duration_s"]:
                speeds.setdefault(row["stroke_pk"], []).append(row["dist"] / row["duration_s"])
        for row in connection.execute(
                f"""SELECT stroke_pk, avg(abs(resist_mean)) AS along, max(lat_max) AS side
                    FROM stroke_passes WHERE stroke_pk IN ({marks}) GROUP BY stroke_pk""", chunk):
            forces[row["stroke_pk"]] = row
    groups = {}
    for pk, st in strokes.items():
        key = (st["material_key"] or "모름", st["cut_speed_mm_s"], st["planned_passes"])
        g = groups.setdefault(key, {"tries": 0, "completed": 0, "through": [], "speed": [], "time": [], "est": [],
                                    "along": [], "side": [], "tiles": set()})
        g["tries"] += 1
        g["completed"] += st["status"] == "completed"
        if st["through_auto"] is not None:
            g["through"].append(st["through_auto"])
        g["speed"] += speeds.get(pk, [])
        if st["status"] == "completed" and st["actual_time_s"]:
            g["time"].append(st["actual_time_s"])
            if st["est_time_s"]:
                g["est"].append(st["actual_time_s"] / st["est_time_s"])
        if pk in forces:
            g["along"].append(forces[pk]["along"])
            g["side"].append(forces[pk]["side"])
        if st["order_id"] and st["sheet_no"]:
            g["tiles"].add((st["order_id"], st["sheet_no"], st["batch_id"]))
    out = []
    for (material, speed, passes), g in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0, kv[0][2] or 0)):
        # 사람 결과: 이 묶음 선이 들어 있는 타일 중, 그 타일의 마지막 완료 묶음이 이 묶음인 것만
        quality, slip, tile_times = [], [], []
        for order_id, sheet_no, batch_id in g["tiles"]:
            last = connection.execute(
                "SELECT max(batch_id) FROM cut_batches WHERE order_id = ? AND sheet_no = ? AND status = 'completed'",
                (order_id, sheet_no)).fetchone()[0]
            if last != batch_id:
                continue
            part = connection.execute("SELECT quality_score, slip FROM parts WHERE order_id = ? AND sheet_no = ? AND checked_at IS NOT NULL",
                                      (order_id, sheet_no)).fetchone()
            if part:
                quality.append(part["quality_score"])
                slip.append(part["slip"])
            tile_times.append(connection.execute("SELECT sum(actual_time_s) FROM strokes WHERE batch_id = ?", (batch_id,)).fetchone()[0])
        out.append({
            "material": material, "cut_speed_mm_s": speed, "passes": passes, "tries": g["tries"], "completed": g["completed"],
            "success_rate": g["completed"] / g["tries"] if g["tries"] else None,
            "through_rate": _avg(g["through"]), "through_n": len(g["through"]),
            "real_speed_mm_s": _avg(g["speed"]), "speed_n": len(g["speed"]),
            "line_time_s": _avg(g["time"]), "time_vs_est": _avg(g["est"]), "tile_time_s": _avg(tile_times),
            "along_n": _avg(g["along"]), "side_max_n": _avg(g["side"]),
            "quality": _avg(quality), "slip_rate": _avg(slip), "checked_tiles": len(quality),
        })
    return out


# 칼날이 판 · 매트에 닿아 끈 거리(mm): 선마다 패스별 끌기(phase cut) 구간에서 시작점부터 간 거리의 최대를 더한다.
# 시작 앞 · 끝 뒤 연장 포함, 멈춘 패스는 멈춘 곳까지. 힘 기록(CSV)이 없는 선은 0 (사용자 결정 12-16: 끈 거리만 셈).
DRAGGED_MM_SQL = """COALESCE((SELECT sum(d) FROM (SELECT max(f.dist_mm) AS d FROM force_samples f
                     WHERE f.stroke_pk = s.stroke_pk AND f.phase = 'cut' AND f.dist_mm IS NOT NULL GROUP BY f.pass_no)), 0)"""


def blade_wear(connection):
    """칼날 사용량 vs 끄는 힘: 전체 기간 실제 재단 선을 시간순으로 쌓은 끈 거리(DRAGGED_MM_SQL)와 그 선의 끄는 힘 평균.
    칼 교체 기록이 DB에 없어 처음부터 누적한다(교체 완료는 화면만, 사용자 결정 12-16)."""
    rows = connection.execute(
        f"""SELECT s.stroke_pk, {DRAGGED_MM_SQL} AS dragged_mm, COALESCE(s.started_at, s.created_at) AS at, s.material_key,
                  (SELECT avg(abs(p.resist_mean)) FROM stroke_passes p WHERE p.stroke_pk = s.stroke_pk) AS along
           FROM strokes s WHERE s.mode = 'cut' AND s.status IN ('completed', 'failed', 'aborted')
           ORDER BY at, s.stroke_pk""").fetchall()
    total, points = 0.0, []
    for row in rows:
        if row["along"] is not None:
            points.append({"line_id": row["stroke_pk"], "used_m": total / 1000, "along_n": row["along"],
                           "material": row["material_key"], "at": row["at"]})
        total += row["dragged_mm"] or 0
    slope = None
    if len(points) >= 5:   # 최소제곱 직선: 1 m 더 쓸 때 끄는 힘이 몇 N 변하나
        xs, ys = [p["used_m"] for p in points], [p["along_n"] for p in points]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx > 0:
            slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return {"total_m": total / 1000, "points": points[-500:], "slope_n_per_m": slope, "lines": len(rows)}


def mat_heights(connection, ids):
    """매트 접촉 높이 추이: 기간 안 선 중 접촉으로 새로 찾은 값(앞 선 값 다시 쓴 것은 뺌)."""
    points = []
    for chunk, marks in _chunks(ids):
        points += [dict(row) for row in connection.execute(
            f"""SELECT stroke_pk AS line_id, mat_z_mm, COALESCE(started_at, created_at) AS at FROM strokes
                WHERE stroke_pk IN ({marks}) AND mat_z_mm IS NOT NULL AND COALESCE(mat_z_reused, 0) = 0""", chunk)]
    points.sort(key=lambda p: (p["at"], p["line_id"]))
    zs = [p["mat_z_mm"] for p in points]
    mean = sum(zs) / len(zs) if zs else None
    return {"points": points[-500:], "min": min(zs) if zs else None, "max": max(zs) if zs else None, "mean": mean,
            "sd": (sum((z - mean) ** 2 for z in zs) / len(zs)) ** 0.5 if len(zs) >= 2 else None}


def create_app():
    app = Flask(__name__)
    from safe_arm_link import bp as safe_arm_bp   # 대기열의 선을 safe_arm line_cut.py로 넘김 (실제 재단)
    from cutcell_api import bp as cutcell_bp     # 개발자 페이지 재단셀 화면 (읽기 전용)
    app.register_blueprint(safe_arm_bp)
    app.register_blueprint(cutcell_bp)
    from robot_logs import bp as robot_logs_bp   # 로봇 실행 로그 받기 · 작업 기록 (12-18, 웹 실행 · 직접 실행 모두)
    app.register_blueprint(robot_logs_bp)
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
        relaxed = cutcell.relax_order_checks(database(), db_path.parent / "backups")
        if relaxed:
            print(f"[db] 주문 장 수 규칙 넓힘(시공 계획, 12-17): {relaxed}")
        if cutcell.needs_migration(database()):   # 12-15 구조 → 재단셀 구조 (12-16, 사용자 결정), 백업 후 옮김
            moved = cutcell.migrate_old(database(), schema.read_text(encoding="utf-8"), db_path.parent / "backups")
            print(f"[db] 재단셀 구조로 옮김: {moved}")
        else:
            database().executescript(schema.read_text(encoding="utf-8"))
        cutcell.add_new_columns(database())
        try:   # 12-18: 아직 웹 표로 옮기지 않은 로봇 직접 실행 기록(서버가 꺼져 있을 때 받은 것 · 이 기능 전 기록)
            import robot_logs
            with database() as connection:
                robot_logs.mirror_all(connection)
        except Exception as error:
            print(f"[robot_logs] 직접 실행 기록 옮기기 실패: {error!r}", file=sys.stderr)
        cutcell.sync_materials(database())
        import records
        records.fail_unfinished(str(db_path))   # 전에 "작업 중"이던 선은 결과를 모름 → 실패

    # 로봇 알람·연결 끊김(robot_monitor가 ROS 토픽으로 받음) → events 표. 재단 중이면 그 선 번호도 같이.
    def log_robot_event(kind, reason, detail):
        import records
        from safe_arm_link import current_line_id
        records.add_event(str(db_path), "ros", kind, reason=reason, stroke_pk=current_line_id(), detail=detail)

    from robot_monitor import monitor as robot
    robot.on_event = log_robot_event
    robot.local_busy = safe_arm_link.is_running   # 12-18: 이 웹이 띄운 작업이 돌면 모니터 읽기를 줄인다

    @app.errorhandler(HTTPException)
    def json_error(error):
        response = error.get_response()
        response.set_data(app.json.dumps({"error": error.description}))
        response.content_type = "application/json"
        return response

    @app.get("/")
    @app.get("/hmi")
    def hmi_page():
        from safe_arm_link import AIR_ONLY_WORK_PAGE, AIR_HEIGHT_MM
        return render_template("hmi.html", air_only=AIR_ONLY_WORK_PAGE, air_height=f"{AIR_HEIGHT_MM:g}")

    @app.get("/analysis")
    def analysis_page():
        # 개발자 페이지 (노트북): 조그 · 시스템. 예전 작업 분석 화면을 대체했다(2026-12-14, 사용자 결정).
        return render_template("dev.html")

    @app.get("/api/materials")
    def material_list():
        """소재 표 (폼보드·데코타일). in_script = safe_arm materials.py에 값이 있어 재단할 수 있는지."""
        materials, _, _ = cutcell.read_values()
        script = materials.get("MATERIALS", {})
        rows = database().execute("SELECT * FROM materials ORDER BY rowid").fetchall()
        return {"materials": [{**dict(row), "in_script": row["material_key"] in script,
                               "passes": script.get(row["material_key"], {}).get("passes")} for row in rows],
                "current": materials.get("CURRENT")}

    @app.post("/api/batches")
    def create_batch():
        """HMI 작업 페이지 "작업 시작": 대기열을 묶음 1개 + 절단선 N개로 저장하고 선 번호(stroke_pk)를 돌려준다.
        받는 값: {lines: [{x1, y1, x2, y2}, ...], material_key?} (화면 좌표 mm). 소재를 안 보내면 materials.py CURRENT(12-18부터 화면에서 고름)."""
        data = request.get_json(silent=True)
        lines = data.get("lines") if isinstance(data, dict) else None
        material = data.get("material_key") if isinstance(data, dict) else None
        if material is not None:
            if not isinstance(material, str) or database().execute(
                    "SELECT 1 FROM materials WHERE material_key = ?", (material,)).fetchone() is None:
                abort(400, description="없는 소재예요.")
            if material not in cutcell.read_values()[0].get("MATERIALS", {}):
                abort(400, description=f"{material}은(는) 아직 재단 값(materials.py)이 없어서 시작하지 않았어요.")
        if not isinstance(lines, list) or not 1 <= len(lines) <= BATCH_LINES_MAX:
            abort(400, description=f"선을 1~{BATCH_LINES_MAX}개 보내야 해요.")
        if safe_arm_link.is_running():   # 겹쳐 만든 묶음이 지금 묶음의 상태를 가리지 않게
            abort(409, description="로봇이 이미 작업 중이에요.")
        points, script_values = [], cutcell.read_values()
        for number, line in enumerate(lines, 1):
            if not isinstance(line, dict) or set(line) - {"x1", "y1", "x2", "y2"} or len(line) != 4:
                abort(400, description=f"{number}번 선: x1, y1, x2, y2만 보내야 해요.")
            x1, y1, x2, y2 = (coord_value(line[key], f"{number}번 선 {key}") for key in ("x1", "y1", "x2", "y2"))
            if (x1, y1) == (x2, y2):
                abort(400, description=f"{number}번 선: 두 점이 같아요.")
            if safe_arm_link.blocked_diagonal(x1, y1, x2, y2):
                abort(400, description=f"{number}번 선: {safe_arm_link.DIAGONAL_MESSAGE}")
            points.append((x1, y1, x2, y2))
        try:   # 12-18 지그 판단(팀원 방식, 로봇 jig_check): 못 자르는 선만 거부, 아주 짧은 선은 건너뜀. 화면이 대기열 순서로 맞춰 보므로 순서는 안 바꿈
            _, jig_notes, skips = safe_arm_link.jig_plan(points, material or script_values[0].get("CURRENT"), script_values, reorder=False)
        except ValueError as error:
            abort(400, description=str(error))
        with database() as connection:
            saved = save_batch(connection, points, material_key=material)
            mark_skipped(connection, saved, skips)
            return {**saved, "jig_notes": jig_notes, "skipped": [why for _, why in skips]}, 201

    def mark_skipped(connection, saved, skips):
        """건너뛸 선(지그 판단 skip)은 만들 때 바로 완료(건너뜀)로 남긴다. 실행할 때 로봇에 보내지 않음(safe_arm_link._work · _auto)"""
        for index, why in skips:
            line = saved["lines"][index]
            connection.execute("UPDATE strokes SET result = 'skipped' WHERE stroke_pk = ?", (line["line_id"],))
            records.finish_line(connection, line["line_id"], "completed", "건너뜀: " + why)
            line["skipped"] = why

    def save_batch(connection, points, order_id=None, sheet_no=None, material_key=None):
        """묶음 1개 + 절단선 N개 저장. 좌표는 지그 좌표 (x, −y)로, 계획 값(길이·패스·속도·예상 시간)을 같이 남긴다.
        돌려주는 선 좌표는 화면 좌표(로봇에 보낼 때 그대로 씀)."""
        batch_id = connection.execute(
            "INSERT INTO cut_batches (status, order_id, sheet_no, material_key) VALUES ('queued', ?, ?, ?)",
            (order_id, sheet_no, material_key)).lastrowid
        values = cutcell.read_values()
        saved = []
        for seq, (x1, y1, x2, y2) in enumerate(points, 1):
            plan = cutcell.plan_stroke(material_key, x1, y1, x2, y2, values=values)
            columns = ["batch_id", "order_id", "sheet_no", "seq", "part_id", "material_key", *plan]
            row = [batch_id, order_id, sheet_no, seq, f"T{sheet_no}" if sheet_no else None, material_key, *plan.values()]
            stroke_pk = connection.execute(
                f"INSERT INTO strokes ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", row).lastrowid
            saved.append({"line_id": stroke_pk, "seq": seq, "x1": x1, "y1": y1, "x2": x2, "y2": y2})
        return {"batch_id": batch_id, "lines": saved}

    @app.post("/api/orders")
    def create_order():
        """주문서 "확인": 시공 계획에서 보낸 조각만 받는다(모양 A~G 무작위 주문은 12-17 사용자 결정으로 폐기)."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or "pieces" not in data:
            abort(400, description="시공 계획에서 보낸 조각(pieces)만 주문할 수 있어요.")
        return create_plan_order(data)

    def create_plan_order(data):
        """시공 계획 페이지에서 넘어온 주문: {pieces: [{name, cuts: [{from, to}]}], material_key, note}.
        조각 하나 = 타일 1장(qty 1), 선 = 그 조각의 재단선(150×150 화면 좌표). 장 수 제한 없음(사용자 결정 12-17)."""
        pieces = data.get("pieces")
        if not isinstance(pieces, list) or not 1 <= len(pieces) <= PLAN_PIECES_MAX:
            abort(400, description=f"조각을 1~{PLAN_PIECES_MAX}개 보내야 해요.")
        names, items = set(), []
        for number, piece in enumerate(pieces, 1):
            name = piece.get("name") if isinstance(piece, dict) else None
            cuts = piece.get("cuts") if isinstance(piece, dict) else None
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= PIECE_NAME_MAX:
                abort(400, description=f"{number}번 조각: 이름이 없거나 너무 길어요.")
            name = name.strip()
            if name in names:
                abort(400, description=f"{number}번 조각: 이름 {name}이 겹쳐요.")
            names.add(name)
            if not isinstance(cuts, list) or not 1 <= len(cuts) <= BATCH_LINES_MAX:
                abort(400, description=f"{name}: 선이 1~{BATCH_LINES_MAX}개여야 해요.")
            clean = []
            for cut in cuts:
                try:
                    a, b = cut["from"], cut["to"]
                    points = [coord_value(v, f"{name} 선 좌표") for v in (a[0], a[1], b[0], b[1])]
                    if len(a) != 2 or len(b) != 2:
                        raise ValueError
                except (TypeError, KeyError, IndexError, ValueError):
                    abort(400, description=f"{name}: 선은 {{from: [x, y], to: [x, y]}}여야 해요.")
                if points[:2] == points[2:]:
                    abort(400, description=f"{name}: 두 점이 같은 선이 있어요.")
                clean.append({"from": points[:2], "to": points[2:]})
            items.append((name, clean))
        material = data.get("material_key")
        connection = database()
        if not isinstance(material, str) or connection.execute(
                "SELECT 1 FROM materials WHERE material_key = ?", (material,)).fetchone() is None:
            abort(400, description="소재를 골라야 해요(폼보드 또는 데코타일).")
        note = data.get("note")
        note = note.strip()[:200] if isinstance(note, str) and note.strip() else None
        with connection:
            order_id = connection.execute("INSERT INTO orders (total_tiles, material_key, note) VALUES (?, ?, ?)",
                                          (len(items), material, note)).lastrowid
            for item_no, (name, cuts) in enumerate(items, 1):
                connection.execute(
                    "INSERT INTO order_items (order_id, item_no, name, qty, cuts_json) VALUES (?, ?, ?, 1, ?)",
                    (order_id, item_no, name, json.dumps(cuts)))
            cutcell.make_sheets(connection, order_id)
            row = connection.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        import threading
        threading.Thread(target=fill_paths_safely, args=(order_id,), daemon=True).start()
        return dict(row), 201

    def fill_paths_safely(order_id):
        try:
            cutcell.fill_paths(str(db_path), order_id)
        except Exception as error:   # 계산 실패가 주문을 막지 않게
            print(f"[order.py] #{order_id} 경로 비교 실패: {error}")

    @app.get("/api/orders/<int:order_id>")
    def order_detail(order_id):
        connection = database()
        row = connection.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if row is None:
            abort(404, description=f"#{order_id} 주문이 없어요.")
        items = connection.execute("SELECT item_no, name, qty FROM order_items WHERE order_id = ? ORDER BY item_no",
                                   (order_id,)).fetchall()
        return {**dict(row), "items": [dict(item) for item in items], "tiles": order_tiles(connection, order_id)}

    def order_tiles(connection, order_id):
        """판(타일)마다 상태: 그 판의 마지막 묶음 상태. 묶음이 없으면 waiting.
        묶음을 만들었는데 서버가 실행하고 있지 않으면(시작 직전에 화면을 닫음 등) incomplete.
        result = 사람이 넣은 결과(관통·품질·밀림·메모), 없으면 None."""
        running_batch = safe_arm_link.running_batch()
        last = {row["sheet_no"]: row for row in connection.execute(
            "SELECT batch_id, sheet_no, status FROM cut_batches WHERE order_id = ? ORDER BY batch_id", (order_id,))}
        parts = {row["sheet_no"]: row for row in connection.execute(
            "SELECT sheet_no, through_checked, quality_score, slip, inspector, checked_at, note FROM parts WHERE order_id = ?",
            (order_id,))}
        # 자동값(읽기 전용): 마지막 완료 묶음의 도착 오차 최대, 방향 오차 최대(절댓값), 로봇 관통 판정(선 모두 1이어야 1,
        # 판정 없는 선이 하나라도 있으면 None — 옛 스크립트), 패스 합
        auto = {row["sheet_no"]: {"arrive_err_mm": row["arrive"], "dir_err_deg": row["dir_err"], "through_auto": row["through"],
                                  "passes_done": row["passes"]}
                for row in connection.execute(
                    """SELECT b.sheet_no, max(s.arrive_err_mm) AS arrive, max(abs(s.dir_err_deg)) AS dir_err,
                              CASE WHEN count(s.through_auto) = count(*) THEN min(s.through_auto) END AS through,
                              sum(s.passes_done) AS passes
                       FROM cut_batches b JOIN strokes s USING (batch_id)
                       WHERE b.order_id = ? AND b.status = 'completed'
                         AND b.batch_id = (SELECT max(batch_id) FROM cut_batches x WHERE x.order_id = b.order_id
                                           AND x.sheet_no = b.sheet_no AND x.status = 'completed')
                       GROUP BY b.sheet_no""", (order_id,))}
        tiles = []
        for sheet_no, (_item, tile_type, cuts, _copy) in enumerate(cutcell.order_sequence(connection, order_id), 1):
            status = last[sheet_no]["status"] if sheet_no in last else "waiting"
            if status in ("queued", "running"):
                status = "running" if last[sheet_no]["batch_id"] == running_batch else "incomplete"
            part = parts.get(sheet_no)
            result = dict(part) if part and part["checked_at"] else None
            if result:
                result.pop("sheet_no")
            tiles.append({"tile_no": sheet_no, "tile_type": tile_type, "status": status, "result": result,
                          "auto": auto.get(sheet_no), "cuts": cuts})   # cuts: 주문 당시 선 (시공 계획 조각 그림용, 12-17)
        return tiles

    @app.get("/api/orders")
    def order_recent():
        """주문서 ①의 "지난 주문 열기" 목록 (12-18): 최근 30개, 타일 수 · 끝난 타일 수 · 마지막이 실패한 타일 수 · 조각 이름."""
        connection = database()
        rows = connection.execute("SELECT order_id, created_at, status, material_key, note, total_tiles FROM orders "
                                  "ORDER BY order_id DESC LIMIT 30").fetchall()
        out = []
        for row in rows:
            last = {r["sheet_no"]: r["status"] for r in connection.execute(
                "SELECT sheet_no, status FROM cut_batches WHERE order_id = ? ORDER BY batch_id", (row["order_id"],))}
            names = [r["name"] for r in connection.execute(
                "SELECT name FROM order_items WHERE order_id = ? ORDER BY item_no", (row["order_id"],))]
            out.append({**dict(row), "done": sum(1 for v in last.values() if v == "completed"),
                        "last_failed": sum(1 for v in last.values() if v in ("failed", "aborted")), "tile_types": names})
        return {"orders": out}

    def order_running(connection, order_id):
        batch = safe_arm_link.running_batch()
        return batch is not None and connection.execute(
            "SELECT 1 FROM cut_batches WHERE batch_id = ? AND order_id = ?", (batch, order_id)).fetchone() is not None

    @app.delete("/api/orders/<int:order_id>")
    def order_delete(order_id):
        """주문 지우기 (12-18): 주문 · 품목 · 판 · 사람 결과를 지운다. 이미 자른 기록(묶음 · 선 · 힘)은 남기고 주문 번호만 뗀다.
        로봇이 이 주문 타일을 자르는 중이면 409."""
        connection = database()
        if connection.execute("SELECT 1 FROM orders WHERE order_id = ?", (order_id,)).fetchone() is None:
            abort(404, description=f"#{order_id} 주문이 없어요.")
        if order_running(connection, order_id):
            abort(409, description=f"#{order_id} 주문 타일을 자르는 중이라 지울 수 없어요. 끝난 뒤에 지우세요.")
        with connection:
            connection.execute("UPDATE strokes SET order_id = NULL WHERE order_id = ?", (order_id,))
            connection.execute("UPDATE cut_batches SET order_id = NULL WHERE order_id = ?", (order_id,))
            connection.execute("DELETE FROM orders WHERE order_id = ?", (order_id,))   # 품목 · 판 · 결과는 CASCADE
        return {"deleted": order_id}

    @app.delete("/api/orders/<int:order_id>/tiles/<int:tile_no>")
    def order_tile_delete(order_id, tile_no):
        """주문에서 타일 1장 빼기 (12-18): 그 타일과 뒤 타일이 아직 한 번도 시작 안 했을 때만(뒤 번호가 당겨지므로).
        마지막 남은 1장은 못 뺌(주문 지우기를 쓰세요)."""
        connection = database()
        row = connection.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if row is None:
            abort(404, description=f"#{order_id} 주문이 없어요.")
        sequence = cutcell.order_sequence(connection, order_id)
        if not 1 <= tile_no <= len(sequence):
            abort(400, description=f"타일 번호는 1~{len(sequence)}이어야 해요.")
        if len(sequence) == 1:
            abort(409, description="마지막 1장은 뺄 수 없어요. 주문을 지우세요.")
        started = connection.execute("SELECT min(sheet_no) FROM cut_batches WHERE order_id = ? AND sheet_no >= ?",
                                     (order_id, tile_no)).fetchone()[0]
        if started is not None:
            abort(409, description=f"{started}번 타일을 이미 시작해서 {tile_no}번 타일은 뺄 수 없어요(뒤 번호가 바뀌어요).")
        if order_running(connection, order_id):
            abort(409, description="이 주문을 자르는 중이에요. 끝난 뒤에 빼세요.")
        item_no = sequence[tile_no - 1][0]
        with connection:
            connection.execute("DELETE FROM sheets WHERE order_id = ? AND sheet_no >= ?", (order_id, tile_no))   # 결과(parts)는 CASCADE
            qty = connection.execute("SELECT qty FROM order_items WHERE order_id = ? AND item_no = ?", (order_id, item_no)).fetchone()[0]
            if qty > 1:
                connection.execute("UPDATE order_items SET qty = qty - 1 WHERE order_id = ? AND item_no = ?", (order_id, item_no))
            else:
                connection.execute("DELETE FROM order_items WHERE order_id = ? AND item_no = ?", (order_id, item_no))
                for later in [r[0] for r in connection.execute(
                        "SELECT item_no FROM order_items WHERE order_id = ? AND item_no > ? ORDER BY item_no", (order_id, item_no))]:
                    connection.execute("UPDATE order_items SET item_no = ? WHERE order_id = ? AND item_no = ?", (later - 1, order_id, later))
            connection.execute("UPDATE orders SET total_tiles = total_tiles - 1, path_json = NULL WHERE order_id = ?", (order_id,))
            cutcell.make_sheets(connection, order_id, from_sheet=tile_no)
        import threading
        threading.Thread(target=fill_paths_safely, args=(order_id,), daemon=True).start()
        return order_detail(order_id)

    @app.post("/api/orders/<int:order_id>/tiles/<int:tile_no>/start")
    def start_order_tile(order_id, tile_no):
        """주문서 ③ "작업 시작": 그 판(타일) 조각의 선(주문 당시 저장한 선)을 묶음 1개로 저장하고 선 번호를 돌려준다.
        이어서 화면이 POST /api/robot/run {batch_id}로 실행한다(작업 페이지와 같은 길). 소재 = 주문 소재."""
        if safe_arm_link.is_running():   # 겹쳐 만든 묶음이 지금 묶음의 상태를 가리지 않게
            abort(409, description="로봇이 이미 작업 중이에요.")
        with database() as connection:
            row = connection.execute("SELECT status, material_key FROM orders WHERE order_id = ?", (order_id,)).fetchone()
            if row is None:
                abort(404, description=f"#{order_id} 주문이 없어요.")
            if row["material_key"] is None:
                abort(409, description=f"#{order_id} 주문은 소재가 정해지지 않아(12-16 이전 주문) 재단할 수 없어요.")
            sequence = cutcell.order_sequence(connection, order_id)
            if not 1 <= tile_no <= len(sequence):
                abort(400, description=f"타일 번호는 1~{len(sequence)}이어야 해요.")
            done = connection.execute("SELECT 1 FROM cut_batches WHERE order_id = ? AND sheet_no = ? AND status = 'completed'",
                                      (order_id, tile_no)).fetchone()
            if done:
                abort(409, description=f"{tile_no}번 타일은 이미 끝났어요.")
            _item, tile_type, cuts, _copy = sequence[tile_no - 1]
            points = [(*cut["from"], *cut["to"]) for cut in cuts]
            script_values = cutcell.read_values()
            try:   # 12-18 지그 판단(팀원 방식): 못 자르는 선은 거부, 아주 짧은 선은 건너뜀, 첫 선 바꾸기(로봇 자동 공정과 같은 순서)
                points, jig_notes, skips = safe_arm_link.jig_plan(points, row["material_key"], script_values)
            except ValueError as error:
                abort(409, description=f"{tile_no}번 타일: {error}")
            if any(safe_arm_link.blocked_diagonal(*p) for p in points):
                abort(409, description=f"{tile_no}번 타일({tile_type} 모양): {safe_arm_link.DIAGONAL_MESSAGE}")
            saved = save_batch(connection, points, order_id, tile_no, row["material_key"])
            mark_skipped(connection, saved, skips)
            connection.execute("UPDATE orders SET status = 'running' WHERE order_id = ? AND status = 'planned'", (order_id,))
        return {**saved, "tile_no": tile_no, "tile_type": tile_type, "jig_notes": jig_notes, "skipped": [why for _, why in skips]}, 201

    @app.put("/api/orders/<int:order_id>/tiles/<int:tile_no>/result")
    def save_tile_result(order_id, tile_no):
        """사람 결과 입력(타일 1장마다, 12-16 사용자 결정): {through_checked: bool, quality_score: 1~5, slip: bool,
        inspector?: 글자, note?: 글자}. 그 타일 재단이 끝난(완료) 뒤에만. 다시 보내면 고친다."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) - {"through_checked", "quality_score", "slip", "inspector", "note"}:
            abort(400, description="through_checked, quality_score, slip, inspector, note만 보낼 수 있어요.")
        if type(data.get("through_checked")) is not bool or type(data.get("slip")) is not bool:
            abort(400, description="관통 여부와 밀림 여부는 예/아니오로 골라야 해요.")
        score = data.get("quality_score")
        if type(score) is not int or not 1 <= score <= 5:
            abort(400, description="품질 점수는 1~5 중 하나를 골라야 해요.")
        texts = {}
        for key, limit in (("inspector", NAME_MAX), ("note", MEMO_MAX)):
            value = data.get(key)
            if value is not None and not isinstance(value, str):
                abort(400, description=f"{key}는 글자여야 해요.")
            value = (value or "").strip() or None
            if value and len(value) > limit:
                abort(400, description=f"{'확인자' if key == 'inspector' else '메모'}는 {limit}자까지 쓸 수 있어요.")
            texts[key] = value
        with database() as connection:
            part = connection.execute("SELECT 1 FROM parts WHERE order_id = ? AND sheet_no = ?", (order_id, tile_no)).fetchone()
            if part is None:
                abort(404, description=f"#{order_id} 주문의 {tile_no}번 타일이 없어요.")
            done = connection.execute("SELECT 1 FROM cut_batches WHERE order_id = ? AND sheet_no = ? AND status = 'completed'",
                                      (order_id, tile_no)).fetchone()
            if not done:
                abort(409, description=f"{tile_no}번 타일은 재단이 끝난 뒤에 결과를 넣을 수 있어요.")
            connection.execute(
                """UPDATE parts SET through_checked = ?, quality_score = ?, slip = ?, inspector = ?, note = ?,
                       checked_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE order_id = ? AND sheet_no = ?""",
                (int(data["through_checked"]), score, int(data["slip"]), texts["inspector"], texts["note"], order_id, tile_no))
            saved = connection.execute("SELECT through_checked, quality_score, slip, inspector, checked_at, note FROM parts "
                                       "WHERE order_id = ? AND sheet_no = ?", (order_id, tile_no)).fetchone()
        return dict(saved)

    @app.get("/api/hmi/config")
    def hmi_config():
        return {"board_width_mm": BOARD_WIDTH_MM, "board_height_mm": BOARD_HEIGHT_MM}

    # 로봇 연결 상태는 버튼 없이 자동: 관절값 신호를 최근 ROBOT_SIGNAL_MAX_AGE_S초 안에 받았으면 연결됨.
    # 신호를 받는다는 뜻일 뿐, 웹이 로봇을 움직일 수 있다는 뜻은 아니다.
    @app.get("/api/status")
    def robot_status():
        return {"robot_connected": safe_arm_link.robot_connected(), "stage": current_stage(),
                "kickback_lock": safe_arm_link.kickback_lock(), "home_available": safe_arm_link.HOME_SCRIPT.is_file(),
                # 12-18: 로봇 작업 중인지, 이 웹이 띄우지 않은 작업(다른 PC · 터미널)이 도는지 → 화면이 시작 버튼을 끄고 이유를 보여 줌
                "busy": robot.busy(), "task_nodes": list(robot.task_nodes), "other_task": safe_arm_link.other_task()}

    # 작업 페이지 아래 진행 막대(준비·재단·옮기기·완료·중단): 가장 최근 묶음 상태로 정한다.
    # 옮기기는 주문서 자동 공정(cutter/logic/auto_process.py)이 조각을 옮기는 동안만 켜진다(12-17).
    STAGE_OF_BATCH = {"queued": "cutting", "running": "cutting", "completed": "done", "failed": "aborted", "aborted": "aborted"}

    def current_stage():
        phase = safe_arm_link.job_phase()   # 홈 후퇴 중에는 앞 묶음 상태(중단)를 그대로 보여 준다
        if phase in ("supply", "cut", "move"):
            return {"supply": "ready", "cut": "cutting", "move": "moving"}[phase]
        row = database().execute(   # 웹이 실행한 묶음만 (로봇 직접 실행을 옮긴 묶음 origin direct는 빼고, 12-18)
            "SELECT status FROM cut_batches WHERE origin IS NULL ORDER BY batch_id DESC LIMIT 1").fetchone()
        return STAGE_OF_BATCH.get(row["status"], "ready") if row else "ready"

    @app.post("/api/gripper")
    def gripper():
        """그리퍼 열기·닫기 {action: "open" | "close", force} — 반대쪽 출력을 끄고 2/1을 켜 둔다(robot_monitor.gripper). 재단 중에도 허용(사용자 결정).
        12-18: 로봇 작업 중이면 쥔 칼 · 흡착판을 놓칠 수 있어 막지는 않고 한 번 더 확인 → force: true 없이 오면 409 busy_confirm"""
        body = request.get_json(silent=True)
        action = body.get("action") if isinstance(body, dict) else None
        if action not in ("open", "close"):
            abort(400, description="action은 open 또는 close여야 해요.")
        from robot_monitor import monitor
        if monitor.busy() and body.get("force") is not True:
            return {"error": "로봇 작업 중이에요. 지금 그리퍼를 바꾸면 쥔 공구를 놓칠 수 있어요.", "busy_confirm": True}, 409
        ok, why, busy = monitor.gripper(action)
        if busy:
            abort(409, description=why)
        if not ok:
            abort(503, description=why)
        return {"ok": True, "action": action}

    @app.get("/hmi/logs")
    def operator_logs():
        return render_template("hmi_logs.html")

    @app.get("/hmi/plan")
    def plan_page():
        """시공 계획: 팀원 TileCut 방 프리셋으로 타일 배치 · 재단 조각 → 주문서로 보내기 (12-17)."""
        return render_template("hmi_plan.html")

    @app.get("/hmi/order")
    def order_page():
        # 주문서: 시공 계획에서 보낸 조각 → 확인 → 주문서 → 기계 작업
        return render_template("hmi_order.html")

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

    # ── 개발자 페이지 > 데이터 분석 (읽기 전용 집계) ──
    @app.get("/api/analysis")
    def analysis_summary():
        """기간(today/7d/30d/all) 안의 선 결과 요약, 날짜별 결과, 실패·중단 원인과 목록, 주문별 진행.
        날짜는 한국 시간(UTC+9) 기준. 선의 날짜 = 시작 시각(없으면 만든 시각). 대기 중인 선은 세지 않는다."""
        period = request.args.get("period", "7d")
        days = {"today": 1, "7d": 7, "30d": 30, "all": None}
        if period not in days:
            abort(400, description="period는 today, 7d, 30d, all 중 하나예요.")
        connection = database()
        day_of = "date(COALESCE(l.started_at, l.created_at), '+9 hours')"
        today = connection.execute("SELECT date('now', '+9 hours')").fetchone()[0]
        if days[period] is None:
            first = connection.execute(f"SELECT MIN({day_of}) FROM strokes l WHERE l.status != 'waiting'").fetchone()[0]
            start = first or today
        else:
            start = connection.execute("SELECT date(?, ?)", (today, f"-{days[period] - 1} days")).fetchone()[0]
        lines = connection.execute(
            f"""SELECT l.stroke_pk AS line_id, l.batch_id, l.seq, l.status, l.message, l.start_x AS x1_mm, -l.start_y AS y1_mm,
                       l.end_x AS x2_mm, -l.end_y AS y2_mm, l.mode,
                       COALESCE(l.started_at, l.created_at) AS at, {day_of} AS day, b.order_id, b.sheet_no AS tile_no
                FROM strokes l JOIN cut_batches b ON b.batch_id = l.batch_id
                WHERE l.status != 'waiting' AND {day_of} BETWEEN ? AND ?
                ORDER BY at DESC, l.stroke_pk DESC""", (start, today)).fetchall()

        counts = {status: 0 for status in ("completed", "failed", "aborted", "running")}
        daily = {}
        day = start
        while day <= today:   # 빈 날도 0으로 채움
            daily[day] = {"completed": 0, "failed": 0, "aborted": 0}
            day = connection.execute("SELECT date(?, '+1 day')", (day,)).fetchone()[0]
        causes = {}
        for line in lines:
            counts[line["status"]] = counts.get(line["status"], 0) + 1
            if line["status"] in daily.get(line["day"], {}):
                daily[line["day"]][line["status"]] += 1
            if line["status"] in ("failed", "aborted"):
                message = line["message"] or "이유 없음"
                key = message.split(":", 1)[0] if message.startswith("종료 코드") else message   # 종료 코드별로 묶음
                cause = causes.setdefault(key, {"cause": key, "failed": 0, "aborted": 0})
                cause[line["status"]] += 1
        finished = counts["completed"] + counts["failed"] + counts["aborted"]

        tile_types = {}
        def tile_type(order_id, tile_no):
            if order_id not in tile_types:
                tile_types[order_id] = [name for _item, name, _cuts, _copy in cutcell.order_sequence(connection, order_id)]
            types = tile_types[order_id]
            return types[tile_no - 1] if tile_no and 0 < tile_no <= len(types) else None

        problems = [{
            "line_id": line["line_id"], "batch_id": line["batch_id"], "seq": line["seq"], "status": line["status"],
            "message": line["message"], "at": line["at"], "order_id": line["order_id"], "tile_no": line["tile_no"],
            "tile_type": tile_type(line["order_id"], line["tile_no"]) if line["order_id"] else None,
            "line": [line["x1_mm"], line["y1_mm"], line["x2_mm"], line["y2_mm"]],
        } for line in lines if line["status"] in ("failed", "aborted")][:100]

        orders = []
        shapes = {}
        for order in connection.execute(
                "SELECT order_id, created_at, total_tiles, status FROM orders "
                "WHERE date(created_at, '+9 hours') BETWEEN ? AND ? ORDER BY order_id DESC", (start, today)):
            batches = connection.execute("SELECT sheet_no AS tile_no, status FROM cut_batches WHERE order_id = ? ORDER BY batch_id",
                                         (order["order_id"],)).fetchall()
            done = {batch["tile_no"] for batch in batches if batch["status"] == "completed"}
            for batch in batches:
                name = tile_type(order["order_id"], batch["tile_no"])
                if name and batch["status"] in ("completed", "failed", "aborted"):
                    shape = shapes.setdefault(name, {"tile_type": name, "tries": 0, "completed": 0})
                    shape["tries"] += 1
                    shape["completed"] += batch["status"] == "completed"
            orders.append({**dict(order), "done_tiles": len(done), "tries": len(batches),
                           "problem_tries": sum(batch["status"] in ("failed", "aborted") for batch in batches)})
        estops = connection.execute(
            "SELECT COUNT(*) FROM events WHERE kind = 'estop_pressed' AND date(occurred_at, '+9 hours') BETWEEN ? AND ?",
            (start, today)).fetchone()[0]
        compare = compare_conditions(connection, lines, start, today)
        return {
            "period": period, "from": start, "to": today,
            "summary": {**counts, "finished": finished, "estops": estops,
                        "success_rate": counts["completed"] / finished if finished else None},
            "daily": [{"day": day, **values} for day, values in daily.items()],
            "causes": sorted(causes.values(), key=lambda c: -(c["failed"] + c["aborted"])),
            "problems": problems,
            "orders": orders,
            "shapes": [shapes[name] for name in sorted(shapes)],
            "compare": compare,
        }

    @app.get("/api/supplies")
    def supplies():
        """개발자 페이지 시스템 > 소모품: 칼날이 지금까지 끈 거리(mm)와 양면테이프 사용 횟수(타일). 교체 완료는 화면에서만 0으로(저장 안 함)."""
        connection = database()
        row = connection.execute(
            f"""SELECT COALESCE(sum({DRAGGED_MM_SQL}), 0) AS mm, count(*) AS lines,
                       sum(NOT EXISTS (SELECT 1 FROM force_samples f WHERE f.stroke_pk = s.stroke_pk)) AS no_record
                FROM strokes s WHERE s.mode = 'cut' AND s.status IN ('completed', 'failed', 'aborted') AND s.origin IS NULL""").fetchone()
        # (12-18) 로봇 직접 실행 기록(origin direct)은 아직 안 셈 — 넣을지 사용자에게 물어봄
        # 양면테이프 1회 = 칼이 판에 닿아 끈 선이 하나라도 있는 타일 1장. 주문서 ③은 같은 주문 · 타일을 다시 해도 1회,
        # 작업 페이지는 "작업 시작"(묶음)마다 1회. 움직이기 전에 멈춘 묶음은 안 셈 (사용자 결정 12-17)
        tape = connection.execute(
            """SELECT count(DISTINCT CASE WHEN b.order_id IS NOT NULL THEN 'o' || b.order_id || '-' || b.sheet_no
                                          ELSE 'b' || b.batch_id END)
               FROM cut_batches b
               WHERE b.origin IS NULL AND EXISTS (SELECT 1 FROM strokes s JOIN force_samples f ON f.stroke_pk = s.stroke_pk
                             WHERE s.batch_id = b.batch_id AND s.mode = 'cut' AND f.phase = 'cut' AND f.dist_mm > 0)""").fetchone()[0]
        return {"blade_dragged_mm": row["mm"], "cut_lines": row["lines"], "lines_without_force_record": row["no_record"] or 0,
                "tape_tiles": tape}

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
        where, params = ["origin IS NULL"], []   # HMI 로그 페이지: 웹이 실행한 선만 (로봇 직접 실행은 개발자 페이지에서, 12-18)
        if status:
            where.append("status = ?")
            params.append(status)
        if line_id is not None:
            if not 0 <= line_id <= 2**63 - 1:
                abort(400, description="번호가 올바르지 않아요.")
            where.append("stroke_pk = ?")
            params.append(line_id)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        connection = database()
        rows = connection.execute(
            "SELECT stroke_pk AS line_id, batch_id, seq, start_x AS x1_mm, -start_y AS y1_mm, end_x AS x2_mm, -end_y AS y2_mm, "
            "status, message, created_at, started_at, ended_at, mode, result "
            f"FROM strokes{clause} ORDER BY stroke_pk DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ).fetchall()
        total = connection.execute(f"SELECT count(*) FROM strokes{clause}", params).fetchone()[0]
        return {"lines": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}

    @app.post("/api/logs/reset")
    def reset_logs():
        """작업 기록 전체 삭제(묶음·절단선·패스·힘·이상·옮기기·이벤트, 사람 결과). 주문서·판·소재·보정값은 남긴다(주문 상태는 계획으로).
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
            deleted = connection.execute("SELECT count(*) FROM strokes").fetchone()[0]
            connection.execute("DELETE FROM events")
            connection.execute("UPDATE orders SET status = 'planned'")   # 타일 기록이 지워지니 주문도 계획 상태로
            connection.execute("UPDATE sheets SET actual_total_s = NULL")
            connection.execute("UPDATE parts SET through_checked = NULL, quality_score = NULL, slip = NULL, inspector = NULL, "
                               "checked_at = NULL, note = NULL")   # 지운 재단의 사람 결과도 같이
            connection.execute("DELETE FROM cut_batches")   # 절단선·패스·힘·이상·옮기기는 따라 지워진다(ON DELETE CASCADE)
            connection.execute("DELETE FROM sqlite_sequence WHERE name IN ('cut_batches', 'strokes', 'anomalies', 'transfers', 'events')")
        return {"deleted": deleted, "backup": backup_path.name}

    @app.post("/api/estop")
    def emergency_stop():
        """화면 비상정지: 로봇에 정지(move_stop) → 실행 중인 로봇 스크립트 끝내기 → 한 번 더 정지.
        스크립트를 끝내는 사이에 나간 동작 명령까지 멈추려고 정지를 두 번 보낸다. 물리 비상정지를 대신하지 않는다."""
        from robot_monitor import monitor
        from safe_arm_link import current_line_id, note_estop, stop_script
        import records
        note_estop()
        line_id = current_line_id()   # 끝내기 전에 어느 선이 돌고 있었는지 기억
        # 성공 여부는 마지막 정지 신호로 본다: 스크립트를 끝내는 사이에 나간 동작은 두 번째 신호만 멈출 수 있다(팀원 12-17)
        ok, error, script_stopped = False, "정지 신호 오류", False
        try:
            ok, error = monitor.move_stop()
            script_stopped = stop_script()   # 진행 중이던 선은 실행 스레드가 aborted로 기록한다
            if script_stopped:
                ok, error = monitor.move_stop()
        finally:
            safe_arm_link.note_stop_result(ok)
        records.add_event(app.config["DB_PATH"], "web", "estop_pressed", reason="operator",
                          success=ok, stroke_pk=line_id,
                          detail={"script_stopped": script_stopped, "error": error})
        if not ok:
            done = " 실행 중이던 로봇 스크립트는 끝냈어요." if script_stopped else ""
            abort(503, description=f"로봇에 정지 신호를 보내지 못했어요({error}).{done} 물리 비상정지 버튼을 누르세요.")
        return {"robot_stopped": True, "script_stopped": script_stopped}

    @app.get("/health")
    def health():
        database().execute("SELECT 1 FROM strokes LIMIT 1").fetchone()
        return {"status": "ok"}

    return app
