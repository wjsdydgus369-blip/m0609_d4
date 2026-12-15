"""작업 기록 DB 쓰기 도우미 (Flask 요청 밖, 예: 로봇 스크립트를 지켜보는 스레드에서도 쓴다).

- 선(cut_lines) 상태: waiting → running → completed / failed / aborted
- 묶음(cut_batches) 상태: queued → running → completed / failed / aborted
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


def start_line(db_path, line_id):
    """선 실행 시작: 선은 running, 묶음은 running."""
    with connect(db_path) as connection:
        connection.execute(f"UPDATE cut_lines SET status = 'running', started_at = {NOW}, ended_at = NULL, message = NULL "
                           "WHERE line_id = ?", (line_id,))
        connection.execute("UPDATE cut_batches SET status = 'running' WHERE batch_id = "
                           "(SELECT batch_id FROM cut_lines WHERE line_id = ?) AND status = 'queued'", (line_id,))


def finish_line(db_path, line_id, status, message=None):
    """선 실행 끝. 실패·중단이면 묶음도 같은 상태로, 남은 선이 없고 모두 완료면 묶음 완료."""
    message = (message or None) and message[:MESSAGE_MAX]
    with connect(db_path) as connection:
        connection.execute(f"UPDATE cut_lines SET status = ?, message = ?, ended_at = {NOW} WHERE line_id = ?",
                           (status, message, line_id))
        batch = connection.execute("SELECT batch_id FROM cut_lines WHERE line_id = ?", (line_id,)).fetchone()
        if batch is None:
            return
        if status in ("failed", "aborted"):
            connection.execute("UPDATE cut_batches SET status = ?, message = ? WHERE batch_id = ?",
                               (status, message, batch["batch_id"]))
            return
        left = connection.execute("SELECT count(*) FROM cut_lines WHERE batch_id = ? AND status != 'completed'",
                                  (batch["batch_id"],)).fetchone()[0]
        if left == 0:
            connection.execute("UPDATE cut_batches SET status = 'completed' WHERE batch_id = ?", (batch["batch_id"],))


RESTART_MESSAGE = "서버 재시작으로 결과 모름"


def fail_unfinished(db_path):
    """서버가 켜질 때: 전에 "작업 중"이던 선·묶음은 결과를 알 수 없으니 실패로 바꾼다 (2026-12-15, 사용자 결정).
    바꾼 선 개수를 돌려준다."""
    with connect(db_path) as connection:
        changed = connection.execute(
            f"UPDATE cut_lines SET status = 'failed', message = ?, ended_at = {NOW} WHERE status = 'running'",
            (RESTART_MESSAGE,)).rowcount
        connection.execute("UPDATE cut_batches SET status = 'failed', message = ? WHERE status = 'running'",
                           (RESTART_MESSAGE,))
    return changed


def fail_batch_of_line(db_path, line_id, message):
    """선을 시작하지도 못했을 때(예: 로봇 스크립트 없음): 선은 대기로 두고 묶음만 실패로."""
    with connect(db_path) as connection:
        connection.execute("UPDATE cut_batches SET status = 'failed', message = ? WHERE batch_id = "
                           "(SELECT batch_id FROM cut_lines WHERE line_id = ?)", (message[:MESSAGE_MAX], line_id))


def add_event(db_path, source, kind, reason=None, success=None, line_id=None, detail=None):
    """일어난 일 하나. 선 번호를 주면 그 선의 묶음 번호도 같이 남긴다."""
    with connect(db_path) as connection:
        batch_id = None
        if line_id is not None:
            row = connection.execute("SELECT batch_id FROM cut_lines WHERE line_id = ?", (line_id,)).fetchone()
            batch_id = row["batch_id"] if row else None
            if row is None:
                line_id = None
        connection.execute(
            "INSERT INTO events (source, kind, reason, success, batch_id, line_id, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (source, kind, reason, None if success is None else int(bool(success)), batch_id, line_id,
             None if detail is None else json.dumps(detail, ensure_ascii=False)),
        )
