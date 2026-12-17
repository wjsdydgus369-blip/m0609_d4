"""재단 기록 CSV (logs/linecut_날짜_pid.csv). 로봇 호출 없음."""
import csv
import os
import time
from datetime import datetime

HEADER = ["phase", "t", "x", "y", "z", "a", "b", "c", "fx", "fy", "fz", "mx", "my", "mz", "f_along", "f_side", "event", "pass"]


def open_log():
    """CSV를 열고 머리줄을 쓴다 → (파일, writer, 경로)"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs",
                        f"linecut_{datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}.csv")
    f = open(path, "w", newline="")
    w = csv.writer(f)
    w.writerow(HEADER)
    return f, w, path


def row(w, phase, t0, p, fo, fa="", fs="", event="", k=""):
    """한 줄: 단계, 시작부터 시간, 위치 6, 힘 6, 진행·옆 힘, 이벤트, 패스 번호"""
    w.writerow([phase, round(time.monotonic() - t0, 4), *p, *fo, fa, fs, event, k])
