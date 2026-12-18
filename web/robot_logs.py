"""로봇 실행 로그 받기 · 읽기 (12-18 사용자: "HMI 통해서 진행된 작업만이 아니라 모든 기록을 다 받아서 분석할 수 있게").

로봇 컴퓨터의 run_log.py가 스크립트마다(auto_process · line_cut · home · material_grip · line_follow) 화면 출력을 logs/run_*.log로 남기고
POST /api/robot/logs로 보낸다(예전 자동 공정 자식 로그 auto_line_* · auto_grip_*도). 웹은
  robot_logs      원본 로그 (host + file 하나, 다시 오면 덮어씀)
  robot_jobs      로그 하나 = 작업 하나: 종류 · 출처(직접/웹 묶음) · 시작 · 끝 · 결과 · 소재 · 단계 수 · 건너뜀 수
  robot_job_steps 단계 줄(STAGE · SKIP · 중단 · 선 결과)과 시각
  transfers       직접 실행한 자동 공정의 조각 옮기기 (웹으로 실행한 것은 웹이 이미 남김 → 겹치지 않게 source가 web이면 안 넣음)
로 바꿔 넣는다. 로그 형식: 줄 앞 "시각<TAB>"(run_*만), 첫 줄 "#RUN_LOG {json}", 끝 줄 "#RUN_LOG_END {json}".

API
  POST /api/robot/logs                  {host, file, size, mtime, text, live} (gzip 가능)
  GET  /api/robot/jobs?kind=&source=&host=&limit=   작업 목록 (자식 로그 중 부모에 들어 있는 것은 뺌)
  GET  /api/robot/jobs/<log_id>         작업 하나: 단계 · 조각 · 같은 시간대 재단 기록(robot_runs) · 원본 로그
"""
import json
import math
import re
import zlib
from datetime import datetime

from flask import Blueprint, abort, current_app, request

import records
from safe_arm_link import PIECE_SKIP, PIECE_STAGE, PIECE_TOUCH

bp = Blueprint("robot_logs", __name__)
UNPACKED_MAX = 32 * 1024 * 1024
TIME_PREFIX = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)\t")
FILE_NAME = re.compile(r"^(?:run_([a-z_]+)_(\d{8}_\d{6})_(\d+)|auto_(line|grip)_(\d+)(?:_[^.]*)?)\.log$")
AUTO_HEAD = re.compile(r"^자동 공정: 소재 (\S+), 선 (\d+)개 → 조각 (\d+)개")
CUT_HEAD = re.compile(r"^소재 (\S+?): 두께")
STEP_KINDS = (("STAGE ", "stage"), ("SKIP ", "skip"), ("LINE_START ", "line"), ("LINE_RESULT ", "line"), ("중단", "stop"), ("REPLY_LOST", "stop"),
              ("STOP_FAILED", "stop"), ("  이어갈 수 없음", "stop"))


def db():
    return records.connect(current_app.config["DB_PATH"])


def split_lines(text):
    """원본 로그 → [(시각 또는 None, 글자)], 머리 · 끝 json"""
    head, end, out = {}, {}, []
    for raw in text.splitlines():
        t = None
        if m := TIME_PREFIX.match(raw):
            t, raw = m.group(1), raw[m.end():]
        if raw.startswith("#RUN_LOG_END "):
            end = _json(raw[13:])
        elif raw.startswith("#RUN_LOG "):
            head = _json(raw[9:])
        else:
            out.append((t, raw))
    return head, end, out


def _json(s):
    try:
        v = json.loads(s)
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _seconds(a, b):
    try:
        return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds(), 3)
    except (TypeError, ValueError):
        return None


def parse(c, log_id):
    """robot_logs 하나 → robot_jobs · robot_job_steps · transfers(직접 실행 자동 공정) 다시 채움"""
    log = c.execute("SELECT * FROM robot_logs WHERE log_id = ?", (log_id,)).fetchone()
    head, end, lines = split_lines(log["text"] or "")
    name = FILE_NAME.match(log["file"])
    if head.get("kind"):
        kind = head["kind"]
    elif name and name.group(1):
        kind = name.group(1)
    elif name and name.group(4):
        kind = f"auto_{name.group(4)}"
    else:
        kind = "unknown"
    parent = int(name.group(5)) if name and name.group(5) else None
    pid = head.get("pid") or (int(name.group(3)) if name and name.group(3) else None)
    source = head.get("source") or "unknown"
    web_batch = int(source[4:]) if source.startswith("web:") and source[4:].isdigit() else None
    # 로봇 시각은 그 컴퓨터의 한국 시간(시간대 없음) → 웹 표는 모두 UTC(Z)
    started = head.get("started_at") or next((t for t, _ in lines if t), None)
    ended = end.get("ended_at") or next((t for t, _ in reversed(lines) if t), None) or log["mtime"]
    if not started and not head:   # 예전 자식 로그: 시각이 없음 → 파일 시각
        started = log["mtime"]
    started, ended = _utc(started), _utc(ended)
    material = n_lines = n_pieces = None
    steps, message = [], None
    for t, text in lines:
        if m := AUTO_HEAD.match(text):
            material, n_lines, n_pieces = m.group(1), int(m.group(2)), int(m.group(3))
        elif material is None and (m := CUT_HEAD.match(text)):
            material = m.group(1)
        for prefix, step_kind in STEP_KINDS:
            if text.startswith(prefix):
                steps.append((_utc(t), step_kind, text.strip()[:500]))
                break
        if text.strip():
            message = text.strip()
    code = end.get("exit_code") if end else None
    if code == 0 and any("REPLY_LOST" in s[2] for s in steps):
        code = 5   # safety.watch는 raise SystemExit(5)라 run_log가 코드를 못 봄
    if end:
        if code == 0:
            result = "ok"
        elif kind == "auto_process" and str(code) == "2" and any(s[1] == "skip" for s in steps) and not any(s[1] == "stop" for s in steps):
            result = "partial"   # 끝까지 갔지만 건너뛴 단계가 있음(auto_faults.exit_code 2)
        else:
            result = "failed"
    elif log["live"]:
        result = "running"
    elif head:
        result = "stopped"   # 머리는 있는데 끝 줄이 없음 = 비상정지 · 강제 종료로 끊김
    else:
        result = "unknown" if not any(s[1] == "stop" for s in steps) else "failed"
    covered = 0
    if parent is not None:
        covered = int(c.execute("SELECT 1 FROM robot_jobs WHERE host = ? AND kind = 'auto_process' AND pid = ?",
                                (log["host"], parent)).fetchone() is not None)
    job = {"log_id": log_id, "host": log["host"], "kind": kind, "source": source, "web_batch_id": web_batch, "pid": pid,
           "parent_pid": parent, "covered": covered, "argv": json.dumps(head.get("argv"), ensure_ascii=False) if head.get("argv") else None,
           "started_at": started, "ended_at": ended, "duration_s": _seconds(started, ended) if started and ended else None,
           "material": material, "lines": n_lines, "pieces": n_pieces, "exit_code": None if code is None else str(code),
           "result": result, "message": message and message[:500], "stages": sum(s[1] == "stage" for s in steps),
           "skips": sum(s[1] == "skip" for s in steps)}
    c.execute("DELETE FROM robot_job_steps WHERE log_id = ?", (log_id,))
    c.execute(f"INSERT OR REPLACE INTO robot_jobs ({', '.join(job)}) VALUES ({', '.join('?' * len(job))})", list(job.values()))
    c.executemany("INSERT INTO robot_job_steps (log_id, seq, t, kind, text) VALUES (?, ?, ?, ?, ?)",
                  [(log_id, i, t, k, x) for i, (t, k, x) in enumerate(steps, 1)])
    if kind == "auto_process" and pid is not None:   # 부모가 왔으면 그 자식 로그는 부모에 들어 있음
        c.execute("UPDATE robot_jobs SET covered = 1 WHERE host = ? AND parent_pid = ?", (log["host"], pid))
    c.execute("DELETE FROM transfers WHERE robot_log_id = ?", (log_id,))
    if kind == "auto_process" and web_batch is None:
        for piece in pieces(lines, result):
            c.execute("INSERT INTO transfers (robot_log_id, source, piece_no, piece_total, pick_pose, place_pose, pick_contact_z_mm, pick_fz, "
                      "place_contact_z_mm, place_fz, result, message, started_at, ended_at) VALUES (?, 'direct', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (log_id, piece["no"], piece["total"], json.dumps(piece.get("pick_pose")), json.dumps(piece.get("place_pose")),
                       piece.get("pick_z"), piece.get("pick_fz"), piece.get("place_z"), piece.get("place_fz"), piece["result"],
                       "; ".join(piece["notes"])[:500] or None, piece.get("started_at"), piece.get("ended_at")))
    return job


def pieces(lines, result):
    """자동 공정 로그 → 조각 옮기기 (웹 safe_arm_link.PieceLog와 같은 규칙: 집기 STAGE에서 열고 그 조각 놓기가 아닌 다음 STAGE에서 닫음)"""
    out, piece, act, last_t = [], None, None, None

    def close(unfinished=None):
        nonlocal piece
        if piece is None:
            return
        done = piece.get("pick_z") is not None and piece.get("place_z") is not None
        piece["result"] = unfinished if unfinished and not done else ("done" if done and not piece["notes"] else "skipped")
        piece["ended_at"] = _utc(last_t)
        out.append(piece)
        piece = None

    for t, text in lines:
        last_t = t or last_t
        if text.startswith("STAGE "):
            stage = PIECE_STAGE.match(text)
            same = stage and piece and int(stage.group(1)) == piece["no"] and stage.group(3) == "놓기"
            if not same:
                close()
            if stage:
                if not same:
                    piece = {"no": int(stage.group(1)), "total": int(stage.group(2)), "notes": [], "started_at": _utc(t)}
                act = "pick" if stage.group(3) == "집기" else "place"
                piece[f"{act}_pose"] = [float(stage.group(4)), float(stage.group(5))]
            continue
        if piece is None:
            continue
        if touch := PIECE_TOUCH.match(text):
            piece[f"{act}_fz"] = float(touch.group(3))
            if touch.group(1) == "접촉":
                piece[f"{act}_z"] = float(touch.group(2))
        elif skip := PIECE_SKIP.match(text):
            piece["notes"].append(f"{skip.group(2)}: {skip.group(3)}")
    close({"ok": None, "running": None, "stopped": "aborted"}.get(result, "failed"))
    return out


@bp.post("/api/robot/logs")
def receive():
    raw = request.get_data()
    if request.headers.get("Content-Encoding", "").lower() == "gzip":
        unpack = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            raw = unpack.decompress(raw, UNPACKED_MAX)
        except zlib.error:
            abort(400, description="gzip을 풀지 못했어요.")
        if unpack.unconsumed_tail:
            abort(413, description="로그가 너무 커요.")
    try:
        data = json.loads(raw)
    except ValueError:
        abort(400, description="JSON이 아니에요.")
    if not isinstance(data, dict) or set(data) - {"host", "file", "size", "mtime", "text", "live"}:
        abort(400, description="host, file, size, mtime, text, live만 보낼 수 있어요.")
    host, file, text = data.get("host"), data.get("file"), data.get("text")
    if not isinstance(host, str) or not host.strip() or not isinstance(file, str) or not FILE_NAME.match(file) or not isinstance(text, str):
        abort(400, description="host, file(run_*.log · auto_line_*.log · auto_grip_*.log), text가 있어야 해요.")
    size = data.get("size") if type(data.get("size")) is int else len(text.encode())
    mtime = data.get("mtime") if isinstance(data.get("mtime"), str) else None
    with db() as c:
        c.execute("""INSERT INTO robot_logs (host, file, size, mtime, live, text) VALUES (?, ?, ?, ?, ?, ?)
                     ON CONFLICT (host, file) DO UPDATE SET size = excluded.size, mtime = excluded.mtime, live = excluded.live,
                       text = excluded.text, received_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')""",
                  (host.strip(), file, size, mtime, int(bool(data.get("live"))), text))
        log_id = c.execute("SELECT log_id FROM robot_logs WHERE host = ? AND file = ?", (host.strip(), file)).fetchone()[0]
        job = parse(c, log_id)
        c.execute("SAVEPOINT mirror")   # 재단 기록으로 옮기기는 덤: 실패하면 그것만 되돌리고 로그는 받음
        try:
            mirror_job(c, log_id)
            c.execute("RELEASE mirror")
        except Exception as error:
            c.execute("ROLLBACK TO mirror")
            c.execute("RELEASE mirror")
            current_app.logger.warning("robot_logs mirror_job #%s 실패: %r", log_id, error)
    return {"log_id": log_id, "kind": job["kind"], "result": job["result"], "steps": job["stages"]}, 201


@bp.get("/api/robot/jobs")
def job_list():
    """작업 목록(최근 것부터). kind · source(direct · web · unknown) · host로 거름. 부모 로그에 들어 있는 자식 로그는 뺌"""
    where, args = ["j.covered = 0"], []
    for key in ("kind", "host"):
        if value := request.args.get(key):
            where.append(f"j.{key} = ?")
            args.append(value)
    if source := request.args.get("source"):
        where.append("j.source LIKE ?" if source == "web" else "j.source = ?")
        args.append("web:%" if source == "web" else source)
    limit = min(max(request.args.get("limit", 200, type=int), 1), 1000)
    with db() as c:
        rows = [dict(r) for r in c.execute(
            f"""SELECT j.*, l.file, l.size, l.received_at,
                       (SELECT count(*) FROM transfers t WHERE t.robot_log_id = j.log_id) AS transfers
                FROM robot_jobs j JOIN robot_logs l USING (log_id) WHERE {' AND '.join(where)}
                ORDER BY j.started_at DESC, j.log_id DESC LIMIT ?""", args + [limit])]
        kinds = [dict(r) for r in c.execute(
            "SELECT kind, count(*) AS n, sum(result = 'ok') AS ok FROM robot_jobs WHERE covered = 0 GROUP BY kind ORDER BY n DESC")]
    return {"jobs": rows, "kinds": kinds}


@bp.get("/api/robot/jobs/<int:log_id>")
def job_detail(log_id):
    with db() as c:
        job = c.execute("SELECT j.*, l.file, l.size, l.received_at, l.text FROM robot_jobs j JOIN robot_logs l USING (log_id) "
                        "WHERE j.log_id = ?", (log_id,)).fetchone()
        if job is None:
            abort(404, description=f"#{log_id} 작업 기록이 없어요.")
        job = dict(job)
        steps = [dict(r) for r in c.execute("SELECT seq, t, kind, text FROM robot_job_steps WHERE log_id = ? ORDER BY seq", (log_id,))]
        transfers = [dict(r) for r in c.execute("SELECT * FROM transfers WHERE robot_log_id = ? ORDER BY piece_no", (log_id,))]
        if job["web_batch_id"]:   # 웹으로 실행한 작업: 웹이 남긴 조각 기록
            transfers = [dict(r) for r in c.execute("SELECT * FROM transfers WHERE batch_id = ? ORDER BY piece_no", (job["web_batch_id"],))]
        cuts = []
        if job["started_at"] and job["ended_at"]:   # 이 작업 동안 끝난 재단(robot_runs, 같은 컴퓨터, 시각은 로봇 한국 시간)
            local = [(datetime.fromisoformat(job[k].rstrip("Z")) + KST).isoformat() for k in ("started_at", "ended_at")]
            cuts = [dict(r) for r in c.execute(
                """SELECT r.robot_run_id, r.local_run_id, r.started_at, r.ended_at, r.material, r.batch, r.result, r.exit_code, r.total_s,
                          r.x1, r.y1, r.x2, r.y2, r.mat_z, r.passes,
                          (SELECT s.stroke_pk FROM strokes s WHERE s.robot_run_id = r.robot_run_id) AS stroke_pk
                   FROM robot_runs r WHERE r.host = ? AND r.ended_at >= ? AND r.started_at <= ? ORDER BY r.started_at""",
                (job["host"], local[0], local[1]))]
    text = job.pop("text") or ""
    return {"job": job, "steps": steps, "transfers": transfers, "cuts": cuts,
            "text": "\n".join(t for _, t in split_lines(text)[2])[-200_000:]}


# ── 직접 실행 기록을 웹 표로 옮기기 (12-18) ──
# 기록 · 분석 · RLS 화면은 웹 표(cut_batches · strokes · stroke_passes · force_samples · rls_estimates)를 읽는다.
# 로봇에서 직접 돌린 재단(robot_runs, 출처가 웹이 아닌 것)과 끝 줄 없이 끊긴 재단(robot_jobs)을 같은 꼴로 넣고 origin = 'direct'로 표시한다.
#   묶음 = 로봇 컴퓨터 + --batch 이름(없으면 run마다). 좌표: strokes는 지그 좌표(x, −화면 y). 시각: 로봇은 한국 시간(+9) → 웹은 UTC(Z)
#   force_samples x · y · z는 로봇 CSV 그대로(record.py: 베이스 좌표, 웹 재단과 같음). dist_mm · z_min도 웹(cutcell.store_run)과 같은 식
import socket
from datetime import timedelta

import cutcell

KST = timedelta(hours=9)
STAGE_CUT = re.compile(r"^STAGE 절단 (\d+)/(\d+): \((-?[\d.]+),(-?[\d.]+)\)→\((-?[\d.]+),(-?[\d.]+)\)")


def _utc(local):
    if isinstance(local, str) and local.endswith("Z"):
        return local
    try:
        return (datetime.fromisoformat(local) - KST).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    except (TypeError, ValueError):
        return None


def is_web_run(c, run):
    """웹이 실행한 재단이면 True (웹 기록이 이미 있음 → 옮기지 않음)"""
    source = run["source"] or ""
    if source.startswith("web:"):
        return True
    if source:   # direct
        return False
    batch = (run["batch"] or "").strip()   # 출처 열이 생기기 전 기록: 웹 서버 컴퓨터에서 웹 묶음 번호로 돈 것은 웹 것
    return run["host"] == socket.gethostname() and batch.isdigit() and \
        c.execute("SELECT 1 FROM cut_batches WHERE batch_id = ? AND origin IS NULL", (int(batch),)).fetchone() is not None


def _batch(c, host, name, material, started):
    name = (name or "").strip() or None
    row = c.execute("SELECT batch_id FROM cut_batches WHERE origin = 'direct' AND robot_host = ? AND robot_batch IS ?",
                    (host, name)).fetchone() if name else None
    if row:
        return row[0]
    return c.execute("INSERT INTO cut_batches (created_at, status, material_key, origin, robot_host, robot_batch) "
                     "VALUES (?, 'running', ?, 'direct', ?, ?)", (started or _utc(datetime.now().isoformat()), material, host, name)).lastrowid


def _batch_status(c, batch_id):
    states = [r[0] for r in c.execute("SELECT status FROM strokes WHERE batch_id = ?", (batch_id,))]
    status = "aborted" if "aborted" in states else "failed" if "failed" in states else "completed" if states else "failed"
    c.execute("UPDATE cut_batches SET status = ? WHERE batch_id = ?", (status, batch_id))


def _next_seq(c, batch_id):
    return (c.execute("SELECT max(seq) FROM strokes WHERE batch_id = ?", (batch_id,)).fetchone()[0] or 0) + 1


def mirror_run(c, robot_run_id, values=None):
    """robot_runs 하나 → strokes 하나(+ 패스 · 힘 · RLS). 웹이 실행한 것이나 이미 옮긴 것은 건너뜀 → stroke_pk 또는 None"""
    run = c.execute("SELECT * FROM robot_runs WHERE robot_run_id = ?", (robot_run_id,)).fetchone()
    if run is None or is_web_run(c, run) or \
            c.execute("SELECT 1 FROM strokes WHERE robot_run_id = ?", (robot_run_id,)).fetchone():
        return None
    materials, params, positions = values or cutcell.read_values()
    started, ended = _utc(run["started_at"]), _utc(run["ended_at"])
    batch_id = _batch(c, run["host"], run["batch"] or f"run_{run['local_run_id']}", run["material"], started)
    flip = -1 if run["hmi"] else 1   # --hmi면 화면 좌표(y 아래 +) → 지그 좌표 y = −화면 y
    passes = [dict(r) for r in c.execute("SELECT * FROM robot_passes WHERE robot_run_id = ? ORDER BY pass_no", (robot_run_id,))]
    code = run["exit_code"]
    status = "completed" if code == 0 else "failed"
    message = None if code == 0 else f"종료 코드 {code}: {run['result'] or '이유 없음'}"
    stroke = {"batch_id": batch_id, "seq": _next_seq(c, batch_id), "start_x": run["x1"], "start_y": flip * run["y1"],
              "end_x": run["x2"], "end_y": flip * run["y2"], "length_mm": run["line_len"], "overcut_start_mm": run["lead_in"],
              "overcut_end_mm": run["overrun"], "planned_passes": run["passes"], "cut_speed_mm_s": run["cut_vel"],
              "started_at": started, "ended_at": ended, "actual_time_s": run["cut_s"], "mode": "cut", "exit_code": code,
              "result": run["result"], "passes_done": len(passes), "arrive_err_mm": passes[-1]["end_err_mm"] if passes else None,
              "dir_err_deg": run["rot_err"], "log_file": run["csv_path"], "status": status, "message": message, "created_at": started,
              "material_key": run["material"], "mat_z_mm": run["mat_z"], "mat_z_reused": run["mat_z_reused"], "tcp_name": run["tcp_name"],
              "mat_clear_mm": run["mat_clear"], "origin": "direct", "robot_run_id": robot_run_id}
    if None in (stroke["start_x"], stroke["start_y"], stroke["end_x"], stroke["end_y"]):
        return None
    pk = c.execute(f"INSERT INTO strokes ({', '.join(stroke)}) VALUES ({', '.join('?' * len(stroke))})", list(stroke.values())).lastrowid
    samples, start_xy = [], {}
    for r in c.execute("SELECT * FROM robot_samples WHERE robot_run_id = ? ORDER BY t", (robot_run_id,)):
        k, dist = r["pass_no"], None
        if k is not None and r["phase"] == "cut" and r["x"] is not None:
            start_xy.setdefault(k, (r["x"], r["y"]))
            dist = math.hypot(r["x"] - start_xy[k][0], r["y"] - start_xy[k][1])
        samples.append((pk, k, r["phase"], r["t"], r["x"], r["y"], r["z"], r["a"], r["b"], r["c"], r["fx"], r["fy"], r["fz"],
                        r["mx"], r["my"], r["mz"], r["f_along"], r["f_side"], dist, r["event"]))
    c.executemany("INSERT INTO force_samples VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", samples)
    ref, tol = (materials.get("MATERIALS") or {}).get(run["material"] or "", {}).get("rls_k"), params.get("RLS_TOL")
    for p in passes:
        zs = [cutcell.to_material(positions, (s[4], s[5], s[6]))[2] for s in samples
              if s[1] == p["pass_no"] and s[2] == "cut" and s[4] is not None]
        zs = [z for z in zs if z is not None]
        lat = [abs(s[17]) for s in samples if s[1] == p["pass_no"] and s[2] == "cut" and s[17] is not None]
        c.execute("""INSERT OR REPLACE INTO stroke_passes (stroke_pk, pass_no, depth_target_mm, z_min, resist_mean, resist_max,
                         lat_mean, lat_max, fz_mean, duration_s, result, message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                  (pk, p["pass_no"], p["depth_z"], min(zs) if zs else None, p["fa_mean"], p["fa_max"],
                   sum(lat) / len(lat) if lat else None, p["fs_max"], p["fz_mean"], p["secs"], "ok" if (p["result"] or "cut_end") == "cut_end" else p["result"],
                   "로봇 직접 실행 기록(cut_log.db)"))
        if p["rls_k"] is not None:
            judged = ref is not None and tol is not None
            match = int(abs(p["rls_k"] - ref) <= tol * ref) if judged else None
            c.execute("""INSERT INTO rls_estimates (stroke_pk, pass_no, material_key, k_est, a_fixed, k_var, predicted_material, match, created_at)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                      (pk, p["pass_no"], run["material"], p["rls_k"], params.get("RLS_A"), p["rls_p"],
                       (run["material"] if match else "다른소재") if judged else None, match, ended))
    # 이상(정지 이력): 웹 재단과 같은 규칙(cutcell.store_run) — 종료 코드 2 · 4면 그때 줄(event = 이유, 없으면 그 패스 마지막 줄)
    if code in cutcell.ANOMALY_CODES:
        bad = next((p for p in passes if (p["result"] or "ok") not in ("ok", "cut_end")), None)
        reason = run["result"] or (bad and bad["result"]) or "error"
        pass_no = bad["pass_no"] if bad else None
        at = next((x for x in reversed(samples) if x[19] == reason), None) \
            or next((x for x in reversed(samples) if pass_no is None or x[1] == pass_no), None)
        value = threshold = None
        if at and reason == "side_force_limit" and at[10] is not None:
            value, threshold = math.hypot(at[10], at[11]), params.get("SIDE_LIMIT")
        elif at and reason == "z_force_limit":
            value, threshold = at[12], params.get("Z_LIMIT")
        mx = my = None
        if at and at[4] is not None:
            mx, my, _ = cutcell.to_material(positions, (at[4], at[5], at[6]))
        c.execute("""INSERT INTO anomalies (stroke_pk, pass_no, level, code, message, value, threshold, t, x, y, fx_at, fy_at, fz_at, source, created_at)
                     VALUES (?, ?, 'stop', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'live', ?)""",
                  (pk, pass_no, reason, f"로봇 직접 실행 · 종료 코드 {code}: {reason}", value, threshold, at[3] if at else None, mx, my,
                   at[10] if at else None, at[11] if at else None, at[12] if at else None, ended or started))
    # 팀원 측정 CSV로 넣은 RLS(12-17, 선 없이 시작 시각만)가 이 재단 것이면 이 선에 붙임 (cut_log.db에는 그때 RLS 열이 없었음)
    c.execute("UPDATE rls_estimates SET stroke_pk = ? WHERE stroke_pk IS NULL AND created_at = ?", (pk, started))
    _batch_status(c, batch_id)
    return pk


def mirror_job(c, log_id):
    """끝 줄 없이 끊긴(비상정지 · 강제 종료) 직접 실행 재단 → strokes(aborted). 재단 기록(robot_runs)은 끝까지 간 것만 있어서.
    line_cut 로그면 그 선, auto_process 로그면 시작했는데 결과 줄이 없는 선. 다시 받으면 지우고 다시 넣음"""
    old = [r[0] for r in c.execute("SELECT DISTINCT batch_id FROM strokes WHERE robot_log_id = ?", (log_id,))]
    c.execute("DELETE FROM strokes WHERE robot_log_id = ?", (log_id,))
    for b in old:
        _batch_status(c, b)
    job = c.execute("SELECT * FROM robot_jobs WHERE log_id = ?", (log_id,)).fetchone()
    if job is None or job["source"].startswith("web:") or job["result"] != "stopped" or job["kind"] not in ("line_cut", "auto_process"):
        return []
    head, _, lines = split_lines(c.execute("SELECT text FROM robot_logs WHERE log_id = ?", (log_id,)).fetchone()[0] or "")
    argv = [str(a) for a in (head.get("argv") or [])[1:]]   # line_cut.py와 같게: sys.argv[1:], --이름=값 / 자리 인자
    opt = {a[2:].split("=", 1)[0]: a.split("=", 1)[1] if "=" in a else "" for a in argv if a.startswith("--")}
    cut, material = None, job["material"]
    if job["kind"] == "line_cut":
        nums = [a for a in argv if not a.startswith("--")][:4]
        try:
            nums = [float(v) for v in nums]
        except ValueError:
            nums = []
        if len(nums) == 4:
            cut = nums + [job["started_at"], "hmi" in opt, opt.get("batch")]
    else:
        stage, open_line = None, False
        for t, text in lines:
            if m := STAGE_CUT.match(text):
                stage = [float(m.group(i)) for i in range(3, 7)] + [t, True, opt.get("batch") or f"auto_{job['pid']}"]
            elif text.startswith("LINE_START "):
                open_line = True
            elif text.startswith("LINE_RESULT "):
                open_line = False
        cut = stage if open_line else None
    if not cut:
        return []
    x1, y1, x2, y2, at, hmi, batch = cut
    flip = -1 if hmi else 1
    started = at if job["kind"] == "line_cut" else _utc(at)   # line_cut은 job 시작(UTC), auto_process는 로그 줄 시각(한국)
    batch_id = _batch(c, job["host"], batch or f"log_{log_id}", material, started)
    stroke = {"batch_id": batch_id, "seq": _next_seq(c, batch_id), "start_x": x1, "start_y": flip * y1, "end_x": x2, "end_y": flip * y2,
              "length_mm": math.hypot(x2 - x1, y2 - y1), "started_at": started, "ended_at": job["ended_at"], "mode": "cut",
              "status": "aborted", "message": "기록이 끝 줄 없이 끊김(비상정지 · 강제 종료로 추정)", "created_at": started,
              "material_key": material, "origin": "direct", "robot_log_id": log_id}
    pk = c.execute(f"INSERT INTO strokes ({', '.join(stroke)}) VALUES ({', '.join('?' * len(stroke))})", list(stroke.values())).lastrowid
    _batch_status(c, batch_id)
    return [pk]


def mirror_all(c):
    """아직 옮기지 않은 직접 실행 기록 전부 (서버를 켤 때)"""
    values = cutcell.read_values()
    n = sum(mirror_run(c, r[0], values) is not None for r in c.execute(
        "SELECT robot_run_id FROM robot_runs r WHERE NOT EXISTS (SELECT 1 FROM strokes s WHERE s.robot_run_id = r.robot_run_id) "
        "ORDER BY started_at").fetchall())
    for r in c.execute("SELECT log_id FROM robot_jobs j WHERE result = 'stopped' AND NOT EXISTS "
                       "(SELECT 1 FROM strokes s WHERE s.robot_log_id = j.log_id)").fetchall():
        n += len(mirror_job(c, r[0]))
    return n
