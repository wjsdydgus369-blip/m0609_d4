"""150x150 시험 재단용 값 (값만, def/class 없음). test/cut150.py가 읽는다.
2026-12-16 사용자 지시: 시험용 자재를 자르려고 만드는 것이라 test에 따로 둔다. 배포본(dev/arm)과 팀 웹에는 넘기지 않는다.
logic/positions.py의 자재 원점(폼보드 타일 자리)과 logic/materials.py는 그대로 둔다.

ORIGIN    : 자를 조각의 왼쪽 위 귀 (TP 표시 BASE x, y). 조각은 +X로 SIZE, -Y로 SIZE (사용자 확인 12-16)
SIZE      : 조각 한 변 mm. 화면 좌표 0~SIZE
MATERIALS : 이 자리에서 쓰는 소재. 키와 뜻은 logic/materials.py와 같다. 이름을 따로 둬서 logs/cut_log.db에서 타일 자리 기록과 구분한다
"""
# 재단.jpg (2026-12-16 17:16): BASE [409.58, 13.17, 35.78, 2.25, -179.79, 2.08], 관절 [3.37, 11.54, 103.54, -0.05, 65.14, 3.36]
#   사용자: 150x150을 정밀하게 재단하려고 지그 옆에 만들어 둔 좌표. z 35.78은 쓰지 않는다(높이는 재단할 때 접촉으로 찾는다)
ORIGIN = [409.58, 13.17]
SIZE = 150.0
# 이 자리의 자재 좌표 보정(제안 17-1). 타일 자리(logic/positions.py)와 따로 둔다. 단위·0이면 보정 없음. 값은 test/mat_fit.py --station=cut150 결과를 승인 뒤 넣는다
FIX_A = [[1.0, 0.0], [0.0, 1.0]]
FIX_T = [0.0, 0.0]
# 이 자리의 지그 간섭 구역(이 자리 자재 좌표 [x 최소, x 최대, y 최소, y 최대]). 타일 자리(positions.JIG_KEEPOUT)와 따로 둔다
KEEPOUT = []
CURRENT = "폼보드_150"
MATERIALS = {
    # mat_clear: 마지막 패스를 매트 높이 + 이 값에서 끝낸다. 12-17 사용자: 바닥이 긁혀 0.4 → 0.45, 접촉 찾기를 바꾼 뒤 허공을 그어 → 0 ("그거 빼줘")
    "폼보드_150": {"thick": 5.0, "passes": 2, "cut_vel": 15, "mat_clear": 0.0, "w": SIZE, "h": SIZE},   # 그 밖의 값은 logic/materials.py 폼보드와 같음(12-15 실기)
    # 12-17 사용자: PVC 데코 타일 1.6mm, 쓰리 패스, 마지막 높이는 폼보드와 같이 0.45. 끌기 5mm/s는 PVC 힘 자료가 없어 낮게 잡은 값(미확인)
    "PVC_데코타일_150": {"thick": 1.6, "passes": 3, "cut_vel": 5, "mat_clear": 0.0, "w": SIZE, "h": SIZE},
}
