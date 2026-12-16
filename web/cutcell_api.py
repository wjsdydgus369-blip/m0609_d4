"""개발자 페이지 "재단 기록" 화면용 읽기 전용 API (팀원 재단셀 설계안 화면 A~E, 12-16).

- A 주문 목록:        GET /api/cutcell/orders
- B·C 배치·절단선:    GET /api/cutcell/orders/<order_id>   (0 = 작업 페이지에서 직접 넣은 선)
- D 힘 그래프:        GET /api/cutcell/strokes/<stroke_pk>/forces
- E 이상 감지 이력:   GET /api/cutcell/anomalies
- 이벤트(비상정지·로봇 알람·연결 끊김): GET /api/cutcell/events
- 조건 튜닝(Optuna):  GET /api/cutcell/tuning   (tuning_trials 표 그대로. 실험 결과가 들어오면 바로 보임)
- 옮기기 기록:        GET /api/cutcell/transfers   (옮기기 스크립트가 아직 없어서 비어 있음, 12-16)
"""

from flask import Blueprint, abort, current_app

import cutcell
import records

bp = Blueprint("cutcell_api", __name__)
FORCE_POINTS_MAX = 3000   # 그래프에 보낼 최대 점 수 (넘으면 고르게 솎음)
BENCHMARK = {   # 팀원 계산(벤치마크 30건 평균, 계산 추정) — 재단셀_DB_UI_반영.md 화면 B
    "travel_input_s": 219, "travel_nn2opt_s": 128, "travel_ortools_s": 105, "solve_s": 6.2, "n": 30}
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
        free = c.execute(
            """SELECT count(*) AS strokes, max(created_at) AS last_at,
                      (SELECT count(*) FROM anomalies a JOIN strokes t USING (stroke_pk)
                        WHERE t.order_id IS NULL AND a.level = 'stop') AS stops
               FROM strokes WHERE order_id IS NULL""").fetchone()
    return {"orders": [dict(r) for r in rows], "free": dict(free)}


@bp.get("/api/cutcell/orders/<int:order_id>")
def order_detail(order_id):
    """주문 상세: 판, 품목, 절단선(모든 시도, 패스 요약·이상 포함). order_id 0 = 작업 페이지 선."""
    with db() as c:
        if order_id == 0:
            order, items, sheets = None, [], []
            where, args = "s.order_id IS NULL", ()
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
            f"""SELECT s.*, b.status AS batch_status FROM strokes s JOIN cut_batches b USING (batch_id)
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
    return {"order": order, "items": items, "sheets": sheets, "strokes": strokes, "benchmark": BENCHMARK,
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
            """SELECT a.*, s.order_id, s.sheet_no, s.seq, s.batch_id, s.started_at, s.ended_at
               FROM anomalies a JOIN strokes s USING (stroke_pk) ORDER BY a.id DESC LIMIT 100""").fetchall()
    return {"anomalies": [dict(r) for r in rows]}


EVENTS_MAX = 50


@bp.get("/api/cutcell/events")
def event_list():
    """최근 이벤트 50건: 화면 비상정지(web), 로봇 알람·연결 끊김(ros, robot_monitor가 /dsr01/error·robot_disconnection으로 받음)."""
    with db() as c:
        rows = c.execute(
            """SELECT e.event_id, e.occurred_at, e.source, e.kind, e.reason, e.success, e.detail,
                      e.batch_id, e.stroke_pk, s.order_id, s.sheet_no, s.seq
               FROM events e LEFT JOIN strokes s USING (stroke_pk) ORDER BY e.event_id DESC LIMIT ?""", (EVENTS_MAX,)).fetchall()
    return {"events": [dict(r) for r in rows]}


@bp.get("/api/cutcell/transfers")
def transfer_list():
    """옮기기 기록(최근 100건). 옮기기 스크립트(팀원)가 오면 채운다 — 지금은 늘 빈 목록."""
    with db() as c:
        rows = c.execute(
            """SELECT t.*, s.order_id, s.sheet_no, s.seq FROM transfers t LEFT JOIN strokes s USING (stroke_pk)
               ORDER BY t.transfer_id DESC LIMIT 100""").fetchall()
    return {"transfers": [dict(r) for r in rows], "script_ready": False}


# 팀원 문서 "Optuna 절단 조건 탐색 · 경로 벤치마크 · 실험 방법"(12-15)의 config/tuning.yaml 값 — 화면 안내용.
# 실제 tuning.yaml을 받으면 그 파일에서 읽도록 바꾼다.
TUNING_PLAN = {
    "source": "팀원 문서 12-15 (config/tuning.yaml)",
    "speed": {"min": 3.0, "max": 8.0, "step": 0.5, "start": 5.0},
    "depth": {"min": 1.5, "max": 3.0, "step": 0.25, "start": 2.5},
    "quality_min": 4, "fail_time_s": 600, "startup_trials": 6, "line_mm": 105,
}


@bp.get("/api/cutcell/tuning")
def tuning():
    """Optuna 시도 기록(tuning_trials). 연구(study)별로 묶고, 조건을 지킨 시도 중 가장 빠른 것을 best로 표시."""
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM tuning_trials ORDER BY study, trial_no")]
    studies = {}
    for row in rows:
        studies.setdefault(row["study"], []).append(row)
    result = []
    for name, trials in studies.items():
        marked = [t for t in trials if t["is_best"] == 1]
        ok = [t for t in trials if t["feasible"] == 1 and t["time_s"] is not None]
        best = marked[-1] if marked else (min(ok, key=lambda t: t["time_s"]) if ok else None)
        result.append({"study": name, "trials": trials, "best_trial": best["trial_no"] if best else None,
                       "best_from": "is_best" if marked else ("computed" if best else None)})
    return {"studies": result, "plan": TUNING_PLAN}
