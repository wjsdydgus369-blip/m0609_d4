"""재단 기록 DB (logs/cut_log.db, SQLite). 로봇 호출 없음: line_cut이 끝날 때 방금 쓴 CSV와 실행 값으로 계산해 넣는다.
표: runs(선 하나) / passes(패스 하나) / samples(CSV 한 줄). 이름은 웹 DB의 cut_runs·run_samples에 맞춤.
자재 좌표 변환은 계산(지그 면 수평, 축 = JIG_FRAME_X1→X2, 원점 = JIG1_ORIGIN, frame.register_jig가 1mm 안으로 확인한 좌표계와 같은 정의).
DB 쓰기가 실패해도 재단 결과·종료 코드에는 영향이 없다(오류만 출력).
웹 DB로 보내기(12-18): 기록한 뒤 push()가 아직 안 보낸 run을 웹 서버(params.WEB_URL) POST /api/robot/runs로 보낸다.
  못 보내면(서버 꺼짐·네트워크) runs.sent = 0으로 남겨 두고 다음 실행 때 같이 보낸다. 웹은 같은 기록을 두 번 넣지 않는다.
  밀린 것 전부 보내기: python3 db_log.py --push"""
import csv
import gzip
import json
import math
import os
import socket
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from positions import JIG_FRAME_X1, JIG_FRAME_X2, JIG1_ORIGIN, MAT_X0, MAT_Y0
from params import RLS_A, RLS_LAMBDA, RLS_TOL
import params

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "cut_log.db")
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, ended_at TEXT, host TEXT, pid INTEGER,
  x1 REAL, y1 REAL, x2 REAL, y2 REAL, hmi INTEGER, material TEXT, thick REAL, passes INTEGER, cut_vel REAL, mat_clear REAL,
  lead_in REAL, overrun REAL, line_len REAL, batch TEXT, jig_id INTEGER, tcp_name TEXT,
  mat_z REAL, mat_z_reused INTEGER, rot_target REAL, rot_err REAL,
  result TEXT, lift INTEGER, exit_code INTEGER,
  total_s REAL, prep_s REAL, approach_s REAL, cut_s REAL,
  loop_ms_mean REAL, loop_ms_max REAL, samples INTEGER, csv_path TEXT);
CREATE TABLE IF NOT EXISTS passes (
  run_id INTEGER REFERENCES runs(run_id), pass_no INTEGER, depth_z REAL, result TEXT,
  start_t REAL, secs REAL, gap_s REAL, dragged_mm REAL, target_mm REAL, len_err_pct REAL, end_err_mm REAL,
  side_dev_max REAL, depth_err_mean REAL, depth_err_max REAL,
  fa_mean REAL, fa_max REAL, fs_max REAL, fz_mean REAL, fz_max REAL, loop_ms_mean REAL, loop_ms_max REAL,
  rls_f REAL, rls_depth REAL, rls_k_pass REAL, rls_k REAL, rls_p REAL);
CREATE TABLE IF NOT EXISTS samples (
  run_id INTEGER REFERENCES runs(run_id), phase TEXT, t REAL, x REAL, y REAL, z REAL, a REAL, b REAL, c REAL,
  fx REAL, fy REAL, fz REAL, mx REAL, my REAL, mz REAL, f_along REAL, f_side REAL, event TEXT, pass_no INTEGER);
CREATE INDEX IF NOT EXISTS samples_run ON samples (run_id, t);
"""


def save_run(info, csv_path):
    """실행 하나를 DB에 넣고 요약을 출력한다 → run_id, 실패면 None.
    info: line_cut 값(x1, y1, x2, y2, hmi, material, thick, passes, cut_vel, mat_clear, lead_in, overrun, line_len, batch, jig_id,
          tcp_name, mat_z, mat_z_reused, rot_target, rot_err, depths, start, end, result, lift, exit_code, total_s)"""
    try:
        rows = list(csv.DictReader(open(csv_path))) if csv_path and os.path.exists(csv_path) else []
        f = lambda r, k: float(r[k]) if r.get(k) not in (None, "") else None
        phi = math.atan2(JIG_FRAME_X2[1] - JIG_FRAME_X1[1], JIG_FRAME_X2[0] - JIG_FRAME_X1[0])
        def mat(r):   # 베이스 → 자재 x, y, 지그 z (계산)
            dx, dy = f(r, "x") - JIG1_ORIGIN[0], f(r, "y") - JIG1_ORIGIN[1]
            import frame   # 보정 되돌리기(unfix). line_cut이 이미 불러온 뒤라 로봇 호출 없음
            x, y = frame.unfix(dx * math.cos(phi) + dy * math.sin(phi) - MAT_X0, -dx * math.sin(phi) + dy * math.cos(phi) - MAT_Y0)
            return (x, y, f(r, "z") - JIG1_ORIGIN[2])
        def loop_ms(rs):   # 기록 줄 간격 = 감시 루프 한 바퀴(서비스 호출 3~4번) ms
            d = [(f(b, "t") - f(a, "t")) * 1000 for a, b in zip(rs, rs[1:]) if not a.get("event") and not b.get("event")]
            return (round(sum(d) / len(d), 1), round(max(d), 1)) if d else (None, None)
        appr = [r for r in rows if r["phase"] == "approach"]
        cut = [r for r in rows if r["phase"] == "cut"]
        (xs, ys), (xe, ye) = info["start"], info["end"]
        ux, uy = (xe - xs) / math.hypot(xe - xs, ye - ys), (ye - ys) / math.hypot(xe - xs, ye - ys)
        tot = info["total_s"]
        now = datetime.now()
        prow = []
        prev_end = None
        for k in range(1, info["passes"] + 1):
            rs = [r for r in cut if r["pass"] == str(k)]
            if not rs:
                continue
            m = [mat(r) for r in rs]
            zk = info["depths"][k - 1]
            dragged = math.hypot(m[-1][0] - m[0][0], m[-1][1] - m[0][1])
            target = info["lead_in"] + info["line_len"] + info["overrun"]
            fa = [abs(f(r, "f_along")) for r in rs if f(r, "f_along") is not None]
            fs = [abs(f(r, "f_side")) for r in rs if f(r, "f_side") is not None]
            fz = [abs(f(r, "fz")) for r in rs]
            de = [abs(q[2] - zk) for q in m]
            ev = [r["event"] for r in rs if r["event"]]
            lm = loop_ms(rs)
            prow.append([k, round(zk, 3), ev[-1] if ev else None, f(rs[0], "t"), round(f(rs[-1], "t") - f(rs[0], "t"), 3),
                         round(f(rs[0], "t") - prev_end, 3) if prev_end is not None else None,
                         round(dragged, 2), round(target, 2), round((dragged - target) / target * 100, 2),
                         round(math.hypot(m[-1][0] - xe, m[-1][1] - ye), 3),
                         round(max(abs(-(q[0] - xs) * uy + (q[1] - ys) * ux) for q in m), 3),   # 선에서 옆으로 벗어난 최대 mm
                         round(sum(de) / len(de), 3), round(max(de), 3),
                         round(sum(fa) / len(fa), 2) if fa else None, round(max(fa), 2) if fa else None, round(max(fs), 2) if fs else None,
                         round(sum(fz) / len(fz), 2), round(max(fz), 2), *lm])
            prev_end = f(rs[-1], "t")
        lm = loop_ms(appr + cut)
        run = {"started_at": (now - timedelta(seconds=tot)).isoformat(timespec="milliseconds"), "ended_at": now.isoformat(timespec="milliseconds"),
               "host": socket.gethostname(), "pid": os.getpid(),
               **{k: info.get(k) for k in ("x1", "y1", "x2", "y2", "material", "thick", "passes", "cut_vel", "mat_clear", "lead_in", "overrun",
                                           "line_len", "batch", "jig_id", "tcp_name", "mat_z", "rot_target", "rot_err", "result", "lift", "exit_code")},
               "source": os.environ.get("RUN_LOG_SOURCE") or "direct",   # 12-18: 웹이 실행했으면 "web:묶음", 아니면 direct
               "hmi": int(bool(info.get("hmi"))), "mat_z_reused": int(bool(info.get("mat_z_reused"))), "total_s": round(tot, 2),
               "prep_s": f(appr[0], "t") if appr else None,
               "approach_s": round(f(appr[-1], "t") - f(appr[0], "t"), 2) if appr else None,
               "cut_s": round(f(cut[-1], "t") - f(cut[0], "t"), 2) if cut else None,
               "loop_ms_mean": lm[0], "loop_ms_max": lm[1], "samples": len(rows), "csv_path": os.path.normpath(csv_path) if csv_path else None}
        os.makedirs(os.path.dirname(DB), exist_ok=True)
        con = sqlite3.connect(DB, timeout=5)
        con.executescript(SCHEMA)
        have = [r[1] for r in con.execute("PRAGMA table_info(passes)")]
        for c in ("rls_f", "rls_depth", "rls_k_pass", "rls_k", "rls_p"):   # 12-17 전에 만든 DB에 RLS 열 더하기
            if c not in have:
                con.execute(f"ALTER TABLE passes ADD COLUMN {c} REAL")
        if "source" not in [r[1] for r in con.execute("PRAGMA table_info(runs)")]:   # 12-18: 출처 열
            con.execute("ALTER TABLE runs ADD COLUMN source TEXT")
        # RLS 소재 추정 (12-17 측정 묶음 방식): 패스마다 진행 방향 힘에서 공중값(끌기 1~7mm)을 빼고 판 안쪽(앞당김 끝 +15 ~ 선 끝 -15mm) 평균 F,
        # 깊이 d = 자재 윗면 - 패스 높이, 이번 패스 k = F / d^RLS_A. 같은 소재의 앞 패스 추정(rls_k, rls_p)에서 이어서 갱신. 계산만(로봇 호출 없음)
        last = con.execute("SELECT p.rls_k, p.rls_p FROM passes p JOIN runs r ON r.run_id = p.run_id WHERE r.material = ? AND p.rls_k IS NOT NULL "
                           "ORDER BY p.run_id DESC, p.pass_no DESC LIMIT 1", (info.get("material"),)).fetchone()
        kr, pr = last if last else (info.get("rls_k_ref"), 1.0)
        rls = {}
        if info.get("mat_z") is not None and info["lead_in"] >= 8.0 and info["line_len"] >= 40.0:   # 공중값 구간·판 안 구간이 있을 때만
            for p in prow:
                if p[0] == info.get("resume_pass"):   # 이어 자른 패스: 공중값 구간이 없다 → 건너뜀
                    continue
                rs = [r for r in cut if r["pass"] == str(p[0]) and f(r, "f_along") is not None]
                if len(rs) < 10:
                    continue
                m0 = mat(rs[0])
                s = [(math.hypot(mat(r)[0] - m0[0], mat(r)[1] - m0[1]), f(r, "f_along")) for r in rs]
                air = [v for d, v in s if 1.0 <= d <= 7.0]
                seg = [v for d, v in s if info["lead_in"] + 15.0 <= d <= info["lead_in"] + info["line_len"] - 15.0]
                dep = info["mat_z"] + info["thick"] - p[1]
                if len(air) < 3 or len(seg) < 5 or dep <= 0.2:
                    continue
                F = abs(sum(seg) / len(seg) - sum(air) / len(air))
                phi = dep ** RLS_A
                if kr is None:          # 기준도 앞 기록도 없으면 첫 패스 값에서 시작
                    kr, pr = F / phi, 1.0
                g = pr * phi / (RLS_LAMBDA + phi * phi * pr)
                kr, pr = kr + g * (F - phi * kr), (pr - g * phi * pr) / RLS_LAMBDA
                rls[p[0]] = (round(F, 3), round(dep, 3), round(F / phi, 3), round(kr, 3), round(pr, 4))
        cur = con.execute(f"INSERT INTO runs ({','.join(run)}) VALUES ({','.join('?' * len(run))})", list(run.values()))
        rid = cur.lastrowid
        con.executemany("INSERT INTO passes VALUES (" + ",".join("?" * 26) + ")", [[rid] + p + list(rls.get(p[0], (None,) * 5)) for p in prow])
        con.executemany("INSERT INTO samples VALUES (" + ",".join("?" * 19) + ")",
                        [[rid, r["phase"]] + [f(r, k) for k in ("t", "x", "y", "z", "a", "b", "c", "fx", "fy", "fz", "mx", "my", "mz", "f_along", "f_side")]
                         + [r["event"] or None, int(r["pass"]) if r["pass"] else None] for r in rows])
        old = con.execute("SELECT run_id FROM runs WHERE material = ? AND exit_code = 0 AND run_id < ? ORDER BY run_id DESC LIMIT 1",
                          (info.get("material"), rid)).fetchone()
        con.commit()
        print(f"DB 기록 run {rid}: 전체 {run['total_s']}초, 준비 {run['prep_s']}초, 통신 루프 평균 {lm[0]}ms 최대 {lm[1]}ms")
        for p in prow:
            print(f"  패스 {p[0]}: 끌기 {p[4]}초, 끝점 오차 {p[9]}mm, 길이 오차 {p[8]}%, 선 벗어남 최대 {p[10]}mm, 깊이 오차 평균 {p[11]} 최대 {p[12]}mm, "
                  f"진행 힘 평균 {p[13]} 최대 {p[14]}N, 옆 최대 {p[15]}N, |fz| 최대 {p[17]}N")
        for n, (F, dep, kp, kk, _) in sorted(rls.items()):
            ref = info.get("rls_k_ref")
            msg = f"  RLS 패스 {n}: 힘 {F:.2f}N, 깊이 {dep:.2f}mm, 이번 k {kp:.2f}, 추정 k {kk:.2f}"
            if ref:
                msg += f" (기준 {ref:g}, 차이 {(kk - ref) / ref * 100:+.0f}%" + (", 다른 소재일 수 있음 — 경고만" if abs(kk - ref) > RLS_TOL * ref else "") + ")"
            print(msg)
        if old and prow:
            q = con.execute("SELECT pass_no, fa_mean, fa_max, fz_max, secs, end_err_mm FROM passes WHERE run_id = ?", old).fetchall()
            for p in prow:
                o = next((x for x in q if x[0] == p[0]), None)
                if o and None not in (o[1], o[2], p[13], p[14]):
                    print(f"  패스 {p[0]} 이전 같은 소재 정상 run {old[0]} 대비: 진행 힘 평균 {p[13] - o[1]:+.2f} 최대 {p[14] - o[2]:+.2f}N, "
                          f"|fz| 최대 {p[17] - o[3]:+.2f}N, 시간 {p[4] - o[4]:+.2f}초, 끝점 오차 {p[9] - o[5]:+.3f}mm")
        con.close()
    except Exception as e:
        print(f"DB 기록 실패(재단 결과와 무관): {e!r}")
        return None
    push()
    return rid


def push(limit=None):
    """아직 안 보낸 run을 웹 서버로 보낸다 → 보낸 개수. 실패는 출력만(재단 결과와 무관), 다음 실행 때 다시.
    limit: 한 번에 보낼 최대 개수(없으면 params.PUSH_LIMIT, 0이면 전부)"""
    url = getattr(params, "WEB_URL", "")
    if not url or not os.path.exists(DB):
        return 0
    limit = getattr(params, "PUSH_LIMIT", 20) if limit is None else limit
    timeout = getattr(params, "PUSH_TIMEOUT_S", 3.0)
    sent = 0
    try:
        con = sqlite3.connect(DB, timeout=5)
        con.row_factory = sqlite3.Row
        if "sent" not in [r[1] for r in con.execute("PRAGMA table_info(runs)")]:   # 12-18 전 DB: 열 더하기(전 기록은 0 = 안 보냄 → 차례로 보냄)
            con.execute("ALTER TABLE runs ADD COLUMN sent INTEGER NOT NULL DEFAULT 0")
            con.commit()
        todo = con.execute("SELECT * FROM runs WHERE sent = 0 ORDER BY run_id" + (f" LIMIT {int(limit)}" if limit else "")).fetchall()
        left = con.execute("SELECT count(*) FROM runs WHERE sent = 0").fetchone()[0]
        for r in todo:
            run = dict(r)
            rid = run.pop("run_id")
            run.pop("sent")
            body = {"host": run.get("host") or socket.gethostname(), "local_run_id": rid, "run": run,
                    "passes": [{k: p[k] for k in p.keys() if k != "run_id"} for p in con.execute("SELECT * FROM passes WHERE run_id = ? ORDER BY pass_no", (rid,))],
                    "samples": [{k: s[k] for k in s.keys() if k != "run_id"} for s in con.execute("SELECT * FROM samples WHERE run_id = ? ORDER BY t", (rid,))]}
            req = urllib.request.Request(url.rstrip("/") + "/api/robot/runs", data=gzip.compress(json.dumps(body).encode()), method="POST",
                                         headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    ok = resp.status in (200, 201)
            except urllib.error.HTTPError as e:   # 서버가 거절(형식 등): 이 기록은 남겨 두고 다음 기록으로
                print(f"웹 DB로 보내기 거절 run {rid}: {e.code} {e.read()[:200].decode(errors='replace')}")
                continue
            if ok:
                con.execute("UPDATE runs SET sent = 1 WHERE run_id = ?", (rid,))
                con.commit()
                sent += 1
        con.close()
        if todo:
            print(f"웹 DB로 보냄: {sent}/{len(todo)}개" + (f" (안 보낸 기록 {left - sent}개 남음)" if left - sent else ""))
    except Exception as e:   # 서버 꺼짐 · 네트워크 · 시간 초과: 남겨 두고 다음 실행 때 다시
        print(f"웹 DB로 보내기 실패(재단 결과와 무관, 다음 실행 때 다시): {e!r}" + (f" — {sent}개는 보냄" if sent else ""))
    return sent


if __name__ == "__main__" and "--push" in sys.argv:   # 밀린 기록 전부 보내기 (로봇 호출 없음)
    print(f"보낸 기록 {push(limit=0)}개")
