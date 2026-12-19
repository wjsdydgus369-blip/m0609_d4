"""그리퍼 마지막 명령 기억 (2026-12-18 사용자 "통합본 수정").

팀 5055 웹의 그리퍼 버튼은 출력을 1초 켰다 끈다(펄스) → 누른 뒤 출력은 항상 0/0이라 출력만 보고는 쥠·빈 손을 모른다.
그래서 그리퍼에 명령을 보내는 길마다 마지막 명령을 logs/gripper_last.json에 적고, 시작할 때 출력이 0/0이면 이 기록으로 판단한다.

적는 곳: 팀 5055 웹 버튼(safe_arm/web/robot_monitor.py), 통합 웹 버튼(web/robot_monitor.py),
        auto_process.py(공구 집기·놓기, 집기 전 열기), material_grip.py(자재 집기 전 열기·닫기·놓기)
못 적는 곳: TP에서 직접 바꾼 출력, 그 밖의 시험 스크립트(cut_force_dsr.py 등). 이 길로 바꿨으면 기록이 틀릴 수 있다.

판단(decide): 출력이 1/0(닫힘)·0/1(열림)으로 켜져 있으면 출력을 따른다. 단 기록과 다르면 누가 나중에 바꿨는지 몰라 멈춘다.
             출력이 0/0이면 기록을 따른다. 기록이 없으면 멈춘다(그리퍼를 멋대로 열어 공구를 떨어뜨리지 않게).
             둘 다 1이거나 읽기 실패(-1)면 멈춘다.
"""
import json
import os
import time

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "gripper_last.json")


def save(action, source, path=PATH):
    """action = "close" | "open". 실패해도 예외를 내지 않는다(그리퍼 동작을 막지 않게)."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump({"action": action, "source": source, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "epoch": time.time()}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception as error:
        print(f"  그리퍼 기록 저장 실패({error}) → 다음 시작 때 출력이 0/0이면 멈춤", flush=True)


def load(path=PATH):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if d.get("action") in ("close", "open") else None
    except Exception:
        return None


def decide(do_close, do_open, path=PATH):
    """→ ("close" | "open" | None, 설명). None이면 쥠·빈 손을 모름 → 움직이지 말 것."""
    mem = load(path)
    note = f"마지막 그리퍼 명령 {mem['action']}({mem['source']}, {mem['time']})" if mem else "그리퍼 명령 기록 없음"
    if (do_close, do_open) in ((1, 0), (0, 1)):
        out = "close" if do_close == 1 else "open"
        if mem and mem["action"] != out:
            return None, f"출력은 {'닫힘' if out == 'close' else '열림'}인데 {note} → 어느 쪽이 나중인지 모름(TP로 바꿨을 수 있음)"
        return out, f"출력 {do_close}/{do_open}" + (f", {note}" if mem else "")
    if (do_close, do_open) == (0, 0):
        if mem:
            return mem["action"], f"출력 0/0(웹 버튼은 1초만 켬) → {note}로 판단"
        return None, "출력 0/0이고 그리퍼 명령 기록도 없음"
    return None, f"출력 닫기 {do_close}/열기 {do_open}"
