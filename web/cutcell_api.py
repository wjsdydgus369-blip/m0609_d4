"""개발자 페이지 "재단 기록" 화면용 읽기 전용 API (팀원 재단셀 설계안 화면 A~E, 12-16).

- A 주문 목록:        GET /api/cutcell/orders
- B·C 배치·절단선:    GET /api/cutcell/orders/<order_id>   (0 = 작업 페이지에서 직접 넣은 선)
- D 힘 그래프:        GET /api/cutcell/strokes/<stroke_pk>/forces
- E 이상 감지 이력:   GET /api/cutcell/anomalies
- 이벤트(비상정지·로봇 알람·연결 끊김): GET /api/cutcell/events
- 옮기기 기록:        GET /api/cutcell/transfers   (12-18: 주문서 자동 공정 로그에서 조각마다 저장)
- RLS 소재 확인:      GET /api/cutcell/rls         (rls_estimates 표 + 설정값 + 입력이 몇 개 모였는지)
- 로봇 기록 받기:     POST /api/robot/runs         (12-18: 로봇 db_log.py가 line_cut 실행마다 보냄 → robot_runs · passes · samples)
                     GET /api/robot/runs          (받은 기록 목록, 최근 것부터)
"""

import json
import zlib

from flask import Blueprint, abort, current_app, request

import cutcell
import records

bp = Blueprint("cutcell_api", __name__)
FORCE_POINTS_MAX = 3000   # 그래프에 보낼 최대 점 수 (넘으면 고르게 솎음)
REFERENCE = {"pass1_max_n": 18.8, "pass3_max_n": 7.5}   # 팀원 실측 비교값(12-15) — 화면 D


def db():
    return records.connect(current_app.config["DB_PATH"])


@bp.get("/api/cutcell/orders")
def order_list():
    with db() as c:
        rows = c.execute(
            """SELECT o.order_id, o.material_key, o.created_at, o.status, o.total_tiles,
                      (SELECT count(*) FROM order_items i WHERE i.order_id = o.order_id) AS item_count,
                      (SELECT sum(qty) FROM order_items i WHERE i.order_id = o.order_id) AS qty_total,
                      (SELECT sum(est_total_s) FROM sheets s WHERE s.order_id = o.order_id) AS est_total_s,
                      (SELECT count(est_total_s) FROM sheets s WHERE s.order_id = o.order_id) AS est_known,
                      (SELECT sum(actual_total_s) FROM sheets s WHERE s.order_id = o.order_id) AS actual_total_s,
                      (SELECT count(actual_total_s) FROM sheets s WHERE s.order_id = o.order_id) AS sheets_done,
                      (SELECT count(*) FROM anomalies a JOIN strokes t USING (stroke_pk)
                        WHERE t.order_id = o.order_id AND a.level = 'stop') AS stops
               FROM orders o ORDER BY o.order_id DESC""").fetchall()
        # 주문 없는 선: 작업 페이지(HMI, origin NULL)와 로봇에서 직접 실행한 것(origin direct, 12-18 robot_logs가 옮김)을 따로
        free, direct = (c.execute(
            f"""SELECT count(*) AS strokes, max(created_at) AS last_at,
                       (SELECT count(*) FROM anomalies a JOIN strokes t USING (stroke_pk)
                         WHERE t.order_id IS NULL AND {where.replace('origin', 't.origin')} AND a.level = 'stop') AS stops,
                       (SELECT count(DISTINCT batch_id) FROM strokes t WHERE t.order_id IS NULL AND {where.replace('origin', 't.origin')}) AS batches,
                       (SELECT group_concat(DISTINCT robot_host) FROM cut_batches b WHERE {where.replace('origin', 'b.origin')}) AS hosts
                FROM strokes WHERE order_id IS NULL AND {where}""").fetchone() for where in ("origin IS NULL", "origin = 'direct'"))
    return {"orders": [dict(r) for r in rows], "free": dict(free), "direct": dict(direct)}


@bp.get("/api/cutcell/orders/<int:order_id>")
def order_detail(order_id):
    """주문 상세: 판, 품목, 절단선(모든 시도, 패스 요약·이상 포함). order_id 0 = 작업 페이지 선, 0?origin=direct = 로봇 직접 실행 선."""
    direct = order_id == 0 and request.args.get("origin") == "direct"
    with db() as c:
        if order_id == 0:
            order, items, sheets = None, [], []
            where, args = ("s.order_id IS NULL AND s.origin = 'direct'" if direct else "s.order_id IS NULL AND s.origin IS NULL"), ()
        else:
            order = c.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
            if order is None:
                abort(404, description=f"#{order_id} 주문이 없어요.")
            order = dict(order)
            items = [dict(r) for r in c.execute(
                "SELECT item_no, shape, name, qty, cuts_json FROM order_items WHERE order_id = ? ORDER BY item_no", (order_id,))]
            sheets = [dict(r) for r in c.execute(
                """SELECT s.*, i.name AS tile_type, p.part_id, p.through_checked, p.quality_score, p.slip, p.inspector,
                          p.checked_at, p.note
                   FROM sheets s LEFT JOIN order_items i ON i.order_id = s.order_id AND i.item_no = s.item_no
                   LEFT JOIN parts p ON p.order_id = s.order_id AND p.sheet_no = s.sheet_no
                   WHERE s.order_id = ? ORDER BY s.sheet_no""", (order_id,))]
            where, args = "s.order_id = ?", (order_id,)
        strokes = [dict(r) for r in c.execute(
            f"""SELECT s.*, b.status AS batch_status, b.robot_host, b.robot_batch FROM strokes s JOIN cut_batches b USING (batch_id)
                WHERE {where} ORDER BY s.sheet_no, s.batch_id, s.seq""", args)]
        if order_id == 0:
            strokes = strokes[-200:]
        ids = [s["stroke_pk"] for s in strokes] or [-1]
        marks = ",".join("?" * len(ids))
        passes = {}
        for r in c.execute(f"SELECT * FROM stroke_passes WHERE stroke_pk IN ({marks}) ORDER BY pass_no", ids):
            passes.setdefault(r["stroke_pk"], []).append(dict(r))
        anomalies = {}
        for r in c.execute(f"SELECT * FROM anomalies WHERE stroke_pk IN ({marks}) ORDER BY id", ids):
            anomalies.setdefault(r["stroke_pk"], []).append(dict(r))
        samples = {r[0]: r[1] for r in c.execute(
            f"SELECT stroke_pk, count(*) FROM force_samples WHERE stroke_pk IN ({marks}) GROUP BY stroke_pk", ids)}
    # 같은 판을 다시 시도했으면 시도 번호(1부터)
    attempt, seen = {}, {}
    for s in strokes:
        key = (s["sheet_no"], s["batch_id"])
        if key not in attempt:
            seen[s["sheet_no"]] = seen.get(s["sheet_no"], 0) + 1
            attempt[key] = seen[s["sheet_no"]]
        s["attempt"] = attempt[key] if s["order_id"] is not None else None
        s["passes"] = passes.get(s["stroke_pk"], [])
        s["anomalies"] = anomalies.get(s["stroke_pk"], [])
        s["samples"] = samples.get(s["stroke_pk"], 0)
        s["screen"] = [s["start_x"], -s["start_y"], s["end_x"], -s["end_y"]]
    _, params, positions = cutcell.read_values()
    return {"order": order, "items": items, "sheets": sheets, "strokes": strokes,
            "prep_s": cutcell.PREP_S, "move_speed_pct": params.get("MOVE_SPEED"), "overrun_mm": positions.get("OVERRUN")}


@bp.get("/api/cutcell/strokes/<int:stroke_pk>/forces")
def stroke_forces(stroke_pk):
    """선 하나의 힘 그래프: 끌기(phase cut) 점들 — 거리, 끄는 방향 힘, 옆 힘, fz, 패스 번호."""
    with db() as c:
        stroke = c.execute("SELECT * FROM strokes WHERE stroke_pk = ?", (stroke_pk,)).fetchone()
        if stroke is None:
            abort(404, description=f"#{stroke_pk} 선 기록이 없어요.")
        rows = c.execute(
            """SELECT pass_no, t, dist_mm, f_along, f_side, fz, event FROM force_samples
               WHERE stroke_pk = ? AND phase = 'cut' AND dist_mm IS NOT NULL ORDER BY pass_no, t""", (stroke_pk,)).fetchall()
        total = c.execute("SELECT count(*) FROM force_samples WHERE stroke_pk = ?", (stroke_pk,)).fetchone()[0]
        passes = [dict(r) for r in c.execute("SELECT * FROM stroke_passes WHERE stroke_pk = ? ORDER BY pass_no", (stroke_pk,))]
        anomalies = [dict(r) for r in c.execute("SELECT * FROM anomalies WHERE stroke_pk = ? ORDER BY id", (stroke_pk,))]
    step = max(1, len(rows) // FORCE_POINTS_MAX + (len(rows) % FORCE_POINTS_MAX > 0))
    points = [dict(r) for i, r in enumerate(rows) if i % step == 0 or r["event"]]
    return {"stroke": dict(stroke), "points": points, "thinned_every": step, "samples_total": total,
            "passes": passes, "anomalies": anomalies, "reference": REFERENCE}


@bp.get("/api/cutcell/anomalies")
def anomaly_list():
    """정지 이력(최근 100건): 시각, 위치, 그때 힘, 주문·판·선 번호."""
    with db() as c:
        rows = c.execute(
            """SELECT a.*, s.order_id, s.sheet_no, s.seq, s.batch_id, s.started_at, s.ended_at, s.origin, b.robot_host, b.robot_batch
               FROM anomalies a JOIN strokes s USING (stroke_pk) LEFT JOIN cut_batches b ON b.batch_id = s.batch_id
               ORDER BY a.id DESC LIMIT 100""").fetchall()
    return {"anomalies": [dict(r) for r in rows]}


EVENTS_MAX = 50


@bp.get("/api/cutcell/events")
def event_list():
    """최근 이벤트 50건: 화면 비상정지(web), 로봇 알람·연결 끊김(ros, robot_monitor가 /dsr01/error·robot_disconnection으로 받음)."""
    with db() as c:
        rows = c.execute(
            """SELECT e.event_id, e.occurred_at, e.source, e.kind, e.reason, e.success, e.detail,
                      e.batch_id, e.stroke_pk, s.order_id, s.sheet_no, s.seq, s.origin, b.robot_host, b.robot_batch
               FROM events e LEFT JOIN strokes s USING (stroke_pk) LEFT JOIN cut_batches b ON b.batch_id = s.batch_id ORDER BY e.event_id DESC LIMIT ?""", (EVENTS_MAX,)).fetchall()
    return {"events": [dict(r) for r in rows]}


@bp.get("/api/cutcell/transfers")
def transfer_list():
    """옮기기 기록(최근 100건). 12-18부터 서버가 자동 공정 로그(STAGE 옮기기 k/N · 접촉 줄 · SKIP 줄)를 읽어 조각마다 남긴다."""
    with db() as c:
        rows = c.execute(
            """SELECT t.*, COALESCE(b.order_id, s.order_id) AS order_id, COALESCE(b.sheet_no, s.sheet_no) AS sheet_no, s.seq
                      , j.host AS robot_host, j.kind AS robot_kind
               FROM transfers t LEFT JOIN strokes s USING (stroke_pk) LEFT JOIN cut_batches b ON b.batch_id = t.batch_id
               LEFT JOIN robot_jobs j ON j.log_id = t.robot_log_id
               ORDER BY t.transfer_id DESC LIMIT 100""").fetchall()
    return {"transfers": [dict(r) for r in rows], "script_ready": True}


@bp.get("/api/cutcell/rls")
def rls():
    """RLS 소재 추정 화면: 추정 결과(rls_estimates — 12-18 팀원 측정 CSV + 웹 재단마다 스크립트 RLS 줄)와 입력 데이터가 얼마나 모였는지.
    입력 = 실제 재단 선의 끌기 샘플(힘 진행 성분 · 위치 · 시간) + 매트 높이 + 소재 두께. 셀 수만 세고 계산은 안 한다."""
    with db() as c:
        estimates = [dict(r) for r in c.execute(
            """SELECT e.stroke_pk, e.pass_no, e.material_key, e.k_est, e.a_fixed, e.k_var, e.predicted_material, e.match,
                      e.created_at, s.order_id, s.sheet_no, s.origin, b.robot_host, b.robot_batch
               FROM rls_estimates e LEFT JOIN strokes s USING (stroke_pk) LEFT JOIN cut_batches b ON b.batch_id = s.batch_id ORDER BY e.created_at DESC LIMIT 500""")]
        row = c.execute(
            """SELECT count(*) AS cut_lines,
                      sum(EXISTS (SELECT 1 FROM force_samples f WHERE f.stroke_pk = s.stroke_pk AND f.phase = 'cut'
                                  AND f.f_along IS NOT NULL)) AS with_force,
                      sum(s.mat_z_mm IS NOT NULL) AS with_mat_z,
                      sum(m.thickness_mm IS NOT NULL) AS with_thickness,
                      sum(s.material_key IS NOT NULL) AS with_material
               FROM strokes s LEFT JOIN materials m ON m.material_key = s.material_key
               WHERE s.mode = 'cut' AND s.status IN ('completed', 'failed', 'aborted')""").fetchone()
        ready = c.execute(
            """SELECT s.material_key, count(*) AS lines,
                      (SELECT count(*) FROM force_samples f JOIN strokes t ON t.stroke_pk = f.stroke_pk
                       WHERE t.material_key = s.material_key AND t.mode = 'cut' AND f.phase = 'cut' AND f.f_along IS NOT NULL
                         AND t.mat_z_mm IS NOT NULL) AS samples
               FROM strokes s JOIN materials m ON m.material_key = s.material_key
               WHERE s.mode = 'cut' AND s.status IN ('completed', 'failed', 'aborted') AND s.mat_z_mm IS NOT NULL
                 AND m.thickness_mm IS NOT NULL
                 AND EXISTS (SELECT 1 FROM force_samples f WHERE f.stroke_pk = s.stroke_pk AND f.phase = 'cut')
               GROUP BY s.material_key ORDER BY s.material_key""").fetchall()
        materials = [dict(r) for r in c.execute("SELECT material_key, name, thickness_mm FROM materials ORDER BY material_key")]
    mats, params, _ = cutcell.read_values()
    setting = {"a": params.get("RLS_A"), "lambda": params.get("RLS_LAMBDA"), "tol": params.get("RLS_TOL"),
               "ref": {k: v.get("rls_k") for k, v in mats.get("MATERIALS", {}).items()}}
    return {"setting": setting, "estimates": estimates, "inputs": {k: row[k] or 0 for k in row.keys()},
            "ready": [dict(r) for r in ready], "materials": materials}


# ── 로봇 기록 받기 (12-18 사용자: "매번 로봇에서 작업 수행할 때 동시에 쌓이게") ──
# 로봇 컴퓨터의 db_log.py가 line_cut이 끝날 때 logs/cut_log.db에 쓰고, 같은 기록을 여기로 보낸다(실패하면 로봇 쪽에 남겨 두고 다음 실행 때 다시).
# 받는 값: {host, local_run_id, run: {runs 열}, passes: [{passes 열}], samples: [{samples 열}]}. gzip(Content-Encoding: gzip)도 받음.
# 같은 기록(host + local_run_id + started_at)을 다시 받으면 넣지 않고 200 {duplicate: true} → 로봇은 보낸 것으로 표시.
ROBOT_RUN_UNPACKED_MAX = 64 * 1024 * 1024   # gzip 푼 크기 한도


def _columns(c, table):
    return [r[1] for r in c.execute(f"PRAGMA table_info({table})")
            if r[1] not in ("robot_run_id", "received_at", "extra")]


def _scalar(value):
    return value is None or isinstance(value, (int, float, str))


def _split(row, columns, where):
    """robot 표에 있는 열 값과 없는 열(extra, JSON). 값은 숫자 · 글자 · null만"""
    if not isinstance(row, dict) or not all(isinstance(k, str) and _scalar(v) for k, v in row.items()):
        abort(400, description=f"{where}: 열 이름은 글자, 값은 숫자 · 글자 · null이어야 해요.")
    known = {k: v for k, v in row.items() if k in columns}
    extra = {k: v for k, v in row.items() if k not in columns}
    return known, (json.dumps(extra, ensure_ascii=False) if extra else None)


@bp.post("/api/robot/runs")
def robot_run_receive():
    raw = request.get_data()
    if request.headers.get("Content-Encoding", "").lower() == "gzip":
        unpack = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            raw = unpack.decompress(raw, ROBOT_RUN_UNPACKED_MAX)
        except zlib.error:
            abort(400, description="gzip을 풀지 못했어요.")
        if unpack.unconsumed_tail:
            abort(413, description="기록이 너무 커요.")
    try:
        data = json.loads(raw)
    except ValueError:
        abort(400, description="JSON이 아니에요.")
    if not isinstance(data, dict) or set(data) - {"host", "local_run_id", "run", "passes", "samples"}:
        abort(400, description="host, local_run_id, run, passes, samples만 보낼 수 있어요.")
    host, local_id = data.get("host"), data.get("local_run_id")
    run, passes, samples = data.get("run"), data.get("passes", []), data.get("samples", [])
    if not isinstance(host, str) or not host.strip() or type(local_id) is not int:
        abort(400, description="host(글자)와 local_run_id(정수)가 있어야 해요.")
    if not isinstance(run, dict) or not isinstance(passes, list) or not isinstance(samples, list):
        abort(400, description="run은 객체, passes · samples는 목록이어야 해요.")
    with db() as c:
        run_cols = _columns(c, "robot_runs")
        known, extra = _split(run, run_cols, "run")
        known.pop("host", None)
        row = {"host": host.strip(), "local_run_id": local_id, **known, "extra": extra}
        cur = c.execute(f"INSERT OR IGNORE INTO robot_runs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        if cur.rowcount == 0:
            same = c.execute("SELECT robot_run_id FROM robot_runs WHERE host = ? AND local_run_id = ? AND started_at IS ?",
                             (row["host"], local_id, known.get("started_at"))).fetchone()
            return {"duplicate": True, "robot_run_id": same[0] if same else None}, 200
        rid = cur.lastrowid
        pass_cols = _columns(c, "robot_passes")
        for n, p in enumerate(passes, 1):
            known, extra = _split(p, pass_cols, f"passes {n}번")
            known.pop("run_id", None)
            prow = {"robot_run_id": rid, **known, "extra": extra}
            c.execute(f"INSERT INTO robot_passes ({', '.join(prow)}) VALUES ({', '.join('?' * len(prow))})", list(prow.values()))
        sample_cols = [k for k in _columns(c, "robot_samples") if k != "robot_run_id"]
        rows = []
        for n, smp in enumerate(samples, 1):
            known, _ = _split(smp, sample_cols, f"samples {n}번")   # 샘플은 열이 정해져 있어 모르는 열은 버림
            rows.append([rid] + [known.get(k) for k in sample_cols])
        c.executemany(f"INSERT INTO robot_samples (robot_run_id, {', '.join(sample_cols)}) VALUES ({', '.join('?' * (len(sample_cols) + 1))})", rows)
        import robot_logs   # 직접 실행이면 웹 표(strokes …)로도 옮김 → 기록 · 분석 화면에 같이 보임 (12-18)
        robot_logs.mirror_run(c, rid)
    return {"robot_run_id": rid, "passes": len(passes), "samples": len(samples)}, 201


@bp.get("/api/robot/runs")
def robot_run_list():
    """받은 로봇 기록(최근 100개). 샘플은 개수만"""
    with db() as c:
        rows = [dict(r) for r in c.execute(
            """SELECT r.robot_run_id, r.host, r.local_run_id, r.received_at, r.started_at, r.material, r.batch, r.result, r.exit_code,
                      r.total_s, r.passes, (SELECT count(*) FROM robot_samples s WHERE s.robot_run_id = r.robot_run_id) AS sample_rows
               FROM robot_runs r ORDER BY r.started_at DESC, r.robot_run_id DESC LIMIT 100""")]
    return {"runs": rows}
