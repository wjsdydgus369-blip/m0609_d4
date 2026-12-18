"""자동 공정 계획: 인자 검사 · 빠진 좌표 · 단계 목록 만들기 (2026-12-18 auto_process.py 모듈화).
로봇에 요청을 보내지 않는다(조각 집는 점의 베이스 좌표만 받은 mat_to_base로 바꾼다).

단계 = (종류, 이름, 값...) 튜플
  ("tcp",   이름, TCP 이름)                         TCP·공구 무게 바꾸기 (수동 모드에서)
  ("tool",  이름, 보관 자리 posx, DO, [거치는 점])   툴 체인지: DO_OPEN = 내려놓기, DO_CLOSE = 집기
  ("grip",  이름, material_grip.py 경로)             세워 둔 자재 집어 Ry 기울여 지그에 놓고 홈 (따로 실행)
  ("cut",   이름, [x1, y1, x2, y2(, line_id)])       line_cut.py 실행
  ("touch", 이름, 베이스 x, y, 기다리는 초, 옵션)    힘을 보며 내려 닿고 기다린 뒤 올림 (조각 집기·놓기, 공구 자리 확인)
  ("home",  이름, 관절 6개)                          공중으로 올린 뒤 관절 이동으로 홈"""
import os

import materials
from auto_faults import Stop
from params import AUTO_PLUNGE as AUTO_PLUNGE_DEFAULT
from params import (CUT_VEL_RANGE, TCP_NAME, PAD_TCP_NAME, DO_CLOSE, DO_OPEN, END_TOOL, SUPPLY_ABOVE, APPROACH_ABOVE, PAD_SURFACE_Z,
                    PAD_HOLD_S, PLACE_STACK_HOLD_S)
from positions import TOOL_KNIFE_STORE, TOOL_PAD_STORE, KEEP_PLACE_XY, DISCARD_PLACE_XY, AUTO_LINES, MATERIAL, PAD_STORE_SIDE, HOME_POSJ, MATERIAL_PICK_TOP


def options(argv):
    """명령줄 → 설정 dict. 잘못되면 Stop (움직이기 전, 종료 1). 사용법 출력이 필요하면 Stop(None)"""
    OPT = {a[2:].split("=", 1)[0]: (a.split("=", 1)[1] if "=" in a else "") for a in argv[1:] if a.startswith("--")}
    MAT_NAME = OPT.get("material", materials.CURRENT)
    if MAT_NAME not in materials.MATERIALS:
        raise Stop(f"중단: 소재 '{MAT_NAME}'가 materials.py에 없음")
    MAT_W, MAT_H = materials.MATERIALS[MAT_NAME].get("w", MATERIAL), materials.MATERIALS[MAT_NAME].get("h", MATERIAL)
    try:
        LINES = [[float(v) for v in s.split(",")] for s in OPT.get("lines", "").split(";") if s.strip()]
    except ValueError:
        raise Stop(None)
    PROBE = "probe-knife" in OPT            # 커터칼 집는 자리 확인: 빈 손으로 찍은 좌표까지 힘을 보며 내려가 그 자리에 멈춰 둔다(그리퍼는 건드리지 않음)
    PUT_ONLY = "put-tool" in OPT            # 쥔 공구를 제자리에 놓기만(사용자 12-17): 다른 공구는 집지 않는다
    GRAB_KNIFE = "grab-knife" in OPT        # 커터칼 집기만(사용자 12-17 19:4x "나이프 집기 코드 실행"): 빈 손 → 커터칼 TCP → 보관 자리에서 집기
    CHANGE_ONLY = "change" in OPT or PROBE or PUT_ONLY or GRAB_KNIFE
    if not LINES and not CHANGE_ONLY:   # 선을 안 주면 고정 선(positions.AUTO_LINES, 사용자 12-17)
        LINES = [list(map(float, l)) for l in AUTO_LINES]
    SUPPLY = not CHANGE_ONLY and "no-supply" not in OPT
    AUTO_PLUNGE = AUTO_PLUNGE_DEFAULT or "auto-plunge" in OPT   # 지그에 걸리는 선을 양쪽 수직 내리기로 자름(12-18 옮김, 기본 params.AUTO_PLUNGE). --no-auto-plunge면 끔
    if "no-auto-plunge" in OPT:
        AUTO_PLUNGE = False
    CUT_VEL_OPT = []                        # --cut-vel: 움직이기 전에 범위를 보고 line_cut.py에 그대로 넘긴다(12-18)
    if "cut-vel" in OPT:
        try:
            _v = float(OPT["cut-vel"])
        except ValueError:
            raise Stop(f"중단: --cut-vel={OPT['cut-vel']}가 숫자가 아님")
        if not CUT_VEL_RANGE[0] <= _v <= CUT_VEL_RANGE[1]:
            raise Stop(f"중단: 끌기 속도 {_v:g}mm/s가 {CUT_VEL_RANGE[0]:g}~{CUT_VEL_RANGE[1]:g} 밖(params.CUT_VEL_RANGE)")
        CUT_VEL_OPT = [f"--cut-vel={_v:g}"]
    if (not LINES and not CHANGE_ONLY) or any(len(l) not in (4, 5) for l in LINES):
        raise Stop("중단: --lines는 선마다 x1,y1,x2,y2[,line_id]")
    if any(not (0 <= v <= W) for l in LINES for v, W in zip(l[:4], (MAT_W, MAT_H, MAT_W, MAT_H))):
        raise Stop(f"중단: 선 좌표가 자재({MAT_W:g}x{MAT_H:g}) 밖")
    return dict(OPT=OPT, MAT_NAME=MAT_NAME, MAT_W=MAT_W, MAT_H=MAT_H, LINES=LINES, PROBE=PROBE, PUT_ONLY=PUT_ONLY,
                GRAB_KNIFE=GRAB_KNIFE, CHANGE_ONLY=CHANGE_ONLY, SUPPLY=SUPPLY, CUT_VEL_OPT=CUT_VEL_OPT, AUTO_PLUNGE=AUTO_PLUNGE)


def jig_plan(cfg):
    """지그 간섭 분기 (팀원 7ea7fbd, 시연 묶음 12-17에서 옮김 12-18, 사용자 "지그 간섭 일어나면 분기 나누는 코드 실제 동작에 반영"):
    선마다 jig_check.decide → normal(그대로) | plunge(양쪽 수직 내리기, line_cut에 --auto-plunge를 넘김) | blocked(너무 짧아 못 자름 → 움직이기 전 중단).
    양쪽 수직 내리기 선은 같은 묶음 앞 선의 매트 높이를 다시 써야 하므로(폼보드는 칼로 윗면을 안 찾음) 첫 선은 지그에 안 걸리는 선으로 바꾼다.
    cfg["LINES"] 순서를 그 자리에서 바꾼다. 할 수 없으면 Stop"""
    import jig_check
    from positions import OVERRUN
    LINES, OPT, CHANGE_ONLY, AUTO_PLUNGE = cfg["LINES"], cfg["OPT"], cfg["CHANGE_ONLY"], cfg["AUTO_PLUNGE"]
    _dec = [jig_check.decide(l[0], -l[1], l[2], -l[3], OVERRUN, OVERRUN) for l in LINES]
    if AUTO_PLUNGE and LINES and not CHANGE_ONLY and _dec[0] == "plunge" and not materials.MATERIALS[cfg["MAT_NAME"]].get("top_contact") and "mat-z" not in OPT:
        if "normal" not in _dec:
            raise Stop(f"중단: 모든 선이 지그에 걸려 매트 높이를 먼저 찾을 선이 없음 ({cfg['MAT_NAME']}은 칼로 윗면을 찾지 않음) → 지그에 안 걸리는 선을 하나 넣거나 --mat-z")
        _i = _dec.index("normal")
        LINES.insert(0, LINES.pop(_i)); _dec.insert(0, _dec.pop(_i))
        print(f"  첫 선을 {_i + 1}번째 선으로 바꿈: 양쪽 수직 내리기 선은 앞 선의 매트 높이를 다시 써야 해서")
    for l, _jd in zip(LINES, _dec):
        if _jd != "normal":
            print(f"  선 ({l[0]:g},{l[1]:g})→({l[2]:g},{l[3]:g}): 지그 간섭 → " + ("양쪽 수직 내리기(--plunge)로 자름" if _jd == "plunge" else "너무 짧아 자를 수 없음"))
    if not CHANGE_ONLY and not AUTO_PLUNGE and "plunge" in _dec:
        raise Stop("중단: 지그에 걸리는 선이 있음 (움직이지 않음). 양쪽 수직 내리기로 자르려면 --auto-plunge 또는 params.AUTO_PLUNGE = True")
    if not CHANGE_ONLY and "blocked" in _dec:
        raise Stop("중단: 지그에 걸리고 양쪽 수직 내리기에도 짧은 선이 있음 (움직이지 않음)")


def title(cfg, PIECES, KEEP):
    """첫 줄: 무엇을 하는지"""
    if cfg["GRAB_KNIFE"]:
        return "커터칼 집기만"
    if cfg["PUT_ONLY"]:
        return "쥔 공구 제자리에 놓기만"
    if cfg["PROBE"]:
        return "커터칼 집는 자리 확인"
    if cfg["CHANGE_ONLY"]:
        return "공구 바꾸기만"
    return f"자동 공정: 소재 {cfg['MAT_NAME']}, 선 {len(cfg['LINES'])}개 → 조각 {len(PIECES)}개 (집을 것 {len(KEEP)}, 부스러기 {len(PIECES) - len(KEEP)})"


def missing(cfg):
    """positions.py에 없는 좌표 이름 목록 (공구만 바꿀 때는 조각·자재 자리, 자재를 사람이 올릴 때는 자재 집기 자리를 보지 않음)"""
    CHANGE_ONLY, SUPPLY = cfg["CHANGE_ONLY"], cfg["SUPPLY"]
    return [n for n, v in (("TOOL_KNIFE_STORE(커터칼 보관)", TOOL_KNIFE_STORE), ("TOOL_PAD_STORE(흡착 그리퍼 보관)", TOOL_PAD_STORE),
                           ("KEEP_PLACE_XY(쓸 부분 자리)", KEEP_PLACE_XY), ("MATERIAL_PICK_TOP(자재 집기)", MATERIAL_PICK_TOP))
            if v is None and not (CHANGE_ONLY and ("KEEP" in n or "MATERIAL_PICK" in n)) and not (not SUPPLY and "MATERIAL_PICK" in n)]


def tool_stores(cfg):
    """공구 보관 자리 (커터칼, 흡착 그리퍼). --tool-air=mm (12-18 사용자 "공중 100mm에서 테스트"): z를 그만큼 올려 같은 경로를 공중에서 돈다
    (그리퍼는 공중에서 열고 닫음). 공구 단계만 도는 옵션에서만"""
    OPT = cfg["OPT"]
    knife, pad = TOOL_KNIFE_STORE, TOOL_PAD_STORE
    TOOL_AIR = float(OPT["tool-air"]) if OPT.get("tool-air") else 0.0
    if TOOL_AIR:
        if not cfg["CHANGE_ONLY"] or not 0.0 < TOOL_AIR <= 200.0:
            raise Stop("중단: --tool-air는 0 초과 200 이하, --change·--put-tool·--grab-knife와만 같이 씀")
        knife = list(knife[:2]) + [knife[2] + TOOL_AIR] + list(knife[3:])
        pad = list(pad[:2]) + [pad[2] + TOOL_AIR] + list(pad[3:])
        print(f"공중 시험: 공구 보관 자리 z를 {TOOL_AIR:g}mm 올림 → 커터칼 z {knife[2]:.2f}, 흡착 그리퍼 z {pad[2]:.2f}", flush=True)
    return knife, pad


def steps(cfg, HOLD, KEEP, jig, mat_to_base, grip_script, knife_store, pad_store):
    """단계 목록. HOLD = 쥔 공구("knife"/"pad"/"none"), mat_to_base = frame.mat_to_base. 할 수 없는 조합이면 Stop"""
    CHANGE_ONLY, LINES = cfg["CHANGE_ONLY"], cfg["LINES"]
    STEPS = []
    CHANGE = {"knife": [("tcp", "커터칼 TCP", TCP_NAME), ("tool", "커터칼 보관", knife_store, DO_OPEN),
                        ("tcp", "흡착 그리퍼 TCP", PAD_TCP_NAME), ("tool", "흡착 그리퍼 집기", pad_store, DO_CLOSE, PAD_STORE_SIDE)],
              "pad": [("tcp", "흡착 그리퍼 TCP", PAD_TCP_NAME), ("tool", "흡착 그리퍼 보관", pad_store, DO_OPEN, PAD_STORE_SIDE),
                      ("tcp", "커터칼 TCP", TCP_NAME), ("tool", "커터칼 집기", knife_store, DO_CLOSE)]}
    # 쥔 공구 → 다른 공구. 보관 자리는 그 자리 공구의 TCP로 찍은 좌표라 그 TCP로 바꾼 뒤 간다(빈 그리퍼로 집으러 갈 때도 같은 플랜지 위치)
    GRAB = {"pad": CHANGE["knife"][2:], "knife": CHANGE["pad"][2:]}   # 빈 손 → 그 공구 집기: TCP를 그 공구로 바꾸고 보관 자리에서 닫는다
    if cfg["PROBE"]:   # 흡착 그리퍼를 쥐고 있으면 먼저 내려놓고, 빈 손으로 커터칼 TCP → 찍은 좌표까지 힘을 보며 내려가 멈춰 둔다
        if HOLD == "knife":
            raise Stop("중단: 커터칼을 쥐고 있어 집는 자리를 확인할 수 없음")
        STEPS += (CHANGE["pad"][:2] if HOLD == "pad" else []) + [("tcp", "커터칼 TCP", TCP_NAME),
                  ("touch", "커터칼 집는 자리 확인", knife_store[0], knife_store[1], 0.0,
                   {"ori": knife_store[3:], "surf": knife_store[2], "start": APPROACH_ABOVE, "floor": knife_store[2], "touch_ok": False, "stay": True})]
    elif cfg["PUT_ONLY"]:
        if HOLD == "none":
            raise Stop("중단: 쥔 공구가 없어 놓을 것이 없음")
        STEPS += CHANGE[HOLD][:2]   # 그 공구의 TCP → 보관 자리에 놓기(열기)
    elif cfg["GRAB_KNIFE"]:   # 빈 손 → 커터칼 TCP → 보관 자리 위 50mm → 그리퍼 열기 → 내림 → 닫기 → 올림 (자동 공정의 "커터칼 집기" 단계 그대로)
        if HOLD != "none":
            raise Stop(f"중단: 이미 공구를 쥐고 있음({HOLD}) → 커터칼 집기만은 빈 손에서")
        STEPS += GRAB["knife"]
    elif CHANGE_ONLY:
        STEPS += GRAB["pad"] if HOLD == "none" else CHANGE[HOLD]   # 빈 손이면 흡착 그리퍼를 집는다(자동 공정의 첫 공구)
    if cfg["SUPPLY"]:   # 자재 집어 지그에 놓기(사용자 12-18 "흡착 그리퍼로 집어 옮기던 것을 집어서 옮기는 것으로 대체"): 빈 손이어야 하므로 쥔 공구를 먼저 내려놓는다
        STEPS += CHANGE[HOLD][:2] if HOLD != "none" else []
        STEPS += [("grip", "자재 집어 지그에 놓기", grip_script)]   # 12-18 실제 로봇에서 확인한 시험 코드 그대로 (집기 → Ry 기울여 놓기 → 홈)
        STEPS += GRAB["knife"]
    elif not CHANGE_ONLY:   # 자재를 사람이 올려 둠 → 커터칼이 있어야 함
        STEPS += GRAB["knife"] if HOLD == "none" else CHANGE["pad"] if HOLD == "pad" else []
    STEPS += [] if CHANGE_ONLY else [("cut", f"절단 {k + 1}/{len(LINES)}", l) for k, l in enumerate(LINES)]
    if KEEP and not CHANGE_ONLY:
        STEPS += CHANGE["knife"]
        for k, (px, py, kind, area, clr, jig_len) in enumerate(KEEP):
            bp = mat_to_base(jig, px, -py, 0.0)   # 화면 → 자재(y 부호) → 베이스
            dst = KEEP_PLACE_XY if kind == "keep" else DISCARD_PLACE_XY
            STEPS += [("touch", f"옮기기 {k + 1}/{len(KEEP)} 집기", bp[0], bp[1], PAD_HOLD_S, {"surf": PAD_SURFACE_Z, "start": SUPPLY_ABOVE}),
                      ("touch", f"옮기기 {k + 1}/{len(KEEP)} 놓기({'쓸' if kind == 'keep' else '버릴'} 부분)", dst[0], dst[1], PLACE_STACK_HOLD_S,
                       {"surf": PAD_SURFACE_Z, "start": APPROACH_ABOVE, "stack": "keep" if kind == "keep" else "discard"})]   # 놓는 자리는 조각이 쌓이므로 50mm 위부터 접촉 찾기
        if END_TOOL == "knife":
            STEPS += CHANGE["pad"]
        elif END_TOOL == "none":
            STEPS += CHANGE["pad"][:2]   # 흡착 그리퍼 TCP → 보관 자리에 내려놓기(순응 제어) → 빈 손
    elif not CHANGE_ONLY and END_TOOL == "pad":
        STEPS += CHANGE["knife"]
    elif not CHANGE_ONLY and END_TOOL == "none":
        STEPS += CHANGE["knife"][:2]     # 옮길 조각이 없으면 커터칼을 내려놓는다
    if not CHANGE_ONLY and END_TOOL == "none":   # 공구 정리 뒤 홈으로 (사용자 12-17 18:1x)
        STEPS += [("home", "홈으로", list(HOME_POSJ))]
    return STEPS
