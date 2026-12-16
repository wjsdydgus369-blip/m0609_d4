"""line_cut 공통 값 (값만, def/class 없음). 소재마다 바뀌는 값은 materials.py, 위치·좌표계 값은 positions.py."""
TCP_NAME = "knife_tmp_legacy"          # TP에서 선택돼 있어야 하는 TCP (2026-12-16 케이블 타이로 묶은 커터 날 기준 새 TCP, 이전 "knife_tmp")
LIFT = 5.0                             # 패스 사이 자재 윗면 위로 올리는 높이 mm
H = 0.0                                # 지그 좌표 z 0 = 지그 윗면(JIG_Z) = 자재 윗면(가정). 하강 전 계산용
APPROACH_H = 12.0                      # 이 높이(지그 z)까지는 빠르게, 그 아래는 접촉을 찾으며 천천히
MAX_DESCENT = 20.0                     # APPROACH_H에서 최대 이만큼 내려간다 mm → 지그 z -8까지
APPROACH_VEL = 10                      # 접촉 찾기 속도 mm/s (OP_SPEED가 곱해짐 → 3.5mm/s)
CONTACT_N = 8.0                        # |Fz|가 이 값 N 이상이면 접촉
HINT_ABOVE = 12.0                      # 매트 높이를 다시 쓸 때 빠르게 내려오는 높이 = 매트 + 이만큼 (그 아래는 힘을 보며 내림)
HINT_DOWN_VEL = 15                     # 매트 높이를 다시 쓸 때 1패스 깊이까지 내리는 속도 mm/s (힘 감시)
SIDE_LIMIT, Z_LIMIT = 40.0, 40.0       # 끌기 중 힘 한계 N (수평 크기, Z)
DR_QSTOP = 1                           # MoveStop stop_mode: Quick stop
AIR_Z = 140.0                          # 공중 이동 높이 (베이스 z mm)
MOVE_SPEED, OP_SPEED = 100, 35         # 속도 비율 %: 공중 이동 100, 접촉 찾기 35
CUT_OP_SPEED = 100                     # 속도 비율 %: 끌기
MOVE_VEL, MOVE_ACC = [100, 60], [200, 120]   # 공중 이동 [직선 mm/s, 회전 deg/s], 가속 [mm/s2, deg/s2]
DOWN_VEL, DOWN_ACC = 15, 30            # 패스 시작 깊이로 내려갈 때만 mm/s (자재 밖 매트 바로 위라 느리게)
J6_LIMIT = 350.0                       # M0609 6축 ±360 (미확인) 보다 10도 안쪽
HOME_J = [0.0, 0.0, 90.0, 0.0, 90.0, 0.0]   # 칼날 방향 0도 기준 관절 (팀원 blade_direction.py HOME_DEG와 같음)
MIN_DOWN = 0.7                         # 공구 z축 아래 성분 −cos(b) 최소 (팀원 MIN_DOWNWARD와 같음)
ROT_TOL = 1.0                          # 회전 뒤 칼날 방향 허용 오차 도
TOP_TOL = 1.2                          # --top-contact: 닿은 높이와 예상 윗면 높이의 허용 차이 mm (12-16 실측: 매트는 판 윗면보다 약 2mm 낮게 잡힘 → 매트에 닿으면 걸러짐)
END_TOL = 1.0                          # 목표 도착 허용 오차 mm. 넘으면 밖에서 멈춘 것으로 본다(정상 패스 끝점 차이 0.03~0.11, 12-15 기록)
DEPTH_TOL = 0.3                        # 관통 판정(THROUGH): 마지막 패스 끝 높이와 목표 깊이의 허용 차이 mm (12-16 기록 9패스: 끝 높이 차이 0.01~0.05, 끄는 중 최대 0.22)
STOP_TRIES, STOP_WAIT = 3, 1.0         # move_stop 시도 횟수, 한 번 응답 기다리는 초
