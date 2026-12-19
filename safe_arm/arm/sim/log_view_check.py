"""log_view.py 거르기·요약 시험 (12-18): 20번 시험이 남긴 가짜 /rosout 줄을 Viewer에 넣어 본다. ROS 없이."""
import io
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "cutter", "cutter", "logic"))
import log_view as V

rows = [ln.rstrip("\n").split("\t", 2) for ln in open(sys.argv[1], encoding="utf-8") if ln.strip()]
rows.append(["30", "dsr01.dsr_controller2", "service call timeout"])   # 드라이버 경고 흉내
rows.append(["20", "dsr01.dsr_controller2", "joint ok"])
rows.append(["20", "log_view", "자기 줄은 안 보여야 함"])


def run(argv):
    out = io.StringIO()
    o = V.parse(argv + ["--no-save"])
    v = V.Viewer(o, out)
    for lv, name, msg in rows:
        v.show(1797500000.0, int(lv), name, msg)
    v.summary()
    return out.getvalue()


a = run([])
assert "자기 줄" not in a, "자기 줄이 보임"
assert "중단: 드라이버가" in a and "joint ok" in a
g = run(["--guard"])
assert "중단: 드라이버가" in g and "service call timeout" in g and "joint ok" not in g, g
assert "패스" not in g.split("── 요약")[0]
w = run(["--level=error"])
assert "중단: 드라이버가" in w and "재연결하며" not in w.split("── 요약")[0]
n = run(["--node=dsr_controller2"])
assert "service call timeout" in n and "중단:" not in n.split("── 요약")[0]
r = run(["--grep=재연결"])
assert "재연결하며" in r and "joint ok" not in r.split("── 요약")[0]
assert "요청 관련:" in a and "중단" in a.split("요청 관련:")[1]
print("OK 22")
