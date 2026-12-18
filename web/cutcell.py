"""재단셀 DB(팀원 설계안 12-16) 도우미: 옛 구조 옮기기, 소재 맞추기, 계획 값, 재단 결과 기록.

- 값 파일: safe_arm cutter/logic의 materials.py · params.py · positions.py (실행할 때마다 다시 읽음).
- 결과 기록: line_cut.py 표준 출력(로그)과 그 실행의 힘 로그 CSV(logs/linecut_날짜_pid.csv)를 읽어
  strokes(실제 열) · stroke_passes · force_samples · anomalies · sheets.actual_total_s를 채운다.
- 로봇은 부르지 않는다.
"""

import csv
import json
import math
import os
import re
import runpy
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path

SAFE_ARM = Path(os.environ.get("SAFE_ARM_DIR") or Path.home() / "ws_cobot_pjt/safe_arm")
LOGIC_DIR = SAFE_ARM / "arm/src/cutter/cutter/logic"
LOG_DIR = SAFE_ARM / "arm/src/cutter/logs"
TILE_MM = 150.0
PREP_S = 24.1   # 선당 준비 시간(접근·회전·하강·복귀), 팀원 설계안 실측 값 → 예상 시간 = 끌기 + 이 값

PASS_LINE = re.compile(r"^STAGE 패스 (\d+)/(\d+): (\S+?),")
DEPTH_IN_PASS = re.compile(r"윗면에서 (-?[\d.]+)mm")
ARRIVE_IN_PASS = re.compile(r"연장 끝점과 차이 (-?[\d.]+)mm")
MATERIAL_LINE = re.compile(r"^소재 (.+?): 두께 ([\d.]+)mm, (\d+)패스, 끌기 ([\d.]+)mm/s, 띄움 ([\d.]+)mm")
MAT_Z_LINE = re.compile(r"^MAT_Z (-?[\d.]+)( reused)?")
CSV_LINE = re.compile(r"^기록 (\S+\.csv)")
STOP_IN_FINAL = re.compile(r"중단 \(([^,)\s]+)")   # lift_failed = 재단은 끝났는데 마지막 상승만 실패 (팀원 12-16)
# 팀원 12-16 추가(8fc6e1b): 회전 직후 방향 오차(목표 − 실제, 도) 한 번, 재단 단계에 들어가면 로봇 관통 판정 한 번.
# 줄이 없으면(옛 스크립트, 움직이기 전 중단) None으로 둔다.
DIR_ERR_LINE = re.compile(r"^DIR_ERR (-?[\d.]+)")
# 팀원 db_log.py(12-17, safe_arm 9cd9c4d~): "  RLS 패스 n: 힘 F N, 깊이 d mm, 이번 k a, 추정 k b (기준 r, 차이 +c%[, 다른 소재일 수 있음 — 경고만])"
RLS_LINE = re.compile(r"^RLS 패스 (\d+): 힘 (-?[\d.]+)N, 깊이 (-?[\d.]+)mm, 이번 k (-?[\d.]+), 추정 k (-?[\d.]+)(?: \(기준 ([\d.]+), 차이 [+-]?\d+%(, 다른 소재일 수 있음)?)?")
THROUGH_LINE = re.compile(r"^THROUGH ([01])(?: \((.*)\))?")
ANOMALY_CODES = (2, 4)   # 2 = 재단 중 멈춤, 4 = 정지 신호 실패(위험). 3 = 밖에서 멈춤(움직이지 않음)은 실패로만
NUMBERS = ("t", "x", "y", "z", "a", "b", "c", "fx", "fy", "fz", "mx", "my", "mz", "f_along", "f_side")


def read_values():
    """(materials, params, positions) dict. 하나라도 못 읽으면 그 자리는 빈 dict."""
    out = []
    for name in ("materials", "params", "positions"):
        try:
            out.append(runpy.run_path(str(LOGIC_DIR / f"{name}.py")))
        except Exception:
            out.append({})
    return tuple(out)


# ── 옛 구조(12-15: orders·order_items·cut_lines·cut_runs·run_samples·cut_measurements) → 재단셀 구조 ──
OLD_TABLES = ("orders", "order_items", "cut_batches", "cut_lines", "cut_runs", "run_samples", "cut_measurements",
              "events", "transfers")
ORDER_STATUS = {"received": "planned", "running": "running", "completed": "done"}


# 표를 만든 뒤 추가한 열 (CREATE TABLE IF NOT EXISTS는 있는 표에 열을 안 붙임). (표, 열, 타입)
NEW_COLUMNS = [("strokes", "mat_clear_mm", "REAL"),   # 12-16: 마지막 패스 띄움 (Optuna "기록 먼저"에 필요)
               ("transfers", "batch_id", "INTEGER REFERENCES cut_batches(batch_id) ON DELETE CASCADE"),   # 12-18: 조각 옮기기 기록
               ("transfers", "piece_no", "INTEGER"), ("transfers", "piece_total", "INTEGER"),
               ("transfers", "robot_log_id", "INTEGER REFERENCES robot_logs(log_id) ON DELETE CASCADE"),   # 12-18: 직접 실행한 자동 공정 로그에서 읽은 조각
               ("transfers", "source", "TEXT"),   # web(웹 묶음) · direct(로봇에서 직접) — 비어 있으면 web
               ("robot_runs", "source", "TEXT"),
               # 12-18: 로봇에서 직접 실행한 재단도 웹 표로 옮김(robot_logs.mirror_*) → 기존 기록 · 분석 화면이 같이 읽음. NULL = HMI
               ("cut_batches", "origin", "TEXT"), ("cut_batches", "robot_host", "TEXT"), ("cut_batches", "robot_batch", "TEXT"),
               ("strokes", "origin", "TEXT"), ("strokes", "robot_run_id", "INTEGER"), ("strokes", "robot_log_id", "INTEGER")]   # 12-18: 로봇 cut_log.db 출처(web:묶음 · direct)


def add_new_columns(connection):
    for table, column, kind in NEW_COLUMNS:
        have = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        if column not in have:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    connection.commit()


# 12-17 (사용자 결정): 시공 계획 주문은 장 수 제한 없음 → DB 규칙을 넓힌다. SQLite는 CHECK를 못 바꿔서 표를 다시 만든다.
RELAXED_CHECKS = [("orders", "CHECK (total_tiles BETWEEN 2 AND 8)", "CHECK (total_tiles >= 1)"),
                  ("order_items", "CHECK (qty BETWEEN 1 AND 5)", "CHECK (qty >= 1)")]


def relax_order_checks(connection, backup_dir):
    """옛 규칙이 남은 표만 백업 후 다시 만든다(내용 그대로). 고친 표 이름 목록을 돌려준다."""
    todo = []
    for table, old, new in RELAXED_CHECKS:
        row = connection.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
        if row and old in row[0]:
            todo.append((table, row[0].replace(old, new)))
    if not todo:
        return []
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"cutting-before-order-limits-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
    with sqlite3.connect(backup_path) as backup:
        connection.backup(backup)
    backup.close()
    connection.commit()
    connection.execute("PRAGMA foreign_keys = OFF")   # 다른 표의 REFERENCES orders는 이름으로 이어져서 새 표를 가리킨다
    try:
        with connection:
            for table, sql in todo:
                columns = ", ".join(r[1] for r in connection.execute(f"PRAGMA table_info({table})"))
                connection.execute(sql.replace(f"CREATE TABLE {table}", f"CREATE TABLE {table}_new", 1)
                                   .replace(f'CREATE TABLE "{table}"', f"CREATE TABLE {table}_new", 1))
                connection.execute(f"INSERT INTO {table}_new ({columns}) SELECT {columns} FROM {table}")
                connection.execute(f"DROP TABLE {table}")
                connection.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
            bad = connection.execute("PRAGMA foreign_key_check").fetchall()
            if bad:
                raise RuntimeError(f"외래 키 확인 실패 {bad[:3]}")
    finally:
        connection.execute("PRAGMA foreign_keys = ON")
    return [table for table, _sql in todo]


def needs_migration(connection):
    return connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'cut_lines'").fetchone() is not None


def migrate_old(connection, schema_sql, backup_dir):
    """옛 표를 새 표로 옮긴다. 먼저 DB 전체를 backup_dir에 백업. 옮긴 개수를 돌려준다.
    선마다 측정값(cut_measurements)은 사용자 결정(12-16)으로 옮기지 않는다(백업에는 남음)."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"cutting-before-cutcell-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
    with sqlite3.connect(backup_path) as backup:
        connection.backup(backup)
    backup.close()
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("PRAGMA legacy_alter_table = ON")
    have = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for name in OLD_TABLES:
        if name in have:
            connection.execute(f"ALTER TABLE {name} RENAME TO old_{name}")
    connection.commit()
    connection.executescript(schema_sql)
    connection.execute("PRAGMA foreign_keys = OFF")
    c = connection
    counts = {}
    c.execute("BEGIN")
    for order in c.execute("SELECT * FROM old_orders ORDER BY order_id").fetchall():
        c.execute("INSERT INTO orders (order_id, created_at, status, note, total_tiles) VALUES (?, ?, ?, ?, ?)",
                  (order["order_id"], order["created_at"], ORDER_STATUS.get(order["status"], "planned"),
                   order["message"], order["total_tiles"]))
        items = c.execute("SELECT tile_type, count, cuts_json FROM old_order_items WHERE order_id = ? ORDER BY tile_type",
                          (order["order_id"],)).fetchall()
        for item_no, item in enumerate(items, 1):
            c.execute("INSERT INTO order_items (order_id, item_no, name, qty, cuts_json) VALUES (?, ?, ?, ?, ?)",
                      (order["order_id"], item_no, item["tile_type"], item["count"], item["cuts_json"]))
        make_sheets(c, order["order_id"])
    counts["orders"] = c.execute("SELECT count(*) FROM orders").fetchone()[0]
    c.execute("INSERT INTO cut_batches (batch_id, created_at, status, message, order_id, sheet_no) "
              "SELECT batch_id, created_at, status, message, order_id, tile_no FROM old_cut_batches")
    for line in c.execute("SELECT l.*, b.order_id, b.tile_no FROM old_cut_lines l JOIN old_cut_batches b USING (batch_id)").fetchall():
        cut = c.execute("SELECT 1 FROM old_cut_runs WHERE line_id = ? LIMIT 1", (line["line_id"],)).fetchone()
        c.execute(
            """INSERT INTO strokes (stroke_pk, batch_id, order_id, sheet_no, seq, start_x, start_y, end_x, end_y, direction,
                   length_mm, mode, status, message, created_at, started_at, ended_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'forward', ?, ?, ?, ?, ?, ?, ?)""",
            (line["line_id"], line["batch_id"], line["order_id"], line["tile_no"], line["seq"], line["jig_x1_mm"],
             line["jig_y1_mm"], line["jig_x2_mm"], line["jig_y2_mm"],
             math.hypot(line["jig_x2_mm"] - line["jig_x1_mm"], line["jig_y2_mm"] - line["jig_y1_mm"]),
             "cut" if cut else "air",   # 12-15까지 HMI는 공중 따라가기(cut_runs 없음)
             line["status"], line["message"], line["created_at"], line["started_at"], line["ended_at"]))
    counts["strokes"] = c.execute("SELECT count(*) FROM strokes").fetchone()[0]
    c.execute("INSERT INTO stroke_passes (stroke_pk, pass_no, result, message) "
              "SELECT line_id, pass_no, result, message FROM old_cut_runs")
    c.execute("""INSERT INTO force_samples (stroke_pk, phase, t, x, y, z, rx, ry, rz, fx, fy, fz, mx, my, mz, event)
                 SELECT r.line_id, s.phase, s.t_s, s.x, s.y, s.z, s.a, s.b, s.c, s.fx, s.fy, s.fz, s.mx, s.my, s.mz, s.event
                 FROM old_run_samples s JOIN old_cut_runs r USING (run_id)""")
    c.execute("""INSERT INTO events (event_id, occurred_at, source, kind, reason, success, batch_id, stroke_pk, transfer_id, detail)
                 SELECT event_id, occurred_at, source, kind, reason, success, batch_id, line_id, transfer_id, detail FROM old_events""")
    c.execute("""INSERT INTO transfers SELECT transfer_id, line_id, pick_pose, place_pose, contact_force_n, pick_contact_z_mm,
                 pick_descent_mm, pick_fx, pick_fy, pick_fz, place_contact_z_mm, place_descent_mm, place_fx, place_fy, place_fz,
                 wait_s, result, message, started_at, ended_at, received_at FROM old_transfers""")
    counts["events"] = c.execute("SELECT count(*) FROM events").fetchone()[0]
    counts["dropped_measurements"] = c.execute("SELECT count(*) FROM old_cut_measurements").fetchone()[0]
    for name in OLD_TABLES:
        c.execute(f"DROP TABLE IF EXISTS old_{name}")
    c.execute("DELETE FROM sqlite_sequence WHERE name LIKE 'old_%'")
    c.commit()
    c.execute("PRAGMA foreign_keys = ON")
    bad = c.execute("PRAGMA foreign_key_check").fetchall()
    if bad:
        raise RuntimeError(f"옮긴 뒤 연결이 안 맞는 줄이 있어요: {[tuple(row) for row in bad][:5]}")
    return {**counts, "backup": backup_path.name}


def sync_materials(connection):
    """materials.py에 있는 소재(폼보드·데코타일 중)의 두께·끌기 속도와 params.py 끌기 속도 비율을 DB에 맞춘다."""
    materials, params, _ = read_values()
    table = materials.get("MATERIALS", {})
    with connection:
        for key, values in table.items():
            connection.execute("UPDATE materials SET thickness_mm = ?, cut_speed_mm_s = ?, op_speed_pct = ? WHERE material_key = ?",
                               (values.get("thick"), values.get("cut_vel"), params.get("CUT_OP_SPEED"), key))


def prep_s(params=None):
    """선당 준비 시간. 12-17부터 스크립트가 연결 뒤 첫 요청 전에 기다리는 시간(params.FIRST_CALL_WAIT_S)이 더해진다."""
    return PREP_S + ((read_values()[1] if params is None else params).get("FIRST_CALL_WAIT_S") or 0.0)


# ── 계획 값 ──
def plan_stroke(material_key, x1, y1, x2, y2, values=None):
    """화면 좌표 선 하나의 계획 열. 소재가 materials.py에 없으면 패스·속도·예상 시간은 None."""
    materials, params, positions = values or read_values()
    name = material_key or materials.get("CURRENT")
    mat = materials.get("MATERIALS", {}).get(name)
    overrun = positions.get("OVERRUN")
    length = math.hypot(x2 - x1, y2 - y1)
    passes = mat.get("passes") if mat else None
    speed = mat.get("cut_vel") if mat else None
    est = None
    if passes and speed and overrun is not None:
        est = passes * (length + 2 * overrun) / speed + prep_s(params)
    return {"start_x": x1, "start_y": -y1, "end_x": x2, "end_y": -y2, "direction": "forward", "length_mm": length,
            "overcut_start_mm": overrun, "overcut_end_mm": overrun, "planned_passes": passes, "cut_speed_mm_s": speed,
            "op_speed_pct": params.get("CUT_OP_SPEED"), "est_time_s": est, "mode": "cut"}


def order_sequence(connection, order_id):
    """주문을 판 1장씩 푼 목록 [(item_no, 모양, 선들, copy_no)]: 품목 순서, 장수만큼 반복."""
    rows = connection.execute("SELECT item_no, name, qty, cuts_json FROM order_items WHERE order_id = ? ORDER BY item_no",
                              (order_id,)).fetchall()
    return [(row["item_no"], row["name"], json.loads(row["cuts_json"]), copy) for row in rows for copy in range(1, row["qty"] + 1)]


def make_sheets(connection, order_id, from_sheet=1):
    """주문의 판(sheets)과 사람 입력 자리(parts, 판마다 1줄)를 만든다. 예상 시간은 주문 소재로 계산.
    from_sheet: 그 번호부터만 만든다(타일 지우기 뒤 뒤쪽 판 다시 만들기, 12-18)."""
    row = connection.execute("SELECT material_key FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    values = read_values()
    square = json.dumps([[0, 0], [TILE_MM, 0], [TILE_MM, -TILE_MM], [0, -TILE_MM]])
    for sheet_no, (item_no, _name, cuts, copy) in enumerate(order_sequence(connection, order_id), 1):
        if sheet_no < from_sheet:
            continue
        plans = [plan_stroke(row["material_key"], *cut["from"], *cut["to"], values=values) if row["material_key"] else None
                 for cut in cuts]
        est_total = sum(p["est_time_s"] for p in plans) if plans and all(p and p["est_time_s"] for p in plans) else None
        est_cut = est_total - prep_s() * len(plans) if est_total is not None else None
        connection.execute("INSERT INTO sheets (order_id, sheet_no, item_no, est_cut_s, est_total_s) VALUES (?, ?, ?, ?, ?)",
                           (order_id, sheet_no, item_no, est_cut, est_total))
        connection.execute("INSERT INTO parts (order_id, sheet_no, part_id, item_no, copy_no, rotated, polygon) "
                           "VALUES (?, ?, ?, ?, ?, 0, ?)", (order_id, sheet_no, f"T{sheet_no}", item_no, copy, square))


# ── 경로 계획 비교 (팀원 order.py, 12-16 사용자 결정: 비교·표시만, 자르는 순서는 바꾸지 않음, 주문서만) ──
ORDER_PY = LOGIC_DIR / "order.py"
ORDER_VENV_PY = SAFE_ARM / ".venv_order/bin/python"   # OR-Tools가 있는 가상환경(safe_arm.sh order와 같음). 없으면 python3 → 최근접+2-opt만
ORDER_TIMEOUT_S = 60


def run_order_py(cuts):
    """선 목록(HMI 화면 좌표 {"from": [x, y], "to": [x, y]}) → order.py --hmi --json 결과(dict).
    시작 위치는 order.py 기본값(자재 원점, 칼날 0°). 로봇·ROS는 부르지 않는다."""
    python = str(ORDER_VENV_PY) if ORDER_VENV_PY.exists() else "python3"
    text = "".join(f"{c['from'][0]} {c['from'][1]} {c['to'][0]} {c['to'][1]}\n" for c in cuts)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    done = subprocess.run([python, "-u", str(ORDER_PY), "-", "--hmi", "--json"], input=text, capture_output=True,
                          text=True, timeout=ORDER_TIMEOUT_S, env=env, cwd=str(LOGIC_DIR))
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout).strip()[-300:] or f"order.py 종료 코드 {done.returncode}")
    return json.loads(done.stdout.strip().splitlines()[-1])


def fill_paths(db_path, order_id):
    """주문의 품목(모양)마다 order.py를 한 번 돌려 sheets의 경로 비교 열과 orders.path_json을 채운다.
    주문을 만든 뒤 백그라운드 스레드에서 부른다(OR-Tools는 품목마다 약 3초)."""
    with sqlite3.connect(db_path, timeout=5) as c:
        items = c.execute("SELECT item_no, name, cuts_json FROM order_items WHERE order_id = ? ORDER BY item_no",
                          (order_id,)).fetchall()
    results = {}
    for item_no, name, cuts_json in items:
        try:
            results[item_no] = {"name": name, **run_order_py(json.loads(cuts_json))}
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
            results[item_no] = {"name": name, "error": str(error)[:300]}
    with sqlite3.connect(db_path, timeout=5) as c:
        for item_no, r in results.items():
            cmp = r.get("compare") or {}
            c.execute("""UPDATE sheets SET chosen_method = ?, travel_input_s = ?, travel_nn2opt_s = ?, travel_ortools_s = ?,
                             solve_s = ? WHERE order_id = ? AND item_no = ?""",
                      (r.get("method"), (cmp.get("input") or {}).get("time_s"), (cmp.get("nn2opt") or {}).get("time_s"),
                       (cmp.get("ortools") or {}).get("time_s"), (cmp.get("ortools") or {}).get("calc_s"), order_id, item_no))
        c.execute("UPDATE orders SET path_json = ? WHERE order_id = ?",
                  (json.dumps({"tool": "order.py --hmi --json", "start": "자재 원점, 칼날 0° (order.py 기본)",
                               "use": "비교·표시만 (자르는 순서는 그대로)", "items": results}, ensure_ascii=False), order_id))
    return results


# ── 결과 읽기 ──
def parse_output(lines):
    """line_cut.py 표준 출력 → 소재·매트 높이·패스·CSV·마지막 줄."""
    out = {"material": None, "mat_z": None, "mat_z_reused": False, "passes": [], "csv": None, "final": None,
           "dir_err_deg": None, "through": None, "through_note": None}
    for line in lines:
        line = line.strip()
        if m := MATERIAL_LINE.match(line):
            out["material"] = {"name": m.group(1), "thick_mm": float(m.group(2)), "passes": int(m.group(3)),
                               "cut_vel_mm_s": float(m.group(4)), "mat_clear_mm": float(m.group(5))}
        elif m := MAT_Z_LINE.match(line):
            out["mat_z"], out["mat_z_reused"] = float(m.group(1)), bool(m.group(2))
        elif m := PASS_LINE.match(line):
            depth, arrive = DEPTH_IN_PASS.search(line), ARRIVE_IN_PASS.search(line)
            out["passes"].append({"pass_no": int(m.group(1)), "passes": int(m.group(2)), "result": m.group(3), "text": line,
                                  "depth_mm": float(depth.group(1)) if depth else None,
                                  "arrive_err_mm": float(arrive.group(1)) if arrive else None})
        elif m := DIR_ERR_LINE.match(line):
            out["dir_err_deg"] = float(m.group(1))
        elif m := THROUGH_LINE.match(line):
            out["through"], out["through_note"] = int(m.group(1)), m.group(2)
        elif m := CSV_LINE.match(line):
            out["csv"] = m.group(1)
        elif line.startswith("전체 "):
            out["final"] = line
    return out


def read_csv(path):
    """힘 로그 CSV → 줄 목록(dict). 빈 칸은 None."""
    rows = []
    try:
        with open(path, newline="") as f:
            for raw in csv.DictReader(f):
                row = {"phase": raw.get("phase") or None, "event": raw.get("event") or None}
                for key in NUMBERS:
                    try:
                        row[key] = float(raw[key]) if raw.get(key) not in (None, "") else None
                    except ValueError:
                        row[key] = None
                row["pass"] = int(raw["pass"]) if (raw.get("pass") or "").isdigit() else None
                rows.append(row)
    except OSError:
        return []
    return rows


def find_csv(parsed, pid):
    """스크립트가 알려 준 CSV, 없으면(비상정지로 끝냄) 같은 pid 이름의 CSV."""
    if parsed["csv"]:
        path = Path(parsed["csv"])
        return path if path.is_absolute() else LOG_DIR / path
    found = sorted(LOG_DIR.glob(f"linecut_*_{pid}.csv")) if pid and LOG_DIR.is_dir() else []
    return found[-1] if found else None


def to_material(positions, p):
    """베이스 좌표 → (자재 x, 자재 y, 지그 z). frame.base_to_mat과 같은 계산(자세는 무시)."""
    from robot_model import user_frame_axes
    try:
        axes = user_frame_axes(positions["JIG_FRAME_X1"][:3], positions["JIG_FRAME_X2"][:3], positions["JIG_FRAME_X3"][:3])
        origin = positions["JIG1_ORIGIN"][:3]
        d = [p[i] - origin[i] for i in range(3)]
        q = [sum(d[i] * axis[i] for i in range(3)) for axis in axes]
        return q[0] - positions["MAT_X0"], q[1] - positions["MAT_Y0"], q[2]
    except (KeyError, TypeError, ZeroDivisionError):
        return None, None, None


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _max_abs(values):
    values = [abs(v) for v in values if v is not None]
    return max(values) if values else None


def record_run(connection, stroke_pk, code, aborted, lines, pid):
    """스크립트가 끝난 선 하나의 결과를 남긴다(같은 연결의 트랜잭션 안에서 부름)."""
    materials, params, positions = read_values()
    parsed = parse_output(lines)
    csv_path = find_csv(parsed, pid)
    rows = read_csv(csv_path) if csv_path else []
    passes = parsed["passes"]
    if code == 0:
        result = "ok"
    elif aborted:
        result = "estop"
    else:
        bad = next((p["result"] for p in passes if p["result"] != "ok"), None)
        stop = STOP_IN_FINAL.search(parsed["final"] or "")
        result = bad or (stop.group(1) if stop else "error")
    times = [r["t"] for r in rows if r["t"] is not None]
    material = parsed["material"]
    connection.execute(
        """UPDATE strokes SET exit_code = ?, result = ?, passes_done = ?, actual_time_s = ?, log_file = ?, arrive_err_mm = ?,
               material_key = COALESCE(?, material_key), mat_z_mm = ?, mat_z_reused = ?,
               cut_speed_mm_s = COALESCE(?, cut_speed_mm_s), planned_passes = COALESCE(planned_passes, ?),
               contact_force_n = ?, side_limit_n = ?, z_limit_n = ?, tcp_name = ?, dir_err_deg = ?, through_auto = ?,
               mat_clear_mm = ?
           WHERE stroke_pk = ?""",
        (code, result, len(passes), (max(times) - min(times)) if times else None, str(csv_path) if csv_path else None,
         passes[-1]["arrive_err_mm"] if passes else None, material["name"] if material else None, parsed["mat_z"],
         int(parsed["mat_z_reused"]) if parsed["mat_z"] is not None else None,
         material["cut_vel_mm_s"] if material else None, material["passes"] if material else None,
         params.get("CONTACT_N"), params.get("SIDE_LIMIT"), params.get("Z_LIMIT"), params.get("TCP_NAME"),
         parsed["dir_err_deg"], parsed["through"], material["mat_clear_mm"] if material else None, stroke_pk))

    # 힘 원본 + 패스별 요약
    start_xy = {}
    samples = []
    for r in rows:
        k = r["pass"]
        dist = None
        if k is not None and r["phase"] == "cut" and r["x"] is not None:
            start_xy.setdefault(k, (r["x"], r["y"]))
            dist = math.hypot(r["x"] - start_xy[k][0], r["y"] - start_xy[k][1])
        samples.append((stroke_pk, k, r["phase"], r["t"], r["x"], r["y"], r["z"], r["a"], r["b"], r["c"], r["fx"], r["fy"],
                        r["fz"], r["mx"], r["my"], r["mz"], r["f_along"], r["f_side"], dist, r["event"]))
    connection.executemany("INSERT INTO force_samples VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", samples)
    for p in passes:
        cut = [r for r in rows if r["pass"] == p["pass_no"] and r["phase"] == "cut"]
        zs = [to_material(positions, (r["x"], r["y"], r["z"]))[2] for r in cut if r["x"] is not None]
        zs = [z for z in zs if z is not None]
        t = [r["t"] for r in cut if r["t"] is not None]
        connection.execute(
            """INSERT OR REPLACE INTO stroke_passes (stroke_pk, pass_no, depth_target_mm, z_min, resist_mean, resist_max,
                   lat_mean, lat_max, fz_mean, duration_s, result, message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (stroke_pk, p["pass_no"], p["depth_mm"], min(zs) if zs else None, _mean([r["f_along"] for r in cut]),
             _max_abs([r["f_along"] for r in cut]), _mean([abs(r["f_side"]) for r in cut if r["f_side"] is not None]),
             _max_abs([r["f_side"] for r in cut]), _mean([abs(r["fz"]) for r in cut if r["fz"] is not None]),
             (max(t) - min(t)) if t else None, p["result"], p["text"]))

    # 이상 감지: 재단 중 멈춤(종료 코드 2)과 정지 신호 실패(4). 그때 줄(event = 이유, 없으면 그 패스 마지막 줄)의 시각·위치·힘
    if code in ANOMALY_CODES and not aborted:
        bad = next((p for p in passes if p["result"] != "ok"), None)
        pass_no = bad["pass_no"] if bad else None
        at = next((r for r in reversed(rows) if r["event"] == result), None) \
            or next((r for r in reversed(rows) if pass_no is None or r["pass"] == pass_no), None)
        value = threshold = None
        if at and result == "side_force_limit" and at["fx"] is not None:
            value, threshold = math.hypot(at["fx"], at["fy"]), params.get("SIDE_LIMIT")
        elif at and result == "z_force_limit":
            value, threshold = at["fz"], params.get("Z_LIMIT")
        mx = my = None
        if at and at["x"] is not None:
            mx, my, _ = to_material(positions, (at["x"], at["y"], at["z"]))
        connection.execute(
            """INSERT INTO anomalies (stroke_pk, pass_no, level, code, message, value, threshold, t, x, y, fx_at, fy_at, fz_at, source)
               VALUES (?, ?, 'stop', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'live')""",
            (stroke_pk, pass_no, result, bad["text"] if bad else parsed["final"] or (lines[-1].strip() if lines else None),
             value, threshold, at["t"] if at else None, mx, my, at["fx"] if at else None, at["fy"] if at else None,
             at["fz"] if at else None))

    # RLS 소재 추정(12-18): 스크립트가 패스마다 찍은 줄 → rls_estimates. 판별은 스크립트와 같게 "그 소재 기준 k의 ±RLS_TOL 안이면 그 소재"
    material_key = material["name"] if material else None
    for line in lines:
        if m := RLS_LINE.match(line.strip()):
            judged = m.group(6) is not None
            connection.execute(
                """INSERT INTO rls_estimates (stroke_pk, pass_no, material_key, k_est, a_fixed, k_var, predicted_material, match, created_at)
                   VALUES (?, ?, ?, ?, ?, NULL, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))""",
                (stroke_pk, int(m.group(1)), material_key, float(m.group(5)), params.get("RLS_A"),
                 (("다른소재" if m.group(7) else material_key) if judged else None), (int(not m.group(7)) if judged else None)))

    # 판 실제 시간: 그 판의 이번 묶음에서 첫 선 시작 ~ 마지막 선 끝 (묶음의 선이 모두 끝났을 때)
    row = connection.execute("SELECT order_id, sheet_no, batch_id FROM strokes WHERE stroke_pk = ?", (stroke_pk,)).fetchone()
    if row and row["order_id"] is not None:
        span = connection.execute(
            """SELECT (julianday(MAX(ended_at)) - julianday(MIN(started_at))) * 86400, SUM(status != 'completed')
               FROM strokes WHERE batch_id = ?""", (row["batch_id"],)).fetchone()
        if span[1] == 0 and span[0] is not None:
            connection.execute("UPDATE sheets SET actual_total_s = ? WHERE order_id = ? AND sheet_no = ?",
                               (span[0], row["order_id"], row["sheet_no"]))
    return {"result": result, "passes": len(passes), "samples": len(samples), "csv": str(csv_path) if csv_path else None}
