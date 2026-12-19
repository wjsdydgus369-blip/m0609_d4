#!/usr/bin/env bash
# 가짜 로봇 시험 모음 (2026-12-18). 응답 잃음 시험은 시간을 덜 빠르게(SIM_SPEED 4~8): 기다리는 0.15초가 가짜 시간으로 늘어나 칼이 실제보다 멀리 가므로. 실제 로봇·ROS 없이 safe_arm 스크립트 흐름을 돌려 보고 종료 코드·로그 줄을 확인한다.
# 사용: bash safe_arm/arm/sim/run_tests.sh   (python3만 있으면 됨, optuna는 없어도 됨)
# 통과는 "흐름이 맞다"는 뜻이지 실기 확인이 아니다 (sim/README.md).
set -u
SIM="$(cd "$(dirname "$0")" && pwd)"
CUT="$SIM/../src/cutter"
LOGIC="$CUT/cutter/logic"
TEST="$CUT/test"
export PYTHONPATH="$SIM" SIM_SPEED="${SIM_SPEED:-40}" SIM_STATE="/tmp/m0609_sim_state_$$.json"
OUT="/tmp/m0609_sim_$$"; mkdir -p "$OUT"
BACKUP="$OUT/logs_backup"; [ -d "$CUT/logs" ] && cp -r "$CUT/logs" "$BACKUP"
PASS=0; FAIL=0
reset() { rm -f "$SIM_STATE" "$CUT/logs/mat_state.json" "$CUT/logs/jig_frame.json" "$CUT/logs/kickback_lock.json" "$CUT/logs/gripper_last.json"; }
check() {   # 이름, 기대 종료 코드, 로그에 있어야 할 글(정규식), 명령...
  local name="$1" want="$2" pat="$3"; shift 3
  reset
  ( "$@" ) > "$OUT/$name.log" 2>&1; local got=$?
  if [ "$got" = "$want" ] && grep -Eq "$pat" "$OUT/$name.log"; then
    PASS=$((PASS + 1)); echo "통과  $name (종료 $got)"
  else
    FAIL=$((FAIL + 1)); echo "실패  $name (종료 $got, 기대 $want, 찾는 글 '$pat') → $OUT/$name.log"; tail -5 "$OUT/$name.log" | sed 's/^/      /'
  fi
}
cd "$LOGIC"
check 1_보통_재단          0 "THROUGH 1"                         python3 line_cut.py 60 0 60 150 --hmi --material=폼보드 --batch=s1
check 2_응답2%잃음        0 "THROUGH 1"                         env SIM_SPEED=4 SIM_DROP=0.02 python3 line_cut.py 60 0 60 150 --hmi --material=폼보드 --batch=s2
check 3_예전코드_멈춤     99 "SIM_HANG"                          env DSR_GUARD=0 SIM_HANG_S=3 SIM_DROP_FIRST=get_tool_force:1 python3 line_cut.py 60 0 60 150 --hmi --batch=s3
check 4_힘읽기_무응답      6 "재연결하며"                         env DSR_RECOVER_S=3 SIM_HANG=get_tool_force python3 line_cut.py 60 0 60 150 --hmi --batch=s4
check 5_자재없음_RLS멈춤   2 "ANOMALY stop no_material"          env SIM_NO_MATERIAL=1 RLS_ANOMALY=stop python3 line_cut.py 60 0 60 150 --hmi --batch=s5
check 6_RLS_warn이면계속   0 "THROUGH 1"                         env SIM_K=4.5 python3 line_cut.py 60 0 60 150 --hmi --batch=s6
check 7_지그선_수직내리기  0 "지그 쪽 끝: 시작점.*칼 안 돌림"     python3 line_cut.py 100 80 100 150 --hmi --batch=s7 --auto-plunge --mat-z=4.0
check 7d_돌려겹치기_plunge옵션 0 "STAGE 반대편"                    python3 line_cut.py 100 80 100 150 --hmi --batch=s7d --plunge --mat-z=4.0
check 7b_지그쪽끝_수직       0 "THROUGH 1"                         python3 line_cut.py 0 40 150 40 --hmi --batch=s7b --auto-plunge --mat-z=4.0
check 7c_지그옆따라감_거부   1 "지그 옆을"                          python3 line_cut.py 2 10 2 60 --hmi --batch=s7c --auto-plunge --mat-z=4.0
cd "$TEST"
check 8_그리퍼_모름        1 "공구를 쥐었는지 모름"              env SIM_DO1=0 SIM_DO2=0 python3 auto_process.py --no-supply --lines=60,0,60,150
# 12-18 통합본 수정: 팀 웹 그리퍼 버튼(1초 펄스) 뒤 출력 0/0 → 마지막 그리퍼 명령 기록(grip_memory)으로 판단
check 8b_펄스뒤_기록닫힘     0 "그리퍼 판단: 출력 0/0.*close"        env GM="$CUT/logs/gripper_last.json" SIM_DO1=0 SIM_DO2=0 sh -c 'echo "{\"action\": \"close\", \"source\": \"sim\", \"time\": \"t\"}" > "$GM" && python3 auto_process.py --no-supply --lines=60,0,60,150'
check 8c_출력과기록다름     1 "어느 쪽이 나중인지 모름"            env GM="$CUT/logs/gripper_last.json" sh -c 'echo "{\"action\": \"open\", \"source\": \"sim\", \"time\": \"t\"}" > "$GM" && python3 auto_process.py --no-supply --lines=60,0,60,150'
check 8d_기록이_남는지      0 "STAGE 홈으로"                        env GM="$CUT/logs/gripper_last.json" sh -c 'python3 auto_process.py --no-supply --lines=60,0,60,150 && grep -q "auto_process" "$GM"'
check 9_자동공정_전체      0 "STAGE 홈으로"                      python3 auto_process.py --no-supply --lines="0,80,150,80,1;60,0,60,150,2;100,80,100,150,3"
check 9b_데코타일_통째로    0 "통째로 옮기기.*판 중심"             python3 auto_process.py --no-supply --material=데코타일 --lines="0,80,150,80,1;60,0,60,150,2;100,80,100,150,3"
check 9c_데코타일_조각별    0 "STAGE 홈으로"                      python3 auto_process.py --no-supply --material=데코타일 --pieces --lines="0,80,150,80,1;60,0,60,150,2;100,80,100,150,3"
check 9d_지그쪽끝_자동공정    0 "양쪽 수직 내리기.*STAGE 홈으로|STAGE 홈으로"   python3 auto_process.py --no-supply --lines="60,0,60,150;0,40,150,40"
check 9e_전부지그_최근매트높이 0 "최근 정상 재단의 매트 높이"  env MS="$CUT/logs/mat_state.json" sh -c 'echo "{\"batch\": \"x\", \"status\": \"ok\", \"material\": \"폼보드\", \"mat_z\": 4.0}" > "$MS" && python3 auto_process.py --no-supply --lines="0,76.88,73.88,76.88;73.88,76.88,147,150"'
check 9f_전부지그_높이없음   1 "8시간 안에 잰 매트 높이도 없음"     env MS="$CUT/logs/mat_state.json" sh -c 'rm -f "$MS"; python3 auto_process.py --no-supply --lines="0,76.88,73.88,76.88;73.88,76.88,147,150"'
check 9g_지그옆짧은선_건너뜀  0 "건너뜀 → 남은 부분은 손으로"  python3 auto_process.py --no-supply --lines="0,76.5,150,76.5;61.75,150,61.75,148.47;61.75,148.47,83.72,126.5;83.72,126.5,114.78,126.5;114.78,126.5,136.75,148.47;136.75,148.47,136.75,150"
check 10_자동공정_1%잃음   0 "STAGE 홈으로"                      env SIM_SPEED=8 SIM_DROP=0.01 python3 auto_process.py --no-supply --lines="0,80,150,80,1;60,0,60,150,2;100,80,100,150,3"
check 11_이동답잃음        0 "답이 사라짐 → 로봇 상태로 판단: 이동 끝" env SIM_DROP_KIND=reply SIM_DROP_FIRST=move_line:3,move_joint:1 python3 auto_process.py --no-supply --lines=60,0,60,150,2
check 12_실패뒤_공구정리   2 "ABORT .*공구\(knife\) 정리 후 홈"   env SIM_NO_MATERIAL=1 RLS_ANOMALY=stop FAIL_POLICY=abort python3 auto_process.py --no-supply --lines="60,0,60,150,2;100,80,100,150,3"
check 13_실패뒤_그자리멈춤 2 "올린 자리에서 멈춤"                env SIM_NO_MATERIAL=1 RLS_ANOMALY=stop FAIL_POLICY=abort ABORT_CLEANUP=0 python3 auto_process.py --no-supply --lines=60,0,60,150,2
# 14: 끌기 중 SIGTERM (웹 비상정지·건너뛰기가 보내는 신호) → move_stop
reset; ( cd "$LOGIC"; SIM_SPEED=2 exec python3 line_cut.py 60 0 60 150 --hmi --batch=s14 > "$OUT/14_SIGTERM.log" 2>&1 ) & P=$!
for _ in $(seq 1 150); do grep -q "MAT_Z" "$OUT/14_SIGTERM.log" 2>/dev/null && break; sleep 0.1; done; sleep 1.5; kill -TERM $P 2>/dev/null; wait $P; got=$?
if [ "$got" = 143 ] && grep -q "GUARD_STOP 신호 SIGTERM: move_stop 성공" "$OUT/14_SIGTERM.log"; then PASS=$((PASS + 1)); echo "통과  14_SIGTERM (종료 $got)"; else FAIL=$((FAIL + 1)); echo "실패  14_SIGTERM (종료 $got) → $OUT/14_SIGTERM.log"; fi
cd "$LOGIC"
check 15_홈후퇴_첫요청잃음 0 "홈"                                env SIM_DROP_FIRST=get_robot_state:1 python3 home.py
# 12-18 저녁 "무조건 움직이게"
check 16_끌기중_끊김_이어끎 0 "이어 끎"        env SIM_SPEED=8 SIM_OUTAGE=get_tool_force:150:3 python3 line_cut.py 60 0 60 150 --hmi --material=폼보드 --batch=s16
check 17_자재없음_기본계속 0 "ANOMALY warn no_material"            env SIM_NO_MATERIAL=1 python3 line_cut.py 60 0 60 150 --hmi --batch=s17
check 18_설정_끊김_재연결  0 "클라이언트 다시 만듦"               env SIM_OUTAGE=change_operation_speed:1:17 python3 line_cut.py 60 0 60 150 --hmi --batch=s18
cd "$TEST"
check 19_선실패_다시뒤이어감 2 "RETRY .*SKIP|SKIP"                env SIM_NO_MATERIAL=1 RLS_ANOMALY=stop python3 auto_process.py --no-supply --lines="60,0,60,150,2;100,80,100,150,3"
# 12-18 로그 보기: 스크립트 출력이 /rosout에도 나가는지(가짜 발행을 파일로), 끝 줄(중단·DSR_GUARD 요약)이 shutdown 전에 나가는지
cd "$LOGIC"
RO="$OUT/rosout_20.txt"; rm -f "$RO"
check 20_로그_rosout_중단줄 6 "재연결하며"                         env SIM_ROSOUT="$RO" DSR_RECOVER_S=3 SIM_HANG=get_tool_force python3 line_cut.py 60 0 60 150 --hmi --batch=s20
if grep -Pq "^40\tsafe_arm.line_cut\t중단: 드라이버가" "$RO" && grep -Pq "^30\tsafe_arm.line_cut\tDSR_GUARD 요청" "$RO" && grep -Pq "^30\t.*재연결하며" "$RO"; then
  PASS=$((PASS + 1)); echo "통과  20b_rosout에_중단·요약·경고 ($(wc -l < "$RO")줄)"
else FAIL=$((FAIL + 1)); echo "실패  20b_rosout에_중단·요약·경고 → $RO"; fi
RO="$OUT/rosout_21.txt"; rm -f "$RO"
check 21_로그끄기_LOG_RELAY0 0 "THROUGH 1"                         env SIM_ROSOUT="$RO" LOG_RELAY=0 python3 line_cut.py 60 0 60 150 --hmi --material=폼보드 --batch=s21
if [ ! -s "$RO" ]; then PASS=$((PASS + 1)); echo "통과  21b_LOG_RELAY=0이면_발행없음"; else FAIL=$((FAIL + 1)); echo "실패  21b_LOG_RELAY=0인데 발행함 → $RO"; fi
check 22_보기_거르기 0 "OK 22"                                     python3 "$SIM/log_view_check.py" "$OUT/rosout_20.txt"
rm -rf "$CUT/logs"; [ -d "$BACKUP" ] && cp -r "$BACKUP" "$CUT/logs"
rm -f "$SIM_STATE"
echo "결과: 통과 $PASS, 실패 $FAIL (로그 $OUT)"
[ "$FAIL" = 0 ]
