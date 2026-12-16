# DB 설계 — 재단셀 구조 (팀원 설계안 적용)

2026-12-16 · 웹·DB 담당. 실제 코드: `web/schema.sql`, `web/cutcell.py`(옮기기·결과 기록), `web/cutcell_api.py`(개발자 페이지 읽기).
근거: 팀원 설계안 `재단셀_DB_UI_반영.md` · `재단셀_DB_테이블_설명.pdf`(12-16). 12-15 구조(`orders`·`cut_lines`·`cut_runs`…)는 이 구조로 바꿨다(사용자 결정 12-16: 설계안 표를 메인으로, 기존 데이터는 옮김).

## 1. 설계안에서 바꾼 것 (사용자 결정 12-16)

- **소재는 폼보드·데코타일 2종만.** `materials.material_key` = safe_arm `materials.py`의 이름(`폼보드`, `데코타일`). 이 이름을 `line_cut.py --material=`로 그대로 넘긴다.
  - 서버가 켜질 때 `materials.py`에 있는 소재의 두께·끌기 속도와 `params.py`의 `CUT_OP_SPEED`를 DB에 맞춘다.
  - 데코타일은 아직 `materials.py`에 값이 없다 → 두께 등 빈칸, 화면에 "예정". 데코타일 주문을 재단하면 `line_cut.py`가 움직이기 전에 멈춘다(종료 코드 1).
- **판은 항상 150 × 150.** 크기를 정하는 열은 없다. `order_items`의 `w_mm`·`h_mm`은 뺐다.
- **사람 결과 입력(`parts`)은 타일 1장마다 1줄.** `part_id` = `T` + 판 번호. 설계안의 "조각마다"는 우리 방식(타일 한 장에 선 몇 개)에 안 맞아서.
- **선마다 측정값(`cut_measurements`: 잘린 정도·깊이)은 뺐다.** 설계안 입력(관통·품질·밀림·메모)으로 대체. 기존 측정값은 0건이었다.
- **주문번호는 숫자**(`INTEGER`, 자동 번호). 설계안은 `TEXT`(경로 계획 폴더 이름 job_id)인데, 우리는 HMI 주문서가 번호를 붙인다.
- 데이터는 지금 HMI가 돌리는 `line_cut.py`에서 채운다(사용자 결정). 경로 계획(`plan.py`·`path.json`·`summary.csv`)은 아직 연결 안 됨 → 그 값은 비어 있고 화면에 "예정".

## 2. 값의 상태 표시

DB에 열로 저장하지 않고 열마다 정해져 있다. 개발자 페이지 값 옆에 붙는다.

| 표시 | 뜻 | 지금 해당 |
|---|---|---|
| 실측 | 로봇이 재거나 사람이 확인한 값 | 힘, 패스 요약, 실제 시간, 도착 오차, 사람 결과 |
| 추정 | 계획 때 계산한 값 | 예상 시간, 공중 이동 비교(order.py 계산) |
| 예정 | 자리만 있고 데이터 없음 | 판 사용률·자투리, 경로 비교(이 주문), 방향 오차, 로봇 관통 판정, Optuna·RLS |

## 3. 표

`웹:` = 설계안에 없고 웹이 더한 열. 좌표 = 지그(자재) 좌표 mm (x 0~150, y 0~−150). 화면 좌표(왼쪽 위 원점, Y ↓)로는 (x, −y).

### materials — 소재 기준값
| 열 | 채우는 곳 | 상태 |
|---|---|---|
| material_key, name | `폼보드`, `데코타일` (schema.sql) | — |
| thickness_mm, cut_speed_mm_s | `materials.py`의 thick, cut_vel (서버 시작 때) | — |
| op_speed_pct | `params.py` CUT_OP_SPEED | — |
| process, depth_per_pass_mm, base_resist_mean/max, base_lat_mean, repeat_n, repeat_mean_N, repeat_std_N | 아직 없음 (반복 시험 후) | 예정 |

### orders — 주문 1건 (HMI 주문서 "확인")
order_id(숫자), material_key, created_at, status(`planned` 계획 / `running` 작업 중 / `done` 완료 / `stopped` 멈춤 — 지금 stopped는 안 씀), path_json(빈칸), note, 웹: total_tiles.

### order_items — 모양별 장수
order_id, item_no(1부터, 모양 A→G 순서), shape(빈칸), name(모양 A~G), qty(장수), 웹: cuts_json(주문 당시 `tile.json` 선, 화면 좌표).

### sheets — 판 1장 = 타일 1장
| 열 | 채우는 곳 | 상태 |
|---|---|---|
| order_id, sheet_no, 웹: item_no | 주문 "확인" 때 장수만큼 | — |
| est_cut_s, est_total_s | 선마다 예상 시간 합 (아래 strokes.est_time_s) | 추정 |
| actual_total_s | 그 판의 마지막 묶음에서 첫 선 시작 ~ 마지막 선 끝 (모두 완료일 때) | 실측 |
| utilization_pct, scrap_area_mm2, chosen_method, travel_*_s, solve_s, preview_svg | 경로 계획 연결 전이라 빈칸 | 예정 |

### parts — 사람 결과 (타일 1장마다)
order_id, sheet_no, part_id(`T1`…), item_no, copy_no, rotated(0), polygon(150 × 150 사각형), **through_checked(관통 0/1), quality_score(1~5), slip(밀림 0/1), inspector, checked_at, note** — HMI 주문서 ③에서 그 타일이 완료된 뒤 입력.

### cut_batches — 웹: "작업 시작" 한 번
batch_id, created_at, status(queued·running·completed·failed·aborted), message, order_id·sheet_no(주문서에서 시작했을 때), material_key(`--material`로 넘긴 소재, 작업 페이지면 빈칸 = `materials.py` CURRENT). 같은 판을 다시 하면 새 묶음 → 시도 기록이 남는다. `line_cut.py --batch=`에 이 번호를 넘긴다(같은 묶음이면 매트 높이 다시 씀).

### strokes — 절단선 1개 (DB의 중심)
| 열 | 채우는 곳 | 상태 |
|---|---|---|
| stroke_pk, 웹: batch_id, order_id, sheet_no, seq, part_id | 작업 시작 때 | — |
| start_x, start_y, end_x, end_y, direction(forward), length_mm | 작업 시작 때 (화면 좌표 → (x, −y)) | 추정(계획) |
| overcut_start_mm, overcut_end_mm | `positions.py` OVERRUN | — |
| planned_passes, cut_speed_mm_s | `materials.py` (그 소재) | — |
| op_speed_pct | `params.py` CUT_OP_SPEED | — |
| est_time_s | 패스 × (길이 + 앞당김 + 연장) ÷ 끌기 속도 + 선당 준비 24.1초(팀원 실측) | 추정 |
| started_at, ended_at, 웹: status, message, created_at | 웹이 스크립트 시작·끝 때 | 실측 |
| actual_time_s | 힘 CSV `t` 최대 − 최소 | 실측 |
| mode | `cut` (12-15까지 옮긴 선은 `air` = 공중 따라가기) | — |
| exit_code, result | 종료 코드, 결과(`ok` / 멈춘 이유 그대로 `side_force_limit`·`no_contact`… / `error` 시작 전 멈춤 / `estop` 화면 비상정지) | 실측 |
| passes_done | `STAGE 패스` 줄 수 | 실측 |
| arrive_err_mm | 마지막 패스 줄의 "연장 끝점과 차이 X mm" = 멈춘 곳과 연장 끝점의 수평 거리(높이 제외, 팀원 확인 12-16). 정상 0.03~0.11mm | 실측 |
| log_file | 힘 CSV 경로 | — |
| through_auto, dir_err_deg | `THROUGH 0/1`(마지막 패스 끝 높이가 목표 깊이와 0.3mm 안, 칼끝 높이로만 판단 → 사람 확인 대신 못 함), `DIR_ERR 도`(목표 − 실제, 회전 직후 한 번) 줄. 팀원 12-16 추가, 옛 스크립트면 빈칸 | 실측 |
| 웹: material_key, mat_z_mm, mat_z_reused | `소재 …` 줄, `MAT_Z` 줄 | 실측 |
| 웹: contact_force_n, side_limit_n, z_limit_n, tcp_name | 그때 `params.py` 값 | — |

### stroke_passes — 패스별 요약 (힘 CSV의 `phase = cut`, 그 패스 줄로 계산)
stroke_pk, pass_no, depth_target_mm(패스 줄 "윗면에서 X mm"), z_min(최저 지그 z — 베이스 → 지그 좌표 변환), resist_mean·resist_max(끄는 방향 힘 `f_along` 평균·|최대|), lat_mean·lat_max(옆 힘 |`f_side`| 평균·최대), fz_mean(|fz| 평균), duration_s, 웹: result, message(패스 줄 전체). 모두 실측.

### force_samples — 힘 원본
힘 CSV(`logs/linecut_날짜_pid.csv`) 전체를 선이 끝날 때 옮긴다. x·y·z·rx·ry·rz = **CSV 그대로(베이스 좌표)**, fx~mz, f_along, f_side, phase, event, pass_no, t. dist_mm = 그 패스 첫 끌기 점에서 거리(수평). 선 하나에 몇백~1,500줄.

### anomalies — 이상 감지
지금은 **`line_cut.py`가 재단 중에 멈춘 경우(종료 코드 2)만** 한 줄: level `stop`, code = 멈춘 이유 그대로, message = 그 패스 줄, value·threshold(수평 힘이면 √(fx²+fy²)와 SIDE_LIMIT, Z 힘이면 fz와 Z_LIMIT), t·x·y(자재 좌표)·fx_at·fy_at·fz_at = CSV에서 그 이유가 찍힌 줄, source `live`. 설계안의 jam·lateral·air_cut·undercut·drop·rising 판정은 `monitor.judge`가 연결되면 넣는다(예정).

### tuning_trials, rls_estimates — 7번
표만 만들고 비워 둠(예정).

### 그대로 둔 웹 표
`calibrations`, `transfers`(선 연결 열이 `stroke_pk`로 바뀜), `events`(`line_id` → `stroke_pk`, `run_id` 뺌).

## 4. 언제 넣나

| 시점 | 표 | 누가 |
|---|---|---|
| 서버 시작 | materials 값 맞추기, 옛 구조면 옮기기 | 서버 |
| 주문서 "확인" | orders, order_items, sheets(예상 시간), parts(빈 결과) | `POST /api/orders` |
| 작업 시작 | cut_batches, strokes(계획 열) | `POST /api/batches`, `POST /api/orders/<id>/tiles/<n>/start` |
| 선 시작·끝 | strokes 상태·시각 | `follow-line` |
| 선이 끝난 직후 | strokes 실제 열, stroke_passes, force_samples, anomalies, sheets.actual_total_s | `cutcell.record_run` (로그 + 힘 CSV) |
| 타일 끝난 뒤 사람 | parts | `PUT /api/orders/<id>/tiles/<n>/result` |
| 화면 비상정지 | events | `POST /api/estop` |

## 5. 옛 구조 옮기기 (12-16, 서버 시작 때 한 번)

- `cut_lines` 표가 있으면 옮긴다. 먼저 DB 전체를 `instance/backups/cutting-before-cutcell-<날짜>.db`로 백업.
- 주문 → orders(상태 received→planned, completed→done, 소재는 빈칸), order_items(item_no 붙임), sheets·parts 새로 만듦.
- 묶음 → cut_batches(tile_no → sheet_no), 선 → strokes(번호 그대로, 지그 좌표, `cut_runs`가 없던 선은 mode `air`), cut_runs → stroke_passes, run_samples → force_samples, events·transfers 연결 열 바꿈.
- `cut_measurements`는 옮기지 않음(사용자 결정, 0건).
- **소재가 없는 옛 주문(12-15)은 재단할 수 없다**(409). 새 주문을 만들어야 한다.

## 6. 남은 것

- 데코타일 재단 값(`materials.py`), 소재 반복 시험 값(materials.repeat_*).
- 경로 계획(path.json) 연결 → sheets 사용률·경로 비교, strokes 방향.
- `line_cut.py`에 로봇 관통 판정·방향 오차 기록, `monitor.judge` 연결 → anomalies 주의(warn) 판정.
- 걸림 정지 기준(끄기 vs 35 N 고정), 접촉 판정 값 — 팀원 결정 대기.
- 칼을 케이블타이로 임시 고정한 뒤(12-15 18:11) 힘 데이터는 이전과 직접 비교 주의 → 메모에 공구 상태.
