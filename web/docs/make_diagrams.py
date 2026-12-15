import html, sys
from xml.sax.saxutils import quoteattr

OUT = sys.argv[1]
BLUE = "fillColor=#dae8fc;strokeColor=#6c8ebf;"
GREEN = "fillColor=#d5e8d4;strokeColor=#82b366;"
ORANGE = "fillColor=#ffe6cc;strokeColor=#d79b00;"
PURPLE = "fillColor=#e1d5e7;strokeColor=#9673a6;"
GREY = "fillColor=#f5f5f5;strokeColor=#666666;fontColor=#333333;"
NOTE = "fillColor=#fff2cc;strokeColor=#d6b656;"
BOX = "rounded=1;whiteSpace=wrap;html=1;arcSize=8;fontSize=12;align=center;verticalAlign=middle;"
LEFT = "align=left;spacingLeft=8;"
GROUP = "rounded=1;whiteSpace=wrap;html=1;arcSize=3;fontSize=14;fontStyle=1;verticalAlign=top;align=left;spacingLeft=10;spacingTop=6;container=0;"
EDGE = "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;fontSize=11;endArrow=block;endFill=1;labelBackgroundColor=#ffffff;"
PLAN = "dashed=1;dashPattern=8 4;strokeColor=#999999;fontColor=#666666;"
TEXT = "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;fontSize=12;"


class Page:
    def __init__(self, name, pid):
        self.name, self.pid, self.cells, self.n = name, pid, [], 0

    def _id(self):
        self.n += 1
        return f"{self.pid}-{self.n}"

    def box(self, label, x, y, w, h, style=BOX + BLUE):
        cid = self._id()
        self.cells.append(f'<mxCell id="{cid}" value={quoteattr(label)} style="{style}" vertex="1" parent="1">'
                          f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return cid

    def edge(self, a, b, label="", style=EDGE, both=False):
        cid = self._id()
        st = style + ("startArrow=block;startFill=1;" if both else "")
        self.cells.append(f'<mxCell id="{cid}" value={quoteattr(label)} style="{st}" edge="1" parent="1" source="{a}" target="{b}">'
                          f'<mxGeometry relative="1" as="geometry"/></mxCell>')
        return cid

    def xml(self):
        body = "".join(self.cells)
        return (f'<diagram name={quoteattr(self.name)} id="{self.pid}"><mxGraphModel dx="1400" dy="900" grid="1" gridSize="10" '
                f'guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1700" pageHeight="1100" '
                f'math="0" shadow="0"><root><mxCell id="0"/><mxCell id="1" parent="0"/>{body}</root></mxGraphModel></diagram>')


def title(p, main, sub):
    p.box(f"<b style='font-size:22px'>{main}</b><br><span style='color:#666'>{sub}</span>", 40, 10, 1600, 60, TEXT)


def legend(p, x, y):
    p.box("<b>보는 법</b><br>실선 = 지금 동작함<br>점선(회색) = 계획 · 아직 없음<br>노란 메모 = 확인 안 된 것", x, y, 230, 86, BOX + NOTE + LEFT + "align=left;")


def table(rows, widths=None):
    head, *rest = rows
    th = "".join(f"<th style='text-align:left;padding:4px 8px;border-bottom:2px solid #333;background:#eeeeee'>{c}</th>" for c in head)
    trs = "".join("<tr>" + "".join(f"<td style='padding:4px 8px;border-bottom:1px solid #ccc;vertical-align:top'>{c}</td>" for c in r) + "</tr>" for r in rest)
    return f"<table style='width:100%;border-collapse:collapse;font-size:12px'><tr>{th}</tr>{trs}</table>"


pages = []

# ───────────── 1. 시스템 아키텍쳐 ─────────────
p = Page("시스템 아키텍쳐", "uipNwK4WxmXMaE2BzD3F")
title(p, "시스템 아키텍쳐", "기준: 로컬 web/ 코드(dev/web 8a1433f 이후) + dev/arm 9d000b5 (2026-12-15) · 화살표 = 데이터가 가는 방향")
p.box("작업자 기기", 40, 90, 300, 640, GROUP + GREY)
tab = p.box("<b>태블릿</b> (갤럭시 탭 S7+, 브라우저)<hr>/hmi 작업 페이지<br>/hmi/order 주문서 (①주문 ②주문서 ③기계 작업)<br>/hmi/logs 로그<br>/hmi/robot 로봇 상태", 60, 140, 260, 170, BOX + BLUE + LEFT)
lap = p.box("<b>노트북 브라우저</b><hr>/analysis 개발자 페이지<br>(조그 · 시스템, 읽기 전용)", 60, 360, 260, 110, BOX + BLUE + LEFT)

p.box("웹 서버 PC · 172.24.1.190:5000<br><span style='font-weight:normal;font-size:12px'>systemd 사용자 서비스 hyopdong-flask</span>", 400, 90, 440, 640, GROUP + BLUE)
flask = p.box("<b>Flask (app.py)</b><br>페이지 + HTTP API (JSON)", 430, 160, 380, 70)
db = p.box("<b>SQLite</b><br>instance/cutting.db<br>(작업 기록·측정값)", 430, 280, 170, 70, BOX + PURPLE)
tile = p.box("<b>tile.json</b><br>타일 모양 A~G (mm)", 640, 280, 170, 70, BOX + PURPLE)
mon = p.box("<b>robot_monitor.py</b><br>ROS 2 노드 hmi_robot_monitor<br>(Flask 안 백그라운드 스레드, 읽기 전용)", 430, 420, 380, 80, BOX + GREEN)
blade = p.box("<b>blade_direction.py</b><br>URDF 순기구학 → 칼날 방향 (홈 = ↓ = 0°)", 430, 560, 380, 60)

p.box("로봇 PC (ms-08) · 172.24.0.149", 900, 90, 420, 640, GROUP + GREEN)
disc = p.box("<b>Fast DDS discovery server</b><br>:11811 · ROS_DOMAIN_ID 80", 930, 140, 360, 60, BOX + GREEN)
drv = p.box("<b>두산 드라이버</b><br>m0609_rg2_bringup · 네임스페이스 dsr01<br>dsr_controller2<br>(safe_arm.sh driver real)", 930, 415, 360, 90, BOX + GREEN)
scr = p.box("<b>로봇 스크립트 (safe_arm, DSR_ROBOT2)</b><hr>cut_force_dsr: 직선 절단 + 힘 기록<br>place_pad: 흡착판으로 옮기기<br>line_follow: 두 점 공중 따라가기 (시험)<br>jig_tour 등 위치 확인 시험", 930, 250, 360, 130, BOX + GREEN + LEFT)
p.box("스크립트가 ms-08에서 도는지,<br>ms-08 → 웹 서버 HTTP가 되는지 <b>확인 안 함</b>", 930, 560, 360, 60, BOX + NOTE)

p.box("로봇", 1380, 90, 270, 640, GROUP + ORANGE)
ctl = p.box("<b>M0609 제어기</b><br>192.168.1.100:12345", 1400, 425, 230, 70, BOX + ORANGE)
tp = p.box("<b>티칭 펜던트</b><br>공구·TCP 선택", 1400, 250, 230, 60, BOX + ORANGE)
arm = p.box("<b>M0609 로봇팔</b><br>+ RG2 그리퍼(칼)<br>+ 흡착판(양면 테이프)", 1400, 560, 230, 80, BOX + ORANGE)
es = p.box("<b>물리 비상정지</b>", 1400, 140, 230, 50, BOX + "fillColor=#f8cecc;strokeColor=#b85450;")

p.edge(tab, flask, "HTTP (Wi-Fi)", EDGE + "exitX=1;exitY=0.3;entryX=0;entryY=0.3;", both=True)
p.edge(lap, flask, "HTTP", EDGE + "exitX=1;exitY=0.5;entryX=0;entryY=0.8;", both=True)
p.edge(flask, db, "SQL", EDGE + "exitX=0.25;exitY=1;entryX=0.5;entryY=0;")
p.edge(tile, flask, "읽기", EDGE + "exitX=0.5;exitY=0;entryX=0.75;entryY=1;")
p.edge(mon, flask, "", EDGE + "exitX=0.5;exitY=0;entryX=0.5;entryY=1;")
p.edge(blade, mon, "관절값 → 방향", EDGE + "exitX=0.5;exitY=0;entryX=0.5;entryY=1;")
p.edge(drv, mon, "ROS 2 (DDS) · 읽기 전용<br>관절 구독 · 서비스 호출", EDGE + "exitX=0;exitY=0.5;entryX=1;entryY=0.5;")
p.edge(scr, drv, "ROS 2 서비스 (이동·힘 제어·DO)", EDGE + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
p.edge(drv, ctl, "TCP 12345<br>(유선)", EDGE + "exitX=1;exitY=0.5;entryX=0;entryY=0.5;", both=True)
p.edge(tp, ctl, "", EDGE + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
p.edge(ctl, arm, "", EDGE + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
p.edge(scr, flask, "계획: 선 목록 받기 ·<br>실행 결과 보내기 (HTTP)", EDGE + PLAN + "exitX=0;exitY=0.3;entryX=1;entryY=0.5;")
legend(p, 40, 760)
p.box("<b>원칙</b> (사용자 결정)<br>· 웹은 로봇에 읽기만 한다. 움직이는 명령은 로봇 스크립트 쪽.<br>· 백엔드는 Flask만 (rosbridge 안 씀).<br>· 비상정지 API(/api/estop)는 아직 503 — 물리 비상정지가 기본.", 300, 760, 560, 86, BOX + GREY + LEFT)
pages.append(p)

# ───────────── 2. 하드웨어 구상도 ─────────────
p = Page("하드웨어 구상도", "XQJNLWEvf2XTpkRvbR0z")
title(p, "하드웨어 구상도", "왼쪽: 로봇 베이스 기준으로 위에서 본 작업 셀 (positions.py에 기록된 위치를 1 mm = 1 px로 그림) · 오른쪽: 장비 목록과 연결")
OX, OY = 180, 360            # 베이스 (0,0) 화면 위치. +X → 오른쪽, +Y → 위
P = lambda x, y: (OX + x, OY - y)
p.box("작업 셀 (위에서 본 그림 · 베이스 좌표 mm, +X →, +Y ↑)", 40, 90, 860, 640, GROUP + GREY)
bx, by = P(0, 0)
p.box("<b>M0609<br>베이스</b><br>(0, 0)", bx - 50, by - 50, 100, 100, "ellipse;whiteSpace=wrap;html=1;fontSize=12;" + ORANGE)
mx, my = P(227.76, 55.23)
p.box("", mx, my, 647.45 - 227.76, 55.23 + 213.15, "rounded=0;html=1;fillColor=#e8f0e0;strokeColor=#82b366;dashed=1;")
p.box("커팅 매트 (FRAME_X1·X2·X3로 찍은 범위)", mx + 6, my + 236, 260, 28, TEXT + "fontColor=#4d7a3a;fontSize=11;")
jx, jy = P(225.63, 55.23)
p.box("<b>지그 1 · 타일</b><br>150 × 150 mm<br>원점 = 왼쪽 위", jx, jy, 150, 150, "rounded=0;whiteSpace=wrap;html=1;fontSize=12;fillColor=#d8c7a3;strokeColor=#a8946c;")
for (x, y, label) in [(225.63, 55.23, "지그 1 원점 (225.6, 55.2)"), (396.67, -109.13, "지그 2 원점 (396.7, −109.1)<br>윗면 높이 미확인"),
                      (365.34, -4.26, "칼 집는 곳 (365.3, −4.3)"), (585.50, -169.92, "흡착판 놓는 곳 P_PLACE<br>(585.5, −169.9)")]:
    px, py = P(x, y)
    p.box("", px - 6, py - 6, 12, 12, "ellipse;html=1;fillColor=#e5484d;strokeColor=#b85450;")
    p.box(label, px + 8, py - 4, 190, 40, TEXT + "fontSize=11;")
p.box("Z 높이 (베이스 기준): 매트 윗면 31.47 · 지그 윗면 36.92 mm<br>자재는 원점에서 +X, −Y 쪽 (positions.py 주석: 미확인)", 60, 650, 520, 44, TEXT + "fontSize=11;fontColor=#555;")
p.box("그림의 로봇 기준 방향이 실제 현장에서 어느 쪽인지(작업자 위치 등)는 기록에 없음", 600, 130, 280, 44, BOX + NOTE + "fontSize=11;")

y0 = 90
items = [
    ("<b>M0609 로봇팔</b> (두산, 6축) · 홈 관절 (0, 0, 90, 0, 90, 0)°", ORANGE),
    ("<b>OnRobot RG2 그리퍼</b> — 칼을 쥠<br>제어기 디지털 출력 DO1 ON = 닫기, DO2 ON = 열기", ORANGE),
    ("<b>칼</b> — TCP knife_tmp (TP 등록값, 축 미확정)<br>소모품: 칼날 20 m (개발자 페이지)", ORANGE),
    ("<b>흡착판 (양면 테이프)</b> — 자른 조각을 눌러 붙여 옮김<br>소모품: 테이프 20회 (개발자 페이지)", ORANGE),
    ("<b>제어기 (컨트롤 박스)</b> 192.168.1.100 · 포트 12345<br>DO1·DO2 → RG2", ORANGE),
    ("<b>티칭 펜던트</b> — 공구/TCP는 여기서 선택 (드라이버는 autonomous 모드)", ORANGE),
    ("<b>물리 비상정지</b>", "fillColor=#f8cecc;strokeColor=#b85450;"),
]
ids = []
for i, (label, col) in enumerate(items):
    ids.append(p.box(label, 940, y0 + i * 66, 360, 56, BOX + col + LEFT))
p.edge(ids[4], ids[1], "DO", EDGE + "exitX=1;exitY=0.5;entryX=1;entryY=0.5;")
p.box("네트워크", 1330, 90, 330, 640, GROUP + GREY)
wifi = p.box("<b>Wi-Fi 172.24.x.x</b>", 1350, 140, 290, 40, BOX + BLUE)
t = p.box("<b>태블릿</b> 갤럭시 탭 S7+", 1350, 230, 140, 50, BOX + BLUE)
l = p.box("<b>웹 서버 노트북</b><br>172.24.1.190", 1500, 230, 140, 50, BOX + BLUE)
m = p.box("<b>로봇 PC ms-08</b><br>172.24.0.149", 1420, 330, 150, 50, BOX + GREEN)
wire = p.box("<b>유선 192.168.1.x</b>", 1350, 440, 290, 40, BOX + ORANGE)
c = p.box("<b>제어기</b> 192.168.1.100", 1420, 530, 150, 50, BOX + ORANGE)
for a in (t, l, m):
    p.edge(a, wifi, "", EDGE + "endArrow=none;")
p.edge(m, wire, "", EDGE + "endArrow=none;")
p.edge(c, wire, "", EDGE + "endArrow=none;")
legend(p, 940, 600)
pages.append(p)

# ───────────── 3. 노드 구조도 ─────────────
p = Page("노드 구조도", "afEU2oJYFx8fPyelHVYU")
title(p, "노드 구조도 (ROS 2 Jazzy)", "ROS_DOMAIN_ID 80 · RMW Fast DDS · discovery server 172.24.0.149:11811 · 타원 = 노드, 사각형 = 토픽, 둥근 보라 = 서비스")
NODE = "ellipse;whiteSpace=wrap;html=1;fontSize=12;" + GREEN
WEBN = "ellipse;whiteSpace=wrap;html=1;fontSize=12;" + BLUE
TOPIC = "rounded=0;whiteSpace=wrap;html=1;fontSize=12;" + "fillColor=#fff2cc;strokeColor=#d6b656;"
SRV = BOX + PURPLE
drv = p.box("<b>/dsr01/dsr_controller2</b><br>두산 드라이버<br>(m0609_rg2_bringup)", 660, 340, 260, 110, NODE)
js = p.box("<b>/dsr01/joint_states</b><br>sensor_msgs/JointState<br>약 110 Hz · 발행자 2개 (12-11 측정)", 1080, 150, 280, 70, TOPIC)
posx = p.box("<b>aux_control/get_current_posx</b><br>0.2초마다 (ref = 0 베이스)", 1080, 270, 280, 56, SRV)
force = p.box("<b>aux_control/get_tool_force</b><br>0.2초마다 (ref = 0 베이스)", 1080, 350, 280, 56, SRV)
dout = p.box("<b>io/get_ctrl_box_digital_output</b><br>DO1·DO2, 0.5초마다 (값 뜻 미확인)", 1080, 430, 280, 56, SRV)
mon = p.box("<b>hmi_robot_monitor</b><br>웹 서버 Flask 안<br>(읽기 전용)", 1420, 290, 220, 110, WEBN)
p.edge(drv, js, "발행", EDGE + "exitX=0.95;exitY=0.3;entryX=0;entryY=0.5;")
p.edge(js, mon, "구독", EDGE + "exitX=1;exitY=0.5;entryX=0.5;entryY=0;")
for k, s in enumerate((posx, force, dout)):
    p.edge(drv, s, "제공" if k == 1 else "", EDGE + "endArrow=none;exitX=1;exitY=0.5;entryX=0;entryY=0.5;")
    p.edge(mon, s, "호출" if k == 1 else "", EDGE + "exitX=0;exitY=0.5;entryX=1;entryY=0.5;")
grp = p.box("로봇 스크립트 노드 (네임스페이스 dsr01, DSR_ROBOT2 사용)", 40, 90, 480, 560, GROUP + GREEN)
sn = []
for i, (n, d) in enumerate([("cut_force_dsr", "직선 절단 · 접촉 찾기 · 힘 제어 · CSV 기록"), ("place_pad", "흡착판 집기·옮기기"),
                            ("line_follow", "두 점 공중 따라가기 + 칼날 방향 (시험)"), ("jig_tour 등 test/", "지그 좌표계 · 위치 확인"),
                            ("safe_arm_check", "드라이버·로봇 응답 점검 (안 움직임)"), ("safe_arm_stop", "move_stop만 보냄")]):
    sn.append(p.box(f"<b>{n}</b><br><span style='font-size:11px'>{d}</span>", 70, 140 + i * 82, 420, 66, NODE))
calls = p.box("<b>dsr_controller2 서비스들</b> (DSR_ROBOT2 함수가 부름)<br>movel · amovel · movej · task_compliance_ctrl · set_desired_force · release_force · check_force_condition<br>set_digital_output (DO1 닫기 / DO2 열기) · set_user_cart_coord · coord_transform · fkin · get_current_posx …", 600, 540, 440, 110, SRV + LEFT)
stop = p.box("<b>motion/move_stop</b><br>stop_mode 1 (Quick stop)<br>cut_force_dsr 급정지 · safe_arm_stop", 560, 140, 260, 70, SRV)
p.edge(drv, calls, "제공", EDGE + "endArrow=none;exitX=0.5;exitY=1;entryX=0.6;entryY=0;")
p.edge(grp, calls, "호출", EDGE + "exitX=1;exitY=0.85;entryX=0;entryY=0.5;")
p.edge(grp, stop, "호출", EDGE + "exitX=1;exitY=0.12;entryX=0;entryY=0.5;")
p.edge(drv, stop, "제공", EDGE + "endArrow=none;exitX=0.3;exitY=0.05;entryX=0.7;entryY=1;")
p.box("계획 · 비어 있음 (dev/arm README: 설계 승인 대기)", 1080, 560, 580, 150, GROUP + GREY + "dashed=1;")
p.box("cutter/ui_comm<br>UI 쪽 통신", 1100, 610, 170, 70, BOX + GREY + "dashed=1;")
p.box("cutter/robot_comm<br>내부 통신", 1290, 610, 170, 70, BOX + GREY + "dashed=1;")
p.box("cutter_msgs<br>UI ↔ 로봇팔 메시지", 1480, 610, 160, 70, BOX + GREY + "dashed=1;")
p.box("웹 쪽 결정: 웹 ↔ 로봇 스크립트는 ROS가 아니라 <b>HTTP</b>로 (통신 인터페이스 페이지 참고)", 1080, 720, 580, 40, BOX + NOTE)
p.box("joint_states 발행자 2개의 노드 이름은 확인 안 함", 1080, 500, 280, 40, BOX + NOTE + "fontSize=11;")
legend(p, 40, 680)
pages.append(p)

# ───────────── 4. 통신 인터페이스 ─────────────
p = Page("통신 인터페이스", "rqutG_M8h7T3ZbRvfFWn")
title(p, "통신 인터페이스", "누가 → 누구에게 · 무엇을 · 얼마나 자주 (자세한 값은 web/docs/통신 명세서.html, web/README.md)")
http_rows = [["주소", "부르는 화면", "주기", "내용"],
             ["GET /api/status", "작업 · 주문서", "1초", "robot_connected (관절값 1초 안) · stage (지금 항상 ready)"],
             ["GET /api/robot/pose", "작업(칼날) · 주문서③ · 로봇 상태 · 개발자", "0.2초", "관절 6개 · 칼끝 위치 · 힘 · DO · blade_screen_deg"],
             ["GET /api/hmi/config", "작업", "처음 1번", "타일 크기 150 × 150"],
             ["GET /api/tiles", "주문서", "처음 1번", "tile.json (모양 A~G 자르는 선)"],
             ["GET /api/jobs", "로그", "검색할 때", "작업 기록 목록"],
             ["POST /api/jobs/reset", "로그", "누를 때", "백업 후 기록 삭제"],
             ["POST /api/estop", "작업 · 개발자", "누를 때", "<b>미구현 — 503</b>, 물리 비상정지 안내"],
             ["GET /health", "점검용", "-", "서버·DB 응답"]]
p.box("<b style='font-size:15px'>① 태블릿 · 노트북 → 웹 서버</b> (HTTP · JSON · Wi-Fi)<br><br>" + table(http_rows), 40, 90, 800, 360, BOX + BLUE + LEFT + "verticalAlign=top;spacingTop=8;")
ros_rows = [["이름", "종류", "주기", "웹에서 쓰는 곳"],
            ["/dsr01/joint_states", "토픽 구독", "약 110 Hz 들어옴", "로봇 연결 판단 · 칼날 방향 · 관절"],
            [".../aux_control/get_current_posx", "서비스 (GetCurrentPosx)", "0.2초", "칼끝 위치"],
            [".../aux_control/get_tool_force", "서비스 (GetToolForce)", "0.2초", "힘 FX·FY·FZ"],
            [".../io/get_ctrl_box_digital_output", "서비스 (index 1, 2)", "0.5초", "그리퍼 DO1·DO2 (뜻 미확인)"]]
p.box("<b style='font-size:15px'>② 웹 서버 ← 두산 드라이버</b> (ROS 2 · 읽기 전용 · 노드 hmi_robot_monitor)<br><br>" + table(ros_rows), 870, 90, 790, 250, BOX + GREEN + LEFT + "verticalAlign=top;spacingTop=8;")
plan_rows = [["주소", "방향", "언제", "상태"],
             ["(선 목록 주소, 이름 미정)", "로봇 스크립트 ← 웹", "작업 시작 후", "웹이 만들 예정 · 팀원 스크립트 수정 필요"],
             ["POST /api/batches", "태블릿 → 웹", "작업 시작", "계획 (DB 설계 초안)"],
             ["POST /api/robot/runs", "로봇 스크립트 → 웹", "선 하나 끝날 때", "계획 · line_id · 시작/끝 시각(팀원 답 대기)"],
             ["POST /api/robot/transfers", "로봇 스크립트 → 웹", "옮기기 한 번 끝날 때 (선마다)", "계획"]]
p.box("<b style='font-size:15px'>③ 로봇 스크립트 ↔ 웹 서버</b> (HTTP · <b>계획, 아직 없음</b>)<br><br>" + table(plan_rows), 870, 370, 790, 230, BOX + GREY + LEFT + "verticalAlign=top;spacingTop=8;dashed=1;")
p.box("ms-08 → 172.24.1.190:5000 HTTP 연결은 <b>확인 안 함</b> (가정). 확인: ms-08에서 curl -s http://172.24.1.190:5000/health", 870, 610, 790, 40, BOX + NOTE)
low_rows = [["구간", "방식", "내용"],
            ["로봇 스크립트 → 드라이버", "ROS 2 서비스 (DSR_ROBOT2)", "이동 · 힘 제어 · DO · 좌표계 · move_stop"],
            ["드라이버 ↔ 제어기", "TCP 192.168.1.100:12345 (유선)", "두산 드라이버 프로토콜"],
            ["제어기 → RG2", "디지털 출력", "DO1 ON 닫기 · DO2 ON 열기"],
            ["ROS 2 찾기", "Fast DDS discovery server", "172.24.0.149:11811 · 도메인 80"]]
p.box("<b style='font-size:15px'>④ 로봇 쪽 아래 단계</b> (dev/arm 코드 기준)<br><br>" + table(low_rows), 40, 480, 800, 210, BOX + ORANGE + LEFT + "verticalAlign=top;spacingTop=8;")
p.box("좌표 약속: 웹 화면 (x, y) mm, 왼쪽 위 원점, Y ↓ → 로봇 지그 좌표 (x, −y) · 칼날 방향은 홈 자세 ↓ = 0°, 화면 시계 방향 + (웹·line_follow 같음)", 40, 710, 1620, 40, BOX + NOTE)
legend(p, 40, 770)
pages.append(p)

with open(OUT, "w", encoding="utf-8") as f:
    f.write('<mxfile host="app.diagrams.net" pages="4">' + "".join(pg.xml() for pg in pages) + "</mxfile>\n")
print("ok", OUT)
