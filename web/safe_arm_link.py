"""묶음(타일 1장 또는 작업 페이지 대기열)의 선을 차례로 safe_arm 로봇 스크립트로 자른다
(2026-12-14 연결, 12-16 실제 재단, 12-17 선 보내기를 화면에서 서버로 옮김).

- 실행 단위(사용자 결정 12-17): POST /api/robot/run {batch_id, home_first} 한 번 = 묶음 하나. 서버 스레드(_work)가 선을 끝까지 보내므로
  화면을 떠나거나 태블릿이 꺼져도 이어진다. 다음 타일은 사람이 판을 바꾸고 다시 눌러야 시작한다. 진행은 GET /api/robot/run.
- 선 하나라도 실패하거나 비상정지를 누르면 남은 선은 보내지 않는다.
- 실제 재단(사용자 결정 12-16): safe_arm cutter/logic/line_cut.py (팀원 12-16 모듈화, dev/arm 76beed0).
  `python3 -u line_cut.py x1 y1 x2 y2 --hmi [--batch=묶음번호]` — HMI 화면 좌표를 그대로 넘기고 --hmi로 스크립트가 y 부호를 바꾼다.
  같은 묶음이면 스크립트가 앞 선의 매트 높이를 다시 쓴다(logs/mat_state.json).
- 주문서 ③ 타일(12-17): 자동 공정 test/auto_process.py 하나로 타일 1장을 끝까지 — 공급소에서 집기 → 지그 위에서 3초 멈춤(사람이 떼서 지그에
  넣음, 흡착판 = 양면테이프) → 칼로 바꿔 선마다 line_cut.py → 흡착 그리퍼로 바꿔 조각 옮기기. 선 시작·끝은 이 스크립트가 찍는
  LINE_START·LINE_RESULT 줄로 알고 선마다 똑같이 기록한다. 작업 페이지는 재단만(line_cut.py).
  팀원 12-18(safe_arm 9cd9c4d): 선 재단·조각 집기·놓기가 실패해도 "SKIP 단계: 까닭" 줄을 찍고 다음 단계로 이어간다(사용자: 팀원 쪽에 맞춤).
  끝나면 흡착 그리퍼까지 내려놓고 홈으로. 건너뛴 단계가 있으면 종료 코드 2.
- 이어 자르기(12-18, 팀원 main 4f75705 line_cut.py --resume-pass=k, 사용자 결정): 작업 페이지 묶음이 재단 중에 멈추면
  멈춘 선의 로그에서 매트 높이(MAT_Z)와 마지막으로 끝난 패스를 읽어 resume {line, pass, mat_z}로 기억한다.
  POST /api/robot/run {batch_id, resume_from: 멈춘 묶음}이면 새 묶음의 첫 선(= 멈춘 선)에 --resume-pass=k --mat-z=높이를 붙인다.
  칼이 꽂힌 자리·높이·방향이 맞는지는 스크립트가 보고, 안 맞으면 움직이지 않고 종료 1. 서버를 다시 켜면 잊는다.
- 종료 코드(line_cut.py): 0 = 끝, 1 = 움직이기 전 중단(입력·연결·회전), 2 = 재단 중 중단(힘 초과·접촉 없음 등, 상승 후).
- 진행: 표준 출력의 `STAGE 준비 / 회전 / 하강 / 패스 k/P` 줄로 지금 단계를 알린다(GET 응답의 stage).
- 한 번에 하나만 돈다. 화면 비상정지(POST /api/estop)는 stop_script()로 이 스크립트를 끝내고 로봇에 move_stop을 보낸다.
  스크립트를 끝내면 상승도 하지 않으므로 칼이 그 자리에 남는다.
- 기록(12-16 재단셀 DB): line_id(= strokes.stroke_pk)를 같이 받으면 strokes 상태를 running → completed/failed/aborted로 남기고,
  끝나면 cutcell.record_run이 로그·힘 CSV로 strokes 실제 열 · stroke_passes · force_samples · anomalies를 채운다.
- 홈 후퇴(12-17, 팀원 답변): home_first → cutter/logic/home.py(인자 없음, = ./safe_arm.sh home). 칼을 천천히 들고 홈 자세로.
  종료 코드 0 도착, 1 움직이기 전 중단, 2 이동 실패, 마지막 줄 = 이유. 도착하면 이어서 첫 선부터 재단.
- 소재: 주문서에서 시작한 선이면 그 주문 소재를 --material로 넘긴다(작업 페이지는 materials.py CURRENT).
"""

import json
import math
import os
import re
import runpy
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from flask import Blueprint, abort, current_app, request

import cutcell
import records
from cutcell import LOG_DIR, LOGIC_DIR

SCRIPT = LOGIC_DIR / "line_cut.py"
HOME_SCRIPT = LOGIC_DIR / "home.py"
AUTO_SCRIPT = LOGIC_DIR.parent.parent / "test/auto_process.py"   # 주문서 타일 1장 자동 공정
ROBOT_SIGNAL_MAX_AGE_S = 1.0   # 관절값이 이 시간(초) 안에 들어왔으면 "로봇 연결됨"
# 임시(사용자 결정 12-16): 작업 페이지 선은 재단 대신 공중 따라가기만 한다. 타일 감지(접촉 찾기) 없이 경로만 확인하려고.
# 팀원 test/line_follow.py = ./safe_arm.sh follow 와 같음. 높이 = 지그 윗면 위 5 mm(팀원 기본값, 판이 올려져 있으면 닿을 수 있음).
# 주문서 선은 그대로 재단. 되돌리려면 AIR_ONLY_WORK_PAGE = False 로 하고 서버를 다시 켠다.
AIR_ONLY_WORK_PAGE = False
AIR_SCRIPT = LOGIC_DIR.parent.parent / "test/line_follow.py"
AIR_HEIGHT_MM = 5.0
# 임시(사용자 결정 12-16): ↘ ↖ 대각선(화면 기준 왼쪽 위 ↔ 오른쪽 아래, 방향 둘 다)은 로봇에 보내지 않는다.
# 화면 좌표(x 오른쪽 +, y 아래 +)에서 x와 y가 같은 쪽으로 변하는 선 = (x2 - x1) * (y2 - y1) > 0. 기울기는 상관없음.
# 작업 페이지·주문서 모두(서버에서 막음). 12-17 사용자 결정으로 풂(False). 다시 막으려면 True로 하고 서버를 다시 켠다.
BLOCK_TL_BR_DIAGONAL = False
DIAGONAL_MESSAGE = "왼쪽 위 ↔ 오른쪽 아래 대각선(↘ ↖)은 지금 임시로 막혀 있어요."


def blocked_diagonal(x1, y1, x2, y2):
    """화면 좌표 선이 임시로 막은 ↘ ↖ 대각선이면 True."""
    return BLOCK_TL_BR_DIAGONAL and (x2 - x1) * (y2 - y1) > 0


def jig_hit(x1, y1, x2, y2, values=None):
    """화면 좌표 선(앞당김·연장 포함)이 지그 블록 자리에 걸리면 이유, 아니면 None. line_cut.py의 '지그(젠가) 간섭 검사'와 같은 식.
    스크립트도 움직이기 전에 거부하지만, 타일의 앞 선을 자른 뒤에 걸리면 판을 버리게 되므로 시작 전에 모든 선을 먼저 본다."""
    _, _, positions = values or cutcell.read_values()
    keepout, margin = positions.get("JIG_KEEPOUT"), positions.get("JIG_MARGIN")
    lead, over = positions.get("LEAD_IN"), positions.get("OVERRUN")
    if not keepout or None in (margin, lead, over):   # 옛 스크립트: 검사 없음
        return None
    y1, y2 = -y1, -y2
    length = math.hypot(x2 - x1, y2 - y1)
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    n1, n2, n3 = int(lead / 0.5) + 1, int(over / 0.5) + 1, int(length / 0.5) + 1
    points = ([(0.0, "시작점"), (length, "끝점")]
              + [(-lead * i / n1, f"시작점 앞 {lead:g} mm 구간") for i in range(1, n1 + 1)]
              + [(length + over * i / n2, f"끝점 뒤 {over:g} mm 구간") for i in range(1, n2 + 1)]
              + [(length * i / n3, "선 가운데") for i in range(1, n3)])
    for s, name in points:
        px, py = x1 + ux * s, y1 + uy * s
        for a, b, c, d in keepout:
            if b == d:   # 위·아래 변에 붙은 블록
                lo, hi = min(a, c), max(a, c)
                hit = ((lo <= 0 or px >= lo - margin) and (hi >= TILE_MM or px <= hi + margin)
                       and (py >= -margin if b == 0 else py <= b + margin))
            else:        # 왼쪽·오른쪽 변에 붙은 블록
                lo, hi = min(b, d), max(b, d)
                hit = ((lo <= -TILE_MM or py >= lo - margin) and (hi >= 0 or py <= hi + margin)
                       and (px <= margin if a == 0 else px >= a - margin))
            if hit:
                return f"{name}이 지그에 걸려서 자를 수 없어요 (화면 좌표 {px:.0f}, {-py + 0.0:.0f})."
    return None


TILE_MM = 150.0
AUTO_STAGE = re.compile(r"^STAGE (?:툴 체인지: (.+?) 자리 \[|(.+?): )")   # auto_process.py 자기 단계(움직이기 시작할 때 찍힘)
LINE_MARK = re.compile(r"^LINE_(START|RESULT) (\d+)(?: (-?\d+) (\d+) (.+))?$")   # 선 번호 [종료 코드, line_cut PID, 선 로그]
STAGE = re.compile(r"^STAGE (준비|회전|하강|따라가기|패스 (\d+)/(\d+)):")

bp = Blueprint("safe_arm_link", __name__)
run = {"kind": None, "process": None, "log": None, "line_id": None, "stopped": False}   # 지금(마지막) 스크립트. kind: cut | home | auto
_estop = {"at": 0.0, "ok": None}   # 마지막 화면 비상정지 시각(time.time())과 정지 신호가 통했는지(아직 모르면 None)
_job = {"state": "idle"}           # 지금(마지막) 묶음 실행. 새 실행마다 새 dict로 바꾸고, 그 실행의 스레드(_work)만 고친다
_job_lock = threading.Lock()       # 묶음 실행 시작이 겹치지 않게
_start_lock = threading.Lock()     # 스크립트 켜기와 비상정지의 끝내기가 엇갈리지 않게


class Stopped(Exception):
    """비상정지를 눌러서 다음 스크립트를 켜지 않음."""


def robot_connected():
    """관절값이 방금까지 들어오고 있으면 True. 드라이버가 꺼진 채 line_cut.py를 켜면 나중에 드라이버가 켜지는 순간
    움직이므로(팀원 12-17), 연결이 안 됐으면 스크립트를 시작하지 않는다."""
    from robot_monitor import monitor
    monitor.ensure_started()
    age = monitor.snapshot()["joints_age_s"]
    return age is not None and age <= ROBOT_SIGNAL_MAX_AGE_S


@bp.post("/api/robot/run")
def start_run():
    """묶음 하나를 시작한다 {batch_id, home_first?: true면 홈 후퇴부터(작업 재개)}. 바로 답하고 선은 서버 스레드가 차례로 보낸다."""
    global _job
    data = request.get_json(silent=True)
    batch_id = data.get("batch_id") if isinstance(data, dict) else None
    home_first = data.get("home_first", False) if isinstance(data, dict) else None
    resume_from = data.get("resume_from") if isinstance(data, dict) else None
    if type(batch_id) is not int or type(home_first) is not bool or not (resume_from is None or type(resume_from) is int):
        abort(400, description="batch_id(정수)와 home_first(true/false), resume_from(정수)만 보내야 해요.")
    if home_first and resume_from is not None:
        abort(400, description="홈 후퇴와 이어 자르기는 같이 못 해요.")
    db_path = current_app.config["DB_PATH"]
    connected = robot_connected()   # 처음이면 ROS 노드를 켜느라 잠깐 걸려서 잠금 밖에서 본다
    with _job_lock:
        with records.connect(db_path) as connection:
            batch = connection.execute("SELECT * FROM cut_batches WHERE batch_id = ?", (batch_id,)).fetchone()
            rows = connection.execute("SELECT stroke_pk, seq, start_x, start_y, end_x, end_y, status FROM strokes "
                                      "WHERE batch_id = ? ORDER BY seq", (batch_id,)).fetchall()
        if batch is None or not rows:
            abort(404, description=f"#{batch_id} 묶음 기록이 없어요.")
        if batch["status"] != "queued" or any(row["status"] != "waiting" for row in rows):
            abort(409, description=f"#{batch_id} 묶음은 이미 실행했어요.")
        air = AIR_ONLY_WORK_PAGE and batch["order_id"] is None   # 작업 페이지 선만 공중
        auto = batch["order_id"] is not None   # 주문서 타일 = 자동 공정
        refuse = None
        if is_running():
            refuse = 409, "로봇이 이미 작업 중이에요."
        elif datetime.fromisoformat(batch["created_at"]).timestamp() <= _estop["at"]:
            refuse = 409, "비상정지를 눌러서 시작하지 않았어요."
        elif not (AIR_SCRIPT if air else SCRIPT).is_file() or (auto and not AUTO_SCRIPT.is_file()):
            refuse = 503, "safe_arm 로봇 스크립트를 찾지 못했어요."
        elif home_first and not HOME_SCRIPT.is_file():
            refuse = 503, "홈 후퇴 스크립트(home.py)가 아직 없어요."
        elif not connected:
            refuse = 503, "로봇이 연결되지 않아 시작하지 않았어요."
        resume = None
        if not refuse and resume_from is not None:
            old = _job
            point = lambda line: tuple(round(line[key], 3) for key in ("x1", "y1", "x2", "y2"))
            if old.get("batch_id") != resume_from or old["state"] not in ("stopped", "failed") or not old.get("resume"):
                refuse = 409, "이어 자를 수 있는 멈춘 선이 없어요(그 뒤에 다른 작업을 했거나 서버를 다시 켰어요). 작업 재개(홈 후퇴)를 쓰세요."
            elif auto or batch["material_key"] != old["material"] or [point(r) for r in new_lines(rows)] != \
                    [point(line) for line in old["lines"][old["resume"]["line"]:]]:
                refuse = 409, "멈춘 선부터 남은 선과 대기열이 달라서 이어 자르지 않았어요."
            else:
                resume = old["resume"]
        if refuse:
            records.fail_batch_of_line(db_path, rows[0]["stroke_pk"], refuse[1])
            abort(refuse[0], description=refuse[1])
        _job = {"state": "running", "phase": "home" if home_first else "supply" if auto else "cut", "auto": auto, "batch_id": batch_id, "order_id": batch["order_id"],
                "sheet_no": batch["sheet_no"], "index": 0, "message": None, "stop_ok": None, "air": air, "stage": None, "log": None,
                "since": time.time(), "material": batch["material_key"], "cut_vel": applied_speed(db_path, batch["material_key"]),
                "resume_first": resume, "resume": None, "resume_why": None, "lines": new_lines(rows)}
        threading.Thread(target=_work, args=(_job, db_path), daemon=True).start()
        return job_view(_job), 202


def new_lines(rows):
    return [{"line_id": r["stroke_pk"], "seq": r["seq"], "x1": r["start_x"], "y1": -r["start_y"] + 0.0,
             "x2": r["end_x"], "y2": -r["end_y"] + 0.0, "status": "waiting"} for r in rows]


def resume_point(job):
    """재단 중에 멈춘 작업 페이지 묶음 → 이어 자를 자리 ({line, pass, mat_z}, 까닭). 팀원 답변: STAGE 패스 k/P는 그 패스가 끝난 뒤에 찍힌다."""
    failed = [i for i, line in enumerate(job["lines"]) if line["status"] == "failed"]
    if job["auto"] or job["air"] or job["phase"] != "cut" or not failed or not job["log"]:
        return None, None
    lines = read_log(job["log"])
    mat_z = cutcell.parse_output(lines)["mat_z"]
    if mat_z is None:
        return None, "칼이 판에 닿기 전에 멈춰서 이어 자를 게 없어요."
    stage = current_stage(lines) or {}
    passes = stage.get("passes") or (cutcell.parse_output(lines)["material"] or {}).get("passes")
    k = min(stage["pass"] + 1, passes) if stage.get("pass") and passes else 1
    return {"line": failed[0], "pass": k, "mat_z": mat_z}, None


@bp.get("/api/robot/run")
def run_status():
    """지금(서버가 켜진 뒤 마지막) 묶음 실행: state idle·running·done·failed·stopped, phase home·supply(판 올리기)·cut·move(조각 옮기기),
    선마다 상태, 지금 단계, hand(사람이 흡착판에서 떼야 하는 단계), 멈춘 까닭."""
    return job_view(_job)


def job_view(job):
    if job["state"] == "idle":
        return {"state": "idle"}
    view = {key: job[key] for key in ("state", "phase", "batch_id", "order_id", "sheet_no", "index", "message", "stop_ok", "air", "lines",
                                          "resume_why")}
    view["resume"] = {key: job["resume"][key] for key in ("line", "pass")} if job.get("resume") else None
    lines = read_log(job["log"]) if job["log"] else []
    text = auto_stage(lines) if job["auto"] and job["phase"] != "home" else (current_stage(lines) or {}).get("text")
    return {**view, "auto": job["auto"], "stage": text, "hand": bool(job["auto"] and text and "놓기" in text)}


def _work(job, db_path):
    """묶음 하나를 끝까지(서버 스레드): (홈 후퇴) → 선마다 스크립트를 켜고 끝나기를 기다려 기록 → 다음 선."""
    state, message = "failed", "서버 오류로 멈췄어요."
    try:
        if job["phase"] == "home":
            _home(job, db_path)
            job["phase"], job["log"] = "supply" if job["auto"] else "cut", None
        if job["auto"]:
            if not robot_connected():
                raise RuntimeError("로봇 연결이 끊겨서 시작하지 않았어요.")
            _auto(job, db_path)
        for index, line in enumerate(job["lines"] if not job["auto"] else []):
            job["index"], job["log"] = index, None
            if not robot_connected():
                raise RuntimeError("로봇 연결이 끊겨서 남은 선은 보내지 않았어요.")
            _cut(job, line, db_path, job["resume_first"] if index == 0 else None)
        state, message = "done", None
    except Stopped:
        state, message = "stopped", None
        deadline = time.monotonic() + 10   # 정지 신호가 통했는지 나온 뒤에 "멈췄다"고 알린다
        while _estop["ok"] is None and time.monotonic() < deadline:
            time.sleep(0.05)
        job["stop_ok"] = bool(_estop["ok"])
    except RuntimeError as error:
        message = str(error)
    except Exception as error:
        print(f"[safe_arm_link] 묶음 {job['batch_id']} 오류: {error!r}", file=sys.stderr)
    finally:
        if state != "done":
            try:
                job["resume"], job["resume_why"] = resume_point(job)
            except Exception as error:
                print(f"[safe_arm_link] 묶음 {job['batch_id']} 이어 자르기 자리 계산 실패: {error!r}", file=sys.stderr)
            try:
                records.fail_open_batch(db_path, job["batch_id"], message or "비상정지로 남은 선을 보내지 않음")
            except Exception as error:
                print(f"[safe_arm_link] 묶음 {job['batch_id']} 상태 기록 실패: {error}", file=sys.stderr)
        job["message"] = message
        job["state"] = state   # 맨 마지막: 이때부터 다음 작업을 시작할 수 있다


def _cut(job, line, db_path, resume=None):
    """선 하나 재단(resume이면 그 패스부터 이어 자르기). 실패면 RuntimeError(까닭), 비상정지면 Stopped."""
    x1, y1, x2, y2 = (line[key] for key in ("x1", "y1", "x2", "y2"))
    if job["air"]:   # line_follow.py는 자재 좌표(y -)만 받는다 → safe_arm.sh follow처럼 y 부호를 바꿔 넘김
        command = [sys.executable, "-u", str(AIR_SCRIPT), str(x1), str(-y1), str(x2), str(-y2), str(AIR_HEIGHT_MM)]
    else:
        command = [sys.executable, "-u", str(SCRIPT), str(x1), str(y1), str(x2), str(y2), "--hmi", f"--batch={job['batch_id']}"]
    command += [f"--material={job['material']}"] if job["material"] else []
    command += [f"--cut-vel={job['cut_vel']:g}"] if job.get("cut_vel") and not job["air"] else []
    command += [f"--resume-pass={resume['pass']}", f"--mat-z={resume['mat_z']}"] if resume else []
    process = _launch(job, "cut", command, "line_cut_web", line["line_id"])
    line["status"] = "running"
    try:
        records.start_line(db_path, line["line_id"])
    except Exception as error:   # 기록이 안 돼도 이미 움직이는 스크립트는 끝까지 지켜본다
        print(f"[safe_arm_link] #{line['line_id']} 시작 기록 실패: {error}", file=sys.stderr)
    code = _record_when_done(process, job["log"], line["line_id"], db_path, job["air"])
    if code == 0:
        line["status"] = "done"
        return
    line["status"] = "failed"
    if run["stopped"]:
        raise Stopped
    lines = read_log(job["log"])
    raise RuntimeError(lines[-1].strip() if lines else f"로봇 스크립트가 종료 코드 {code}로 끝났어요.")


def _auto(job, db_path):
    """타일 1장 자동 공정(auto_process.py). 로그를 따라 읽으며 선마다 시작·끝을 남긴다. 실패면 RuntimeError(까닭), 비상정지면 Stopped."""
    spec = ";".join(",".join(str(line[key]) for key in ("x1", "y1", "x2", "y2", "line_id")) for line in job["lines"])
    command = [sys.executable, "-u", str(AUTO_SCRIPT), f"--lines={spec}", f"--batch={job['batch_id']}"]
    command += [f"--material={job['material']}"] if job["material"] else []
    command += [f"--cut-vel={job['cut_vel']:g}"] if job.get("cut_vel") else []
    process = _launch(job, "auto", command, "auto_web")
    by_id, cut_log, seen, skipped = {line["line_id"]: line for line in job["lines"]}, None, 0, []
    while True:
        ended = process.poll() is not None   # 끝난 것을 먼저 보고 읽어야 마지막 줄을 놓치지 않는다
        text = Path(job["log"]).read_bytes()
        end = len(text) if ended else text.rfind(b"\n") + 1   # 쓰는 중인 줄은 다음에
        for out in text[seen:end].decode(errors="replace").splitlines():
            mark = LINE_MARK.match(out)
            line = by_id.get(int(mark.group(2))) if mark else None
            if line is None:
                if out.startswith("SKIP "):
                    skipped.append(out[5:].split(": ")[0].strip())   # "SKIP 단계 이름: 결과 → 올림 0, 다음 단계로 이어감"
                elif out.startswith("STAGE ") and job["phase"] == "cut" and all(other["status"] in ("done", "failed") for other in job["lines"]):
                    job["phase"] = "move"   # 마지막 선이 끝난 뒤의 단계(공구 바꾸기·조각 옮기기·홈)
            elif mark.group(1) == "START":
                job["phase"], job["index"], line["status"] = "cut", job["lines"].index(line), "running"
                run["line_id"] = line["line_id"]
                cut_log = LOG_DIR / f"auto_line_{process.pid}_{line['line_id']}.log"
                try:
                    records.start_line(db_path, line["line_id"])
                except Exception as error:
                    print(f"[safe_arm_link] #{line['line_id']} 시작 기록 실패: {error}", file=sys.stderr)
            elif mark.group(3) is not None:
                code = int(mark.group(3))
                _record(code, code != 0 and run["stopped"], read_log(mark.group(5)), int(mark.group(4)), line["line_id"], db_path)
                line["status"], run["line_id"] = "done" if code == 0 else "failed", None
                if code != 0:
                    line["why"] = (read_log(mark.group(5)) or [f"종료 코드 {code}"])[-1].strip()
        seen = end
        if ended:
            break
        time.sleep(0.1)
    code = process.returncode
    if _group_alive(process):   # 자동 공정만 죽고 재단 스크립트가 남음: 다음 동작 명령을 못 보내게 끝낸다
        _kill_group(process)
    for line in job["lines"]:   # 자르던 중에 스크립트가 통째로 끝남(비상정지): 결과 줄이 없으니 여기서 남긴다
        if line["status"] == "running":
            _record(code or -1, run["stopped"], read_log(cut_log), None, line["line_id"], db_path)
            line["status"], run["line_id"] = "failed", None
    if run["stopped"]:
        raise Stopped
    if code == 0 and all(line["status"] == "done" for line in job["lines"]):
        return
    lines = read_log(job["log"])
    why = lines[-1].strip() if lines else f"종료 코드 {code}"
    stopped_at = why[why.rfind("중단"):].split(", 건너뛴 단계")[0] if "중단" in why else None
    bad_lines = [f"{job['lines'].index(line) + 1}번 선({line.get('why', '실패')})" for line in job["lines"] if line["status"] == "failed"]
    others = [name for name in skipped if not name.startswith("절단")]
    parts = ([f"자르지 못한 선: {', '.join(bad_lines)}"] if bad_lines else []) + ([f"건너뛴 단계: {', '.join(others)}"] if others else [])
    why = (f"{stopped_at}" if stopped_at else "끝까지 했지만 실패한 단계가 있어요") + (" · " + " · ".join(parts) if parts else "")
    if code < 0:   # 밖에서 강제로 끝남: 마지막 줄은 까닭이 아니다
        why = f"로봇 스크립트가 갑자기 끝났어요(종료 코드 {code})."
    if stopped_at or others or code < 0:   # 재단 실패만이면 _record가 이미 남김
        records.add_event(db_path, "robot_script", "script_abort", reason=f"종료 코드 {code}: {why}"[:200],
                          detail={"exit_code": code, "script": "auto_process.py", "batch_id": job["batch_id"], "phase": job["phase"],
                                  "skipped": skipped})
    raise RuntimeError(why)


def _home(job, db_path):
    """홈 후퇴. 실패면 events script_abort로 남기고 RuntimeError(비상정지는 estop_pressed로 이미 남음)."""
    process = _launch(job, "home", [sys.executable, "-u", str(HOME_SCRIPT)], "home_web")
    code = process.wait()
    if code == 0:
        return
    if run["stopped"]:
        raise Stopped
    lines = read_log(job["log"])
    why = lines[-1].strip() if lines else "이유를 알 수 없어요."
    records.add_event(db_path, "robot_script", "script_abort", reason=f"종료 코드 {code}: {why}"[:200],
                      detail={"exit_code": code, "script": "home.py"})
    raise RuntimeError(f"홈 후퇴를 못 했어요: {why}")


def _launch(job, kind, command, log_prefix, line_id=None):
    """로봇 스크립트 하나를 켠다. 이 묶음을 시작한 뒤 비상정지를 눌렀으면 켜지 않는다(Stopped)."""
    # DSR_ROBOT2 위치: ROS 환경(AMENT_PREFIX_PATH)의 dsr_common2 아래
    imp = [str(Path(p) / "lib/dsr_common2/imp") for p in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep)
           if p.endswith("dsr_common2")]
    env = dict(os.environ, WEB_DIR=str(Path(__file__).resolve().parent),
               PYTHONPATH=os.pathsep.join(imp + [os.environ.get("PYTHONPATH", "")]))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{log_prefix}_{os.getpid()}_{len(list(LOG_DIR.glob(f'{log_prefix}_*.log'))) + 1:03d}.log"
    with _start_lock:
        if _estop["at"] >= job["since"]:
            raise Stopped
        with open(log_path, "w") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=str(LOG_DIR),
                                       start_new_session=True)   # 자동 공정이 켠 line_cut.py까지 한 묶음으로 끝낼 수 있게
        run.update(kind=kind, process=process, log=log_path, line_id=line_id, stopped=False)
    job["log"] = log_path
    return process


def read_log(path):
    try:
        return [t for t in Path(path).read_text(errors="replace").splitlines() if t.strip() and not t.startswith("_")]
    except OSError:
        return []


def current_stage(lines):
    """마지막 STAGE 줄로 지금 단계: {"name": 준비|회전|하강|패스, "pass": k, "passes": P, "text": 화면 문구}."""
    for text in reversed(lines):
        match = STAGE.match(text)
        if match:
            if match.group(2):
                k, total = int(match.group(2)), int(match.group(3))
                return {"name": "패스", "pass": k, "passes": total, "text": f"패스 {k}/{total} 끝"}   # 이 줄은 그 패스가 끝난 뒤에 찍힌다(팀원 12-17)
            return {"name": match.group(1), "pass": None, "passes": None, "text": match.group(1)}
    return None


def auto_stage(lines):
    """자동 공정의 지금 단계 문구. 재단 중이면 line_cut.py 단계(패스 1/3 끝 등)."""
    for text in reversed(lines):
        if STAGE.match(text):
            return current_stage([text])["text"]
        if match := AUTO_STAGE.match(text):
            return match.group(1) or match.group(2)
    return None


def run_summary(lines):
    """로그 전체 → 소재 설정, 매트 높이(지그 z), 패스 줄, CSV 경로, 마지막 결과 줄."""
    return cutcell.parse_output(lines)


def _record_when_done(process, log_path, line_id, db_path, air=False):
    """스크립트가 끝나기를 기다려 선 상태와 재단 결과를 남기고 종료 코드를 돌려준다.
    0 → completed, 비상정지로 끝냄 → aborted, 1 → failed(시작 전), 2 → failed(재단 중), 메시지 = 로그 마지막 줄."""
    code = process.wait()
    _record(code, run["process"] is process and run["stopped"], read_log(log_path), process.pid, line_id, db_path, air)
    return code


def _record(code, aborted, lines, pid, line_id, db_path, air=False):
    """선 하나의 상태·재단 결과·이벤트를 남긴다."""
    if code == 0:
        status, message = "completed", None
    elif aborted:
        status, message = "aborted", "화면 비상정지로 멈춤"
    else:
        status, message = "failed", f"종료 코드 {code}" + (f": {lines[-1].strip()}" if lines else "")
    try:
        with records.connect(db_path) as connection:
            records.finish_line(connection, line_id, status, message)
            if air:   # 공중 따라가기: 재단 결과가 없으니 방식만 'air'로 (힘·패스 기록 없음)
                connection.execute("UPDATE strokes SET mode = 'air', exit_code = ? WHERE stroke_pk = ?", (code, line_id))
            else:
                cutcell.record_run(connection, line_id, code, aborted, lines, pid)
    except Exception as error:   # 기록 실패가 서버를 멈추게 하지 않도록 (상태만이라도 남김)
        print(f"[safe_arm_link] #{line_id} 기록 실패: {error}", file=sys.stderr)
        try:
            with records.connect(db_path) as connection:
                records.finish_line(connection, line_id, status, message)
        except Exception as again:
            print(f"[safe_arm_link] #{line_id} 상태 기록도 실패: {again}", file=sys.stderr)
    if status == "failed":   # 스크립트가 스스로 멈춤(종료 코드 1~4) → events script_abort (화면 비상정지는 따로 estop_pressed)
        try:
            records.add_event(db_path, "robot_script", "script_abort", reason=message[:200], stroke_pk=line_id,
                              detail={"exit_code": code, "script": "line_follow.py" if air else "line_cut.py"})
        except Exception as error:
            print(f"[safe_arm_link] #{line_id} 이벤트 기록 실패: {error}", file=sys.stderr)


KICK_LOCK = LOG_DIR / "kickback_lock.json"   # line_cut.py가 킥백으로 멈추면 남긴다(dev/arm 4fd5b3b). 있으면 다음 실행을 거부함


def kickback_lock():
    """킥백 잠금 상태(읽기만). 없으면 None, 있으면 {time, line, material} (못 읽으면 {raw}).
    푸는 건 사람이 칼·자재·고정을 확인한 뒤 노트북에서 ./safe_arm.sh kick-ack (사용자 결정 12-16: 웹은 보여 주기만)."""
    try:
        text = KICK_LOCK.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        return {"raw": f"잠금 파일을 읽지 못함: {error}"}
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {"raw": text.strip()}
    except ValueError:
        return {"raw": text.strip()}


def script_running():
    return run["process"] is not None and run["process"].poll() is None


def applied_speed(db_path, material_key):
    """조건 튜닝에서 적용한 끌기 속도(12-18). 작업을 시작할 때 한 번 읽어 그 묶음 끝까지 쓴다. 못 읽으면 None(= materials.py)."""
    try:
        with sqlite3.connect(db_path, timeout=5) as connection:
            return cutcell.applied_cut_vel(connection, material_key)
    except sqlite3.Error:
        return None


def is_running():
    """묶음을 실행하는 중(선과 선 사이 포함)이면 True."""
    return _job["state"] == "running" or script_running()


def job_phase():
    """실행 중이면 home·supply·cut·move, 아니면 None."""
    return _job.get("phase") if is_running() else None


def running_batch():
    """지금 실행 중인 묶음 번호 (없으면 None)."""
    return _job["batch_id"] if _job["state"] == "running" else None


def current_line_id():
    """지금 돌고 있는 선 번호 (없으면 None)."""
    return run["line_id"] if script_running() else None


@bp.get("/api/robot/last-run")
def last_run():
    """개발자 페이지: 마지막(또는 지금) 재단 실행의 전체 로그와 뽑은 값. 이 서버가 켜진 뒤 실행이 없으면 가장 최근 로그 파일."""
    path = run["log"]
    if path is None:
        logs = sorted(LOG_DIR.glob("line_cut_web_*.log"), key=lambda p: p.stat().st_mtime) if LOG_DIR.is_dir() else []
        path = logs[-1] if logs else None
    if path is None:
        return {"log": None, "lines": [], "summary": None, "state": "idle"}
    lines = read_log(path)
    state = ("running" if script_running() else ("stopped" if run["stopped"] else "ended")) if path == run["log"] else "ended"
    return {"log": str(path), "state": state, "line_id": run["line_id"] if path == run["log"] else None,
            "lines": lines[-200:], "stage": current_stage(lines), "summary": run_summary(lines)}


@bp.get("/api/cutting/config")
def cutting_config():
    """개발자 페이지: 재단 설정값(safe_arm materials.py · params.py · positions.py의 OVERRUN), 읽기 전용."""
    values = {}
    for name in ("materials", "params", "positions"):
        try:
            values[name] = runpy.run_path(str(LOGIC_DIR / f"{name}.py"))
        except Exception as error:
            return {"error": f"{name}.py를 읽지 못했어요: {error}", "script": str(SCRIPT)}
    materials, params, positions = values["materials"], values["params"], values["positions"]
    keys = ["TCP_NAME", "CONTACT_N", "SIDE_LIMIT", "Z_LIMIT", "APPROACH_H", "MAX_DESCENT", "APPROACH_VEL", "HINT_ABOVE",
            "HINT_DOWN_VEL", "LIFT", "AIR_Z", "MOVE_SPEED", "OP_SPEED", "CUT_OP_SPEED", "DOWN_VEL", "J6_LIMIT", "ROT_TOL",
            "CONTACT_DN", "PROBE_LIFT", "RISE_N", "FIRST_CALL_WAIT_S", "HOME_LIFT_VEL", "HOME_J_VEL"]
    return {"script": str(SCRIPT), "script_found": SCRIPT.is_file(),
            "current": materials.get("CURRENT"), "materials": materials.get("MATERIALS", {}),
            "params": [[key, params[key]] for key in keys if key in params],   # 순서 유지(JSON 객체는 키가 정렬됨)
            "overrun_mm": positions.get("OVERRUN"), "overrun_max_mm": positions.get("OVERRUN_MAX")}


def note_estop():
    """화면 비상정지를 눌렀다: 지금 묶음의 남은 선과 이 시각 전에 만든 묶음은 이제 보내지 않는다."""
    _estop.update(at=time.time(), ok=None)


def note_stop_result(ok):
    _estop["ok"] = ok


def stop_script(wait_s=2.0):
    """실행 중인 로봇 스크립트를 끝낸다(다음 동작 명령을 못 보내게). 끝낸 게 있으면 True."""
    with _start_lock:   # 막 켜지는 중이던 스크립트까지 잡는다(이 뒤로는 _launch가 켜지 않음)
        process = run["process"]
        if process is None or not (process.poll() is None or (_job["state"] == "running" and _group_alive(process))):
            return False
        run["stopped"] = True
    _kill_group(process, wait_s)
    return True


def _group_alive(process):
    process.poll()   # 끝났으면 거둬서 묶음에서 빠지게
    try:
        os.killpg(process.pid, 0)
        return True
    except ProcessLookupError:
        return False


def _kill_group(process, wait_s=2.0):
    """스크립트와 그 스크립트가 켠 것(line_cut.py)을 함께 끝낸다. 안 끝나면 강제로."""
    for sig, limit in ((signal.SIGTERM, wait_s), (signal.SIGKILL, 2.0)):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            break
        deadline = time.monotonic() + limit
        while _group_alive(process) and time.monotonic() < deadline:
            time.sleep(0.02)
        if not _group_alive(process):
            break
    process.wait()
