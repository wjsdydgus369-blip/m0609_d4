#!/usr/bin/env python3
"""팀원 CSV(12-18) → 웹 DB. 팀원 load_csv_to_web_db.py와 같은 규칙: tuning_trials는 같은 study·trial_no 덮어씀,
rls_estimates는 같은 created_at·pass_no·material_key를 지우고 넣음, materials는 있는 줄의 값만 고침. 사용: python3 -I import_team_csv.py <CSV 폴더> instance/cutting.db"""
import csv, sqlite3, sys
src, db = sys.argv[1], sys.argv[2]
def rows(n):
    with open(f"{src}/{n}", encoding="utf-8-sig") as f:
        return [{k: (None if v == "" else v) for k, v in r.items()} for r in csv.DictReader(f)]
T, R, M = rows("tuning_trials.csv"), rows("rls_estimates.csv"), rows("materials.csv")
con = sqlite3.connect(db, timeout=10)
with con:
    for t, data in (("tuning_trials", T), ("rls_estimates", R), ("materials", M)):
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({t})")]
        assert set(data[0]) <= set(cols), (t, set(data[0]) - set(cols))
    for x in T:
        con.execute("DELETE FROM tuning_trials WHERE study = ? AND trial_no = ?", (x["study"], x["trial_no"]))
        con.execute(f"INSERT INTO tuning_trials ({','.join(x)}) VALUES ({','.join('?' * len(x))})", tuple(x.values()))
    for x in R:
        con.execute("DELETE FROM rls_estimates WHERE created_at = ? AND pass_no = ? AND material_key = ?", (x["created_at"], x["pass_no"], x["material_key"]))
        con.execute(f"INSERT INTO rls_estimates ({','.join(x)}) VALUES ({','.join('?' * len(x))})", tuple(x.values()))
    for x in M:
        rest = {a: b for a, b in x.items() if a not in ("material_key", "name", "thickness_mm", "cut_speed_mm_s", "op_speed_pct")}   # 두께·속도는 서버가 materials.py로 맞춤
        n = con.execute("UPDATE materials SET " + ",".join(f"{a} = ?" for a in rest) + " WHERE material_key = ?", (*rest.values(), x["material_key"])).rowcount
        assert n == 1, ("소재 없음", x["material_key"])
for t in ("tuning_trials", "rls_estimates", "materials"):
    print(t, con.execute(f"SELECT count(*) FROM {t}").fetchone()[0], "줄")
print(con.execute("SELECT material_key, base_resist_mean, repeat_n FROM materials").fetchall())
