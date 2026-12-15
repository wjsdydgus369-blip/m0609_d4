"""소재별 재단 값 (값만, def/class 없음). line_cut.py가 실행할 때마다 읽는다 → 바꾸면 다음 선부터 적용(웹 서버 재시작 필요 없음).

CURRENT: 지금 자르는 소재 이름. HMI에서 소재를 고르기 전까지는 여기서 바꾼다.
  thick     : 소재 두께 mm (패스 깊이 계산)
  passes    : 패스 수 (같은 방향, 매번 더 깊게)
  cut_vel   : 끌기 속도 mm/s (line_cut.CUT_OP_SPEED %가 곱해짐)
  mat_clear : 마지막 패스를 매트 접촉 높이보다 이만큼 위에서 끈다 mm
값 근거: 폼보드 = 2026-12-15 실기(2패스, 15mm/s, 0.4mm 띄움, 전체 36.4초). 나머지 소재는 12-16 시험으로 채운다.
"""
CURRENT = "폼보드"

MATERIALS = {
    "폼보드": {"thick": 5.0, "passes": 2, "cut_vel": 15, "mat_clear": 0.4},
}
