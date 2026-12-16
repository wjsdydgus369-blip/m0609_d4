# DB 표 목록 (재단셀 설계안 반영본)

2026-12-16 · 웹·DB 담당 → 로봇팔 담당.
보내 준 「재단셀_DB_UI_반영.md」 설계안을 **실제 DB 구조로 적용했다**(`web/schema.sql`). 자세한 것: `docs/DB 설계.md`.

## 0. 설계안과 다른 점 (사용자 결정)

- 소재는 **폼보드·데코타일 2종**만. `material_key`는 `materials.py` 이름 그대로(`폼보드`, `데코타일`) → `line_cut.py --material=`로 넘김.
- 판은 항상 **150 × 150** → `order_items.w_mm`·`h_mm` 뺌.
- 사람 결과(`parts`)는 **타일 1장마다 1줄**(part_id `T1`…).
- 선마다 측정값(`cut_measurements`) 뺌.
- `orders.order_id`는 숫자(HMI가 번호를 붙임).
- 데이터는 지금 HMI가 돌리는 **`line_cut.py` 출력 + 힘 CSV**로 채운다. path.json·summary.csv(경로 계획)는 아직 연결 안 함.

## 1. 표

| 표 | 한 줄 = | 지금 채워지는 것 |
|---|---|---|
| `materials` | 소재 | 이름, 두께·끌기 속도(materials.py), 끌기 속도 비율(params.py). 나머지 예정 |
| `orders` | 주문 1건 | 소재, 상태, 시각, 판 수 |
| `order_items` | 모양 A~G 한 줄 | 모양, 장수, 주문 당시 선 |
| `sheets` | 타일 1장 | 예상 시간(추정), 실제 시간(실측). 사용률·경로 비교는 예정 |
| `parts` | 타일 1장의 사람 결과 | 관통·품질 1~5·밀림·확인자·메모 |
| `cut_batches` (웹) | 작업 시작 한 번 | 다시 시도하면 새 줄 → `--batch=` |
| `strokes` | 절단선 1개 | 계획(좌표·길이·패스·속도·예상 시간) + 실제(시각·결과·종료 코드·패스 수·실제 시간·도착 오차·매트 높이) |
| `stroke_passes` | 패스 1번 | 목표 깊이, 최저 z, 끄는 힘·옆 힘 평균·최대, \|fz\| 평균, 시간, 결과 |
| `force_samples` | CSV 한 줄 | CSV 그대로 + 패스 시작점에서 거리 |
| `anomalies` | 멈춤 1건 | 재단 중 멈춤(종료 코드 2)의 이유·그때 위치·힘, source live |
| `tuning_trials`, `rls_estimates` | 7번 | 비어 있음 |
| `calibrations`, `transfers`, `events` (웹) | — | 화면 비상정지 등 |

## 2. 로봇팔 쪽에 부탁할 것

1. 데코타일 값을 `materials.py`에 넣어 주면 DB·화면에 자동으로 들어간다(서버 재시작 때).
2. `result` 값: 지금 `line_cut.py`의 이유 문자열(`side_force_limit`, `z_force_limit`, `no_contact`, `unexpected_contact`, `passK_move_N`…)을 그대로 저장한다. 설계안의 `undercut`·`jam`으로 바꿔 부를지 알려 줘.
3. 패스 줄의 "연장 끝점과 차이 X mm"를 **도착 오차(`arrive_err_mm`)**로 쓰고 있다. 맞는지 확인 부탁.
4. 로봇 관통 판정·방향 오차를 `line_cut.py` 출력에 넣어 주면 `through_auto`·`dir_err_deg`를 채운다.
