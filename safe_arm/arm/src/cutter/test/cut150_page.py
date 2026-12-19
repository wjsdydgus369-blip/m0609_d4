#!/usr/bin/env python3
"""150x150 시험 재단 페이지 (2026-12-16). class 없음. 팀 웹(5055)과 따로 돈다. 배포본(dev/arm)과 팀 웹에는 넘기지 않는다.
사용자 지시: 팀 웹의 150x150 선 고르기 화면과 비슷하게, line_cut으로 실행하되 이쪽 좌표는 150x150 재단용으로 따로 둔다.

로봇을 움직이는 코드는 이 파일에 없다. 버튼을 누르면 test/cut150.py를 따로 실행한다
  공중 따라가기 → cut150.py follow → test/line_follow.py
  재단          → cut150.py cut    → cutter/logic/line_cut.py
이 파일이 로봇에 직접 보내는 것은 정지(move_stop) 하나뿐이다(승인된 서비스, logic/safety.py·safe_arm.sh stop과 같은 호출).
정지 순서(팀 웹과 같음): move_stop → 실행 중인 스크립트를 PID로 끝냄(다음 동작 명령을 못 보내게) → move_stop 한 번 더.

사용: ./safe_arm.sh test cut150_page [포트=5056] [주소=127.0.0.1]     (주소를 0.0.0.0으로 주면 같은 망의 다른 기기에서도 열린다)
"""
import csv, os, runpy, sqlite3, subprocess, sys, threading, time
import rclpy
from dsr_msgs2.srv import MoveStop
from flask import Flask, jsonify, request, send_file

HERE = os.path.dirname(os.path.abspath(__file__))
LOGS = os.path.abspath(os.path.join(HERE, "..", "logs"))
RUNNER = os.path.join(HERE, "cut150.py")
VALUES = os.path.join(HERE, "cut150_values.py")
PAGE = os.path.join(HERE, "cut150_page.html")
DB = os.path.join(LOGS, "cut_log.db")
MEASURE = os.path.join(LOGS, "cut150_measure.csv")     # 자른 조각을 자로 잰 값
KICK_LOCK = os.path.join(LOGS, "kickback_lock.json")
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5056
HOST = sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1"
DR_QSTOP = 1                    # Quick stop (safe_arm.sh stop과 같은 값)
OTHER_SCRIPTS = ("line_cut.py", "line_follow.py", "jig_tour.py", "cut_force_dsr.py", "place_pad.py")   # 이 중 하나가 돌고 있으면 시작하지 않는다
RUN = {"proc": None, "log": None, "mode": None, "line": None, "started": None, "stopped": False}
START_LOCK = threading.Lock()   # 시작을 한 번에 하나씩
STOP_LOCK = threading.Lock()    # move_stop 호출을 한 번에 하나씩

rclpy.init()
NODE = rclpy.create_node("cut150_page", namespace="dsr01")
STOP_CLI = NODE.create_client(MoveStop, "dsr_controller2/motion/move_stop")
app = Flask(__name__)


def values():
    """cut150_values.py를 매번 다시 읽는다(값을 고치면 서버를 다시 켜지 않아도 적용)"""
    v = runpy.run_path(VALUES)
    return {"origin": v["ORIGIN"], "size": v["SIZE"], "current": v["CURRENT"], "materials": v["MATERIALS"]}


def running():
    return RUN["proc"] is not None and RUN["proc"].poll() is None


def move_stop():
    """로봇에 정지를 보낸다 → (성공 여부, 실패 이유)"""
    with STOP_LOCK:
        if not STOP_CLI.wait_for_service(timeout_sec=1.0):
            return False, "정지 서비스가 보이지 않음"
        fut = STOP_CLI.call_async(MoveStop.Request(stop_mode=DR_QSTOP))
        rclpy.spin_until_future_complete(NODE, fut, timeout_sec=2.0)
        if fut.done() and fut.result() is not None and fut.result().success:
            return True, ""
        return False, "move_stop 응답 없음 또는 실패"


def other_script():
    """다른 곳(팀 웹, 터미널)에서 로봇 스크립트가 돌고 있으면 그 이름"""
    out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        for name in OTHER_SCRIPTS:
            if name in line and "python" in line:
                return name
    return None


def log_lines():
    try:
        return [t for t in open(RUN["log"], errors="replace").read().splitlines() if t.strip() and not t.startswith("_")]
    except (OSError, TypeError):
        return []


@app.get("/")
def page():
    return send_file(PAGE, max_age=0)


@app.get("/api/info")
def api_info():
    return jsonify(values())


@app.get("/api/status")
def api_status():
    proc = RUN["proc"]
    return jsonify({"running": running(), "mode": RUN["mode"], "line": RUN["line"], "started": RUN["started"], "stopped": RUN["stopped"],
                    "exit_code": None if proc is None else proc.poll(), "log": log_lines()[-60:],
                    "stop_ready": bool(STOP_CLI.wait_for_service(timeout_sec=0.05)),
                    "kickback_lock": open(KICK_LOCK).read().strip() if os.path.exists(KICK_LOCK) else None})


@app.post("/api/run")
def api_run():
    d = request.get_json(silent=True) or {}
    v = values()
    mode, name = d.get("mode"), d.get("material") or v["current"]
    try:
        x1, y1, x2, y2 = (float(d[k]) for k in ("x1", "y1", "x2", "y2"))
        passes = int(d.get("passes") or v["materials"][name]["passes"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "좌표, 패스 수, 소재를 확인하세요"}), 400
    if mode not in ("follow", "cut"):
        return jsonify({"error": "mode는 follow 또는 cut"}), 400
    if not all(0 <= c <= v["size"] for c in (x1, y1, x2, y2)) or (x1, y1) == (x2, y2):
        return jsonify({"error": f"점이 0~{v['size']:g} 밖이거나 두 점이 같음"}), 400
    if (x2 - x1) * (y2 - y1) > 0:
        return jsonify({"error": "↘ ↖ 대각선은 팀 웹과 같이 막아 둠"}), 400
    if not 1 <= passes <= 5:
        return jsonify({"error": "패스 수는 1~5"}), 400
    if mode == "cut" and d.get("confirm") is not True:
        return jsonify({"error": "재단은 확인을 한 번 더 눌러야 시작"}), 400
    with START_LOCK:
        if running():
            return jsonify({"error": "이미 실행 중"}), 409
        other = other_script()
        if other:
            return jsonify({"error": f"다른 곳에서 로봇 스크립트({other})가 실행 중"}), 409
        if not STOP_CLI.wait_for_service(timeout_sec=1.0):
            return jsonify({"error": "정지 서비스가 보이지 않음 → 드라이버 연결을 확인하세요(정지를 못 보내면 시작하지 않음)"}), 503
        os.makedirs(LOGS, exist_ok=True)
        RUN["log"] = os.path.join(LOGS, f"cut150_page_{time.strftime('%Y%m%d_%H%M%S')}_{mode}.log")
        cmd = [sys.executable, "-u", RUNNER, mode] + [f"{c:g}" for c in (x1, y1, x2, y2)] + ([str(passes)] if mode == "cut" else []) + [f"--material={name}"]
        with open(RUN["log"], "w") as log:
            RUN["proc"] = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=LOGS)
        RUN.update(mode=mode, line=[x1, y1, x2, y2], started=time.strftime("%H:%M:%S"), stopped=False)
    return jsonify({"started": True, "mode": mode, "line": RUN["line"], "passes": passes, "material": name})


@app.post("/api/stop")
def api_stop():
    ok1, why1 = move_stop()
    proc, ended = RUN["proc"], False
    if proc is not None and proc.poll() is None:
        RUN["stopped"] = True
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait()
        ended = True
    ok2, why2 = move_stop() if ended else (ok1, why1)
    ok = ok1 or ok2
    return jsonify({"stopped": ok, "script_ended": ended, "error": "" if ok else (why2 or why1) + " → 물리 비상정지를 누르세요"}), (200 if ok else 500)


@app.get("/api/runs")
def api_runs():
    """이 자리 소재 이름으로 남은 최근 재단 기록 (logs/cut_log.db, 읽기만)"""
    names = list(values()["materials"])
    if not os.path.exists(DB):
        return jsonify([])
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True); con.row_factory = sqlite3.Row
    marks = ",".join("?" * len(names))
    rows = [dict(r) for r in con.execute(f"SELECT run_id, started_at, material, x1, y1, x2, y2, passes, mat_z, result, exit_code, total_s FROM runs WHERE material IN ({marks}) ORDER BY run_id DESC LIMIT 20", names)]
    for r in rows:
        r["pass_rows"] = [dict(p) for p in con.execute("SELECT pass_no, result, dragged_mm, end_err_mm, len_err_pct, side_dev_max, fa_mean, fa_max, fs_max, fz_max FROM passes WHERE run_id = ? ORDER BY pass_no", (r["run_id"],))]
    con.close()
    return jsonify(rows)


@app.route("/api/measure", methods=["GET", "POST"])
def api_measure():
    """자른 조각을 자로 잰 값. POST = 한 줄 추가, GET = 전체"""
    size = values()["size"]
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        try:
            w, h = float(d["w"]), float(d["h"])
        except (KeyError, TypeError, ValueError):
            return jsonify({"error": "가로, 세로를 숫자로"}), 400
        new = not os.path.exists(MEASURE)
        with open(MEASURE, "a", newline="") as f:
            out = csv.writer(f)
            if new:
                out.writerow(["time", "target_mm", "w_mm", "h_mm", "w_err_mm", "h_err_mm", "w_err_pct", "h_err_pct", "note"])
            out.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), f"{size:g}", f"{w:g}", f"{h:g}", f"{w - size:+.2f}", f"{h - size:+.2f}",
                          f"{(w - size) / size * 100:+.2f}", f"{(h - size) / size * 100:+.2f}", str(d.get("note", ""))[:200]])
    if not os.path.exists(MEASURE):
        return jsonify([])
    with open(MEASURE, newline="") as f:
        return jsonify(list(csv.DictReader(f))[-30:])


if __name__ == "__main__":
    print(f"150x150 시험 재단 페이지: http://{'127.0.0.1' if HOST == '0.0.0.0' else HOST}:{PORT}/  (주소 {HOST}, 정지 서비스 {'보임' if STOP_CLI.wait_for_service(timeout_sec=3.0) else '안 보임'})")
    app.run(host=HOST, port=PORT, threaded=True)
