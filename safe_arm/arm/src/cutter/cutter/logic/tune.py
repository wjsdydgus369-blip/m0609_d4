#!/usr/bin/env python3
"""Optuna 재단 조건 찾기 (2026-12-17 시연 준비). 로봇·ROS를 부르지 않는다: 측정 기록(cut_log.db)만 읽어 계산한다.

순서
  1. 측정 읽기: logs/cut_log.db의 정상 종료 줄. 조건은 묶음 이름(opt_..._v67_p2_c1.0 = 속도 67%, 2패스, 띄움 1.0mm)에서,
     없으면 runs 표 값(속도 100%). 패스마다 끄는 힘 F = rls.pass_force(공중 0점 뺀 판 안쪽 평균), 줄 시간 = runs.total_s.
     --results=결과표.csv(여러 개 가능, 쉼표)를 주면 품질(1~5)·판 밀림(slip)을 묶음 이름으로 붙인다.
  2. 대리 모델(측정으로 맞춤): 가장 큰 패스 힘 log F = c0 + c1·log 깊이 + c2·log 패스 + c3·log 속도,
     줄 시간 = t0 + 패스 × (tp + 끄는 길이 / 속도)
  3. Optuna(TPE, 시드 0)로 속도·패스 수를 고른다. 목적 = 줄 시간 최소, 조건 = 예상 힘 <= --fmax(없으면 판이 밀린 힘 × 0.9, 밀린 적 없으면 측정 최대 × 1.1).
     Optuna가 없으면 같은 범위를 모두 계산(격자)해서 고른다.
  4. 결과: 추천 조건·상위 5개·지금 materials.py 값과 비교. --web-db=웹 cutting.db 경로면 tuning_trials에 넣는다(측정 = <소재>_측정, 계산 = <소재>_optuna).
사용: python3 tune.py [--material=폼보드] [--depth=mm(없으면 두께 − 띄움)] [--len=150] [--fmax=N] [--trials=200]
                      [--db=cut_log.db 경로] [--results=결과표.csv,...] [--web-db=web/instance/cutting.db] [--dry]
      ./safe_arm.sh tune [같은 옵션]
설치: pip install optuna (없어도 격자 계산으로 돈다)
"""
import csv
import glob
import json
import math
import os
import re
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rls
from materials import MATERIALS, CURRENT
from positions import OVERRUN

OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in sys.argv[1:] if a.startswith("--")}
MAT = OPT.get("material", CURRENT)
if MAT not in MATERIALS:
    print(f"중단: 소재 '{MAT}'가 materials.py에 없음"); sys.exit(1)
M = MATERIALS[MAT]
DB = OPT.get("db") or os.path.join(HERE, "..", "..", "logs", "cut_log.db")
DEPTH = float(OPT["depth"]) if OPT.get("depth") else M["thick"] - M["mat_clear"]
LEN = float(OPT.get("len", 150.0))           # 자를 선 길이 mm (판 끝에서 끝까지)
VMAX = float(M["cut_vel"])                   # 끌기 속도 상한 = 소재 표 값 (line_cut --speed는 낮추기만 함)
VMIN = VMAX - 0.5 * int((VMAX - VMAX / 3.0) / 0.5)   # 하한 ≈ 1/3, 0.5mm/s 눈금에 맞춤
TRIALS = int(OPT.get("trials", 200))
BATCH = re.compile(r"_v(\d+)_p(\d+)_c([\d.]+)$")

# 1) 측정 읽기
if not os.path.exists(DB):
    print(f"중단: 기록 DB가 없음 {DB}"); sys.exit(1)
con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
qual = {}
for pat in [p for p in OPT.get("results", "").split(",") if p]:
    for path in glob.glob(pat):
        for row in csv.DictReader(open(path, encoding="utf-8")):
            q = (row.get("quality") or "").strip()
            qual[row.get("batch")] = (int(q) if q.isdigit() else None, (row.get("slip") or "0").strip() in ("1", "y", "Y"))
rows = []
for rid, batch, thick, clear, passes, vel, L, li, total, mz in con.execute(
        "SELECT run_id, batch, thick, mat_clear, passes, cut_vel, line_len, lead_in, total_s, mat_z FROM runs "
        "WHERE exit_code = 0 AND material = ? AND mat_z IS NOT NULL", (MAT,)):
    m = BATCH.search(batch or "")
    pct = int(m.group(1)) if m else 100
    if m:
        passes, clear = int(m.group(2)), float(m.group(3))
    v = vel * pct / 100.0 if vel >= VMAX - 1e-6 else vel   # 팀 9cd9c4d부터 runs.cut_vel = --speed 반영한 실제 속도 → 두 번 곱하지 않음
    forces = []
    for pn, dz in con.execute("SELECT pass_no, depth_z FROM passes WHERE run_id = ? ORDER BY pass_no", (rid,)):
        S = con.execute("SELECT x, y, f_along FROM samples WHERE run_id = ? AND pass_no = ? AND phase = 'cut' ORDER BY t", (rid, pn)).fetchall()
        if S:
            F = rls.pass_force([(math.hypot(x - S[0][0], y - S[0][1]), fa) for x, y, fa in S], li or 0.0, L)
            if F is not None:
                forces.append(F)
    if not forces or not total:
        continue
    q, slip = qual.get(batch, (None, False))
    rows.append({"run": rid, "batch": batch, "v": v, "p": passes, "d": thick - clear, "L": L + 2 * (li or 0.0), "t": total,
                 "F": max(forces), "q": q, "slip": slip})
if len(rows) < 5:
    print(f"중단: {MAT} 측정 줄이 {len(rows)}개뿐 (5개 이상 필요)"); sys.exit(1)
# 패스 하나의 끄는 힘 한계 N (판 밀림 방지): --fmax, 없으면 판이 밀린 줄의 가장 작은 힘 × 0.9 (12-17 폼보드 5.1N → 4.6N),
#   밀린 줄이 없으면 측정한 가장 큰 힘 × 1.1 (측정 범위 안에서만 고름)
_slip = [r["F"] for r in rows if r["slip"]]
FMAX = float(OPT["fmax"]) if OPT.get("fmax") else round(0.9 * min(_slip), 2) if _slip else round(1.1 * max(r["F"] for r in rows), 2)


# 2) 대리 모델 (작은 최소제곱: 정규방정식, numpy 없이)
def lstsq(X, y):
    n = len(X[0])
    A = [[sum(r[i] * r[j] for r in X) for j in range(n)] for i in range(n)]
    b = [sum(r[i] * yy for r, yy in zip(X, y)) for i in range(n)]
    for i in range(n):   # 가우스 소거
        piv = max(range(i, n), key=lambda r: abs(A[r][i]))
        A[i], A[piv], b[i], b[piv] = A[piv], A[i], b[piv], b[i]
        for r in range(n):
            if r != i and A[i][i]:
                f = A[r][i] / A[i][i]
                A[r] = [a - f * c for a, c in zip(A[r], A[i])]
                b[r] -= f * b[i]
    return [b[i] / A[i][i] for i in range(n)]


vs = {round(r["v"], 1) for r in rows}
use_v = len(vs) > 1
CF = lstsq([[1.0, math.log(r["d"]), math.log(r["p"])] + ([math.log(r["v"])] if use_v else []) for r in rows], [math.log(r["F"]) for r in rows])
CT = lstsq([[1.0, r["p"]] for r in rows], [r["t"] - r["p"] * r["L"] / r["v"] for r in rows])


def predict(v, p, d=DEPTH, length=LEN):
    F = math.exp(CF[0] + CF[1] * math.log(d) + CF[2] * math.log(p) + (CF[3] * math.log(v) if use_v else 0.0))
    t = CT[0] + p * (CT[1] + (length + 2 * OVERRUN) / v)
    return F, t


err = [abs(predict(r["v"], r["p"], r["d"], r["L"] - 2 * OVERRUN)[0] - r["F"]) / r["F"] for r in rows]
print(f"{MAT} 측정 {len(rows)}줄 (속도 {sorted(vs)}mm/s, 깊이 {sorted({round(r['d'], 2) for r in rows})}mm), 품질 입력 {sum(r['q'] is not None for r in rows)}줄")
print(f"  힘 모델: F = {math.exp(CF[0]):.3f} × 깊이^{CF[1]:.2f} × 패스^{CF[2]:.2f}" + (f" × 속도^{CF[3]:.2f}" if use_v else "")
      + f"  (측정과 평균 차이 {sum(err) / len(err) * 100:.0f}%)")
print(f"  시간 모델: 줄 시간 = {CT[0]:.1f}초 + 패스 × ({CT[1]:.1f}초 + 끄는 길이/속도)")
dmax = max(r["d"] for r in rows)
# 12-18 오후: 측정하지 않은 조건은 고르지 않는다(12-17 tune.py가 5mm 외삽으로 3패스를 추천 → 무시하고 2패스 유지했던 문제).
#   패스 수 = 측정한 패스 수만, 목표 깊이가 측정 범위 밖이면 패스 수는 materials.py 값으로 고정하고 속도만 고른다. --extrapolate면 예전처럼 1~4
P_SET = sorted({r["p"] for r in rows})
if "extrapolate" in OPT:
    P_SET = [1, 2, 3, 4]
elif DEPTH > dmax + 0.01:
    P_SET = [M["passes"]]
    print(f"  주의: 목표 깊이 {DEPTH:g}mm가 측정 범위(최대 {dmax:g}mm) 밖 → 패스 수는 materials.py {M['passes']}로 고정, 속도만 고름 (--extrapolate면 1~4패스)")
BAD = [r for r in rows if r["slip"] or (r["q"] is not None and r["q"] < 4)]
if BAD:
    print("  판 밀림·품질 4점 미만 줄: " + ", ".join(f"{r['batch']}(힘 {r['F']:.1f}N)" for r in BAD))


# 3) Optuna (없으면 격자)
def objective_values(v, p):
    F, t = predict(v, p)
    return t, F, F <= FMAX


cands = []
try:
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    def objective(trial):
        v = trial.suggest_float("speed_mm_s", VMIN, VMAX, step=0.5)
        p = trial.suggest_categorical("passes", P_SET)
        t, F, ok = objective_values(v, p)
        trial.set_user_attr("force", F)
        trial.set_user_attr("feasible", ok)
        return t + (0.0 if ok else 1000.0 + 100.0 * (F - FMAX))   # 힘 한계를 넘으면 큰 벌점

    study = optuna.create_study(direction="minimize", sampler=optuna.samplers.TPESampler(seed=0))
    study.optimize(objective, n_trials=TRIALS)
    METHOD = f"Optuna {optuna.__version__} TPE {TRIALS}회"
    for tr in study.trials:
        v, p = tr.params["speed_mm_s"], tr.params["passes"]
        t, F, ok = objective_values(v, p)
        cands.append((t, v, p, F, ok, tr.number))
except ImportError:
    METHOD = "격자 계산 (optuna 없음: pip install optuna)"
    n = 0
    for p in P_SET:
        v = VMIN
        while v <= VMAX + 1e-9:
            t, F, ok = objective_values(v, p)
            cands.append((t, v, p, F, ok, n)); n += 1
            v += 0.5
feas = sorted({(round(c[1], 1), c[2]): c for c in cands if c[4]}.values())
if not feas:
    print(f"중단: 힘 {FMAX:g}N 안으로 자를 조건이 없음 ({METHOD})"); sys.exit(2)
best = feas[0]
cur_F, cur_t = predict(VMAX, M["passes"])
print(f"\n방법: {METHOD}, 목표 깊이 {DEPTH:g}mm, 선 {LEN:g}mm, 힘 한계 {FMAX:g}N, 속도 {VMIN:g}~{VMAX:g}mm/s, 패스 {P_SET}")
print("  순위 | 속도 mm/s | 패스 | 예상 시간 초 | 예상 힘 N")
for k, (t, v, p, F, ok, n) in enumerate(feas[:5], 1):
    print(f"  {k:>4} | {v:>9.1f} | {p:>4} | {t:>12.1f} | {F:>8.2f}")
print(f"추천: {best[1]:g}mm/s, {best[2]}패스 → 예상 {best[0]:.1f}초, 힘 {best[3]:.2f}N")
print(f"지금 materials.py: {VMAX:g}mm/s, {M['passes']}패스 → 예상 {cur_t:.1f}초, 힘 {cur_F:.2f}N"
      + (" (같음)" if (round(best[1], 1), best[2]) == (round(VMAX, 1), M["passes"]) else
         f"  → 바꾸려면 materials.py \"{MAT}\"의 passes={best[2]}" + (f", line_cut --speed={round(best[1] / VMAX * 100)}" if best[1] < VMAX else "")))
print("OPTUNA_BEST " + json.dumps({"material": MAT, "speed_mm_s": best[1], "passes": best[2], "time_s": round(best[0], 1),
                                   "force_n": round(best[3], 2), "depth_mm": DEPTH, "method": METHOD}, ensure_ascii=False))

# 4) 웹 DB tuning_trials
if OPT.get("web-db"):
    rows_m = [(f"{MAT}_측정", k + 1, MAT, r["v"], r["d"] / r["p"], r["t"], r["q"], int(r["slip"]), int(r["F"] <= FMAX and not r["slip"]), "MEASURED", 0)
              for k, r in enumerate(rows)]
    rows_o = [(f"{MAT}_optuna", n + 1, MAT, v, DEPTH / p, t, None, 0, int(ok), "SURROGATE", int(n == best[5]))
              for k, (t, v, p, F, ok, n) in enumerate(sorted(cands, key=lambda c: c[5]))]
    if "dry" in OPT:
        print(f"웹 DB에 넣을 줄: 측정 {len(rows_m)}, 계산 {len(rows_o)} (--dry라 넣지 않음)")
    else:
        w = sqlite3.connect(OPT["web-db"], timeout=5)
        w.execute("""CREATE TABLE IF NOT EXISTS tuning_trials (study TEXT, trial_no INTEGER, material_key TEXT, cut_speed_mm_s REAL, step_mm REAL,
                     time_s REAL, quality INTEGER, slip INTEGER, feasible INTEGER, state TEXT, is_best INTEGER, PRIMARY KEY (study, trial_no))""")
        w.execute("DELETE FROM tuning_trials WHERE study IN (?, ?)", (f"{MAT}_측정", f"{MAT}_optuna"))
        w.executemany("INSERT INTO tuning_trials VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows_m + rows_o)
        w.commit()
        w.close()
        print(f"웹 DB tuning_trials에 넣음: {OPT['web-db']} (측정 {len(rows_m)}, 계산 {len(rows_o)})")
