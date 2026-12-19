#!/usr/bin/env python3
"""칼날 수명 예측 (2026-12-18 시연 준비).

칼 하나(교체부터 교체까지)마다 두 가지를 쌓는다.
  1. 끈 거리: 실제 재단 패스마다 칼이 끈 거리(mm). 공중 예행은 넣지 않는다.
  2. 마모 지수: 패스마다 RLS의 k_meas(= 힘 / 깊이^a). 같은 조건(소재·몇 번째 패스/패스 수·띄움·속도)끼리만 비교한다.
     조건마다 새 칼 기준 = 교체 뒤 그 조건의 첫 BASE_N패스 k_meas 중앙값(12-17: 하루 첫 줄은 혼자 높아 평균 대신 중앙값).
     마모 지수 = k_meas / 그 조건의 새 칼 기준. 무딘 칼은 같은 깊이에서 힘이 커지므로 오른다
     (12-17 작업정리: 재측정 run 40이 아침 기준 2.26/2.76N보다 1패스 +17%, 2패스 +27%. 이 코드 계산으로는 +13%/+28%).
  쓰지 않는 패스(거리만 셈): RLS가 멈춘 패스(자재 없음·힘 이상), 기준보다 35% 넘게 약한 패스(판 뜸·들림 의심),
  바닥 판(사무용판)을 긁는 마지막 패스, 계산 안 된 패스.
지금 마모 = 최근 WIN점에 맞춘 직선의 지금 거리 값. 기울기(1 m당 마모 증가)로 LIMIT까지 남은 거리를 낸다.
LIMIT·SOON_M은 칼을 끝까지 써 본 기록이 없어 정한 임시 값이다. 교체 기록이 쌓이면 고친다.

사용: python3 blade_life.py            지금 칼 상태
      python3 blade_life.py new        칼 교체(새 칼로 처음부터)
      python3 blade_life.py replay DB [--skip=4,41] [--save]  cut_log.db 기록으로 다시 계산(판 들린 run은 --skip).
                                     --save면 그 결과를 지금 칼 상태로 저장(기존은 .bak)
"""
import json
import math
import os
import sqlite3
import time

import rls

LOGS = rls.LOGS
STATE = os.path.join(LOGS, "blade_state.json")
DB = rls.DB
BASE_N = 10       # 조건마다 새 칼 기준을 잡는 첫 패스 수(중앙값). 12-17 아침 기준도 11줄 평균, 첫 줄은 혼자 +35%
WIN = 30          # 기울기를 보는 최근 점 수
MIN_FIT = 10      # 이만큼 점이 쌓여야 직선을 맞춤(그 전에는 최근 점 평균)
LIMIT = 2.0       # 임시: 새 칼보다 k가 2배면 교체 (12-18 사용자: 부가 기능, 아직 잘 잘림 → 넉넉하게. 힘 이상 정지는 RLS 2.5배)
SOON_M = 1.0      # 남은 거리가 이보다 짧으면 "곧 교체" (넉넉하게)
KEEP = 400        # 상태 파일에 남기는 점 수


def _new(n=1):
    return {"blade": n, "since": time.strftime("%Y-%m-%d %H:%M:%S"), "dragged_mm": 0.0, "passes": 0, "bases": {}, "points": []}


def load():
    try:
        st = json.load(open(STATE))
        return st if "blade" in st else _new()
    except (OSError, ValueError):
        return _new()


def save(st):
    try:
        os.makedirs(LOGS, exist_ok=True)
        json.dump(st, open(STATE, "w"), ensure_ascii=False, indent=1)
    except OSError:
        pass


def usable(r, on_base):
    """RLS 결과 r(rls.update)로 마모 점에 넣을지"""
    return (r is not None and r.get("k_meas") is not None and r["k_meas"] > 0 and r["level"] != "stop"
            and r.get("code") not in ("force_high_base", "k_low") and not on_base)   # k_low = 판 뜸·들림 의심(12-17 run 41·42) → 마모를 가림


def _median(v):
    v = sorted(v)
    return (v[len(v) // 2] + v[(len(v) - 1) // 2]) / 2


def cond(material, k, passes, clear, vel):
    """같은 조건 열쇠: 소재 · 몇 번째 패스/패스 수 · 띄움 mm · 속도 mm/s"""
    return f"{material}|{k}/{passes}|c{float(clear):.1f}|v{float(vel):.1f}"


def add(st, dragged_mm, r=None, key=None):
    """패스 하나 → 상태 갱신, (estimate, 이 패스 마모 지수 또는 None) 반환. key가 없으면 거리만 셈"""
    st["dragged_mm"] += max(0.0, dragged_mm or 0.0)
    st["passes"] += 1
    w = None
    if key:
        b = st["bases"].setdefault(key, [])
        if len(b) < BASE_N:
            b.append(round(r["k_meas"], 4))   # 이 조건의 새 칼 기준 모으는 중
        else:
            w = r["k_meas"] / _median(b)
            st["points"].append([round(st["dragged_mm"] / 1000, 4), round(w, 4), key])
            st["points"] = st["points"][-KEEP:]
    return estimate(st), w


def estimate(st):
    m_now = st["dragged_mm"] / 1000
    out = {"blade": st["blade"], "used_m": m_now, "points": len(st["points"]), "wear": None,
           "slope": None, "remain_m": None, "level": "base"}
    pts = st["points"][-WIN:]
    if not pts:
        return out   # 새 칼 기준 잡는 중
    if len(pts) >= MIN_FIT:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx > 1e-9 else 0.0
        wear = my + slope * (m_now - mx)
    else:
        slope, wear = None, sum(p[1] for p in pts) / len(pts)
    out.update(wear=wear, slope=slope)
    if slope is not None and slope > 1e-6:
        out["remain_m"] = max(0.0, (LIMIT - wear) / slope)
    out["level"] = "replace" if wear >= LIMIT else "soon" if out["remain_m"] is not None and out["remain_m"] < SOON_M else "ok"
    return out


LEVEL_TEXT = {"base": "새 칼 기준 잡는 중", "ok": "괜찮음", "soon": "곧 교체", "replace": "교체 권장"}


def line(e):
    """웹이 읽는 한 줄"""
    head = f"BLADE 칼 #{e['blade']}: 누적 {e['used_m']:.2f}m, 마모 점 {e['points']}개"
    if e["wear"] is None:
        return head + f", 새 칼 기준 잡는 중(조건마다 첫 {BASE_N}패스), 판정 base"
    s = f", 마모 {e['wear']:.2f}배(새 칼 대비 {(e['wear'] - 1) * 100:+.0f}%)"
    s += f", 기울기 {e['slope'] * 100:+.1f}%/m" if e["slope"] is not None else ", 기울기 계산 전"
    s += f", 남은 거리 약 {e['remain_m']:.1f}m" if e["remain_m"] is not None else ", 남은 거리 계산 안 됨(늘지 않음)"
    return head + s + f", 기준 {LIMIT:g}배, 판정 {e['level']}"


def save_db(run_info, k, e, dragged_mm, used):
    try:
        c = sqlite3.connect(DB, timeout=5)
        c.execute("""CREATE TABLE IF NOT EXISTS blade_passes (at TEXT, pid INTEGER, batch TEXT, pass_no INTEGER, blade INTEGER,
                     dragged_mm REAL, used_m REAL, used_for_wear INTEGER, wear REAL, slope REAL, remain_m REAL, level TEXT)""")
        c.execute("INSERT INTO blade_passes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (time.strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), run_info.get("batch"), k, e["blade"], dragged_mm, e["used_m"],
                   int(used), e["wear"], e["slope"], e["remain_m"], e["level"]))
        c.commit()
        c.close()
    except sqlite3.Error as ex:
        print(f"  칼날 DB 기록 실패: {ex}")


def rls_default_vel(material):
    try:
        import materials
        return float(materials.MATERIALS[material]["cut_vel"])
    except (ImportError, KeyError):
        return 0.0


def replay(path, skip=()):
    """cut_log.db(runs·passes·samples)로 처음부터 다시 계산. 속도는 묶음 이름 _vNN(%)으로"""
    import re
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    st = _new()
    for rid, mat, th, mz, batch, L, li, clear, npass, vel in c.execute(
            "SELECT run_id, material, thick, mat_z, batch, line_len, lead_in, mat_clear, passes, cut_vel FROM runs WHERE exit_code = 0 ORDER BY run_id").fetchall():
        if rid in skip:
            continue
        m = re.search(r"_v(\d+)_", batch or "")
        v = (vel or 0) * (int(m.group(1)) / 100 if m else 1)
        if m and vel is not None and vel < rls_default_vel(mat) - 1e-6:   # 팀 9cd9c4d부터 cut_vel = 실제 속도 → 두 번 곱하지 않음
            v = vel
        for pn, dz, dragged in c.execute("SELECT pass_no, depth_z, dragged_mm FROM passes WHERE run_id = ? ORDER BY pass_no", (rid,)).fetchall():
            S = c.execute("SELECT x, y, f_along FROM samples WHERE run_id = ? AND pass_no = ? AND phase = 'cut' ORDER BY t", (rid, pn)).fetchall()
            r, on_base = None, pn == npass and (clear or 0) < rls.BASE_CLEAR
            if len(S) >= 10 and mz is not None:
                d = [(math.hypot(x - S[0][0], y - S[0][1]), fa) for x, y, fa in S]
                F = rls.pass_force(d, li or 0, L or 0)
                r = rls.update(mat, F, mz + th - dz, save=False, on_base=on_base) if F is not None else None
            key = cond(mat, pn, npass, clear or 0, v) if usable(r, on_base) else None
            e, w = add(st, dragged, r, key)
            print(f"run {rid:>2} p{pn} {batch.strip():<24} " + (f"지수 {w:.2f} " if w else "기준 모음 " if key else "거리만 ") + line(e)[6:])
    return st


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["replay"]:
        st = replay(sys.argv[2], [int(v) for a in sys.argv[3:] if a.startswith("--skip=") for v in a[7:].split(",") if v])
        if "--save" in sys.argv:   # 지금 칼의 기록으로 상태를 만든다(기존 상태 파일은 .bak으로)
            if os.path.exists(STATE):
                os.replace(STATE, STATE + ".bak")
            st["since"] += " (replay)"
            save(st)
            print(f"저장: {STATE}")
        sys.exit(0)
    st = load()
    if sys.argv[1:] == ["new"]:
        e = estimate(st)
        print(f"칼 #{st['blade']} 교체: 누적 {e['used_m']:.2f}m, 마모 {e['wear']:.2f}배" if e["wear"] is not None else f"칼 #{st['blade']} 교체: 누적 {e['used_m']:.2f}m")
        try:   # 교체 기록(나중에 LIMIT을 고칠 자료)
            c = sqlite3.connect(DB, timeout=5)
            c.execute("CREATE TABLE IF NOT EXISTS blade_changes (at TEXT, blade INTEGER, used_m REAL, wear REAL, passes INTEGER)")
            c.execute("INSERT INTO blade_changes VALUES (?, ?, ?, ?, ?)", (time.strftime("%Y-%m-%d %H:%M:%S"), st["blade"], e["used_m"], e["wear"], st["passes"]))
            c.commit(); c.close()
        except sqlite3.Error:
            pass
        st = _new(st["blade"] + 1)
        save(st)
    print(line(estimate(st)))
    print(f"(칼 #{st['blade']} 시작 {st['since']}, 패스 {st['passes']}개. 임시 기준: 새 칼의 {LIMIT:g}배면 교체, 남은 {SOON_M:g}m 아래면 곧 교체)")
