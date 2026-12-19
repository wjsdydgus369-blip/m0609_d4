"""팀 draw.io "협동1 D-4" 10페이지를 12-16 코드 기준으로 고친다 (팀 파일을 읽어 고친 사본을 만든다).

사용: cd web/docs && python3 update_drawio_1216.py <팀 파일.drawio> <결과.drawio> <캡처 폴더>
  팀 파일 = Drive에서 받은 최신본. 페이지 id · 다른 사람이 그린 모양은 그대로 두고 글자·표·필요한 칸만 바꾼다.
  캡처 폴더 = HMI화면 페이지에 넣을 png 7장 (hmi, order1, order2, order3, logs, robot, dev).
기준: 로컬 web/ (dev/web 6869820) + 로봇 PC safe_arm (dev/arm 4fd5b3b) + 사용자 결정(12-16). 모르는 값은 "미확인"으로.
"""
import base64
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SRC, OUT, SHOTS = sys.argv[1], sys.argv[2], Path(sys.argv[3])
tree = ET.parse(SRC)
pages = {d.get("name"): d.find("mxGraphModel") for d in tree.getroot().findall("diagram")}

ON = "<span style='background:#d5e8d4;padding:1px 5px;border-radius:3px'>있음</span>"
NO = "<span style='background:#f8cecc;padding:1px 5px;border-radius:3px'>미구현</span>"
ASK = "<span style='background:#fff2cc;padding:1px 5px;border-radius:3px'>확인 필요</span>"
TH = "text-align:left;padding:4px 8px;border-bottom:2px solid #333;background:#eeeeee"
TD = "padding:4px 8px;border-bottom:1px solid #ccc;vertical-align:top"
BASE = "rounded=1;whiteSpace=wrap;html=1;arcSize=8;fontSize=12;align=center;verticalAlign=middle;"
TOPIC = "rounded=0;whiteSpace=wrap;html=1;fontSize=12;fillColor=#fff2cc;strokeColor=#d6b656;"
SERVICE = BASE + "fillColor=#e1d5e7;strokeColor=#9673a6;"
EDGE = "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;fontSize=11;endArrow=block;endFill=1;labelBackgroundColor=#ffffff;"
DASH = "dashed=1;dashPattern=8 4;strokeColor=#999999;fontColor=#666666;"


def table(head, rows, cols=None):
    colgroup = "".join(f"<col style='width:{w}%'>" for w in cols) if cols else ""
    out = f"<table style='width:100%;border-collapse:collapse;font-size:12px'>{colgroup}<tr>"
    out += "".join(f"<th style='{TH}'>{h}</th>" for h in head) + "</tr>"
    for row in rows:
        out += "<tr>" + "".join(f"<td style='{TD}'>{c}</td>" for c in row) + "</tr>"
    return out + "</table>"


def title(main, sub):
    return f"<b style='font-size:22px'>{main}</b><br><span style='color:#666'>{sub}</span>"


class P:
    def __init__(self, name):
        self.g = pages[name]
        self.root = self.g.find("root")

    def cell(self, cid):
        for c in self.root.iter("mxCell"):
            if c.get("id") == cid:
                return c
        raise KeyError(cid)

    def set(self, cid, value):
        self.cell(cid).set("value", value)

    def sub(self, cid, old, new):
        v = self.cell(cid).get("value")
        assert old in v, (cid, old)
        self.cell(cid).set("value", v.replace(old, new))

    def style(self, cid, style=None, drop=None):
        c = self.cell(cid)
        if style is not None:
            c.set("style", style)
        if drop:
            c.set("style", c.get("style").replace(drop, ""))

    def geo(self, cid, **kw):
        g = self.cell(cid).find("mxGeometry")
        for k, v in kw.items():
            g.set(k, str(v))

    def remove(self, cid):
        self.root.remove(self.cell(cid))

    def add(self, cid, value, style, x, y, w, h, parent="1"):
        c = ET.SubElement(self.root, "mxCell", id=cid, value=value, style=style, vertex="1", parent=parent)
        ET.SubElement(c, "mxGeometry", x=str(x), y=str(y), width=str(w), height=str(h)).set("as", "geometry")

    def edge(self, cid, src, tgt, label="", style=EDGE):
        c = ET.SubElement(self.root, "mxCell", id=cid, value=label, style=style, edge="1", parent="1", source=src, target=tgt)
        ET.SubElement(c, "mxGeometry", relative="1").set("as", "geometry")


# ───────────── 1. 시스템 아키텍쳐 (팀원 그림: 글자만) ─────────────
p = P("시스템 아키텍쳐")
k = "8s_mBCQDVVawd4j5m1Hv-"
p.set("uipNwK4WxmXMaE2BzD3F-1", title("시스템 아키텍쳐", "기준: dev/web 6869820 + dev/arm 4fd5b3b (2026-12-16) · 화살표 = 데이터가 가는 방향"))
p.set(k + "76", "재단선 지정 · 주문서<br>진행 단계 · 그리퍼 · 비상정지")
p.set(k + "79", "범위 · 대각선 검사<br>선 하나씩 재단 실행")
p.set(k + "82", "주문서 · 타일 결과 저장<br>선 · 패스 · 힘 · 정지 기록")
p.set(k + "90", "재단 결과 보고")
p.set(k + "91", "선 재단 완료 · 관통 판정<br>중단 이유 · 힘 기록(CSV)")
p.set(k + "92", "한 줄 재단 요청")
p.set(k + "110", "150 × 150 mm 폼보드 · HMI → line_cut.py 실제 재단 연결 (12-16) · HMI에서 첫 재단 결과 확인 전 · 옮기기(흡착판) 미연결")

# ───────────── 2. 네트워크 구성도 ─────────────
p = P("네트워크 구성도")
k = "afEU2oJYFx8fPyelHVYU-"
p.set(k + "1", title("네트워크 구성도", "기기 · 주소 · 연결 방식 (2026-12-16) · 노란 메모 = 확인 안 된 것"))
p.set(k + "6", "<b>웹 서버 PC</b> · 172.24.1.190<hr>Flask :5000 (systemd hyopdong-flask)<br>SQLite instance/cutting.db<br>"
               "ROS 2 노드 hmi_robot_monitor (읽기 · 비상정지 · 그리퍼)<br>safe_arm <b>line_cut.py</b> 실행 (작업 시작 = 실제 재단)<br>"
               "<span style='color:#996600'>유선/Wi-Fi 미확인</span>")
p.geo(k + "6", height=170)
p.set(k + "11", "<b>M0609 로봇팔</b><br>칼(TCP knife_tmp_legacy) · 흡착판")
p.set(k + "23", "<b>확인 안 된 것</b><br>· 태블릿 · 로봇팔 노트북 IP<br>· 공유기 · 서브넷 마스크<br>· 웹 서버 PC 연결 방식 (유선/Wi-Fi)<br>"
                "<span style='font-size:11px'>(재단 결과는 웹이 같은 PC의 safe_arm 출력·CSV를 읽어서, 로봇팔 노트북 → 웹 HTTP는 지금 안 씀)</span>")

# ───────────── 3. 하드웨어 배치도 (1 mm = 1 px, 그림 x = 180 + X, y = 360 − Y) ─────────────
p = P("하드웨어 배치도")
k = "XQJNLWEvf2XTpkRvbR0z-"
px = lambda x: round(180 + x, 2)
py = lambda y: round(360 - y, 2)
p.set(k + "6", "<b>자재 · 타일</b><br>150 × 150 mm<br>원점 = 왼쪽 위 (자재 원점)")
p.geo(k + "6", x=px(222.42), y=py(58.38))
p.geo(k + "7", x=px(235.13) - 6, y=py(48.65) - 6)
p.set(k + "8", "지그 1 중심 (235.13, 48.65)")
p.geo(k + "8", x=px(235.13) + 8, y=py(48.65) - 4)
p.add(k + "m1", "", "ellipse;html=1;fillColor=#3b82f6;strokeColor=#1d4ed8;", px(222.42) - 6, py(58.38) - 6, 12, 12)
p.add(k + "m2", "자재 원점 (222.42, 58.38)", "text;html=1;whiteSpace=wrap;align=right;verticalAlign=top;fontSize=11;",
      px(222.42) - 200, py(58.38) - 22, 190, 20)
p.remove(k + "11")
p.remove(k + "12")
p.set(k + "14", "흡착판 놓는 곳 P_PLACE<br>(585.5, −169.9) · 옮기기 쪽 값<br>(552.83, −202.15)과 달라 확정 전")
p.geo(k + "14", x=680, y=540, width=220, height=56)   # 표시 아래로 (오른쪽 장비 목록과 안 겹치게)
p.set(k + "15", "Z 높이 (베이스 기준): 매트 윗면 31.47 · 지그 윗면 36.92 mm · 자재는 원점에서 +X, −Y 쪽<br>"
                "칼 집는 곳은 관절값으로만 기록: P_TOOL_PICK_J (0, 6.70, 112.41, −0.02, 61.21, 0)° → 그림에서 뺌")
p.geo(k + "15", width=760, height=44)
p.set(k + "18", "<b>OnRobot RG2 그리퍼</b> — 칼을 쥠<br>DO1 ON = 닫기, DO2 ON = 열기 (웹 버튼: 1초 켰다 끔)")
p.set(k + "19", "<b>칼</b> — TCP knife_tmp_legacy (12-16, 케이블 타이로 묶은 커터 날 기준)<br>소모품: 칼날 20 m (개발자 페이지)")

# ───────────── 4. 작업 순서도 ─────────────
p = P("작업 순서도")
k = "uipNwK4WxmXMaE2BzD3F-"
p.sub(k + "4", "<b>knife_tmp</b>", "<b>knife_tmp_legacy</b>")
p.set(k + "17", "① 주문 넣기: <b>소재</b> 고르기 (폼보드 · 데코타일)<br><b>주문서 만들기</b> = 모양 A~G 개수 무작위<br>(모양마다 0~5, 전체 2~8장)")
p.set(k + "18", "<b>확인</b> → 서버에 저장<br>POST /api/orders → DB orders · order_items · sheets<br>뒤에서 order.py 경로 비교 (표시만)")
p.set(k + "20", "③ 기계 작업: 타일 1장씩 목록 · 지금 타일<br>로봇 연결 상태 · 칼날 방향 · 진행 단계")
p.set(k + "21", "<b>작업 시작</b> → POST /api/orders/{번호}/tiles/{n}/start<br>그 타일 선들 → C와 같은 길로 재단 (소재 = 주문 소재)")
p.style(k + "21", BASE + "fillColor=#dae8fc;strokeColor=#6c8ebf;")
p.set(k + "22", "타일 끝 → <b>결과 입력 창</b> (관통 · 품질 1~5 · 밀림 · 확인자)<br>PUT …/result → 다음 타일 · 옮기기는 아직 없음")
p.style(k + "22", BASE + "fillColor=#dae8fc;strokeColor=#6c8ebf;")
p.set(k + "27", "타일마다")
p.style(k + "27", drop=DASH)
p.set(k + "30", "<b>작업 시작</b> → POST /api/batches<br>검사: 타일 안 · ↘↖ 대각선 임시 금지 → 묶음 1개 + 선 N개")
p.set(k + "32", "웹 서버가 safe_arm <b>line_cut.py --hmi --batch</b> 실행<br>실제 재단 (주문서 선은 --material = 주문 소재)")
p.set(k + "33", "준비: 소재 · 범위 · TCP knife_tmp_legacy · 킥백 잠금 · 지그 좌표계")
p.set(k + "34", "시작점 위로 이동 (시작점 10 mm 앞 = LEAD_IN, 자재 밖 매트)")
p.set(k + "35", "칼날 회전 (J6 한계 안, 1° 넘게 다르면 중단) · DIR_ERR 출력")
p.set(k + "36", "접촉 찾기: 천천히 내리며 |Fz| ≥ 8 N → 매트 높이<br>(같은 묶음은 앞 선 값 다시 씀)")
p.geo(k + "36", height=50)
p.set(k + "37", "패스 k/P 끌기 (폼보드 2패스 · 15 mm/s, 끝점 10 mm 더)<br>힘 40 N · 킥백 감시 → THROUGH 판정 → 상승")
p.geo(k + "37", y=425, height=56)
p.set(k + "49", "0 → 선 <b>completed</b><br>결과 · 힘 · 패스 DB 기록")
p.set(k + "50", "1~4 → 선 <b>failed</b> (마지막 줄 = 이유)<br>2 · 4 = 정지 이력(anomalies)")
p.set(k + "58", "\"대기열의 선을 모두 재단했어요\"<br>묶음 completed")
p.set(k + "63", "진행 막대 = 실제 상태 (/api/status stage): 준비 → <b>재단</b> → 옮기기(준비 중) → 완료 / 중단.<br>"
                "옮기기(흡착판)는 팀원 스크립트 기다림 · 킥백으로 멈추면 다음 실행 잠김 (./safe_arm.sh kick-ack로 풂, 웹은 안내만)")

# ───────────── 5. ROS2 인터페이스 정의서 ─────────────
p = P("ROS2 인터페이스 정의서")
k = "rqutG_M8h7T3ZbRvfFWn-"
p.set(k + "1", title("통신 인터페이스", "누가 → 누구에게 · 무엇을 · 얼마나 자주 (2026-12-16 · 자세한 값은 web/docs/통신 명세서.html, web/README.md)"))
p.set(k + "2", "<b style='font-size:15px'>① 태블릿 · 노트북 → 웹 서버</b> (HTTP · JSON · Wi-Fi)<br><br>" + table(
    ["주소", "부르는 화면", "주기", "내용"],
    [["GET /api/status", "작업 · 주문서 · 개발자", "1초 (개발자 2초)", "robot_connected · stage (ready · cutting · done · aborted) · kickback_lock"],
     ["GET /api/robot/pose", "작업 · 주문서③ · 로봇 상태 · 개발자", "0.2초", "관절 · 칼끝 위치 · 힘 · DO · 칼날 방향"],
     ["GET /api/robot/joints/stream", "로봇 상태 (3D)", "SSE 초당 20번", "관절 6개"],
     ["POST /api/batches", "작업", "작업 시작", "묶음 + 선 저장 (타일 안 · ↘↖ 대각선 임시 금지)"],
     ["POST /api/orders · GET /api/orders/{n}", "주문서", "확인 · 화면 바뀔 때", "주문 저장 (소재 필수) · 타일 상태"],
     ["POST …/tiles/{n}/start · PUT …/result", "주문서③", "작업 시작 · 결과 저장", "타일 선 묶음 · 관통 · 품질 · 밀림"],
     ["POST · GET /api/robot/follow-line", "작업 · 주문서③", "선마다 · 1초", "line_cut.py 실행 · 상태 · 단계 · 로그 12줄"],
     ["POST /api/gripper", "작업 · 개발자", "누를 때", "DO1(닫기) / DO2(열기) 1초 켰다 끔"],
     ["POST /api/estop", "작업 · 개발자", "누를 때", "move_stop → 스크립트 끝냄 → move_stop"],
     ["GET /api/cutcell/* · /api/analysis", "개발자", "메뉴 열 때", "재단 기록 · 이벤트 · 조건 튜닝 · 분석"],
     ["GET /api/lines · POST /api/logs/reset", "로그", "검색 · 누를 때", "선 기록 · 백업 후 삭제"],
     ["GET /health", "점검용", "-", "서버 · DB 응답"]]))
p.geo(k + "2", height=470)
p.set(k + "3", "<b style='font-size:15px'>② 웹 서버 ↔ 두산 드라이버</b> (ROS 2 · 노드 hmi_robot_monitor)<br><br>" + table(
    ["이름", "종류", "주기", "웹에서 쓰는 곳"],
    [["/dsr01/joint_states", "토픽 구독", "약 110 Hz", "로봇 연결 판단 · 칼날 방향 · 관절 · 3D"],
     ["/dsr01/error", "토픽 구독 (RobotError)", "알람 날 때", "로봇 알람 → events · 시스템 화면"],
     ["/dsr01/robot_disconnection", "토픽 구독", "끊길 때", "연결 끊김 → events"],
     [".../aux_control/get_current_posx", "서비스", "0.2초", "칼끝 위치"],
     [".../aux_control/get_tool_force", "서비스", "0.2초", "힘 FX · FY · FZ"],
     [".../io/get_ctrl_box_digital_output", "서비스 (index 1, 2)", "0.5초", "그리퍼 DO1(닫기) · DO2(열기) 값"],
     [".../io/set_ctrl_box_digital_output", "서비스 (쓰기)", "그리퍼 누를 때", "값 1 → 1초 → 0 (사용자 승인 12-16)"],
     [".../motion/move_stop", "서비스 (쓰기)", "화면 비상정지", "Quick stop"]]))
p.geo(k + "3", height=320)
p.set(k + "4", "<b style='font-size:15px'>③ 웹 서버 ↔ 로봇 스크립트</b> (같은 PC · 프로세스 실행 · 파일)<br><br>" + table(
    ["무엇", "방식", "언제", "내용"],
    [["웹 → line_cut.py", "프로세스 실행", "선마다", "x1 y1 x2 y2 --hmi --batch=묶음 [--material=소재]"],
     ["line_cut.py → 웹", "표준 출력 (.log)", "실행 중", "STAGE 단계 · DIR_ERR · THROUGH · 마지막 줄 · 종료 코드 0~4"],
     ["line_cut.py → 웹", "힘 CSV (logs/linecut_*.csv)", "선 끝", "패스별 힘 · 위치 → strokes · stroke_passes · force_samples"],
     ["logs/kickback_lock.json", "파일", "킥백 뒤", "웹은 보여 주기만 (푸는 건 ./safe_arm.sh kick-ack)"],
     ["웹 → order.py", "프로세스 실행", "주문 저장 뒤", "경로 비교 (비교 · 표시만)"],
     ["옮기기 스크립트 → 웹", "미정", "옮기기 끝", "팀원 스크립트 기다림 (transfers 표만 있음)"]]))
p.geo(k + "4", y=430, height=250)
p.set(k + "5", "로봇팔 노트북 ↔ 웹 HTTP는 지금 안 씀 (웹이 같은 PC의 safe_arm을 직접 실행). 팀원 logs/cut_log.db는 아직 안 읽음.")
p.geo(k + "5", y=690)
p.sub(k + "6", "이동 · 힘 제어 · DO · 좌표계 · move_stop", "movel · amovel · 접촉·힘 확인 · 좌표계 · move_stop (set_desired_force는 안 씀)")
p.sub(k + "6", "(dev/arm 코드 기준)", "(dev/arm 4fd5b3b 기준)")
p.geo(k + "6", y=580)
p.set(k + "7", "좌표 약속: 웹 화면 (x, y) mm, 왼쪽 위 원점, Y ↓ → 로봇 자재 좌표 (x, −y) · 칼날 방향은 홈 자세 ↓ = 0°, 화면 시계 방향 + "
               "(웹 · line_cut 같음) · ↘↖ 대각선은 임시 금지")
p.geo(k + "7", y=810)
p.geo(k + "8", y=870)

# ───────────── 6. NODE 구조도 ─────────────
p = P("NODE 구조도")
k = "afEU2oJYFx8fPyelHVYU-"
p.set(k + "6", "<b>io/get_ctrl_box_digital_output</b><br>DO1(닫기) · DO2(열기), 0.5초마다")
p.set(k + "7", "<b>hmi_robot_monitor</b><br>웹 서버 Flask 안<br>(읽기 + 비상정지 · 그리퍼)")
p.add(k + "n1", "<b>/dsr01/error</b><br>RobotError · 알람 날 때", TOPIC, 1420, 150, 220, 56)
p.add(k + "n2", "<b>/dsr01/robot_disconnection</b><br>끊길 때", TOPIC, 1420, 216, 220, 56)
p.add(k + "n3", "<b>io/set_ctrl_box_digital_output</b><br>그리퍼 버튼: 1 → 1초 → 0", SERVICE, 1420, 440, 220, 56)
p.edge(k + "e1", k + "n1", k + "7", "구독", EDGE + "exitX=0.5;exitY=1;entryX=0.25;entryY=0;")
p.edge(k + "e2", k + "n2", k + "7", "", EDGE + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
p.edge(k + "e3", k + "7", k + "n3", "호출", EDGE + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
p.edge(k + "e4", k + "2", k + "n3", "제공", EDGE + "exitX=1;exitY=0.9;entryX=0;entryY=0.5;")
p.edge(k + "e5", k + "7", k + "24", "호출 (화면 비상정지)", EDGE + "exitX=0.5;exitY=0;entryX=1;entryY=0.5;")
p.set(k + "17", "<b>line_cut</b> (cutter/logic · 웹이 실행)<br><span style='font-size:11px'>접촉 찾기 · 패스별 끌기 · 힘 40 N · 킥백 정지 · CSV · cut_log.db</span>")
p.set(k + "18", "<b>place_pad</b> (test)<br><span style='font-size:11px'>흡착판 집기 · 옮기기 시험</span>")
p.set(k + "19", "<b>line_follow</b> (test)<br><span style='font-size:11px'>두 점 공중 따라가기 (웹 임시 공중 모드, 지금 꺼짐)</span>")
p.set(k + "20", "<b>cut_force_dsr · jig_tour</b> (test)<br><span style='font-size:11px'>힘 절단 시험 · 지그 위치 확인</span>")
p.set(k + "23", "<b>dsr_controller2 서비스들</b> (DSR_ROBOT2 함수가 부름)<br>movel · amovel · check_force_condition · check_motion · "
                "set_user_cart_coord · coord_transform · fkin · get_current_posx · get_tool_force …<br>(line_cut은 힘 제어 set_desired_force를 안 씀)")
p.set(k + "24", "<b>motion/move_stop</b><br>stop_mode 1 (Quick stop)<br>line_cut 정지 · safe_arm_stop · 웹 비상정지")
p.set(k + "29", "cutter/ui_comm · robot_comm · cutter_msgs 패키지는 dev/arm 76beed0 (12-16)에서 삭제")
p.geo(k + "29", height=40)
for cid in ("30", "31", "32"):
    p.remove(k + cid)
p.set(k + "33", "웹 ↔ 로봇 스크립트는 ROS 토픽이 아니라 <b>웹이 같은 PC에서 line_cut.py를 실행</b>하고 출력 · CSV를 읽음")
p.geo(k + "33", y=610, height=50)
p.geo(k + "34", y=505)

# ───────────── 7. HMI화면 (새 캡처) ─────────────
p = P("HMI화면")
k = "rqutG_M8h7T3ZbRvfFWn-"
p.set(k + "1", title("HMI 화면", "2026-12-16 캡처 (브라우저 창 1280 × 800, 개발자 1440 × 900) · 시험 서버(시험 DB, 로봇 드라이버 꺼짐) · "
                     "태블릿 주소 http://172.24.1.190:5000/hmi"))
captions = {
    "2": "<b>작업 페이지</b> /hmi<br><span style='color:#555;font-size:11px'>두 점 → 대기열 → 작업 시작(실제 재단) · 칼날 방향 · 진행 단계 · 그리퍼 닫기/열기 · 비상정지</span>",
    "4": "<b>주문서 ① 주문 넣기</b> /hmi/order<br><span style='color:#555;font-size:11px'>소재 고르기 · 주문서 만들기(무작위 개수) → 확인</span>",
    "8": "<b>주문서 ③ 기계 작업</b><br><span style='color:#555;font-size:11px'>타일 1장씩 작업 시작(실제 재단) → 끝나면 결과 입력(관통 · 품질 · 밀림)</span>",
    "12": "<b>로봇 상태</b> /hmi/robot<br><span style='color:#555;font-size:11px'>실시간 3D 로봇 · 관절 6개 · 칼끝 위치 · 받는 곳별 수신 상태</span>",
    "14": "<b>개발자 페이지</b> /analysis (노트북)<br><span style='color:#555;font-size:11px'>조그(읽기 · 그리퍼) · 시스템 · 재단 · 재단 기록 · 옮기기(틀) · 조건 튜닝(틀) · 분석</span>",
}
for cid, value in captions.items():
    p.set(k + cid, value)
for cid, name in (("3", "hmi"), ("5", "order1"), ("7", "order2"), ("9", "order3"), ("11", "logs"), ("13", "robot"), ("15", "dev")):
    c = p.cell(k + cid)
    head, _, rest = c.get("style").partition("image=data:image/png,")
    data = base64.b64encode((SHOTS / f"{name}.png").read_bytes()).decode()
    c.set("style", head + "image=data:image/png," + data + (";" + rest.split(";", 1)[1] if ";" in rest else ";"))
p.set(k + "16", "<b>화면 이동</b><br>작업 페이지 왼쪽 위 버튼: 로그 페이지 · 로봇 상태 · 주문서<br>다른 화면 왼쪽 위 \"작업 페이지\"로 돌아옴<br><br>"
                "<b>공통</b><br>· 안내는 가운데 팝업(10초 뒤 닫힘) · 그리퍼는 실패만 알림<br>· 로봇 연결 = 관절값을 1초 안에 받음(자동)<br>"
                "· 칼날 방향: ↓ = 0°, 값이 끊기면 빈 원<br>· ↘↖ 대각선은 임시 금지 (점 입력 때 바로 안내)<br>"
                "· 킥백 잠금이면 위쪽 빨간 안내<br>· 비상정지는 보조용, 물리 비상정지가 기본")
p.set(k + "31", "②·③ 탭은 첫 \"확인\" 전에는 잠김. 같은 탭에서는 새로고침해도 화면 유지(sessionStorage). 기억한 주문이 서버에 없으면 ①로.")
p.geo(k + "31", width=620)

# ───────────── 8. 예외/오류 처리서 ─────────────
p = P("예외/오류 처리서")
k = "8PZW702ReWzzz5V3_hxV-"
p.set(k + "1", title("예외 · 오류 처리서", "상황 → 누가 알아채나 → 시스템이 하는 일 → 화면 · 기록 (2026-12-16 코드 기준)"))
rows = [
    ["태블릿 ↔ 서버 연결 끊김", "태블릿 (1초마다 /api/status)", "요청 안 보냄",
     "상태줄 \"서버 연결 끊김\" · \"로봇 상태 모름\"<br>작업 시작: \"서버에 연결하지 못했어요. 작업을 시작하지 않았어요.\"", ON],
    ["로봇 신호 끊김 (관절값 1초 넘게 안 옴)", "웹 서버 (robot_monitor)", "\"로봇 미연결\"로 바꿈",
     "상태줄 \"로봇 미연결\" · 칼날 방향 빈 원 · 관절 끊김 자체의 DB 기록은 " + NO, ON],
    ["로봇 알람 · 로봇 연결 끊김", "ROS /dsr01/error · robot_disconnection", "events 기록 (재단 중이면 선 번호)",
     "개발자 시스템 \"로봇 알람\" · 이벤트 표", ON],
    ["서버에 ROS 환경 없음", "웹 서버", "다른 화면은 그대로 동작", "로봇 상태 화면 빨간 띠 \"ROS 2 환경을 불러오지 못했어요\"", ON],
    ["입력 오류 (타일 밖 · 두 점이 같음 · 선 0개 · ↘↖ 대각선 임시 금지)", "작업 페이지 · 웹 서버 (400 / 409)", "저장 · 실행 안 함",
     "작업 페이지는 점 입력 때 바로 안내 · \"N번 선: …\" 팝업 · 주문서 E·F 모양 타일은 시작 거절", ON],
    ["로봇이 이미 움직이는 중에 또 시작", "웹 서버 (409)", "새 스크립트 안 돌림", "\"로봇이 이미 움직이는 중이에요.\"", ON],
    ["이미 실행한 선 · 저장 좌표와 다른 선 · 끝난 타일", "웹 서버 (409 / 400)", "실행 안 함",
     "\"#N 선은 이미 실행했어요.\" / \"좌표가 저장된 값과 달라요.\" / \"N번 타일은 이미 끝났어요.\"", ON],
    ["로봇 스크립트 없음", "웹 서버 (503)", "실행 안 함 · 묶음 failed", "\"safe_arm 로봇 스크립트를 찾지 못했어요.\"", ON],
    ["움직이기 전 중단<br>(소재 없음 · 범위 · TCP가 knife_tmp_legacy 아님 · 지그 좌표계 · fkin · 시작점 이동 실패 · J6 한계 · 회전 오차)",
     "line_cut.py (종료 코드 1)", "스크립트가 스스로 멈춤 → 선 · 묶음 failed, 남은 선 안 함",
     "팝업 = 로그 마지막 줄(\"중단: …\") · 그 선은 \"대기\"로 · DB strokes.message", ON],
    ["재단 중 멈춤 (옆 힘 40 N · Z 40 N · 접촉 없음 no_contact · 킥백)", "line_cut.py (종료 코드 2)", "move_stop → 상승 → 선 failed",
     "팝업 마지막 줄 · 정지 이력(anomalies) · 힘 CSV → force_samples · 개발자 \"재단 기록\"", ON],
    ["재단은 끝났는데 칼 올리기 실패 (lift_failed)", "line_cut.py (종료 코드 2)", "선 failed", "결과 \"칼 올리기 실패\" · 정지 이력", ON],
    ["목표 1 mm 전에 동작이 끝남 (stopped_early)", "line_cut.py (종료 코드 3)", "움직이지 않고 끝냄 · 선 failed", "팝업 마지막 줄", ON],
    ["정지 신호 실패 (STOP_FAILED)", "line_cut.py (종료 코드 4)", "움직이지 않음 → 물리 비상정지", "결과 \"정지 신호 실패\" · 정지 이력", ON],
    ["킥백 뒤 다음 실행", "line_cut.py (종료 코드 1) · /api/status", "실행 거부 (logs/kickback_lock.json)",
     "작업 · 주문서 위쪽 빨간 안내 · 개발자 시스템 \"킥백 잠금\" · 푸는 건 ./safe_arm.sh kick-ack (웹에서는 못 풂)", ON],
    ["드라이버가 꺼져 있는데 작업 시작", "line_cut.py", "서비스를 계속 기다림 (\"waiting for …\")",
     "HMI는 \"작업 중\"으로 계속 · 화면 비상정지로 끝낼 수 있음 · 기다리는 시간 제한은 " + NO + " (나중에, 사용자 결정)", ASK],
    ["화면 비상정지", "웹 서버 POST /api/estop", "move_stop(Quick stop) → 스크립트 끝냄(2초 뒤 강제) → move_stop 한 번 더",
     "\"로봇에 정지 신호를 보냈어요.\" · 선 aborted · events (묶음 · 선 번호)", ON],
    ["화면 비상정지인데 정지 서비스 없음 / 서버 연결 안 됨", "웹 서버 (503) / 태블릿", "스크립트는 그래도 끝냄", "\"… 물리 비상정지 버튼을 누르세요.\"", ON],
    ["그리퍼 버튼 실패", "웹 서버 (503 서비스 없음 / 409 보내는 중)", "OFF(0)는 항상 보냄", "실패 팝업만 (성공 알림 없음)", ON],
    ["로봇 실행 중 웹 서버 재시작", "웹 서버 (켜질 때)", "\"작업 중\"이던 선 · 묶음을 failed로", "message \"서버 재시작으로 결과 모름\"", ON],
    ["로봇이 움직이는 중 로그 초기화", "웹 서버 (409)", "지우지 않음", "\"로봇이 움직이는 중에는 기록을 지울 수 없어요.\"", ON],
    ["주문 규칙 위반 · 소재 없음 · 주문 저장 실패", "웹 서버 (400) / 태블릿", "저장 안 함 · ②로 안 넘어감",
     "\"전체 2~8장이어야 해요.\" / \"서버에 연결하지 못했어요. 주문을 저장하지 않았어요.\"", ON],
    ["주문서가 기억한 주문이 서버에 없음", "주문서 (404)", "기억 지움", "① 주문 넣기 화면으로 (메시지 없음)", ON],
]
p.set(k + "2", table(["상황", "알아채는 곳", "시스템이 하는 일", "화면 · 기록", "상태"], rows, [20, 14, 22, 36, 8]))
p.geo(k + "2", height=1060)
pages["예외/오류 처리서"].set("pageHeight", "1250")

# ───────────── 9. 위험요소 및 안전대책 ─────────────
p = P("위험요소 및 안전대책")
k = "2ePLdQREqJXrlnGiYE8Y-"
p.set(k + "1", title("위험요소 및 안전대책", "지금 있는 대책과 남은 것 (2026-12-16) · 위험 등급은 아직 정하지 않음"))
rows = [
    ["드라이버가 제어권을 강제로 가져가고 서보를 켬", "드라이버(sodreal) 켤 때",
     "티칭 펜던트로 수동 조작 중이면 켜지 않음 · 한 컨트롤러에 드라이버는 한 PC에서만", "사람이 지키는 규칙뿐 (코드로 막지 않음)", ON],
    ["웹이 로봇을 움직임 (12-16부터 실제 재단)", "HMI 작업 시작",
     "한 번에 스크립트 하나만 · 이미 실행한 선 · 좌표 다른 선 거절 · ↘↖ 대각선 임시 금지 · 스크립트 안 안전 검사",
     "같은 Wi-Fi의 누구나 API를 부를 수 있음 (지금은 신경 안 씀, 사용자 결정) · HMI에서 첫 실제 재단 확인 전", ASK],
    ["정지가 늦거나 안 됨", "비상 상황",
     "<b>물리 비상정지 버튼이 기본</b> · 화면 비상정지는 보조(move_stop + 스크립트 끝냄, 두 번 정지) · 실패하면 \"물리 비상정지를 누르세요\" · "
     "line_cut 정지 실패는 종료 코드 4", "화면 비상정지 실제 로봇 시험 안 함", ASK],
    ["칼 걸림 · 판에 박힘 · 킥백", "재단 중",
     "옆 힘 40 N · Z 40 N → move_stop 후 상승 · 킥백(힘 변화율 300 N/s 또는 뒤로 1 mm) → 정지 · 상승 · 다음 실행 잠금",
     "Wi-Fi가 늦으면 정지도 늦음 → 제어기 안에서 멈추게(drl_script_run) 검토 중 (로봇팔 담당) · 35 N으로 낮출지 미정", ASK],
    ["접촉 찾기 때 다른 물체를 매트로 앎 · 너무 깊이 내려감", "접촉 찾기",
     "시작점 10 mm 앞(자재 밖 매트)에서 |Fz| 8 N으로 찾음 · 최대 지그 z −8까지(MAX_DESCENT), 없으면 중단",
     "높이 판정 없음 → 시작점 앞은 빈 매트여야 함 · 12-16 판 없이 실행: 접촉 없이 지그 z −8.07까지 내려감(매트 윗면 = 지그 −5.45) → 로봇팔 담당 확인", ASK],
    ["↘↖ 대각선 재단 문제", "대각선 선", "웹 서버가 임시 금지 (작업 페이지 · 주문서, E·F 모양 타일 시작 안 됨)", "원인 확인 뒤 풀기", ON],
    ["칼날 방향이 틀린 채 내려감", "선 시작 전 회전", "회전 뒤 목표와 1° 넘게 다르면 내려가지 않음 · J6 한계 넘으면 중단 · DIR_ERR 기록", "—", ON],
    ["엉뚱한 곳으로 이동", "선 실행",
     "점이 자재(폼보드 150 mm) 밖 · 같은 점이면 중단 · TCP가 knife_tmp_legacy가 아니면 중단 · 지그 좌표계 검사 · 끝점 연장 0~20 mm만", "—", ON],
    ["웹 그리퍼 버튼으로 칼을 놓침", "그리퍼 버튼",
     "1초 펄스 · 겹쳐 누르면 거절 · OFF는 항상 보냄", "재단 중에도 막지 않음(사용자 결정) → 누르는 사람 규칙 · 실제 로봇 시험 전", ASK],
    ["칼 집는 곳과 지그 · 자재 영역 겹침", "칼 집기", "—", "칼 집는 곳이 관절값(P_TOOL_PICK_J)으로 바뀌어 위치 겹침 여부 미확인 → 로봇팔 담당 확인", ASK],
    ["드라이버 꺼진 채 작업 시작 → 스크립트가 계속 기다림", "작업 시작", "화면 비상정지로 끝낼 수 있음", "기다리는 시간 제한 (나중에, 사용자 결정)", NO],
    ["별칭 home 실행 → 로봇이 움직임", "드라이버 PC 터미널", "명령 이름만 보고 실행하지 않기", "—", ASK],
    ["칼날에 손이 닿음", "칼 교체 · 타일 올리기", "칼날 커버 설계(STEP) 있음", "장착 여부 · 타일 올리는 사람(미정) 작업 절차", ASK],
    ["옮기기(흡착판)", "다음 단계", "—", "팀원 스크립트 · 놓는 위치 확정 전 · 시험 후 이 표에 추가", NO],
]
p.set(k + "2", table(["위험요소", "언제", "지금 대책", "남은 것", "상태"], rows, [20, 12, 33, 27, 8]))
p.geo(k + "2", height=700)
p.geo(k + "3", y=820)

# ───────────── 10. 02 요청·실행·정지 상세 (팀원 그림: 글자만) ─────────────
p = P("02 요청·실행·정지 상세")
p.set("range", "재단선이 작업 범위 안인가요?<br><span style='font-size:11px'>(↘↖ 대각선 임시 금지 포함)</span>")
p.set("line-follow", "line_cut.py 실행 (--hmi --batch)<br>화면 좌표를 자재 좌표로 변환")
p.set("air", "접촉 찾기 → 패스별 끌기<br>힘 40 N · 킥백 감시")
p.set("logs", "실행 로그 · 힘 CSV를 읽어<br>DB에 선 · 패스 · 힘 · 정지 기록")
p.set("hardwired", "로봇 컨트롤러로 전달 · 화면 비상정지(move_stop)는 보조")
p.set("source", "12월 16일 기준 (dev/web 6869820 · dev/arm 4fd5b3b) · 웹 → line_cut.py 실제 재단 연결 · 화면 비상정지는 실제 로봇 시험 전")

tree.write(OUT, encoding="utf-8", xml_declaration=False)
print("저장:", OUT)
