"""실행 기록: 스크립트 화면 출력을 로그 파일로 남기고 웹 서버로 보낸다 (2026-12-18). 로봇 호출 없음.

사용자 12-18: "HMI 통해서 진행된 작업만이 아니라 모든 기록을 다 받아서 분석할 수 있게".
  start("auto_process") 등을 스크립트 맨 앞에서 부르면
  - 화면 출력(stdout·stderr)을 그대로 보이면서 logs/run_<종류>_<날짜>_<PID>.log에도 쓴다. 줄마다 앞에 "시각<TAB>"을 붙인다(웹 서버가 떼고 읽음)
  - 끝날 때(정상 종료·sys.exit·예외) 이 로그를 웹 서버(params.WEB_URL) POST /api/robot/logs로 보낸다
  - 시작할 때, 지난 실행에서 못 보낸 로그(비상정지·강제 종료로 끝나 보내지 못한 것 포함)를 먼저 보낸다
  - 자식 프로세스(auto_process가 부르는 line_cut·material_grip)는 따로 남기지 않는다: 부모 로그에 출력이 다 들어간다(auto_steps._child)
  예전 로그(auto_line_*.log, auto_grip_*.log: 자동 공정이 남긴 자식 출력)도 같이 보낸다(시각 없음).
보내기가 실패해도 스크립트 동작·종료 코드와 무관(출력만). 보낸 크기는 logs/run_log_sent.json에 적어 두고, 커졌으면 다시 보낸다(웹은 같은 파일을 덮어씀).
웹이 실행한 스크립트는 환경 변수 RUN_LOG_SOURCE(예: "web:12" = 웹 묶음 12)를 받아 로그 머리에 적는다 → 웹 기록과 겹치지 않게 구분.
밀린 로그 전부 보내기: python3 run_log.py --push
"""
import atexit
import glob
import gzip
import json
import os
import socket
import sys
import urllib.error
import urllib.request
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import params

LOGS = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs"))
SENT = os.path.join(LOGS, "run_log_sent.json")
PATTERNS = ("run_*.log", "auto_line_*.log", "auto_grip_*.log")   # 보낼 로그 (웹이 남긴 line_cut_web_*·auto_web_*는 웹이 이미 기록)
CHILD_ENV = "RUN_LOG_PARENT"   # 부모가 남기는 중이면 자식은 다시 남기지 않음
MAX_SEND = 8 * 1024 * 1024     # 이보다 큰 로그는 앞 8MB만 보냄 (웹 받는 한도)
_current = None
_live = None   # 지금 쓰는 중인 로그(보낼 때 live 표시)
_exit = {"code": 0}   # 끝 줄에 적을 종료 코드: sys.exit(n)이면 n, 처리 안 된 예외면 exception


class _Tee:
    """화면에는 그대로, 파일에는 줄마다 시각을 붙여 쓴다"""
    def __init__(self, stream, f):
        self.stream, self.f, self.start = stream, f, True

    def write(self, s):
        self.stream.write(s)
        try:
            out = []
            for part in s.splitlines(keepends=True):
                if self.start:
                    out.append(datetime.now().isoformat(timespec="milliseconds") + "\t")
                out.append(part)
                self.start = part.endswith("\n")
            self.f.write("".join(out))
            self.f.flush()
        except Exception:
            pass
        return len(s)

    def flush(self):
        self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


def start(kind):
    """스크립트 맨 앞에서 부른다 → 로그 경로(남기지 않으면 None). --check(로봇 없이 확인)는 남기지 않는다"""
    global _current, _live
    if os.environ.get(CHILD_ENV) or "--check" in sys.argv or _current:
        return None
    try:
        os.makedirs(LOGS, exist_ok=True)
        push()   # 지난 실행에서 못 보낸 것 먼저
        path = os.path.join(LOGS, f"run_{kind}_{datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}.log")
        f = open(path, "a", buffering=1, encoding="utf-8")
        head = {"kind": kind, "host": socket.gethostname(), "pid": os.getpid(), "argv": sys.argv[1:],
                "started_at": datetime.now().isoformat(timespec="milliseconds"), "source": os.environ.get("RUN_LOG_SOURCE") or "direct"}
        f.write("#RUN_LOG " + json.dumps(head, ensure_ascii=False) + "\n")
        f.flush()
        sys.stdout, sys.stderr = _Tee(sys.stdout, f), _Tee(sys.stderr, f)
        os.environ[CHILD_ENV] = path
        _current = _live = path
        real_exit, real_hook = sys.exit, sys.excepthook

        def exit_(code=0):   # 종료 코드를 기억만 하고 그대로 끝냄
            _exit["code"] = code
            real_exit(code)

        def hook(kind, value, tb):
            _exit["code"] = f"exception {kind.__name__}: {value}"
            real_hook(kind, value, tb)
        sys.exit, sys.excepthook = exit_, hook
        atexit.register(_finish, f)
        return path
    except Exception as e:
        print(f"실행 기록 파일을 못 만듦(동작과 무관): {e!r}")
        return None


def _finish(f):
    global _live
    _live = None
    try:
        for s in (sys.stdout, sys.stderr):
            if isinstance(s, _Tee):
                s.flush()
        code = _exit["code"]
        f.write("#RUN_LOG_END " + json.dumps({"ended_at": datetime.now().isoformat(timespec="milliseconds"),
                                              "exit_code": code if isinstance(code, int) or code is None else str(code)}, ensure_ascii=False) + "\n")
        f.close()
    except Exception:
        pass
    push()


def _sent():
    try:
        return json.load(open(SENT))
    except (OSError, ValueError):
        return {}


def push(limit=30):
    """크기가 바뀐(또는 안 보낸) 로그를 보낸다 → 보낸 개수. limit 0 = 전부"""
    url = getattr(params, "WEB_URL", "")
    if not url:
        return 0
    sent, n = _sent(), 0
    files = sorted({p for pat in PATTERNS for p in glob.glob(os.path.join(LOGS, pat))}, key=os.path.getmtime)
    todo = [p for p in files if sent.get(os.path.basename(p)) != os.path.getsize(p)]
    if limit:
        todo = todo[-limit:] if len(todo) > limit else todo
    for p in todo:
        name, size = os.path.basename(p), os.path.getsize(p)
        try:
            text = open(p, "rb").read(MAX_SEND).decode("utf-8", errors="replace")
            body = {"host": socket.gethostname(), "file": name, "size": size, "mtime": datetime.fromtimestamp(os.path.getmtime(p)).isoformat(timespec="seconds"),
                    "text": text, "live": p == _live}
            req = urllib.request.Request(url.rstrip("/") + "/api/robot/logs", data=gzip.compress(json.dumps(body, ensure_ascii=False).encode()),
                                         method="POST", headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=getattr(params, "PUSH_TIMEOUT_S", 3.0)) as resp:
                if resp.status not in (200, 201):
                    continue
        except urllib.error.HTTPError as e:
            sys.__stdout__.write(f"실행 기록 보내기 거절 {name}: {e.code}\n")
            continue
        except Exception as e:   # 서버 꺼짐·네트워크: 다음에 다시
            sys.__stdout__.write(f"실행 기록 보내기 실패(동작과 무관, 다음 실행 때 다시): {e!r}\n")
            break
        sent[name] = size
        n += 1
    if n:
        try:
            json.dump(sent, open(SENT, "w"))
        except OSError:
            pass
    return n


if __name__ == "__main__" and "--push" in sys.argv:   # 밀린 로그 전부 보내기 (로봇 호출 없음)
    print(f"보낸 로그 {push(limit=0)}개")
