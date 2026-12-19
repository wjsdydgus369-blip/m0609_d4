"""매트 높이 다시 쓰기 상태 (logs/mat_state.json = {"batch", "status", "material", "mat_z"}). 로봇 호출 없음.

같은 --batch, 같은 소재이고 앞 선이 ok로 끝났으면 그 높이를 쓴다. 선을 시작하자마자 status를 running으로 바꿔 두므로
앞 선이 실패·비상정지(프로세스 종료)로 끝났으면 다음 선은 접촉을 다시 찾는다. --batch가 없는 실행도 이어 쓰기를 끊는다.
"""
import json
import os

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "mat_state.json")


def load_hint(batch, material):
    """앞 선이 같은 묶음·소재로 정상 종료했으면 그 매트 높이(지그 z), 아니면 None"""
    try:
        prev = json.load(open(STATE))
    except (OSError, ValueError):
        return None
    if batch and prev.get("batch") == batch and prev.get("status") == "ok" and prev.get("material") == material:
        return float(prev["mat_z"])
    return None


def last_ok(max_age_s):
    """12-18: 묶음·소재와 상관없이 마지막으로 정상 종료한 선의 매트 높이(지그 z). 파일이 max_age_s보다 오래됐으면 None.
    매트 높이 = 자재 밖 매트에 칼이 닿은 높이라 소재와 상관없다. 모든 선이 지그에 걸린 타일(먼저 높이를 찾을 선이 없음)에서 쓴다."""
    import time
    try:
        if time.time() - os.path.getmtime(STATE) > max_age_s:
            return None
        prev = json.load(open(STATE))
    except (OSError, ValueError):
        return None
    if prev.get("status") == "ok" and prev.get("mat_z") is not None and -8.0 <= float(prev["mat_z"]) <= 10.0:
        return float(prev["mat_z"])
    return None


def save(batch, material, status, mat_z=None):
    """상태 기록. 시작할 때 running, 끝날 때 ok/failed"""
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump({"batch": batch, "status": status, "material": material, "mat_z": mat_z}, open(STATE, "w"))
