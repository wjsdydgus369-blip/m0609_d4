"""패스 하나: 자재 밖에서 깊이 zk로 내리고, 연장 끝점까지 끈다(amovel + 힘 감시, 한계·킥백이면 move_stop).
킥백 감지(보조 안전 기능, params.KICKBACK): 수평 힘이 갑자기 바뀌거나(변화율 >= KICK_DFDT) 진행 반대 방향으로 KICK_BACK 넘게 밀리면 결과 "kickback".
DSR_ROBOT2를 불러오므로 DR_init.__dsr__node를 정한 뒤 import 한다."""
import math
import time
from DSR_ROBOT2 import (get_current_posx, get_tool_force, change_operation_speed, movel, amovel, check_motion,
                        wait, get_robot_state, DR_BASE)
from DR_common2 import posx
from params import (LIFT, SIDE_LIMIT, Z_LIMIT, MOVE_SPEED, CUT_OP_SPEED, MOVE_VEL, MOVE_ACC, DOWN_VEL, DOWN_ACC, END_TOL,
                    KICKBACK, KICK_DFDT, KICK_DT_MIN, KICK_BACK, GUARD_PASS_RESUME)
import dsr_guard
import frame
import record
import safety


import os
FORCE_PAUSE = True      # 12-19: 끌기 중 힘 한계(수평·수직)면 끝내지 않고 칼을 들고 정지 → 재개하면 그 자리에서 이어 끎. False면 예전처럼 그 선을 끝냄
FORCE_PAUSE_MAX = 3     # 한 패스에서 이만큼 걸리면 더 기다리지 않고 끝냄
PAUSE_FLAG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "logs", "pause.flag")   # 12-19 웹 정지 버튼(재개 = 파일 지움)
LAST = []   # 마지막 패스의 (끈 거리 mm, 진행 방향 힘 N) — line_cut이 RLS 계산에 쓴다 (2026-12-17)


def depth(zc, k, passes, thick, mat_clear):
    """k번째 패스 깊이(지그 z). 마지막 패스 = 매트 높이 + mat_clear, 그 위를 passes로 고르게 나눈다"""
    return zc + mat_clear + (thick - mat_clear) * (passes - k) / passes


def run(jig, k, passes, zk, zt, path, ori, cut_vel, target_len, w, t0, here=False, lift=None):
    """k번째 패스. path = (시작 x, y, 연장 끝 x, y) 자재 좌표, zt = 자재 윗면 지그 z.
    here=True: 이어 자르기 — 칼이 이미 이 패스 깊이로 선 위에 꽂혀 있다 → 시작점으로 가지 않고 지금 자리에서 연장 끝점까지 끈다
    → (결과("ok" 또는 중단 이유), 멈춘 곳 높이 - 목표 깊이 mm. 끌기 전에 끝났으면 None)"""
    xs, ys, xe, ye = path
    tk = time.monotonic()
    bs = frame.mat_to_base(jig, xs, ys, zk)   # 이번 패스 시작 (자재 밖, 깊이 zk)
    bc = frame.mat_to_base(jig, xe, ye, zk)   # 이번 패스 끝 (연장 끝점, 깊이 zk)
    change_operation_speed(MOVE_SPEED)
    r = 0
    if here:
        pass
    elif k > 1:   # 앞 패스 끝에서 올라온 뒤 공중으로 시작 위치 위로 돌아옴 (칼날 회전 없음)
        bu = frame.mat_to_base(jig, xs, ys, zt + LIFT)
        r = movel(posx([bu[0], bu[1], bu[2]] + ori), vel=MOVE_VEL, acc=MOVE_ACC, ref=DR_BASE)
    if r == 0 and not here:
        r = movel(posx([bs[0], bs[1], bs[2]] + ori), vel=DOWN_VEL, acc=DOWN_ACC, ref=DR_BASE)   # 자재 밖에서 이번 깊이로
    if r != 0:
        return f"pass{k}_move_{r}", None
    change_operation_speed(CUT_OP_SPEED)
    pc0, _ = get_current_posx(DR_BASE)
    ux, uy = bc[0] - pc0[0], bc[1] - pc0[1]
    un = math.hypot(ux, uy)
    ux, uy = ux / un, uy / un   # 베이스 기준 진행 방향 단위벡터 (힘 나누기용)
    fal = []
    LAST.clear()
    fmax = [0.0, 0.0, 0.0]
    result = "ok"
    tp, fap, fsp, smax, seen = None, 0.0, 0.0, 0.0, False   # 킥백 감지용: 앞 줄 시각·진행 힘·옆 힘, 가장 멀리 간 거리 mm, 이번 패스에서 알렸는지
    resumed = 0
    forced, forced_n = None, 0   # 힘 한계로 세움: (이유, 수평 힘, |fz|)
    paused = False   # 12-19 사용자 "선 긋는 도중 바로 정지": 끄는 중 정지를 누르면 그 자리에서 세우고(칼은 자국 안, 같은 깊이) 재개하면 그 자리에서 이어 끈다
    while True:   # 12-18 "무조건 움직이게": 감시 읽기 답이 끊겨 dsr_guard가 칼을 세웠으면 답이 돌아온 뒤 그 자리에서 연장 끝점까지 이어 끈다
      amovel(posx([bc[0], bc[1], bc[2]] + ori), vel=cut_vel, acc=cut_vel * 4, ref=DR_BASE)
      wait(0.05)
      while check_motion() != 0:
          p, _ = get_current_posx(DR_BASE)
          fo = get_tool_force(DR_BASE)
          fa, fs = fo[0] * ux + fo[1] * uy, -fo[0] * uy + fo[1] * ux   # 진행 방향 성분(+ = 진행 방향), 옆 성분
          fal.append(fa)
          LAST.append(((p[0] - pc0[0]) * ux + (p[1] - pc0[1]) * uy, fa))
          tn = time.monotonic()   # 킥백 감지(계산만, 로봇 호출 없음): 수평 힘 변화율 N/s, 진행 방향으로 간 거리 mm
          s = (p[0] - pc0[0]) * ux + (p[1] - pc0[1]) * uy
          rate = math.hypot(fa - fap, fs - fsp) / max(tn - tp, KICK_DT_MIN) if tp is not None else 0.0
          kick = KICKBACK != "off" and (rate >= KICK_DFDT or smax - s >= KICK_BACK)
          if kick and not seen:
              seen = True
              print(f"KICKBACK 패스 {k}: 수평 힘 변화율 {rate:.0f}N/s (기준 {KICK_DFDT:g}), 뒤로 밀림 {max(smax - s, 0.0):.2f}mm (기준 {KICK_BACK:g}), "
                    f"힘 진행·옆 {fap:.1f}·{fsp:.1f} → {fa:.1f}·{fs:.1f}N, {'정지' if KICKBACK == 'stop' else '기록만'}")
          record.row(w, "cut", t0, p, fo, round(fa, 3), round(fs, 3), event="kick_watch" if kick and KICKBACK == "log" else "", k=k)
          fmax = [max(fmax[0], abs(fa)), max(fmax[1], abs(fs)), max(fmax[2], abs(fo[2]))]
          if kick and KICKBACK == "stop":
              result = "kickback"
          elif math.hypot(fo[0], fo[1]) >= SIDE_LIMIT:   # 수평 힘 크기 (대각선이면 축별 검사는 약 56N까지 못 잡음)
              result = "side_force_limit"
          elif abs(fo[2]) >= Z_LIMIT:   # 12-18: 방금 읽은 힘으로 판정(전 check_force_condition 요청 하나 더 → 감시 한 바퀴 요청 4→3개, 드라이버 부하 25% 줄임)
              result = "z_force_limit"
          tp, fap, fsp, smax = tn, fa, fs, max(smax, s)
          if result in ("side_force_limit", "z_force_limit") and FORCE_PAUSE:
              # 12-19 사용자 "불순물이나 강한 막대에 걸리면 멈추고 다시 재개": 힘 한계면 끝내지 않고 세운 뒤 칼을 들고 정지 상태로 기다린다(킥백은 그대로 끝냄)
              if not safety.quick_stop():
                  return "stop_failed", None
              forced = (result, round(math.hypot(fo[0], fo[1]), 1), round(abs(fo[2]), 1))
              result = "ok"
              break
          if result == "ok" and os.path.exists(PAUSE_FLAG):
              if not safety.quick_stop():
                  return "stop_failed", None
              paused = True
              break
          if result != "ok":
              if not safety.quick_stop():
                  return "stop_failed", None   # 정지 실패: 기다리지 않고 바로 끝낸다
              break
      while check_motion() != 0:
          wait(0.01)
      p, _ = get_current_posx(DR_BASE)
      q = frame.base_to_mat(jig, p)
      if forced:
          why, f_side, f_z = forced
          forced = None
          if forced_n >= FORCE_PAUSE_MAX:
              print(f"  힘 한계 {why}가 이 패스에서 {forced_n}번째 → 더 기다리지 않고 끝냄", flush=True)
              result = why
              break
          forced_n += 1
          change_operation_speed(MOVE_SPEED)
          import params as _pm
          bl = frame.mat_to_base(jig, q[0], q[1], zt + LIFT)
          r = movel(posx([bl[0], bl[1], bl[2]] + ori), vel=_pm.EXIT_VEL, acc=_pm.EXIT_ACC, ref=DR_BASE)   # 곧게 위로 천천히
          if r != 0:
              result = f"force_pause_lift_{r}"
              break
          with open(PAUSE_FLAG, "w") as pf:
              pf.write('{"why": "%s"}' % why)
          print(f"PAUSE_REASON 힘 한계({'수평' if why == 'side_force_limit' else '수직'} {f_side if why == 'side_force_limit' else f_z}N): 칼이 단단한 것에 걸림 → 칼을 들고 멈춤. 걸린 것을 치운 뒤 재개를 누르세요", flush=True)
          print(f"STAGE 일시정지: 패스 {k} 자재 {[round(v, 2) for v in q[:2]]}에서 힘 한계 → 칼 들고 재개를 기다림", flush=True)
          _t = time.monotonic()
          while os.path.exists(PAUSE_FLAG):
              time.sleep(0.3)
          st = get_robot_state()
          if st != 1:
              print(f"  재개 못 함: 로봇 상태 {st} (대기 상태 아님)", flush=True)
              result = why
              break
          from positions import TURN_PLUNGE_VEL as _pv
          bd = frame.mat_to_base(jig, q[0], q[1], zk)
          print(f"STAGE 재개: 패스 {k} 멈춘 자리에서 깊이 {zk:.2f}까지 {_pv:g}mm/s로 곧게 내린 뒤 이어 끎 ({time.monotonic() - _t:.0f}초 멈춤)", flush=True)
          r = movel(posx([bd[0], bd[1], bd[2]] + ori), vel=_pv, acc=_pv * 4, ref=DR_BASE)
          if r != 0:
              result = f"force_pause_down_{r}"
              break
          tp = None
          change_operation_speed(CUT_OP_SPEED)
          continue
      if paused:
          paused = False
          print(f"STAGE 일시정지: 패스 {k} 끄는 중 자재 {[round(v, 2) for v in q[:2]]}에서 멈춤(칼은 자국 안) → 재개를 기다림", flush=True)
          _t = time.monotonic()
          while os.path.exists(PAUSE_FLAG):
              time.sleep(0.3)
          st = get_robot_state()
          if st != 1:
              print(f"  재개 못 함: 로봇 상태 {st} (대기 상태 아님)", flush=True)
              result = "stopped_early"
              break
          print(f"STAGE 재개: 패스 {k} 그 자리에서 연장 끝점까지 이어 끎 ({time.monotonic() - _t:.0f}초 멈춤)", flush=True)
          tp = None   # 멈춘 동안의 시간 차로 킥백 변화율을 계산하지 않게
          change_operation_speed(CUT_OP_SPEED)
          continue
      if result == "ok" and math.hypot(q[0] - xe, q[1] - ye) > END_TOL and dsr_guard.take_interrupted() \
              and resumed < GUARD_PASS_RESUME and get_robot_state() == 1:
          resumed += 1
          print(f"  패스 {k}: 드라이버 답이 끊겨 세운 자리 자재 {[round(v, 2) for v in q[:2]]}에서 이어 끎 ({resumed}/{GUARD_PASS_RESUME})", flush=True)
          continue
      break
    if result == "ok" and math.hypot(q[0] - xe, q[1] - ye) > END_TOL:   # 연장 끝점 전에 멈춤 = 밖에서 멈춤(웹 비상정지 등)
        result = "stopped_early"
    record.row(w, "cut", t0, p, get_tool_force(DR_BASE), event="cut_end" if result == "ok" else result, k=k)
    print(f"STAGE 패스 {k}/{passes}: {result}, 지그 z {zk:.2f} (윗면에서 {zt - zk:.2f}mm), 끈 거리 {math.dist(pc0[:3], p[:3]):.2f}mm (목표 {target_len:.2f}), 도착 자재 {[round(v, 2) for v in q]}, 연장 끝점과 차이 {math.hypot(q[0] - xe, q[1] - ye):.2f}mm, 진행 방향 힘 평균 {(sum(fal) / len(fal) if fal else 0):.1f} 최대 |{fmax[0]:.1f}|, 옆 최대 |{fmax[1]:.1f}|, |fz| 최대 {fmax[2]:.1f} N, {time.monotonic() - tk:.1f}초")
    if result == "ok" and (k % passes != 0 if lift is None else lift):   # lift: 12-18 돌린 패스 수가 다를 때 직접 정함   # 끝점에서 바로 위로 (반대편 패스 k = passes + 1 … 2 × passes도 마지막 빼고 올린다.
        #                                   12-18 전 k < passes: 반대편 패스가 칼을 안 들고 다음 시작점으로 거꾸로 끌림)
        change_operation_speed(MOVE_SPEED)
        be = frame.mat_to_base(jig, xe, ye, zt + LIFT)
        import params as _pm   # 12-18: 칼을 자재에서 뺄 때는 천천히(판이 들리지 않게)
        r = movel(posx([be[0], be[1], be[2]] + ori), vel=_pm.EXIT_VEL, acc=_pm.EXIT_ACC, ref=DR_BASE)
        if r != 0:
            result = f"pass{k}_lift_{r}"
    return result, q[2] - zk
