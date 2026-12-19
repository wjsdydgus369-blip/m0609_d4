"""HMI 대기열의 선 하나를 safe_arm 로봇 스크립트로 넘긴다 (2026-12-14 연결, 2026-12-16 실제 재단으로 바꿈).

- 실제 재단(사용자 결정 12-16): safe_arm cutter/logic/line_cut.py (팀원 12-16 모듈화, dev/arm 76beed0).
  `python3 -u line_cut.py x1 y1 x2 y2 --hmi [--batch=묶음번호]` — HMI 화면 좌표를 그대로 넘기고 --hmi로 스크립트가 y 부호를 바꾼다.
  같은 묶음이면 스크립트가 앞 선의 매트 높이를 다시 쓴다(logs/mat_state.json).
- 종료 코드(line_cut.py): 0 = 끝, 1 = 움직이기 전 중단(입력·연결·회전), 2 = 재단 중 중단(힘 초과·접촉 없음 등, 상승 후).
- 진행: 표준 출력의 `STAGE 준비 / 회전 / 하강 / 패스 k/P` 줄로 지금 단계를 알린다(GET 응답의 stage).
- 한 번에 하나만 돈다. 화면 비상정지(POST /api/estop)는 stop_script()로 이 스크립트를 끝내고 로봇에 move_stop을 보낸다.
  스크립트를 끝내면 상승도 하지 않으므로 칼이 그 자리에 남는다.
- 기록(12-16 재단셀 DB): line_id(= strokes.stroke_pk)를 같이 받으면 strokes 상태를 running → completed/failed/aborted로 남기고,
  끝나면 cutcell.record_run이 로그·힘 CSV로 strokes 실제 열 · stroke_passes · force_samples · anomalies를 채운다.
- 소재: 주문서에서 시작한 선이면 그 주문 소재를 --material로 넘긴다(작업 페이지는 materials.py CURRENT).
"""

import json
import math
import os
import re
import runpy
import subprocess
import sys
import threading
from pathlib import Path

from flask import Blueprint, abort, current_app, request

import cutcell
import records
from cutcell import LOG_DIR, LOGIC_DIR

SCRIPT = LOGIC_DIR / "line_cut.py"
# 임시(사용자 결정 12-16): 작업 페이지 선은 재단 대신 공중 따라가기만 한다. 타일 감지(접촉 찾기) 없이 경로만 확인하려고.
# 팀원 test/line_follow.py = ./safe_arm.sh follow 와 같음. 높이 = 지그 윗면 위 5 mm(팀원 기본값, 판이 올려져 있으면 닿을 수 있음).
# 주문서 선은 그대로 재단. 되돌리려면 AIR_ONLY_WORK_PAGE = False 로 하고 서버를 다시 켠다.
# 12-17(로컬 환경, 사용자 지시): 공중 확인은 line_cut --air로 재단과 같은 경로(지그 간섭 자르기·양쪽 수직 내리기·칼 돌리기)를 접촉 없이 지나간다.
# 높이 21.3 = TP로 잰 지그 블록 윗면 base 56.21 + 2mm - JIG_Z 36.92. 공중 확인이 끝나면 AIR_ONLY_WORK_PAGE = False 로 하고 서버를 다시 켠다.
AIR_ONLY_WORK_PAGE = False
AIR_SCRIPT = SCRIPT
AIR_HEIGHT_MM = 21.3
# 임시(사용자 결정 12-16): ↘ ↖ 대각선(화면 기준 왼쪽 위 ↔ 오른쪽 아래, 방향 둘 다)은 로봇에 보내지 않는다.
# 화면 좌표(x 오른쪽 +, y 아래 +)에서 x와 y가 같은 쪽으로 변하는 선 = (x2 - x1) * (y2 - y1) > 0. 기울기는 상관없음.
# 작업 페이지·주문서 모두(서버에서 막음). 12-17 사용자 결정으로 풂(False). 다시 막으려면 True로 하고 서버를 다시 켠다.
# 12-17(로컬 환경, 사용자 지시): 대각선 전체를 막지 않고 지그(젠가) 간섭 구간만 막는다 → jig_hit(). 아래 값은 False로 둔다.
BLOCK_TL_BR_DIAGONAL = False
DIAGONAL_MESSAGE = "왼쪽 위 ↔ 오른쪽 아래 대각선(↘ ↖)은 지금 임시로 막혀 있어요."


def blocked_diagonal(x1, y1, x2, y2):
    """화면 좌표 선이 임시로 막은 ↘ ↖ 대각선이면 True."""
    return BLOCK_TL_BR_DIAGONAL and (x2 - x1) * (y2 - y1) > 0


TILE_MM = 150.0


def jig_hit(x1, y1, x2, y2):
    """화면 좌표 선이 지그(젠가) 간섭 구간에 걸리면 그 설명, 아니면 None (12-17 로컬 환경. line_cut.py·hmi.js와 같은 식).
    보는 곳: 두 점, 점 1 앞 앞당김 구간, 점 2 뒤 연장 구간, 선 가운데 (0.5 mm 간격).
    블록 자리 = positions.JIG_KEEPOUT 선분이 놓인 변의 바깥쪽 전부 + 변 안쪽 JIG_MARGIN, 변 방향으로는 선분 ± JIG_MARGIN(모서리에 닿으면 끝없이)."""
    pos = cutcell.read_values()[2]
    segs = pos.get("JIG_KEEPOUT") or []
    if not segs:
        return None
    m, lead, over = pos.get("JIG_MARGIN") or 0.0, pos.get("LEAD_IN") or 0.0, pos.get("OVERRUN") or 0.0
    y1, y2 = -y1, -y2   # 화면 좌표 → 자재 좌표 (y −)
    length = math.hypot(x2 - x1, y2 - y1)
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    n1, n2, n3 = int(lead / 0.5) + 1, int(over / 0.5) + 1, int(length / 0.5) + 1
    points = ([(0.0, "점 1이 지그 간섭 구간이에요."), (length, "점 2가 지그 간섭 구간이에요.")]
              + [(-lead * i / n1, f"점 1 앞 앞당김 {lead:g} mm가 지그에 걸려요.") for i in range(1, n1 + 1)]
              + [(length + over * i / n2, f"점 2 뒤 연장 {over:g} mm가 지그에 걸려요.") for i in range(1, n2 + 1)]
              + [(length * i / n3, "선이 지그 간섭 구간을 지나요.") for i in range(1, n3)])
    for s, message in points:
        px, py = x1 + ux * s, y1 + uy * s
        for a, b, c, d in segs:
            if b == d:   # 위·아래 변에 붙은 블록
                lo, hi = min(a, c), max(a, c)
                hit = (lo <= 0 or px >= lo - m) and (hi >= TILE_MM or px <= hi + m) and (py >= -m if b == 0 else py <= b + m)
            else:        # 왼쪽·오른쪽 변에 붙은 블록
                lo, hi = min(b, d), max(b, d)
                hit = (lo <= -TILE_MM or py >= lo - m) and (hi >= 0 or py <= hi + m) and (px <= m if a == 0 else px >= a - m)
            if hit:
                return message
    return None
STAGE = re.compile(r"^STAGE (일시정지|재개|준비|회전|하강|따라가기|집기|놓기|절단 \d+/\d+|툴 체인지|옮기기 \d+/\d+ (?:집기|놓기)[^:]*|패스 (\d+)/(\d+)):")   # 집기·놓기 = test/pick_place.py (12-17 로컬 환경)

bp = Blueprint("safe_arm_link", __name__)
run = {"process": None, "log": None, "line": None, "line_id": None, "stopped": False}
_start_lock = threading.Lock()


def jig_decisions(lines):
    """12-18 지그 쪽까지 자르기: 선마다 arm 쪽 jig_check.py로 판단 → [{decision: normal|plunge|blocked, why}] (화면 좌표).
    normal = 앞당김·연장 그대로, plunge = 지그 쪽 끝을 수직으로 내려 자름(line_cut --auto-plunge), blocked = 못 자름(why).
    로봇 코드와 같은 판단을 쓰려고 그 파일을 그대로 부른다(positions.py를 고치면 바로 반영). 실패하면 None."""
    if not lines:
        return []
    try:
        done = subprocess.run([sys.executable, "-I", str(LOGIC_DIR / "jig_check.py"), "--json"], input=json.dumps([l[:4] for l in lines]),
                              capture_output=True, text=True, timeout=10, cwd=str(LOGIC_DIR))
        return json.loads(done.stdout.strip().splitlines()[-1])
    except Exception:
        return None


def jig_refusal(lines):
    """자를 수 없는 선이 있으면 그 설명(첫 번째), 없으면 None. 판단을 못 하면 예전 식(jig_hit: 걸리면 막음)으로."""
    decisions = jig_decisions(lines)
    if decisions is None:
        for l in lines:
            if jig_hit(*l[:4]):
                return f"({l[0]:g},{l[1]:g})→({l[2]:g},{l[3]:g}) 선: {jig_hit(*l[:4])}"
        return None
    for l, d in zip(lines, decisions):
        if d["decision"] == "blocked":   # "skip"(지그 옆 아주 짧은 선)은 막지 않는다 → 건너뜀으로 남긴다
            return f"({l[0]:g},{l[1]:g})→({l[2]:g},{l[3]:g}) 선은 지그 때문에 못 잘라요: {d['why']}"
    return None


@bp.post("/api/robot/jig-check")
def jig_check_api():
    """화면이 대기열에 넣기 전에 묻는다 (12-18). {lines: [{x1,y1,x2,y2}]} → {decisions: [...]}. 로봇을 부르지 않는다."""
    data = request.get_json(silent=True) or {}
    try:
        lines = [[float(l[k]) for k in ("x1", "y1", "x2", "y2")] for l in (data.get("lines") or [])]
    except (KeyError, TypeError, ValueError):
        abort(400, description="선 좌표는 숫자여야 해요.")
    decisions = jig_decisions(lines)
    if decisions is None:
        abort(503, description="지그 판단(jig_check.py)을 부르지 못했어요.")
    return {"decisions": decisions}


def refuse_if_other_task():
    """12-18 태스크 간섭: 이 웹이 띄우지 않은 로봇 작업(다른 PC의 웹·터미널의 safe_arm.sh)이 ROS 그래프에 보이면 409.
    이 웹의 작업은 각 시작 함수가 run["process"]로 따로 막는다. 노드가 막 끝난 직후 몇 초는 남아 보일 수 있다."""
    if is_running():
        return
    try:
        from robot_monitor import monitor
        others = list(monitor.task_nodes)
    except Exception:
        return
    if others:
        abort(409, description=f"다른 곳(다른 PC나 터미널)에서 로봇 작업이 돌고 있어요: {', '.join(others)}. 끝난 뒤 다시 누르세요.")



@bp.post("/api/robot/follow-line")
def follow_line():
    data = request.get_json(silent=True) or {}
    try:
        x1, y1, x2, y2 = (float(data[k]) for k in ("x1", "y1", "x2", "y2"))
    except (KeyError, TypeError, ValueError):
        abort(400, description="x1, y1, x2, y2 숫자 네 개를 보내야 해요.")
    if not all(0 <= v <= TILE_MM for v in (x1, y1, x2, y2)) or (x1, y1) == (x2, y2):
        abort(400, description="점이 타일 밖이거나 두 점이 같아요.")
    if blocked_diagonal(x1, y1, x2, y2):
        abort(400, description=DIAGONAL_MESSAGE)
    line_id = data.get("line_id")
    if line_id is not None and (type(line_id) is not int or line_id < 1):
        abort(400, description="line_id는 1 이상 정수여야 해요.")
    db_path = current_app.config.get("DB_PATH")
    if line_id is not None:
        with records.connect(db_path) as connection:
            row = connection.execute(
                "SELECT s.batch_id, s.start_x, s.start_y, s.end_x, s.end_y, s.status, s.order_id, b.material_key "
                "FROM strokes s JOIN cut_batches b USING (batch_id) WHERE s.stroke_pk = ?", (line_id,)).fetchone()
        if row is None:
            abort(404, description=f"#{line_id} 선 기록이 없어요.")
        if (row["start_x"], -row["start_y"], row["end_x"], -row["end_y"]) != (x1, y1, x2, y2):
            abort(400, description=f"#{line_id} 선 좌표가 저장된 값과 달라요.")
        if row["status"] != "waiting":
            abort(409, description=f"#{line_id} 선은 이미 실행했어요.")
    batch_id = row["batch_id"] if line_id is not None else None
    material = row["material_key"] if line_id is not None else None
    if material is None and data.get("material"):   # 작업 페이지 소재 탭(12-17, 로컬 환경). materials.py에 있는 이름만
        if data["material"] not in (cutcell.read_values()[0].get("MATERIALS") or {}):
            abort(400, description=f"소재 '{data['material']}'가 materials.py에 없어요.")
        material = data["material"]
    work_line = line_id is None or row["order_id"] is None   # 작업 페이지 선(주문서 선 아님)
    air = (AIR_ONLY_WORK_PAGE or data.get("air") is True) and work_line   # 공중 테스트 탭(12-17)이거나 임시 공중 전용. 작업 페이지 선만
    if air and jig_hit(x1, y1, x2, y2):   # 공중 따라가기는 앞당김·연장 그대로 가므로 예전처럼 막는다
        abort(400, description=jig_hit(x1, y1, x2, y2))
    if not air:   # 12-18 지그 쪽까지 자르기: 걸리는 끝은 line_cut --auto-plunge가 수직으로 내려 자른다. 못 자르는 선만 막는다
        decision = (jig_decisions([[x1, y1, x2, y2]]) or [{}])[0]
        if decision.get("decision") == "skip":   # 12-18: 지그 옆 아주 짧은 선 → 로봇을 안 움직이고 완료(건너뜀)로 남긴다
            if line_id is not None:
                with records.connect(db_path) as connection:
                    connection.execute("UPDATE strokes SET result = 'skipped' WHERE stroke_pk = ?", (line_id,))
                    records.finish_line(connection, line_id, "completed", "건너뜀: " + decision["why"])
            return {"skipped": True, "why": decision["why"]}
        refusal = jig_refusal([[x1, y1, x2, y2]])
        if refusal:
            if line_id is not None:
                records.fail_batch_of_line(db_path, line_id, refusal)
            abort(400, description=refusal)
    refuse_if_other_task()
    _start_lock.acquire()
    try:
        return _start(x1, y1, x2, y2, line_id, batch_id, db_path, material, air)
    finally:
        _start_lock.release()


@bp.get("/api/robot/materials")
def robot_materials():
    """작업 페이지 소재 탭(12-17, 로컬 환경): materials.py의 소재 이름·두께·패스·바닥 남김과 기본 소재"""
    materials = cutcell.read_values()[0]
    table = materials.get("MATERIALS") or {}
    jig = [[x1, -y1 + 0.0, x2, -y2 + 0.0] for x1, y1, x2, y2 in (cutcell.read_values()[2].get("JIG_KEEPOUT") or [])]   # 화면 좌표 선분
    pos = cutcell.read_values()[2]
    return {"current": materials.get("CURRENT"), "jig": jig, "jig_margin": pos.get("JIG_MARGIN") or 0.0,
            "lead_in": pos.get("LEAD_IN") or 0.0, "overrun": pos.get("OVERRUN") or 0.0, "air_height": AIR_HEIGHT_MM,
            "pad": {"place": pos.get("PAD_PLACE_XY"), "tcp": cutcell.read_values()[1].get("PAD_TCP_NAME")},
            "task_missing": task_missing(),
            "materials": {k: {key: v.get(key) for key in ("thick", "passes", "cut_vel", "mat_clear")} for k, v in table.items()}}


PICK_SCRIPT = LOGIC_DIR.parent.parent / "test/pick_place.py"   # 집어 옮기기 기능 시험 (12-17 로컬 환경)
AUTO_SCRIPT = LOGIC_DIR.parent.parent / "test/auto_process.py"   # 자동 공정: 절단 → 툴 체인지 → 조각 옮기기 → 커터칼로 (12-17 로컬 환경)
AUTO_RESULT = re.compile(r"^LINE_RESULT (\S+) (-?\d+) (\d+) (.+)$")


def task_missing():
    """자동 공정에 빠진 좌표 이름들 (positions.py를 요청마다 읽는다). 버릴 부분 자리는 버릴 부분 지정이 생기면 넣는다"""
    pos = cutcell.read_values()[2]
    return [name for name, key in (("커터칼 보관", "TOOL_KNIFE_STORE"), ("흡착 그리퍼 보관", "TOOL_PAD_STORE"),
                                   ("쓸 부분 자리", "KEEP_PLACE_XY"), ("자재 집기", "MATERIAL_PICK_TOP")) if pos.get(key) is None]


def tool_state():
    from robot_monitor import monitor
    """쥔 공구 (12-18 공구 제자리 버튼, 읽기만): 그리퍼 출력 + 마지막 그리퍼 명령(grip_memory) + TCP 이름 → auto_process와 같은 판단."""
    import importlib.util
    try:
        spec = importlib.util.spec_from_file_location("grip_memory_web", LOGIC_DIR / "grip_memory.py")
        gm = importlib.util.module_from_spec(spec); spec.loader.exec_module(gm)
    except Exception as error:
        return {"holding": None, "why": f"grip_memory.py를 못 읽음: {error}"}
    monitor.ensure_started()
    snap = monitor.snapshot()
    outs = {o["index"]: o["raw"] for o in snap.get("gripper_outputs") or []}
    do_c, do_o = outs.get(1), outs.get(2)
    if do_c is None or do_o is None:
        return {"holding": None, "why": "그리퍼 출력을 아직 못 읽었어요"}
    grip, why = gm.decide(int(do_c), int(do_o))
    tcp, tcp_err = monitor.current_tcp()
    names = cutcell.read_values()[1]
    knife, pad = names.get("TCP_NAME"), names.get("PAD_TCP_NAME")
    if grip == "open":
        holding = "none"
    elif grip == "close":
        holding = "knife" if tcp == knife else "pad" if tcp == pad else None
        if holding is None:
            why += f" · 닫힘인데 TCP {tcp or tcp_err}로는 어느 공구인지 몰라요(TP에서 {knife} 또는 {pad})"
    else:
        holding = None
    return {"holding": holding, "tcp": tcp, "tcp_error": tcp_err, "grip": grip, "why": why}


@bp.get("/api/robot/tool")
def tool_state_api():
    return tool_state()


@bp.post("/api/robot/task")
def run_task():
    """자동 공정 — 타일 한 장(12-17 로컬 환경): {lines: [{x1,y1,x2,y2[,line_id]}], material, batch_id, confirm: true}.
    test/auto_process.py를 실행한다: 선마다 line_cut → 툴 체인지 → 조각(선으로 나눈 것) 옮기기 → 커터칼로 되돌림.
    line_id가 있으면(주문서) 끝난 뒤 선마다 웹 DB에 결과를 남기고, 소재는 그 선의 소재를 쓴다.
    상태·로그는 GET /api/robot/follow-line(task: true), 비상정지는 재단과 같이 듣는다(자식 line_cut까지 같이 끝냄)."""
    data = request.get_json(silent=True) or {}
    put = data.get("tool") == "put"       # 12-18 쥔 공구 제자리에 놓기만(auto_process --put-tool): 커터칼·흡착 홀더 중 쥔 것을 TCP로 판단
    change = data.get("change") is True or put   # 공구 바꾸기만 (지금 TCP로 쥔 공구를 알고 바꾼다, TCP도 바뀜)
    try:
        lines = [] if change else [[float(l[k]) for k in ("x1", "y1", "x2", "y2")] + ([int(l["line_id"])] if l.get("line_id") is not None else [])
                 for l in (data.get("lines") or [])]
    except (KeyError, TypeError, ValueError):
        abort(400, description="선 좌표는 숫자여야 해요.")
    fixed = not lines and not change   # 선을 안 주면 고정 선(positions.AUTO_LINES, 사용자 12-17)
    if fixed:
        lines = [[float(v) for v in l] for l in (cutcell.read_values()[2].get("AUTO_LINES") or [])]
        if not lines:
            abort(400, description="자를 선이 없어요(positions.AUTO_LINES도 비어 있음).")
    ids = [l[4] for l in lines if len(l) > 4]
    db_path = current_app.config["DB_PATH"]
    material, batch_id = data.get("material"), data.get("batch_id")
    if ids:
        with records.connect(db_path) as connection:
            row = connection.execute("SELECT material_key, batch_id FROM strokes WHERE stroke_pk = ?", (ids[0],)).fetchone()
        if row is None:
            abort(404, description=f"#{ids[0]} 선이 없어요.")
        material, batch_id = row["material_key"], row["batch_id"]
    refuse = None
    for x1, y1, x2, y2, *_ in lines:
        if not all(0 <= v <= TILE_MM for v in (x1, y1, x2, y2)) or (x1, y1) == (x2, y2):
            refuse = "선 좌표가 타일 밖이거나 두 점이 같아요."
        if refuse:
            break
    skipped = []
    if refuse is None and not change:   # 12-18: 지그에 걸리는 끝은 자동 공정이 수직 내리기로 자른다. 못 자르는 선만 막는다
        refuse = jig_refusal([l[:4] for l in lines])
        decisions = jig_decisions([l[:4] for l in lines]) or []
        skipped = [(l, d["why"]) for l, d in zip(lines, decisions) if d["decision"] == "skip"]   # 지그 옆 아주 짧은 선은 건너뜀
        if refuse is None and skipped and len(skipped) == len(lines):
            refuse = "자를 선이 모두 지그 옆 아주 짧은 선이라 건너뛸 것뿐이에요."
    if refuse is None and material is not None and material not in (cutcell.read_values()[0].get("MATERIALS") or {}):
        refuse = f"소재 '{material}'가 materials.py에 없어요."
    missing = [m for m in task_missing() if not (change and m in ("쓸 부분 자리", "공급소 집기", "자재 집기"))]
    if refuse is None and missing:
        refuse = f"자동 공정 좌표가 아직 없어요: {', '.join(missing)}. positions.py에 넣은 뒤 다시 하세요."
    if refuse is None and data.get("confirm") is not True:
        refuse = "자동 공정은 확인을 한 번 더 눌러야 시작해요."
    if refuse:
        if ids and data.get("confirm") is True:   # 주문서가 만든 묶음을 남겨 두지 않게 실패로 닫는다
            records.fail_batch_of_line(db_path, ids[0], f"자동 공정 시작 안 함: {refuse}")
        abort(400, description=refuse)
    refuse_if_other_task()
    _start_lock.acquire()
    try:
        if run["process"] is not None and run["process"].poll() is None:
            abort(409, description="로봇이 이미 움직이는 중이에요.")
        if not AUTO_SCRIPT.is_file():
            abort(503, description="자동 공정 스크립트(test/auto_process.py)를 찾지 못했어요.")
        imp = [str(Path(p) / "lib/dsr_common2/imp") for p in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep)
               if p.endswith("dsr_common2")]
        env = dict(os.environ, WEB_DIR=str(Path(__file__).resolve().parent),
                   PYTHONPATH=os.pathsep.join(imp + [os.environ.get("PYTHONPATH", "")]))
        command = [sys.executable, "-u", str(AUTO_SCRIPT)] + (["--put-tool"] if put else ["--change"] if change else [] if fixed else
                   ["--lines=" + ";".join(",".join(f"{v:g}" for v in l) for l in lines)])
        keep = data.get("keep")   # 12-19 쓸 부분 영역 {polys, holes}(판 좌표): 조각을 쓸 부분·버릴 부분 자리로 나눔
        if isinstance(keep, dict) and keep.get("polys") and not change:
            command.append("--keep=" + json.dumps({"polys": keep.get("polys"), "holes": keep.get("holes") or []}, separators=(",", ":")))
        if material:
            command.append(f"--material={material}")
        if batch_id:
            command.append(f"--batch={int(batch_id)}")
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        run["log"] = LOG_DIR / f"auto_web_{os.getpid()}_{len(list(LOG_DIR.glob('auto_web_*.log'))) + 1:03d}.log"
        run["line"] = {"x1": lines[0][0], "y1": lines[0][1], "x2": lines[0][2], "y2": lines[0][3]} if lines else None
        run["line_id"] = ids[0] if ids else None
        run["stopped"] = False
        run["air"] = False
        run["pick"] = False
        run["task"] = True
        run["home"] = False
        PAUSE_FLAG.unlink(missing_ok=True)
        with open(run["log"], "w") as log:
            # 새 프로세스 묶음으로 띄운다 → 비상정지 때 자식 line_cut까지 같이 끝낸다(stop_script)
            run["process"] = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=str(LOG_DIR),
                                              start_new_session=True)
        if skipped and ids:   # 건너뛴 선은 시작할 때 완료(건너뜀)로 남긴다. auto_process도 같은 판단으로 그 선을 뺀다
            with records.connect(db_path) as connection:
                for l, why in skipped:
                    if len(l) > 4:
                        connection.execute("UPDATE strokes SET result = 'skipped' WHERE stroke_pk = ?", (l[4],))
                        records.finish_line(connection, l[4], "completed", "건너뜀: " + why)
            ids = [i for i in ids if i not in {l[4] for l, _ in skipped if len(l) > 4}]
        run["skipped"] = [why for _, why in skipped]
        if ids:
            threading.Thread(target=_record_auto_when_done, args=(run["process"], run["log"], ids, db_path), daemon=True).start()
        return {"started": True, "lines": len(lines), "batch_id": batch_id, "material": material, "skipped": run["skipped"]}
    finally:
        _start_lock.release()


def _record_auto_when_done(process, log_path, ids, db_path):
    """자동 공정이 끝나면 선마다(LINE_RESULT 줄) 결과를 남긴다. 결과 줄이 없는 선 = 그 전에 멈춤 → failed/aborted."""
    code = process.wait()
    aborted = run["process"] is process and run["stopped"]
    done = {}
    for text in read_log(log_path):
        m = AUTO_RESULT.match(text.strip())
        if m and m.group(1) != "None":
            done[int(m.group(1))] = (int(m.group(2)), int(m.group(3)), m.group(4))
    try:
        with records.connect(db_path) as connection:
            for line_id in ids:
                if line_id in done:
                    c, pid, path = done[line_id]
                    lines = read_log(Path(path))
                    status = "completed" if c == 0 else "aborted" if aborted else "failed"
                    records.finish_line(connection, line_id, status, None if c == 0 else f"종료 코드 {c}" + (f": {lines[-1].strip()}" if lines else ""))
                    cutcell.record_run(connection, line_id, c, aborted, lines, pid)
                else:
                    records.finish_line(connection, line_id, "aborted" if aborted else "failed",
                                        "화면 비상정지로 멈춤" if aborted else f"자동 공정이 이 선 전에 멈춤(종료 코드 {code})")
    except Exception as error:
        print(f"[safe_arm_link] 자동 공정 기록 실패: {error}", file=sys.stderr)


@bp.post("/api/robot/pick-place")
def pick_place():
    """집어 옮기기 기능 시험(12-17 로컬 환경): 화면 좌표 (x, y)에 내려 닿고 → positions.PAD_PLACE_XY에 내려 놓는다.
    흡착 그리퍼(지금은 젠가)를 쥔 채로 시작. 받는 값: {x, y, confirm: true}. 상태·로그는 GET /api/robot/follow-line으로 본다(pick: true).
    비상정지는 재단과 같이 듣는다. DB 기록은 남기지 않는다."""
    data = request.get_json(silent=True) or {}
    try:
        x, y = float(data["x"]), float(data["y"])
    except (KeyError, TypeError, ValueError):
        abort(400, description="x, y 숫자 두 개를 보내야 해요.")
    if not (0 <= x <= TILE_MM and 0 <= y <= TILE_MM):
        abort(400, description="집을 자리가 타일 밖이에요.")
    if data.get("confirm") is not True:
        abort(400, description="집어 옮기기는 확인을 한 번 더 눌러야 시작해요.")
    refuse_if_other_task()
    _start_lock.acquire()
    try:
        if run["process"] is not None and run["process"].poll() is None:
            abort(409, description="로봇이 이미 움직이는 중이에요.")
        if not PICK_SCRIPT.is_file():
            abort(503, description="집어 옮기기 스크립트(test/pick_place.py)를 찾지 못했어요.")
        imp = [str(Path(p) / "lib/dsr_common2/imp") for p in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep)
               if p.endswith("dsr_common2")]
        env = dict(os.environ, WEB_DIR=str(Path(__file__).resolve().parent),
                   PYTHONPATH=os.pathsep.join(imp + [os.environ.get("PYTHONPATH", "")]))
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        run["log"] = LOG_DIR / f"pick_place_web_{os.getpid()}_{len(list(LOG_DIR.glob('pick_place_web_*.log'))) + 1:03d}.log"
        run["line"] = {"x1": x, "y1": y, "x2": x, "y2": y}
        run["line_id"] = None
        run["stopped"] = False
        run["air"] = False
        run["pick"] = True
        run["task"] = False
        run["skipped"] = []
        with open(run["log"], "w") as log:
            run["process"] = subprocess.Popen([sys.executable, "-u", str(PICK_SCRIPT), str(x), str(y), "--hmi"],
                                              stdout=log, stderr=subprocess.STDOUT, env=env, cwd=str(LOG_DIR))
        return {"started": True, "pick": {"x": x, "y": y}}
    finally:
        _start_lock.release()


def _start(x1, y1, x2, y2, line_id, batch_id, db_path, material=None, air=False):
    if run["process"] is not None and run["process"].poll() is None:
        abort(409, description="로봇이 이미 움직이는 중이에요.")
    run["pick"] = False
    run["task"] = False
    run["skipped"] = []
    script = AIR_SCRIPT if air else SCRIPT
    if not script.is_file():
        if line_id is not None:
            records.fail_batch_of_line(db_path, line_id, "safe_arm 로봇 스크립트를 찾지 못했어요.")
        abort(503, description="safe_arm 로봇 스크립트를 찾지 못했어요.")
    # DSR_ROBOT2 위치: ROS 환경(AMENT_PREFIX_PATH)의 dsr_common2 아래
    imp = [str(Path(p) / "lib/dsr_common2/imp") for p in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep)
           if p.endswith("dsr_common2")]
    env = dict(os.environ, WEB_DIR=str(Path(__file__).resolve().parent),
               PYTHONPATH=os.pathsep.join(imp + [os.environ.get("PYTHONPATH", "")]))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    run["log"] = LOG_DIR / f"line_cut_web_{os.getpid()}_{len(list(LOG_DIR.glob('line_cut_web_*.log'))) + 1:03d}.log"
    run["line"] = {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
    run["line_id"] = line_id
    run["stopped"] = False
    run["air"] = air
    if air:   # line_follow.py는 자재 좌표(y -)만 받는다 → safe_arm.sh follow처럼 y 부호를 바꿔 넘김
        command = [sys.executable, "-u", str(script), str(x1), str(y1), str(x2), str(y2), "--hmi", f"--air={AIR_HEIGHT_MM:g}"]
    else:
        command = ([sys.executable, "-u", str(script), str(x1), str(y1), str(x2), str(y2), "--hmi", "--auto-plunge"]   # 12-18 지그 쪽 끝은 수직 내리기
                   + ([f"--batch={batch_id}"] if batch_id is not None else []))
    command += [f"--material={material}"] if material else []
    with open(run["log"], "w") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=str(LOG_DIR))
    run["process"] = process
    if line_id is not None:
        records.start_line(db_path, line_id)
        threading.Thread(target=_record_when_done, args=(process, run["log"], line_id, db_path, air), daemon=True).start()
    return {"started": True, "line": run["line"], "line_id": line_id, "air": air}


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
                return {"name": "패스", "pass": k, "passes": total, "text": f"패스 {k}/{total}"}
            return {"name": match.group(1), "pass": None, "passes": None, "text": match.group(1)}
    return None


def run_summary(lines):
    """로그 전체 → 소재 설정, 매트 높이(지그 z), 패스 줄, CSV 경로, 마지막 결과 줄."""
    return cutcell.parse_output(lines)


def _record_when_done(process, log_path, line_id, db_path, air=False):
    """스크립트가 끝나면 선 상태와 재단 결과를 남긴다.
    0 → completed, 비상정지로 끝냄 → aborted, 1 → failed(시작 전), 2 → failed(재단 중), 메시지 = 로그 마지막 줄."""
    code = process.wait()
    lines = read_log(log_path)
    aborted = run["process"] is process and run["stopped"]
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
                cutcell.record_run(connection, line_id, code, aborted, lines, process.pid)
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


def is_running():
    return run["process"] is not None and run["process"].poll() is None


def current_line_id():
    """지금 돌고 있는 선 번호 (없으면 None)."""
    return run["line_id"] if is_running() else None


PAUSE_FLAG = LOG_DIR / "pause.flag"   # 12-19 정지·재개: auto_process가 단계 사이에서 이 파일을 보고 멈춘다
HOME_SCRIPT = LOGIC_DIR / "home.py"


@bp.post("/api/robot/pause")
def pause_task():
    """정지(12-19 사용자): 자동 공정이 지금 단계(선 하나 재단 등)를 마치면 공중으로 올리고 기다린다. 끌기 도중엔 그 선을 끝까지 자른 뒤 멈춤."""
    if not (is_running() and not run.get("home")):   # 12-19: 자동 공정뿐 아니라 주문서 "선만 재단"(line_cut 직접)도 받는다
        abort(409, description="정지할 작업이 돌고 있지 않아요.")
    PAUSE_FLAG.write_text(json.dumps({"at": __import__("time").strftime("%Y-%m-%d %H:%M:%S")}))
    return {"paused": True}


@bp.post("/api/robot/resume")
def resume_task():
    """재개: 멈춘 다음 단계부터 이어 간다."""
    had = PAUSE_FLAG.exists()
    PAUSE_FLAG.unlink(missing_ok=True)
    return {"resumed": had}


def start_home_after_stop():
    """비상정지 뒤 홈으로(12-19 사용자 "비상정지하면 작업정지하고 홈으로"): home.py = 지금 자세로 z를 AIR_Z까지 곧게 든 뒤 홈 자세로 천천히.
    로봇이 대기 상태가 아니면(물리 비상정지·보호 정지) home.py가 움직이지 않고 끝난다. 이 홈 이동도 비상정지 버튼으로 멈출 수 있다."""
    PAUSE_FLAG.unlink(missing_ok=True)
    if not HOME_SCRIPT.is_file() or is_running():
        return False
    imp = [str(Path(p) / "lib/dsr_common2/imp") for p in os.environ.get("AMENT_PREFIX_PATH", "").split(os.pathsep) if p.endswith("dsr_common2")]
    env = dict(os.environ, WEB_DIR=str(Path(__file__).resolve().parent), PYTHONPATH=os.pathsep.join(imp + [os.environ.get("PYTHONPATH", "")]))
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    run["log"] = LOG_DIR / f"home_web_{os.getpid()}_{len(list(LOG_DIR.glob('home_web_*.log'))) + 1:03d}.log"
    run.update(line=None, line_id=None, stopped=True, air=False, pick=False, task=True, skipped=[], home=True)
    with open(run["log"], "w") as log:
        run["process"] = subprocess.Popen([sys.executable, "-u", str(HOME_SCRIPT)], stdout=log, stderr=subprocess.STDOUT, env=env,
                                          cwd=str(LOG_DIR), start_new_session=True)
    return True


@bp.get("/api/robot/follow-line")
def follow_line_status():
    if run["process"] is None:
        return {"state": "idle", "line": None, "lines": [], "pause_pending": PAUSE_FLAG.exists()}
    code = run["process"].poll()
    lines = read_log(run["log"])
    state = "running" if code is None else ("stopped" if run["stopped"] else ("done" if code == 0 else "failed"))
    return {"state": state, "line": run["line"], "line_id": run["line_id"], "lines": lines[-12:], "air": run.get("air", False),
            "pick": run.get("pick", False), "task": run.get("task", False), "skipped": run.get("skipped") or [],
            "stage": current_stage(lines), "exit_code": code,
            "paused": PAUSE_FLAG.exists() and code is None, "home": run.get("home", False),
            "pause_pending": PAUSE_FLAG.exists(),
            "pause_reason": next((l[len("PAUSE_REASON "):] for l in reversed(lines) if l.startswith("PAUSE_REASON ")), None)
            if PAUSE_FLAG.exists() and code is None else None,
            "no_material": any(l.startswith(("NO_MATERIAL", "ANOMALY stop no_material: 투입 소재 없음")) for l in lines)}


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
    state = ("running" if is_running() else ("stopped" if run["stopped"] else "ended")) if path == run["log"] else "ended"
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
            "HINT_DOWN_VEL", "LIFT", "AIR_Z", "MOVE_SPEED", "OP_SPEED", "CUT_OP_SPEED", "DOWN_VEL", "J6_LIMIT", "ROT_TOL"]
    return {"script": str(SCRIPT), "script_found": SCRIPT.is_file(),
            "current": materials.get("CURRENT"), "materials": materials.get("MATERIALS", {}),
            "params": [[key, params[key]] for key in keys if key in params],   # 순서 유지(JSON 객체는 키가 정렬됨)
            "overrun_mm": positions.get("OVERRUN"), "overrun_max_mm": positions.get("OVERRUN_MAX")}


def stop_script(wait_s=2.0):
    """실행 중인 로봇 스크립트를 끝낸다(다음 동작 명령을 못 보내게). 끝낸 게 있으면 True."""
    process = run["process"]
    if process is None or process.poll() is not None:
        return False
    run["stopped"] = True
    group = run.get("task")   # 자동 공정은 자식 line_cut까지 같은 묶음(세션)으로 띄웠다 → 묶음째 끝낸다
    try:
        os.killpg(process.pid, 15) if group else process.terminate()
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=wait_s)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, 9) if group else process.kill()
        except ProcessLookupError:
            pass
        process.wait()
    return True
