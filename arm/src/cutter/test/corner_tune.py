#!/usr/bin/env python3
"""꺾인 점(판 안쪽 끝) 마무리 조건을 Optuna로 찾으며 데이터셋 쌓기 (2026-12-18, 사용자 "optuna 넣어서 데이터 셋 만들면서 보정").

로봇은 이 스크립트가 움직이지 않는다. 사람이 하나씩 실행한다:
  1) next : Optuna가 다음 조건을 고르고, 그 조건으로 꺾인 점 하나(세로 선 + 가로 선)를 자르는 line_cut 명령 2개를 보여 준다.
            ./safe_arm.sh corner-tune next [--corner=x,y] [--material=폼보드]
  2) 보여 준 두 명령을 실행해 자른다 (새 꺾인 점마다 한 번).
  3) tell : 잰 값을 넣는다 → Optuna에 결과를 알려 주고 logs/corner_tune.csv(데이터셋)에 한 줄 남긴다.
            ./safe_arm.sh corner-tune tell --over=윗면 넘어감mm --short=밑면 덜 잘림mm --tear=뜯김 0~3 [--note=메모]
            뜯김: 0 없음, 1 살짝, 2 눈에 띔, 3 심함. 잘못 잘렸거나 안 잰 시도는 tell --fail
  4) show : 지금까지 시도와 가장 좋은 조건.  ./safe_arm.sh corner-tune show
  6) record: UI 재단(지금 기본값)의 잰 결과 넣기. ./safe_arm.sh corner-tune record --over=mm --short=mm --tear=0~3 [--batch=웹 묶음]
  5) apply: 가장 좋은 조건을 positions.py·params.py 기본값으로 넣는다(예전 파일은 .ctune.bak).  ./safe_arm.sh corner-tune apply

고르는 조건 (line_cut 한 번만 바꾸는 옵션):
  --plunge-stop     끝점 몇 mm 앞에서 멈추고 칼을 돌릴지 (positions.PLUNGE_STOP)
  --plunge-back     돌린 뒤 끝점에서 반대로 긋는 길이에서 멈춤 거리를 뺀 것 (positions.PLUNGE_BACK)
  --turn-plunge-vel 돌린 뒤 끝점에 수직으로 내리는 속도 mm/s (positions.TURN_PLUNGE_VEL)
  --back-cut-vel    돌린 패스 끌기 속도 mm/s (positions.TURN_CUT_VEL)
  --exit-vel        칼을 자재에서 뺄 때 속도 mm/s (positions.EXIT_TURN_VEL, 이 재단의 다른 빼기에도 씀)
  --exit-back       정방향 끝에서 칼자국 쪽으로 물러나며 빼는 거리 mm (positions.EXIT_BACK, 0 = 수직)
점수(작을수록 좋음) = 넘어감 + 덜 잘림 + 뜯김 × TEAR_W(mm로 환산) + 0.02 × 선 두 개 시간(초, 기록에서)
"""
import csv
import json
import os
import re
import shutil
import sqlite3
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOGIC = os.path.join(HERE, "..", "cutter", "logic")
LOGS = os.path.join(HERE, "..", "logs")
sys.path.insert(0, LOGIC)
STORE = "sqlite:///" + os.path.abspath(os.path.join(LOGS, "corner_tune.db"))
PENDING = os.path.join(LOGS, "corner_tune_pending.json")
DATASET = os.path.join(LOGS, "corner_tune.csv")
CUT_DB = os.path.join(LOGS, "cut_log.db")
STUDY = "corner_finish"
TEAR_W = 1.0       # 뜯김 한 단계 = 1mm로 본다
TIME_W = 0.02      # 시간 1초 = 0.02mm (같으면 빠른 쪽)
SPACE = {"plunge-stop": (3.0, 7.0), "plunge-back": (2.0, 8.0), "turn-plunge-vel": (0.3, 1.5), "back-cut-vel": (3.0, 10.0), "exit-vel": (1.0, 10.0), "exit-back": (0.0, 6.0)}   # 12-18 21시: 돌린 패스 짧고 느리게
COLS = ["trial", "time", "material", "corner", "plunge-stop", "plunge-back", "turn-plunge-vel", "back-cut-vel", "exit-vel", "exit-back",
        "over_mm", "short_mm", "tear", "cut_s", "score", "runs", "note"]

OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--")}
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
MODE = ARGS[0] if ARGS else ""
try:
    import optuna
except ImportError:
    print("중단: optuna가 없음 → python3 -m pip install --user --break-system-packages optuna"); sys.exit(1)
optuna.logging.set_verbosity(optuna.logging.WARNING)
os.makedirs(LOGS, exist_ok=True)


def study():
    return optuna.create_study(study_name=STUDY, storage=STORE, direction="minimize", load_if_exists=True,
                               sampler=optuna.samplers.TPESampler(seed=0, n_startup_trials=5))


def defaults():
    import positions, params
    return {"plunge-stop": positions.PLUNGE_STOP, "plunge-back": positions.PLUNGE_BACK,
            "turn-plunge-vel": positions.TURN_PLUNGE_VEL, "back-cut-vel": positions.TURN_CUT_VEL, "exit-vel": positions.EXIT_TURN_VEL, "exit-back": positions.EXIT_BACK}


def commands(c, p, mat, batch):
    x, y = c
    opts = " ".join(f"--{k}={p[k]:g}" for k in SPACE)
    base = "cd ~/Desktop/협동1/safe_arm_integ_1218_v2/m0609_integ_1218/safe_arm && ./safe_arm.sh cut"
    return [f"{base} {x:g} {y:g} {x:g} 0 --hmi --material={mat} --batch={batch} {opts}",
            f"{base} {x:g} {y:g} 150 {y:g} --hmi --material={mat} --batch={batch} {opts}"]


if MODE == "next":
    if os.path.exists(PENDING) and "force" not in OPT:
        P = json.load(open(PENDING))
        print(f"아직 결과를 안 넣은 시도 #{P['trial']}가 있음 → 먼저 tell(또는 tell --fail). 같은 명령:")
        for cmd in P["commands"]:
            print("  " + cmd)
        sys.exit(1)
    mat = OPT.get("material", "폼보드")
    try:
        c = [float(v) for v in OPT.get("corner", "120,30").split(",")]
        assert len(c) == 2
    except (ValueError, AssertionError):
        print("중단: --corner=x,y"); sys.exit(1)
    import jig_check
    from positions import OVERRUN
    for l in ((c[0], c[1], c[0], 0.0), (c[0], c[1], 150.0, c[1])):
        d = jig_check.decide(l[0], -l[1], l[2], -l[3], OVERRUN, OVERRUN)   # 화면 좌표 → 자재(y 부호)
        if d != "normal":
            print(f"중단: 꺾인 점 {c}의 선 {l}이 지그 판정 {d} → 지그 없는 꺾인 점으로(--corner)"); sys.exit(1)
    s = study()
    if len(s.trials) == 0:   # 첫 시도는 지금 기본값 (기준)
        s.enqueue_trial({k.replace("-", "_"): v for k, v in defaults().items()})
    t = s.ask()
    p = {k: round(t.suggest_float(k.replace("-", "_"), lo, hi, step=0.1), 1) for k, (lo, hi) in SPACE.items()}
    batch = f"ct{t.number}"
    cmds = commands(c, p, mat, batch)
    json.dump({"trial": t.number, "params": p, "corner": c, "material": mat, "batch": batch, "commands": cmds,
               "at": time.strftime("%Y-%m-%d %H:%M:%S")}, open(PENDING, "w"), ensure_ascii=False, indent=1)
    print(f"시도 #{t.number}: 꺾인 점 ({c[0]:g},{c[1]:g}), " + ", ".join(f"{k} {v:g}" for k, v in p.items()))
    print("새 자리(안 자른 폼보드)에서 순서대로 실행:")
    for cmd in cmds:
        print("  " + cmd)
    print("다 자르면 재서: ./safe_arm.sh corner-tune tell --over=mm --short=mm --tear=0~3")

elif MODE == "tell":
    if not os.path.exists(PENDING):
        print("중단: 결과를 넣을 시도가 없음 → 먼저 next"); sys.exit(1)
    P = json.load(open(PENDING))
    s = study()
    runs, cut_s = [], 0.0
    if os.path.exists(CUT_DB):
        with sqlite3.connect(f"file:{CUT_DB}?mode=ro", uri=True) as db:
            for rid, ok, ts in db.execute("SELECT run_id, result, total_s FROM runs WHERE batch = ?", (P["batch"],)):
                runs.append(rid)
                cut_s += ts or 0.0
    row = {"trial": P["trial"], "time": time.strftime("%Y-%m-%d %H:%M:%S"), "material": P["material"],
           "corner": f"{P['corner'][0]:g},{P['corner'][1]:g}", **P["params"], "runs": " ".join(map(str, runs)),
           "cut_s": round(cut_s, 1), "note": OPT.get("note", "")}
    if "fail" in OPT:
        s.tell(P["trial"], state=optuna.trial.TrialState.FAIL)
        row.update(over_mm="", short_mm="", tear="", score="fail")
    else:
        try:
            over, short, tear = float(OPT["over"]), float(OPT["short"]), int(OPT["tear"])
            assert 0 <= tear <= 3 and over >= 0 and short >= 0
        except (KeyError, ValueError, AssertionError):
            print("중단: --over=mm --short=mm --tear=0~3 (모두 0 이상)"); sys.exit(1)
        if len(runs) < 2 and "force" not in OPT:   # 12-18: 자르기 전에 tell → 가짜 0점이 '가장 좋음'이 됨
            print(f"중단: 묶음 {P['batch']}의 재단 기록이 {len(runs)}개 → 보여 준 cut 명령 2개를 먼저 실행(그래도 넣으려면 --force)"); sys.exit(1)
        score = over + short + TEAR_W * tear + TIME_W * cut_s
        s.tell(P["trial"], score)
        row.update(over_mm=over, short_mm=short, tear=tear, score=round(score, 3))
    new = not os.path.exists(DATASET)
    with open(DATASET, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        if new:
            w.writeheader()
        w.writerow(row)
    os.remove(PENDING)
    print(f"시도 #{P['trial']} 기록: 점수 {row['score']} → {os.path.normpath(DATASET)}")
    done = [t for t in s.trials if t.state == optuna.trial.TrialState.COMPLETE]
    if done:
        b = min(done, key=lambda t: t.value)
        print(f"지금까지 가장 좋은 시도 #{b.number}: 점수 {b.value:.3f}, " + ", ".join(f"{k} {v:g}" for k, v in b.params.items()))

elif MODE == "record":   # 12-19 사용자 "지금부터 결과 측정하면서": UI 재단(지금 기본값 그대로)의 잰 결과를 시도 하나로 넣는다(Optuna가 고른 값이 아님)
    import positions
    try:
        over, short, tear = float(OPT["over"]), float(OPT["short"]), int(OPT["tear"])
        assert 0 <= tear <= 3 and over >= 0 and short >= 0
    except (KeyError, ValueError, AssertionError):
        print("중단: --over=mm --short=mm --tear=0~3 (모두 0 이상) [--batch=웹 묶음 번호, 없으면 마지막 묶음] [--corners=꺾인 점 수]"); sys.exit(1)
    runs, cut_s, batch = [], 0.0, OPT.get("batch")
    if os.path.exists(CUT_DB):
        with sqlite3.connect(f"file:{CUT_DB}?mode=ro", uri=True) as db:
            if not batch:
                row = db.execute("SELECT batch FROM runs WHERE batch IS NOT NULL ORDER BY run_id DESC LIMIT 1").fetchone()
                batch = row[0] if row else None
            for rid, ts in db.execute("SELECT run_id, total_s FROM runs WHERE batch = ?", (batch,)):
                runs.append(rid); cut_s += ts or 0.0
    if not runs:
        print(f"중단: 묶음 {batch}의 재단 기록이 없음 → --batch=번호"); sys.exit(1)
    p = defaults()
    n = int(OPT.get("corners", 0)) or len(runs)
    s = study()
    dist = {k.replace("-", "_"): optuna.distributions.FloatDistribution(lo, hi, step=0.1) for k, (lo, hi) in SPACE.items()}
    bad = [k for k, v in p.items() if not SPACE[k][0] <= v <= SPACE[k][1]]
    if bad:
        print(f"중단: 지금 기본값 {bad}가 탐색 범위 밖 → SPACE를 넓히거나 기본값 확인"); sys.exit(1)
    score = over + short + TEAR_W * tear + TIME_W * cut_s / max(len(runs), 1) * 2   # 꺾인 점 하나(선 두 개)에 맞춘 시간
    t = optuna.trial.create_trial(params={k.replace("-", "_"): round(v, 1) for k, v in p.items()}, distributions=dist, value=score,
                                  user_attrs={"source": "ui", "batch": str(batch), "runs": runs, "back_passes": positions.BACK_PASSES})
    s.add_trial(t)
    num = len(s.trials) - 1
    row = {"trial": num, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "material": OPT.get("material", "폼보드"), "corner": f"UI 묶음 {batch}",
           **{k: round(v, 1) for k, v in p.items()}, "over_mm": over, "short_mm": short, "tear": tear, "cut_s": round(cut_s, 1),
           "score": round(score, 3), "runs": " ".join(map(str, runs)), "note": (OPT.get("note", "") + f" 돌린 패스 {positions.BACK_PASSES}").strip()}
    new = not os.path.exists(DATASET)
    with open(DATASET, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        if new:
            w.writeheader()
        w.writerow(row)
    print(f"UI 재단 기록 #{num}: 묶음 {batch}, run {runs[0]}~{runs[-1]} ({len(runs)}개 선), 점수 {score:.3f} → {os.path.normpath(DATASET)}")

elif MODE == "show":
    s = study()
    print(f"시도 {len(s.trials)}개 (데이터셋 {os.path.normpath(DATASET)})")
    for t in s.trials:
        print(f"  #{t.number} {t.state.name:8s} " + (f"점수 {t.value:.3f} " if t.value is not None else "") + ", ".join(f"{k} {v:g}" for k, v in t.params.items()))
    done = [t for t in s.trials if t.state == optuna.trial.TrialState.COMPLETE]
    if done:
        b = min(done, key=lambda t: t.value)
        print(f"가장 좋음 #{b.number}: 점수 {b.value:.3f}, " + ", ".join(f"{k} {v:g}" for k, v in b.params.items()))
    print("지금 기본값: " + ", ".join(f"{k} {v:g}" for k, v in defaults().items()))

elif MODE == "apply":
    s = study()
    done = [t for t in s.trials if t.state == optuna.trial.TrialState.COMPLETE]
    if not done:
        print("중단: 결과를 넣은 시도가 없음"); sys.exit(1)
    b = min(done, key=lambda t: t.value).params
    edits = {"positions.py": [("PLUNGE_STOP", b["plunge_stop"]), ("PLUNGE_BACK", b["plunge_back"]), ("TURN_PLUNGE_VEL", b["turn_plunge_vel"]), ("TURN_CUT_VEL", b["back_cut_vel"]), ("EXIT_TURN_VEL", b["exit_vel"])] + ([("EXIT_BACK", b["exit_back"])] if "exit_back" in b else []),
}
    for fn, items in edits.items():
        path = os.path.join(LOGIC, fn)
        src = open(path).read()
        for name, v in items:
            src, n = re.subn(rf"^{name} = [-0-9.]+", f"{name} = {v:g}", src, count=1, flags=re.M)
            if n != 1:
                print(f"중단: {fn}에서 {name} 줄을 못 찾음"); sys.exit(1)
        shutil.copy(path, path + ".ctune.bak")
        open(path, "w").write(src)
    print("기본값으로 넣음: " + ", ".join(f"{k} {v:g}" for k, v in b.items()) + " (예전 파일 *.ctune.bak)")

else:
    print(__doc__); sys.exit(2)
