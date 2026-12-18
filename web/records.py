"""작업 기록 DB 쓰기 도우미 (Flask 요청 밖, 예: 로봇 스크립트를 지켜보는 스레드에서도 쓴다).

- 절단선(strokes) 상태: waiting → running → completed / failed / aborted
- 묶음(cut_batches) 상태: queued → running → completed / failed / aborted
- 주문(orders) 상태: planned → running → done (판이 모두 끝나면)
- 화면 비상정지 같은 일은 events에 남긴다.
"""

import json
import sqlite3

NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
MESSAGE_MAX = 500


def connect(db_path):
    connection = sqlite3.connect(db_path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def start_line(db_path, stroke_pk):
    """선 실행 시작: 선은 running, 묶음은 running."""
    with connect(db_path) as connection:
        connection.execute(f"UPDATE strokes SET status = 'running', started_at = {NOW}, ended_at = NULL, message = NULL "
                           "WHERE stroke_pk = ?", (stroke_pk,))
        connection.execute("UPDATE cut_batches SET status = 'running' WHERE batch_id = "
                           "(SELECT batch_id FROM strokes WHERE stroke_pk = ?) AND status = 'queued'", (stroke_pk,))


def finish_line(connection, stroke_pk, status, message=None):
    """선 실행 끝(같은 연결의 트랜잭션 안에서). 실패·중단이면 묶음도 같은 상태로, 모두 완료면 묶음 완료."""
    message = (message or None) and message[:MESSAGE_MAX]
    connection.execute(f"UPDATE strokes SET status = ?, message = ?, ended_at = {NOW} WHERE stroke_pk = ?",
                       (status, message, stroke_pk))
    batch = connection.execute("SELECT batch_id FROM strokes WHERE stroke_pk = ?", (stroke_pk,)).fetchone()
    if batch is None:
        return
    if status in ("failed", "aborted"):
        connection.execute("UPDATE cut_batches SET status = ?, message = ? WHERE batch_id = ?",
                           (status, message, batch["batch_id"]))
        return
    left = connection.execute("SELECT count(*) FROM strokes WHERE batch_id = ? AND status != 'completed'",
                              (batch["batch_id"],)).fetchone()[0]
    if left == 0:
        connection.execute("UPDATE cut_batches SET status = 'completed' WHERE batch_id = ?", (batch["batch_id"],))
        complete_order_if_done(connection, batch["batch_id"])


def complete_order_if_done(connection, batch_id):
    """주문서에서 시작한 묶음이 끝났을 때: 그 주문의 판이 모두 완료면 주문을 done으로."""
    row = connection.execute("SELECT o.order_id, o.total_tiles FROM cut_batches b JOIN orders o USING (order_id) "
                             "WHERE b.batch_id = ?", (batch_id,)).fetchone()
    if row is None:
        return
    done = connection.execute("SELECT count(DISTINCT sheet_no) FROM cut_batches WHERE order_id = ? AND status = 'completed'",
                              (row["order_id"],)).fetchone()[0]
    if done >= row["total_tiles"]:
        connection.execute("UPDATE orders SET status = 'done' WHERE order_id = ?", (row["order_id"],))


RESTART_MESSAGE = "서버 재시작으로 결과 모름"


def fail_unfinished(db_path):
    """서버가 켜질 때: 전에 "작업 중"이던 선·묶음은 결과를 알 수 없으니 실패로 바꾼다 (2026-12-15, 사용자 결정)."""
    with connect(db_path) as connection:
        changed = connection.execute(
            f"UPDATE strokes SET status = 'failed', message = ?, ended_at = {NOW} WHERE status = 'running'",
            (RESTART_MESSAGE,)).rowcount
        connection.execute("UPDATE cut_batches SET status = 'failed', message = ? WHERE status = 'running'",
                           (RESTART_MESSAGE,))
    return changed


def fail_batch_of_line(db_path, stroke_pk, message):
    """선을 시작하지도 못했을 때(예: 로봇 스크립트 없음): 선은 대기로 두고 묶음만 실패로."""
    with connect(db_path) as connection:
        connection.execute("UPDATE cut_batches SET status = 'failed', message = ? WHERE batch_id = "
                           "(SELECT batch_id FROM strokes WHERE stroke_pk = ?)", (message[:MESSAGE_MAX], stroke_pk))


def fail_open_batch(db_path, batch_id, message):
    """묶음 실행이 중간에 멈췄을 때: 아직 끝나지 않은 묶음이면 실패로 (선이 실패·중단이면 finish_line이 이미 남겼으니 그대로)."""
    with connect(db_path) as connection:
        connection.execute("UPDATE cut_batches SET status = 'failed', message = ? WHERE batch_id = ? AND status IN ('queued', 'running')",
                           (message[:MESSAGE_MAX], batch_id))


def add_event(db_path, source, kind, reason=None, success=None, stroke_pk=None, detail=None):
    """일어난 일 하나. 선 번호를 주면 그 선의 묶음 번호도 같이 남긴다."""
    with connect(db_path) as connection:
        batch_id = None
        if stroke_pk is not None:
            row = connection.execute("SELECT batch_id FROM strokes WHERE stroke_pk = ?", (stroke_pk,)).fetchone()
            batch_id = row["batch_id"] if row else None
            if row is None:
                stroke_pk = None
        connection.execute(
            "INSERT INTO events (source, kind, reason, success, batch_id, stroke_pk, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (source, kind, reason, None if success is None else int(bool(success)), batch_id, stroke_pk,
             None if detail is None else json.dumps(detail, ensure_ascii=False)),
        )


def add_transfer(db_path, batch_id, piece):
    """조각 하나 옮기기 기록(12-18). 자동 공정 로그에서 읽은 값: 집기·놓기 베이스 [x, y], 닿은 z, 수직 힘 변화(공중 기준 N),
    결과 done(집기·놓기 모두 닿음) · skipped(건너뜀) · failed · aborted(비상정지)."""
    with connect(db_path) as connection:
        connection.execute(
            "INSERT INTO transfers (batch_id, piece_no, piece_total, pick_pose, place_pose, pick_contact_z_mm, pick_fz, "
            "place_contact_z_mm, place_fz, result, message, started_at, ended_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (batch_id, piece["no"], piece["total"], json.dumps(piece.get("pick_pose")), json.dumps(piece.get("place_pose")),
             piece.get("pick_z"), piece.get("pick_fz"), piece.get("place_z"), piece.get("place_fz"), piece["result"],
             ("; ".join(piece.get("notes", [])) or None) and "; ".join(piece["notes"])[:MESSAGE_MAX],
             piece.get("started_at"), piece.get("ended_at")))
