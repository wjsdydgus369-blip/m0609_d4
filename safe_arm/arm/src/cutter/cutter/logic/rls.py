"""RLS 소재 확인·이상 감지 (2026-12-17 시연 준비). 계산과 파일 기록만 한다: 로봇·ROS를 부르지 않는다.

모델: 끄는 힘 F = k × 깊이^a  (F = 진행 방향 저항 N, 판 안쪽 구간 평균 − 공중 구간 평균, 깊이 = 윗면에서 mm)
  a는 소재마다 고정(측정값), k를 패스마다 RLS(망각 계수 LAMBDA)로 갱신한다. 상태는 logs/rls_state.json에 소재별로 남는다.
  기준값(12-17 측정, cut_log_20261217 복사본): 폼보드 k 2.0, a 0.29 (15mm/s, 11줄 22패스) / 데코타일 k 10.2, a 0.82 (5mm/s, 8줄)
판정(패스 하나):
  dev = k_meas / K0 − 1
  normal : |dev| <= WARN
  warn   : WARN < |dev|            → 기록만 ("다른 소재이거나 칼날 무딤 의심")
  (마지막 패스가 바닥까지 가면(띄움 < BASE_CLEAR) 힘 이상은 경고만: 12-17 측정은 사무용판 위에서 했고, 바닥을 긁는 힘은 기준에 없음)
  stop   : k_meas < K0 × EMPTY     → 자재 없음·판 들림 의심. ANOMALY = "stop"이면 남은 패스를 멈춘다(12-17 run 44 판 들림: k 0.27)
           k_meas > K0 × HIGH      → 너무 큰 힘(다른 소재·칼날 손상). ANOMALY = "stop"이면 멈춘다
  소재 맞히기: 소재마다 그 소재의 a로 k를 다시 내서 log(k/K0)가 가장 작은 소재 = predicted
웹이 읽는 줄: "RLS 패스 k/P: 깊이 dmm, 힘 FN, k_meas m, k_est e, P v, a A, 기준 K0, 편차 +x%, 소재 추정 이름(맞음|다름), 판정 normal|warn|stop"
             "ANOMALY level code: 설명"
"""
import json
import math
import os
import sqlite3
import time

LOGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs")
STATE = os.path.join(LOGS, "rls_state.json")
DB = os.path.join(LOGS, "cut_log.db")

# 소재별 기준 (12-17 측정). k0: 15mm/s(폼보드)·5mm/s(데코타일) 기준 N/mm^a
BASE = {"폼보드": {"k0": 2.0, "a": 0.29, "p0": 0.05},
        "데코타일": {"k0": 10.2, "a": 0.82, "p0": 0.5}}
LAMBDA = 0.95          # 망각 계수 (RLS_폼보드_기준_1차.md)
WARN = 0.35            # 기준 k에서 ±35% 넘게 벗어나면 warn (12-17 폼보드 15mm/s 22패스: 첫 줄 +35%, 나머지 −25~+22%)
EMPTY = 0.35           # k가 기준의 35%보다 작으면 자재 없음·판 들림 의심 (12-17 정상 최저 0.75배, 판 들림 0.14배)
HIGH = 2.5             # k가 기준의 2.5배보다 크면 힘 이상 (12-17 폼보드 최고 1.7배: 5mm/s 1패스 4mm)
ANOMALY = "warn"       # "stop" = 자재 없음(k < 기준×EMPTY)·힘 이상(k > 기준×HIGH)이면 남은 패스를 멈춤(±35% 벗어남은 경고만), "warn" = 기록만, "off" = 계산 안 함.
#   12-18 저녁 기본 warn(사용자 "무조건 움직이게": 이상감지는 경고·기록만, 위험한 정지는 킥백·힘 한계가 맡음). 멈추게 하려면 --anomaly=stop 또는 환경 변수 RLS_ANOMALY=stop
ANOMALY = os.environ.get("RLS_ANOMALY", ANOMALY) if os.environ.get("RLS_ANOMALY") in ("stop", "warn", "off") else ANOMALY
AIR_WIN = (1.0, 7.0)   # 끌기 시작에서 이 거리(mm) 구간 = 판 밖 공중(앞당김 안) → 0점
IN_WIN = (0.15, 0.85)  # 선 길이의 이 비율 구간 = 판 안쪽 → 평균 힘
AIR_DEFAULT = -1.13   # 공중 구간 진행 방향 힘 평균 N (12-17 89패스, 표준편차 0.37). 공중 구간이 없을 때 0점으로 씀
BASE_CLEAR = 0.3     # 마지막 패스 띄움이 이보다 작으면 바닥(사무용판)을 긁는 패스로 봄 mm
MIN_DEPTH = 0.3        # 이보다 얕으면 계산하지 않음 mm


def pass_force(samples, lead_in, line_len):
    """samples = [(끈 거리 mm, 진행 방향 힘 N)] → 저항 F(양수, 공중 0점 뺌) 또는 None(구간 샘플 없음)"""
    air = [fa for s, fa in samples if AIR_WIN[0] <= s <= AIR_WIN[1]] if lead_in >= AIR_WIN[1] else []
    inside = [fa for s, fa in samples if lead_in + IN_WIN[0] * line_len <= s <= lead_in + IN_WIN[1] * line_len]
    if len(inside) < 3:
        return None
    zero = sum(air) / len(air) if len(air) >= 2 else AIR_DEFAULT   # 앞당김이 없으면(양쪽 수직 내리기) 12-17 평균 공중값
    return -(sum(inside) / len(inside) - zero)   # f_along은 진행 방향 +, 저항은 반대라 부호를 바꾼다


def k_of(material, F, depth):
    b = BASE.get(material)
    return None if b is None or depth < MIN_DEPTH else F / depth ** b["a"]


def guess(F, depth):
    """모든 기준 소재로 k를 내서 기준과 가장 가까운 소재 → (이름, 비율)"""
    best = None
    for name, b in BASE.items():
        k = F / depth ** b["a"] if depth >= MIN_DEPTH else None
        if k and k > 0:
            score = abs(math.log(k / b["k0"]))
            if best is None or score < best[0]:
                best = (score, name, k / b["k0"])
    return (best[1], best[2]) if best else (None, None)


def _load():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}


def update(material, F, depth, save=True, on_base=False):
    """패스 하나의 측정으로 k를 RLS 갱신 → dict(k_meas, k_est, k_var, dev, level, code, predicted, match).
    on_base: 이 패스가 바닥(사무용판, 12-17 측정 기준 설정)까지 내려가 판 위를 긁음 → 힘이 커지는 것은 정상이라
      힘 이상(force_high)은 멈추지 않고 경고만, k 갱신에도 넣지 않는다(기준 k는 바닥에 안 닿은 깊이 4mm 이하로 잰 값)"""
    b = BASE.get(material)
    out = {"material": material, "F": F, "depth": depth, "k_meas": None, "k_est": None, "k_var": None, "dev": None,
           "level": "normal", "code": None, "predicted": None, "match": None}
    if b is None or F is None or depth < MIN_DEPTH:
        out["code"] = "no_model" if b is None else "no_data"
        return out
    x = depth ** b["a"]
    km = F / x
    st = _load()
    s = st.get(material, {"k": b["k0"], "p": b["p0"], "n": 0})
    # 스칼라 RLS: y = k·x, 이득 g = P·x / (λ + x·P·x)
    g = s["p"] * x / (LAMBDA + x * s["p"] * x)
    k_new = s["k"] + g * (F - s["k"] * x)
    p_new = (s["p"] - g * x * s["p"]) / LAMBDA
    dev = km / b["k0"] - 1.0
    pred, _ = guess(F, depth)
    out.update(k_meas=km, k_est=k_new, k_var=p_new, dev=dev, predicted=pred, match=int(pred == material) if pred else None)
    if km < b["k0"] * EMPTY:
        out["level"], out["code"] = "stop", "no_material"
    elif km > b["k0"] * HIGH:
        out["level"], out["code"] = ("warn", "force_high_base") if on_base else ("stop", "force_high")
    elif abs(dev) > WARN:
        out["level"], out["code"] = "warn", "k_low" if dev < 0 else "k_high"
    if save and out["level"] != "stop" and not on_base:   # 이상한 패스는 기준을 흐리지 않게 갱신에 넣지 않는다
        st[material] = {"k": k_new, "p": min(p_new, 10.0), "n": s.get("n", 0) + 1, "at": time.strftime("%Y-%m-%d %H:%M:%S")}
        try:
            os.makedirs(LOGS, exist_ok=True)
            json.dump(st, open(STATE, "w"), ensure_ascii=False, indent=1)
        except OSError:
            pass
    return out


MESSAGE = {"no_material": "힘이 거의 없음 → 자재 없음·판 들림 의심", "force_high": "힘이 기준보다 훨씬 큼 → 다른 소재·칼날 손상 의심",
           "force_high_base": "바닥 판을 긁는 패스라 힘이 큼(정상일 수 있음) → 기록만",
           "k_low": "기준보다 약함 → 다른 소재(더 무름)이거나 덜 박힘", "k_high": "기준보다 셈 → 다른 소재(더 단단함)이거나 칼날 무딤"}


def line(k, passes, r):
    """웹이 읽는 한 줄"""
    if r["k_meas"] is None:
        return f"RLS 패스 {k}/{passes}: 계산 안 함 ({r['code']})"
    return (f"RLS 패스 {k}/{passes}: 깊이 {r['depth']:.2f}mm, 힘 {r['F']:.2f}N, k_meas {r['k_meas']:.3f}, k_est {r['k_est']:.3f}, P {r['k_var']:.4f}, "
            f"a {BASE[r['material']]['a']:g}, 기준 {BASE[r['material']]['k0']:g}, 편차 {r['dev'] * 100:+.0f}%, "
            f"소재 추정 {r['predicted']}({'맞음' if r['match'] else '다름'}), 판정 {r['level']}")


def save_db(run_info, k, r):
    """logs/cut_log.db의 rls_passes 표에 한 줄 (표가 없으면 만든다). 실패해도 재단은 그대로"""
    try:
        c = sqlite3.connect(DB, timeout=5)
        c.execute("""CREATE TABLE IF NOT EXISTS rls_passes (at TEXT, pid INTEGER, batch TEXT, material TEXT, pass_no INTEGER,
                     depth REAL, force REAL, k_meas REAL, k_est REAL, k_var REAL, dev REAL, level TEXT, code TEXT,
                     predicted TEXT, match INTEGER, line TEXT)""")
        c.execute("INSERT INTO rls_passes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (time.strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), run_info.get("batch"), r["material"], k, r["depth"], r["F"],
                   r["k_meas"], r["k_est"], r["k_var"], r["dev"], r["level"], r["code"], r["predicted"], r["match"],
                   json.dumps(run_info.get("line"))))
        c.commit()
        c.close()
    except sqlite3.Error as e:
        print(f"  RLS DB 기록 실패: {e}")


if __name__ == "__main__":   # 상태 보기 / 초기화: python3 rls.py [reset]
    import sys
    if sys.argv[1:] == ["reset"]:
        if os.path.exists(STATE):
            os.remove(STATE)
        print("RLS 상태를 기준값으로 되돌림")
    st = _load()
    for name, b in BASE.items():
        s = st.get(name)
        print(f"{name}: 기준 k0 {b['k0']:g}, a {b['a']:g} / 지금 k_est {s['k']:.3f} (갱신 {s['n']}번, {s.get('at')})" if s else f"{name}: 기준 k0 {b['k0']:g}, a {b['a']:g} / 아직 갱신 없음")
