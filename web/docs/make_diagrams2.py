"""팀 draw.io의 빈 페이지 5개 (네트워크 구성도 · 작업 순서도 · HMI화면 · 예외/오류 처리서 · 위험요소 및 안전대책).

사용: cd web/docs && python3 make_diagrams2.py "m0609_d4 추가 페이지.drawio"
draw.io에서 파일 → 가져오기 → 장치로 넣으면 페이지가 추가된다(팀 파일의 빈 페이지는 지우면 됨).
기준: 2026-12-15 로컬 web/ 코드(dev/web 7b61a6f) + safe_arm(dev/arm 30df4ce) + 팀원 문서. 모르는 값은 "미확인"으로 적었다.
"""
import base64
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

OUT = sys.argv[1]
HERE = Path(__file__).parent
BLUE = "fillColor=#dae8fc;strokeColor=#6c8ebf;"
GREEN = "fillColor=#d5e8d4;strokeColor=#82b366;"
ORANGE = "fillColor=#ffe6cc;strokeColor=#d79b00;"
PURPLE = "fillColor=#e1d5e7;strokeColor=#9673a6;"
RED = "fillColor=#f8cecc;strokeColor=#b85450;"
GREY = "fillColor=#f5f5f5;strokeColor=#666666;fontColor=#333333;"
NOTE = "fillColor=#fff2cc;strokeColor=#d6b656;"
BOX = "rounded=1;whiteSpace=wrap;html=1;arcSize=8;fontSize=12;align=center;verticalAlign=middle;"
LEFT = "align=left;spacingLeft=8;"
GROUP = "rounded=1;whiteSpace=wrap;html=1;arcSize=3;fontSize=14;fontStyle=1;verticalAlign=top;align=left;spacingLeft=10;spacingTop=6;"
EDGE = "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;fontSize=11;endArrow=block;endFill=1;labelBackgroundColor=#ffffff;"
PLAN = "dashed=1;dashPattern=8 4;strokeColor=#999999;fontColor=#666666;"
TEXT = "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;fontSize=12;"
TABLEBOX = "rounded=0;whiteSpace=wrap;html=1;fontSize=12;fillColor=#ffffff;strokeColor=#999999;align=left;verticalAlign=top;spacing=8;"
DIAMOND = "rhombus;whiteSpace=wrap;html=1;fontSize=12;" + NOTE
ON = "<span style='background:#d5e8d4;padding:1px 5px;border-radius:3px'>있음</span>"
NO = "<span style='background:#f8cecc;padding:1px 5px;border-radius:3px'>미구현</span>"
ASK = "<span style='background:#fff2cc;padding:1px 5px;border-radius:3px'>확인 필요</span>"


class Page:
    def __init__(self, name, pid, height=1100):
        self.name, self.pid, self.height, self.cells, self.n = name, pid, height, [], 0

    def _id(self):
        self.n += 1
        return f"{self.pid}-{self.n}"

    def box(self, label, x, y, w, h, style=BOX + BLUE):
        cid = self._id()
        self.cells.append(f'<mxCell id="{cid}" value={quoteattr(label)} style="{style}" vertex="1" parent="1">'
                          f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return cid

    def edge(self, a, b, label="", style=EDGE, both=False, ports=""):
        cid = self._id()
        st = style + ports + ("startArrow=block;startFill=1;" if both else "")
        self.cells.append(f'<mxCell id="{cid}" value={quoteattr(label)} style="{st}" edge="1" parent="1" source="{a}" target="{b}">'
                          f'<mxGeometry relative="1" as="geometry"/></mxCell>')
        return cid

    def image(self, path, x, y, w, h):
        data = base64.b64encode((HERE / path).read_bytes()).decode()
        return self.box("", x, y, w, h, f"shape=image;html=1;imageAspect=0;strokeColor=#666666;imageBorder=#666666;image=data:image/png,{data};")

    def xml(self):
        return (f'<diagram name={quoteattr(self.name)} id="{self.pid}"><mxGraphModel dx="1400" dy="900" grid="1" gridSize="10" '
                f'guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1700" '
                f'pageHeight="{self.height}" math="0" shadow="0"><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
                f'{"".join(self.cells)}</root></mxGraphModel></diagram>')


def title(p, main, sub):
    p.box(f"<b style='font-size:22px'>{main}</b><br><span style='color:#666'>{sub}</span>", 40, 10, 1600, 60, TEXT)


def table(rows, widths):
    head, *rest = rows
    cols = "".join(f"<col style='width:{w}%'>" for w in widths)
    th = "".join(f"<th style='text-align:left;padding:5px 8px;border-bottom:2px solid #333;background:#eeeeee'>{c}</th>" for c in head)
    trs = "".join("<tr>" + "".join(f"<td style='padding:5px 8px;border-bottom:1px solid #ccc;vertical-align:top'>{c}</td>" for c in r)
                  + "</tr>" for r in rest)
    return f"<table style='width:100%;border-collapse:collapse;font-size:12px;table-layout:fixed'>{cols}<tr>{th}</tr>{trs}</table>"


pages = []

# ───────────── 네트워크 구성도 ─────────────
p = Page("네트워크 구성도", "afEU2oJYFx8fPyelHVYU")
title(p, "네트워크 구성도", "기기 · 주소 · 연결 방식 (2026-12-15) · 노란 메모 = 확인 안 된 것")
p.box("172.24.x.x 네트워크", 40, 90, 1120, 560, GROUP + GREY)
p.box("공유기 · 서브넷 마스크 · SSID 미확인", 900, 96, 250, 30, BOX + NOTE)
tab = p.box("<b>태블릿</b><br>갤럭시 탭 S7+ · 브라우저<hr>Wi-Fi · IP 미확인", 80, 150, 240, 100, BOX + BLUE)
dev = p.box("<b>분석 노트북 브라우저</b><br>/analysis 개발자 페이지<hr>= 웹 서버 PC에서 열기", 80, 330, 240, 100, BOX + BLUE)
web = p.box("<b>웹 서버 PC</b> · 172.24.1.190<hr>Flask :5000 (systemd hyopdong-flask)<br>SQLite instance/cutting.db<br>ROS 2 노드 hmi_robot_monitor<br>safe_arm line_follow.py 실행 (작업 시작)<br><span style='color:#996600'>유선/Wi-Fi 미확인</span>",
          430, 150, 300, 160, BOX + BLUE + LEFT)
arm = p.box("<b>로봇팔 담당 노트북</b><hr>Wi-Fi · IP 미확인<br>safe_arm 로봇 스크립트 (시험·재단)<br>CSV + 실행 로그(.log) 저장", 430, 420, 300, 120, BOX + ORANGE + LEFT)
drv = p.box("<b>드라이버 PC (ms-08)</b> · 172.24.0.149<hr>Fast DDS discovery server :11811<br>두산 드라이버 dsr_controller2 (네임스페이스 dsr01)<br>m0609_rg2_bringup", 820, 200, 320, 130, BOX + GREEN + LEFT)
p.box("로봇 쪽 유선 (192.168.1.x)", 1220, 90, 440, 560, GROUP + GREEN)
ctl = p.box("<b>두산 컨트롤러</b><br>192.168.1.100 : 12345", 1270, 210, 340, 80, BOX + GREEN)
rob = p.box("<b>M0609 로봇팔</b><br>칼(TCP knife_tmp) · 흡착판", 1270, 360, 160, 90, BOX + GREEN)
tp = p.box("<b>티칭 펜던트</b><br>TCP · 툴 선택<br>수동 조작", 1450, 360, 160, 90, BOX + GREEN)
es = p.box("<b>물리 비상정지 버튼</b>", 1270, 520, 340, 50, BOX + RED)
p.edge(tab, web, "HTTP :5000<br>페이지 · JSON API")
p.edge(dev, web, "같은 PC", ports="exitX=1;exitY=0.5;entryX=0;entryY=0.85;")
p.edge(web, drv, "ROS 2", both=True)
p.edge(arm, drv, "ROS 2 (DDS) · Wi-Fi", both=True, ports="exitX=1;exitY=0.5;entryX=0.5;entryY=1;")
p.edge(drv, ctl, "유선 TCP :12345", both=True)
p.edge(ctl, rob, "", both=True)
p.edge(ctl, tp, "", both=True)
p.edge(es, ctl, "", ports="exitX=1;exitY=0.5;entryX=1;entryY=0.5;")
p.box("<b>ROS 2 설정 (웹 서버 · 드라이버 PC 공통)</b><br>ROS_DOMAIN_ID=80 · RMW_IMPLEMENTATION=rmw_fastrtps_cpp<br>ROS_DISCOVERY_SERVER=172.24.0.149:11811 · ROS 2 Jazzy",
      40, 680, 520, 90, BOX + PURPLE + LEFT)
p.box("<b>확인 안 된 것</b><br>· 태블릿 · 로봇팔 노트북 IP<br>· 로봇팔 노트북 → 172.24.1.190:5000 HTTP 연결 (결과 넘기기를 HTTP로 정할 때만 필요)<br>· 공유기 · 서브넷 마스크<br>· 웹 서버 PC 연결 방식 (유선/Wi-Fi)",
      600, 680, 560, 120, BOX + NOTE + LEFT)
p.box("<b>주의</b><br>드라이버를 켜면 제어권을 강제로 가져오고 서보를 켠다. 한 컨트롤러에 드라이버는 한 PC에서만 켠다.",
      1220, 680, 440, 90, BOX + RED + LEFT)
pages.append(p)

# ───────────── 작업 순서도 ─────────────
p = Page("작업 순서도", "uipNwK4WxmXMaE2BzD3F", height=1250)
title(p, "작업 순서도", "켜는 순서 · 주문서 흐름 · 선 작업(작업 시작 → 로봇) · 실선 = 지금 동작 · 점선(회색) = 아직 없음")
# 켜는 순서
p.box("A. 켜는 순서", 40, 90, 360, 1100, GROUP + GREY)
s1 = p.box("컨트롤러 전원 → 로봇 부팅", 70, 140, 300, 50, BOX + GREEN)
s2 = p.box("티칭 펜던트: TCP <b>knife_tmp</b> · 툴 <b>Tool Weight</b> 선택<br><span style='font-size:11px'>(드라이버가 켜진 뒤에는 코드로 못 바꿈)</span>", 70, 230, 300, 70, BOX + GREEN)
s3 = p.box("드라이버 PC:<br>discovery server → sod →<br><b>sodreal</b> (드라이버)", 70, 330, 300, 70, BOX + GREEN)
d1 = p.box("티칭 펜던트로<br>수동 조작 중?", 120, 440, 200, 100, DIAMOND)
s4 = p.box("웹 서버: systemd 서비스로 켜져 있음<br>(http://172.24.1.190:5000)", 70, 590, 300, 60, BOX + BLUE)
s5 = p.box("태블릿 /hmi: 아래 상태줄<br>\"서버 연결됨\" · \"로봇 연결됨\" 확인", 70, 690, 300, 60, BOX + BLUE)
p.box("드라이버를 켜면 제어권을 강제로 가져오고 서보를 켠다", 70, 780, 300, 50, BOX + RED)
p.edge(s1, s2); p.edge(s2, s3); p.edge(s3, d1, "켜기 전에")
p.edge(d1, s4, "아니오")
p.edge(d1, s3, "예 → 끝날 때까지 기다림", ports="exitX=1;exitY=0.5;entryX=1;entryY=0.5;")
p.edge(s4, s5)
# 주문서
p.box("B. 주문서 (/hmi/order)", 440, 90, 380, 1100, GROUP + GREY)
o1 = p.box("① 주문 넣기: <b>주문서 만들기</b><br>모양 A~G 개수 무작위<br>(모양마다 0~5, 전체 2~8장)", 470, 140, 320, 80)
o2 = p.box("<b>확인</b> → 서버에 저장<br>POST /api/orders → DB orders · order_items<br>주문번호 = DB 번호", 470, 260, 320, 80, BOX + PURPLE)
o3 = p.box("② 주문서: 모양별 수량 · 자를 선 · 합계", 470, 380, 320, 60)
o4 = p.box("③ 기계 작업: 타일 1장씩 목록(모두 \"대기\")<br>로봇 연결 상태 · 칼날 방향", 470, 480, 320, 70)
o5 = p.box("작업 시작 → 지금은 안내만<br>\"작업 보내기는 아직 연결되지 않았어요\"", 470, 590, 320, 60, BOX + GREY)
o6 = p.box("타일 올리기 → 재단 → 옮기기 → 다음 타일<br>(누가 타일을 올리나 · 실패한 타일 처리 미정)", 470, 700, 320, 70, BOX + GREY + PLAN)
p.edge(o1, o2); p.edge(o2, o3, "②로 넘어감"); p.edge(o3, o4, "기계 작업 보기"); p.edge(o4, o5)
p.edge(o5, o6, "연결 미정", style=EDGE + PLAN)
# 선 작업
p.box("C. 선 작업 (/hmi 작업 페이지 → 로봇)", 860, 90, 800, 1100, GROUP + GREY)
c1 = p.box("두 점 입력 (좌표 입력 / 터치 입력)<br>→ <b>대기열에 추가</b> (여러 개)", 890, 140, 340, 60)
c2 = p.box("<b>작업 시작</b> → POST /api/batches<br>DB: 묶음 1개 + 선 N개 (line_id 받음)", 890, 240, 340, 60, BOX + PURPLE)
c3 = p.box("다음 선: POST /api/robot/follow-line<br>{x1, y1, x2, y2, line_id} → 선 상태 running", 890, 340, 340, 60)
c4 = p.box("웹 서버가 safe_arm <b>line_follow.py</b> 실행<br>좌표 (x, −y) · 지그 위 5 mm (공중, 자르지 않음)", 890, 440, 340, 60, BOX + GREEN)
r1 = p.box("준비: 범위 · TCP knife_tmp · 지그 좌표계 검사", 1290, 140, 340, 44, BOX + GREEN)
r2 = p.box("시작점 위로 이동 (시작점 10 mm 앞 = LEAD_IN)", 1290, 210, 340, 44, BOX + GREEN)
r3 = p.box("칼날 회전 (J6 ±350° 안, 뒤에 1° 넘게 다르면 중단)", 1290, 280, 340, 44, BOX + GREEN)
r4 = p.box("하강 (지그 윗면 5 mm 위)", 1290, 350, 340, 44, BOX + GREEN)
r5 = p.box("따라가기 (끝점 10 mm 더 = OVERRUN) → 상승", 1290, 420, 340, 44, BOX + GREEN)
p.edge(c4, r1, "", ports="exitX=1;exitY=0.5;entryX=0;entryY=0.5;")
p.edge(r1, r2); p.edge(r2, r3); p.edge(r3, r4); p.edge(r4, r5)
d2 = p.box("스크립트 종료 코드", 960, 560, 200, 90, DIAMOND)
p.edge(c1, c2); p.edge(c2, c3); p.edge(c3, c4); p.edge(c4, d2, "1초마다 상태 확인")
p.edge(r5, d2, "", ports="exitX=0.5;exitY=1;entryX=1;entryY=0.5;")
ok = p.box("0 → 선 <b>completed</b>", 890, 710, 200, 50, BOX + GREEN)
bad = p.box("그 밖 → 선 <b>failed</b><br>(로그 마지막 줄을 메시지로)", 1110, 710, 240, 60, BOX + RED)
stp = p.box("화면 비상정지 → 선 <b>aborted</b><br>events: estop_pressed", 1370, 710, 260, 60, BOX + RED)
p.edge(d2, ok, "성공"); p.edge(d2, bad, "중단"); p.edge(d2, stp, "", ports="exitX=1;exitY=0.5;entryX=0.5;entryY=0;")
more = p.box("남은 선?", 920, 810, 140, 80, DIAMOND)
p.edge(ok, more)
p.edge(more, c3, "예", ports="exitX=0;exitY=0.5;entryX=0;entryY=0.5;")
fin = p.box("\"대기열의 선을 모두 따라갔어요\"<br>묶음 completed", 890, 930, 260, 60, BOX + GREEN)
p.edge(more, fin, "아니오")
halt = p.box("멈춤: 그 선은 \"대기\"로 되돌리고 안내 팝업<br>묶음 failed / aborted", 1170, 820, 460, 60, BOX + RED)
p.edge(bad, halt); p.edge(stp, halt)
p.box("진행 단계 준비 → <b>재단 → 옮기기(흡착판)</b> → 완료: 화면에 칸만 있고 아직 안 바뀜.<br>옮기기는 선 하나마다 한 번(결정), 실제 재단(cut_height)은 웹 연결 전.",
      890, 1040, 740, 60, BOX + GREY + PLAN + LEFT)
pages.append(p)

# ───────────── HMI화면 ─────────────
p = Page("HMI화면", "rqutG_M8h7T3ZbRvfFWn", height=1300)
title(p, "HMI 화면", "2026-12-15 캡처 (브라우저 창 1280 × 800) · 로봇 연결 화면 = 실제 서버, 주문서 · 로그 = 시험 서버(임시 DB) · 태블릿 주소 http://172.24.1.190:5000/hmi")
W, H = 384, 240
shots = [
    ("screens/hmi.png", "<b>작업 페이지</b> /hmi", "두 점(좌표·터치) → 대기열 → 작업 시작 · 칼날 방향 · 진행 단계 · 비상정지"),
    ("screens/order1.png", "<b>주문서 ① 주문 넣기</b> /hmi/order", "주문서 만들기(무작위 개수) → 확인"),
    ("screens/order2.png", "<b>주문서 ② 주문서</b>", "주문번호(DB) · 모양별 수량 · 자를 선 · 합계"),
    ("screens/order3.png", "<b>주문서 ③ 기계 작업</b>", "타일 1장씩 목록(모두 대기) · 로봇 상태 · 칼날 방향"),
    ("screens/logs.png", "<b>로그 페이지</b> /hmi/logs", "선 기록 최신순 · 번호·결과로 거르기 · 로그 초기화(백업 먼저)"),
    ("screens/robot.png", "<b>로봇 상태</b> /hmi/robot", "관절 6개 · 칼끝 위치 · 받는 곳별 수신 상태"),
    ("screens/dev.png", "<b>개발자 페이지</b> /analysis (노트북)", "조그(아직 없음) · 시스템: 연결 · 소모품 · 비상정지"),
]
for i, (path, name, desc) in enumerate(shots):
    x = 40 + (i % 4) * (W + 18)
    y = 100 + (i // 4) * (H + 110)
    p.box(f"{name}<br><span style='color:#555;font-size:11px'>{desc}</span>", x, y, W, 50, TEXT)
    p.image(path, x, y + 52, W, H)
x, y = 40 + 3 * (W + 18), 100 + (H + 110)
p.box("<b>화면 이동</b><br>작업 페이지 왼쪽 위 버튼: 로그 페이지 · 로봇 상태 · 주문서<br>다른 화면 왼쪽 위 \"작업 페이지\"로 돌아옴<br><br><b>공통</b><br>· 안내는 가운데 팝업(10초 뒤 닫힘)<br>· 로봇 연결 = 관절값을 1초 안에 받음(버튼 없음, 자동)<br>· 칼날 방향: ↓ = 0°, 값이 끊기면 빈 원<br>· 비상정지는 보조용, 물리 비상정지가 기본",
      x, y + 52, W, H, BOX + NOTE + LEFT + "verticalAlign=top;spacingTop=6;")
p.box("<b>화면 흐름</b>", 40, 820, 300, 30, TEXT)
h = p.box("작업 페이지<br>/hmi", 40, 860, 160, 60)
lg = p.box("로그 페이지", 300, 820 + 20, 140, 44)
rb = p.box("로봇 상태", 300, 900, 140, 44)
od = p.box("주문서", 300, 980, 140, 44)
p.edge(h, lg, both=True); p.edge(h, rb, both=True); p.edge(h, od, both=True, ports="exitX=0.5;exitY=1;entryX=0;entryY=0.5;")
t1 = p.box("① 주문 넣기", 520, 980, 140, 44)
t2 = p.box("② 주문서", 720, 980, 140, 44)
t3 = p.box("③ 기계 작업", 1000, 980, 140, 44)
p.edge(od, t1); p.edge(t1, t2, "확인"); p.edge(t2, t3, "기계 작업 보기")
p.box("②·③ 탭은 첫 \"확인\" 전에는 잠김. 같은 탭에서는 새로고침해도 화면 유지(sessionStorage).", 520, 1040, 500, 40, TEXT)
pages.append(p)

# ───────────── 예외/오류 처리서 ─────────────
p = Page("예외/오류 처리서", "8PZW702ReWzzz5V3_hxV")
title(p, "예외 · 오류 처리서", "상황 → 누가 알아채나 → 시스템이 하는 일 → 화면 · 기록 (2026-12-15 코드 기준)")
rows = [["상황", "알아채는 곳", "시스템이 하는 일", "화면 · 기록", "상태"],
        ["태블릿 ↔ 서버 연결 끊김", "태블릿 (1초마다 /api/status)", "요청 안 보냄", "상태줄 \"서버 연결 끊김\" · \"로봇 상태 모름\"<br>작업 시작: \"서버에 연결하지 못했어요. 작업을 시작하지 않았어요.\"", ON],
        ["로봇 신호 끊김 (관절값 1초 넘게 안 옴)", "웹 서버 (robot_monitor)", "\"로봇 미연결\"로 바꿈", "상태줄 \"로봇 미연결\" · 칼날 방향 빈 원<br>DB 기록(events signal_lost)은 " + NO, ON],
        ["서버에 ROS 환경 없음", "웹 서버", "다른 화면은 그대로 동작", "로봇 상태 화면 빨간 띠 \"ROS 2 환경을 불러오지 못했어요\"", ON],
        ["입력 오류 (타일 밖 · 두 점이 같음 · 선 0개)", "웹 서버 (400)", "저장 · 실행 안 함", "\"N번 선: 두 점이 같아요\" 등 이유를 팝업", ON],
        ["로봇이 이미 움직이는 중에 또 시작", "웹 서버 (409)", "새 스크립트 안 돌림", "\"로봇이 이미 움직이는 중이에요.\"", ON],
        ["이미 실행한 선 · 저장 좌표와 다른 선", "웹 서버 (409 / 400)", "실행 안 함", "\"#N 선은 이미 실행했어요.\" / \"좌표가 저장된 값과 달라요.\"", ON],
        ["로봇 스크립트 없음", "웹 서버 (503)", "실행 안 함 · 묶음 failed", "\"safe_arm 로봇 스크립트를 찾지 못했어요.\"", ON],
        ["스크립트 안전 검사에서 중단<br>(범위·높이 · TCP가 knife_tmp 아님 · 지그 좌표계 이상 · fkin 실패 · 시작점 이동 실패 · 칼이 누움 · J6 한계 · 회전 뒤 1° 넘게 다름 · movel 실패)",
         "line_follow.py (종료 코드 1)", "스크립트가 스스로 멈춤 → 선 failed, 묶음 failed, 남은 선 안 함", "팝업 = 로그 마지막 줄(\"중단: …\") · 그 선은 \"대기\"로 되돌림<br>DB cut_lines.message = \"종료 코드 1: 중단: …\"", ON],
        ["드라이버가 꺼져 있는데 작업 시작", "line_follow.py", "서비스를 계속 기다림 (\"waiting for …\")", "HMI는 \"작업 중\"으로 계속 · 화면 비상정지로 끝낼 수 있음<br>기다리는 시간 제한은 " + NO + " (나중에, 사용자 결정)", ASK],
        ["화면 비상정지", "웹 서버 POST /api/estop", "move_stop(Quick stop) → 스크립트 끝냄(2초 뒤 강제) → move_stop 한 번 더", "\"로봇에 정지 신호를 보냈어요.\" · 선 aborted · events estop_pressed(묶음·선 번호)", ON],
        ["화면 비상정지인데 정지 서비스 없음 / 서버 연결 안 됨", "웹 서버 (503) / 태블릿", "스크립트는 그래도 끝냄", "\"… 물리 비상정지 버튼을 누르세요.\"", ON],
        ["로봇 실행 중 웹 서버 재시작", "웹 서버 (켜질 때)", "\"작업 중\"이던 선 · 묶음을 failed로", "message \"서버 재시작으로 결과 모름\"", ON],
        ["로봇이 움직이는 중 로그 초기화", "웹 서버 (409)", "지우지 않음", "\"로봇이 움직이는 중에는 기록을 지울 수 없어요.\"", ON],
        ["주문 규칙 위반 · 주문 저장 실패", "웹 서버 (400) / 태블릿", "저장 안 함 · ②로 안 넘어감", "\"전체 2~8장이어야 해요.\" / \"서버에 연결하지 못했어요. 주문을 저장하지 않았어요.\"", ON],
        ["재단 중 칼 걸림 · 판에 박힘 · 접촉 못 찾음<br>(옆 힘 40 N · 위 힘 40 N 초과, no_contact)", "로봇 재단 스크립트 (로봇팔 노트북)", "스크립트가 멈춤 · CSV · .log에 남김", "웹으로 넘기기 " + NO + " ((가) HTTP / (나) 파일 읽기 미정)", NO],
        ["로봇 알람 · 로봇 연결 끊김", "ROS /dsr01/error · robot_disconnection", "—", "DB events 기록 " + NO, NO]]
p.box(table(rows, [20, 14, 22, 36, 8]), 40, 90, 1620, 640, TABLEBOX)
pages.append(p)

# ───────────── 위험요소 및 안전대책 ─────────────
p = Page("위험요소 및 안전대책", "2ePLdQREqJXrlnGiYE8Y")
title(p, "위험요소 및 안전대책", "지금 있는 대책과 남은 것 (2026-12-15) · 위험 등급은 아직 정하지 않음")
rows = [["위험요소", "언제", "지금 대책", "남은 것", "상태"],
        ["드라이버가 제어권을 강제로 가져가고 서보를 켬", "드라이버(sodreal) 켤 때", "티칭 펜던트로 수동 조작 중이면 켜지 않음 · 한 컨트롤러에 드라이버는 한 PC에서만", "사람이 지키는 규칙뿐 (코드로 막지 않음)", ON],
        ["웹이 로봇을 움직임 (12-15부터)", "HMI 작업 시작", "한 번에 스크립트 하나만 · 이미 실행한 선 · 좌표 다른 선 거절 · 스크립트 안 안전 검사", "같은 Wi-Fi의 누구나 API를 부를 수 있음 (지금은 신경 안 씀, 사용자 결정)", ON],
        ["정지가 늦거나 안 됨", "비상 상황", "<b>물리 비상정지 버튼이 기본</b> · 화면 비상정지는 보조(move_stop + 스크립트 끝냄, 두 번 정지) · 실패하면 \"물리 비상정지를 누르세요\"", "화면 비상정지 실제 로봇 시험 안 함", ASK],
        ["칼 걸림 · 판에 박힘", "재단 중", "옆 힘 40 N · 위 힘 40 N 넘으면 스크립트가 멈춤", "Wi-Fi가 늦으면 정지도 늦음 → 제어기 안에서 멈추게(drl_script_run) 검토 중 (로봇팔 담당, 시험 전)", ASK],
        ["칼날 방향이 틀린 채 내려감", "선 시작 전 회전", "회전 뒤 목표와 1° 넘게 다르면 내려가지 않음 · J6 ±350° 넘으면 중단 · 칼이 45° 넘게 누우면 중단", "—", ON],
        ["엉뚱한 곳으로 이동", "선 실행", "점이 자재(150 mm) 밖 · 같은 점 · 높이 2 mm 미만이면 중단 · TCP가 knife_tmp가 아니면 중단 · 지그 좌표계 검사 · 끝점 연장 0~최대만", "—", ON],
        ["공중 따라가기 중 충돌", "작업 시작 (지금)", "지그 윗면 5 mm 위 · 시작점 10 mm 앞에서 내려가고 끝점 10 mm 더 감", "지그 주변 물건 · 높이 실제 확인", ASK],
        ["칼 집는 곳 (365.3, −4.3)이 지그 1 타일 영역 안", "칼 집기", "—", "둘 중 하나가 옛 값일 수 있음 → 로봇팔 담당에게 확인", ASK],
        ["드라이버 꺼진 채 작업 시작 → 스크립트가 계속 기다림", "작업 시작", "화면 비상정지로 끝낼 수 있음", "기다리는 시간 제한 (나중에, 사용자 결정)", NO],
        ["별칭 home 실행 → 로봇이 움직임", "드라이버 PC 터미널", "명령 이름만 보고 실행하지 않기", "—", ASK],
        ["칼날에 손이 닿음", "칼 교체 · 타일 올리기", "칼날 커버 설계(STEP) 있음", "장착 여부 · 타일 올리는 사람(미정) 작업 절차", ASK],
        ["실제 재단 · 옮기기(흡착판)", "다음 단계", "—", "웹 연결 전 · 시험 후 이 표에 추가", NO]]
p.box(table(rows, [20, 12, 33, 27, 8]), 40, 90, 1620, 440, TABLEBOX)
p.box(f"<b>상태 보는 법</b><br>{ON} 대책이 코드 · 규칙으로 있음 &nbsp; {ASK} 확인 · 시험 필요 &nbsp; {NO} 아직 없음<br>위험 등급(가능성 × 심각도)은 팀에서 정하지 않아 비워 둠.",
      40, 560, 900, 80, BOX + NOTE + LEFT)
pages.append(p)

xml = f'<mxfile host="app.diagrams.net" pages="{len(pages)}">' + "".join(pg.xml() for pg in pages) + "</mxfile>"
Path(OUT).write_text(xml, encoding="utf-8")
print("ok", len(pages), "pages", len(xml) // 1024, "KB")
