"""자동 공정 예외 처리 규칙 한 곳 (2026-12-18 auto_process.py 모듈화). 로봇에 요청을 보내지 않는 판단만 모았다.

종료 코드 (auto_process.py)
  0 = 끝, 건너뛴 단계 없음
  1 = 움직이기 전 중단 (인자 · 좌표 없음 · 대기 상태 아님 · 쥔 공구 모름 · 지그 좌표계 실패)
  2 = 움직이는 중 중단 (공구 · TCP · 홈 단계 실패, 올리기 실패) 또는 끝까지 갔지만 건너뛴 단계 있음
  4 = 정지 실패 (move_stop이 안 먹음 → 움직이지 않고 끝)
  5 = 드라이버가 요청에 끝내 답하지 않음 (safety.watch가 정지 후 바로 끝냄)
  그 밖 = 실패한 line_cut의 종료 코드 (예: 3 = 밖에서 멈춤)
건너뛰기 (사용자 12-17 18:2x "마지막 작업까지 무조건 이어지게")
  접촉 단계(touch: 조각 집기 · 놓기 · 공구 자리 확인)와 절단 단계(cut)는 실패해도 공중으로 올린 뒤 다음 단계로 이어간다.
  그대로 멈추는 경우: 정지 실패, line_cut 정지 실패(cut_4), line_cut 드라이버 답 없음(cut_5, 12-18 사용자: 다음 단계도 답을 못 받으므로), 로봇이 대기 상태가 아님(보호 정지 등),
  공구 · TCP · 홈 · 자재 집기(grip) 단계(쥔 공구 · 자재가 틀어지면 다음 자리에서 부딪힘), 올리기 실패"""

EXIT_OK, EXIT_BEFORE_MOVE, EXIT_STOPPED, EXIT_STOP_FAILED, EXIT_NO_REPLY = 0, 1, 2, 4, 5
SKIPPABLE = ("touch", "cut")                  # 실패해도 올리고 이어가는 단계 종류
NO_CONTINUE_RESULTS = ("stop_failed", "cut_4", "cut_5")   # 이 결과면 단계 종류와 상관없이 그대로 멈춤 (cut_5: 12-18 사용자 결정)


class Stop(Exception):
    """움직이기 전 중단: msg를 출력하고 code로 끝낸다 (msg가 None이면 사용법 출력)"""

    def __init__(self, msg, code=EXIT_BEFORE_MOVE):
        super().__init__(msg)
        self.msg, self.code = msg, code


def held_tool(do_close, do_open, tcp, knife_tcp, pad_tcp):
    """쥔 공구 판단 (사용자 12-17 "두 분기"): 닫기 출력만 켜짐 = 공구를 쥠 → TCP 이름으로 어느 공구인지(knife_tmp = 커터칼, GripperDA_v2 = 흡착 그리퍼).
    그 밖(열림, 둘 다 꺼짐 등) = 아무것도 안 쥠 → "knife" / "pad" / "none". 닫혔는데 TCP로 모르면 Stop"""
    if do_close == 1 and do_open == 0:
        if tcp not in (knife_tcp, pad_tcp):
            raise Stop(f"중단: 그리퍼는 닫힘(공구를 쥠)인데 TCP {tcp!r}로는 어느 공구인지 모름 → TP에서 {knife_tcp}(커터칼) 또는 {pad_tcp}(흡착 그리퍼)를 고른 뒤 다시")
        return "pad" if tcp == pad_tcp else "knife"
    return "none"


def can_continue(kind, result, robot_state):
    """실패한 단계 뒤 이어가도 되는지 (위 '건너뛰기' 규칙)"""
    return kind in SKIPPABLE and result not in NO_CONTINUE_RESULTS and robot_state == 1


def exit_code(result, skipped):
    """마지막 결과 → 종료 코드 (위 표)"""
    if result == "ok":
        return EXIT_STOPPED if skipped else EXIT_OK
    if result == "stop_failed":
        return EXIT_STOP_FAILED
    return int(result[4:]) if result.startswith("cut_") else EXIT_STOPPED
