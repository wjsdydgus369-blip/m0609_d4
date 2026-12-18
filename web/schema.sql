-- m0609_d4 작업 기록 DB (2026-12-16 재단셀 구조). 설계: docs/DB 설계.md, 팀원 설계안 재단셀_DB_UI_반영.md
-- 표 이름·열 이름은 팀원 설계안을 따른다. 바꾼 것(사용자 결정 12-16):
--   소재는 폼보드·데코타일 2종(material_key = safe_arm materials.py의 이름), 판은 항상 150×150(크기 열 없음),
--   order_items의 w_mm·h_mm 뺌, 사람 결과 입력(parts)은 타일 1장마다 1줄, 선마다 측정값(cut_measurements)은 뺌.
-- 웹이 더한 열에는 "웹:" 주석. 시각은 UTC 'YYYY-MM-DDTHH:MM:SS.sssZ'.
-- 좌표: strokes.start_x… = 지그(자재) 좌표 mm (x 0~150, y 0~−150). 화면(왼쪽 위 원점, Y ↓)으로는 (x, −y).
PRAGMA foreign_keys = ON;

-- 소재 기준값 (폼보드·데코타일). 두께·끌기 속도는 서버가 켜질 때 materials.py에 있으면 맞춘다.
CREATE TABLE IF NOT EXISTS materials (
    material_key TEXT PRIMARY KEY,
    name TEXT,
    thickness_mm REAL,
    process TEXT,
    depth_per_pass_mm REAL,
    cut_speed_mm_s REAL,
    op_speed_pct INTEGER,
    base_resist_mean REAL, base_resist_max REAL, base_lat_mean REAL,
    repeat_n INTEGER, repeat_mean_N REAL, repeat_std_N REAL
);
INSERT OR IGNORE INTO materials (material_key, name) VALUES ('폼보드', '폼보드'), ('데코타일', '데코타일');

-- 주문 1건 (HMI 주문서 "확인")
CREATE TABLE IF NOT EXISTS orders (
    order_id INTEGER PRIMARY KEY AUTOINCREMENT,   -- 웹: 설계안은 TEXT(job_id). HMI가 붙이는 번호라 숫자
    material_key TEXT REFERENCES materials(material_key),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'running', 'done', 'stopped')),
    path_json TEXT,
    note TEXT,
    total_tiles INTEGER NOT NULL CHECK (total_tiles >= 1)   -- 웹: 타일(판) 수. 주문서 무작위 2~8, 시공 계획은 제한 없음(12-17)
);

-- 주문의 모양 한 줄 (name = 타일 모양 A~G 또는 시공 계획 조각 번호 LW-03 등, qty = 장수)
CREATE TABLE IF NOT EXISTS order_items (
    order_id INTEGER NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    item_no INTEGER NOT NULL CHECK (item_no >= 1),
    shape TEXT,
    name TEXT NOT NULL,
    qty INTEGER NOT NULL CHECK (qty >= 1),   -- 모양마다 0~5는 주문서 무작위 규칙(서버에서 확인)
    cuts_json TEXT NOT NULL,   -- 웹: 주문 당시 자르는 선(화면 좌표). 무작위 = tile.json, 시공 계획 = 그 조각의 선
    PRIMARY KEY (order_id, item_no)
);

-- 판 한 장 = 타일 1장 (150×150 고정)
CREATE TABLE IF NOT EXISTS sheets (
    order_id INTEGER NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    sheet_no INTEGER NOT NULL CHECK (sheet_no >= 1),
    item_no INTEGER,   -- 웹: 몇 번 품목(모양)
    utilization_pct REAL, scrap_area_mm2 REAL, chosen_method TEXT,
    travel_input_s REAL, travel_nn2opt_s REAL, travel_ortools_s REAL, solve_s REAL,
    est_cut_s REAL, est_total_s REAL, actual_total_s REAL, preview_svg TEXT,
    PRIMARY KEY (order_id, sheet_no)
);

-- 사람 결과 입력: 타일 1장마다 1줄 (part_id = 'T' + 판 번호)
CREATE TABLE IF NOT EXISTS parts (
    order_id INTEGER NOT NULL, sheet_no INTEGER NOT NULL, part_id TEXT NOT NULL,
    item_no INTEGER, copy_no INTEGER, rotated INTEGER DEFAULT 0, polygon TEXT,
    through_checked INTEGER CHECK (through_checked IS NULL OR through_checked IN (0, 1)),
    quality_score INTEGER CHECK (quality_score IS NULL OR quality_score BETWEEN 1 AND 5),
    slip INTEGER CHECK (slip IS NULL OR slip IN (0, 1)),
    inspector TEXT, checked_at TEXT, note TEXT,
    PRIMARY KEY (order_id, sheet_no, part_id),
    FOREIGN KEY (order_id, sheet_no) REFERENCES sheets(order_id, sheet_no) ON DELETE CASCADE
);

-- 웹: "작업 시작" 한 번 (주문서 ③이면 판 1장, 작업 페이지면 대기열 전체). 다시 시도하면 새 묶음.
CREATE TABLE IF NOT EXISTS cut_batches (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'aborted')),
    message TEXT,
    order_id INTEGER REFERENCES orders(order_id) ON DELETE SET NULL,
    sheet_no INTEGER CHECK (sheet_no IS NULL OR sheet_no >= 1),
    material_key TEXT   -- line_cut.py에 넘긴 --material (작업 페이지면 NULL = materials.py CURRENT)
);

-- 절단선 1개 (계획 값 + 실제 결과)
CREATE TABLE IF NOT EXISTS strokes (
    stroke_pk INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES cut_batches(batch_id) ON DELETE CASCADE,   -- 웹
    order_id INTEGER, sheet_no INTEGER, seq INTEGER NOT NULL CHECK (seq >= 1),
    part_id TEXT, edge INTEGER,
    start_x REAL NOT NULL, start_y REAL NOT NULL, end_x REAL NOT NULL, end_y REAL NOT NULL,
    direction TEXT, length_mm REAL, overcut_start_mm REAL, overcut_end_mm REAL, toward_clamp TEXT,
    planned_passes INTEGER, cut_speed_mm_s REAL, op_speed_pct INTEGER, est_time_s REAL,
    started_at TEXT, ended_at TEXT, actual_time_s REAL,
    mode TEXT CHECK (mode IS NULL OR mode IN ('air', 'cut')),
    exit_code INTEGER, result TEXT, passes_done INTEGER, through_auto INTEGER,
    arrive_err_mm REAL, dir_err_deg REAL, log_file TEXT,
    -- 웹: 진행 상태 (waiting 대기 / running 작업 중 / completed 완료 / failed 실패 / aborted 비상정지)
    status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'running', 'completed', 'failed', 'aborted')),
    message TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    material_key TEXT,     -- 웹: 실제로 쓴 소재 (스크립트 "소재 …" 줄)
    mat_z_mm REAL,         -- 웹: 매트 접촉 높이(지그 z)
    mat_z_reused INTEGER,  -- 웹: 앞 선 값을 다시 썼나
    contact_force_n REAL, side_limit_n REAL, z_limit_n REAL, tcp_name TEXT,   -- 웹: 그때 params.py 값
    mat_clear_mm REAL,     -- 웹: 마지막 패스 띄움 mm (스크립트 "소재 …" 줄, 12-16 추가)
    UNIQUE (batch_id, seq)
);
CREATE INDEX IF NOT EXISTS strokes_order ON strokes (order_id, sheet_no);

-- 패스별 요약 (힘은 로그 CSV에서 계산)
CREATE TABLE IF NOT EXISTS stroke_passes (
    stroke_pk INTEGER NOT NULL REFERENCES strokes(stroke_pk) ON DELETE CASCADE,
    pass_no INTEGER NOT NULL,
    depth_target_mm REAL, z_min REAL,
    resist_mean REAL, resist_max REAL, lat_mean REAL, lat_max REAL, fz_mean REAL, duration_s REAL,
    result TEXT,    -- 웹: 이 패스 결과 (ok, side_force_limit …)
    message TEXT,   -- 웹: 스크립트의 STAGE 패스 줄
    PRIMARY KEY (stroke_pk, pass_no)
);

-- 힘 데이터 원본 (line_cut.py 로그 CSV를 선이 끝날 때 옮김)
CREATE TABLE IF NOT EXISTS force_samples (
    stroke_pk INTEGER NOT NULL REFERENCES strokes(stroke_pk) ON DELETE CASCADE,
    pass_no INTEGER, phase TEXT, t REAL,
    x REAL, y REAL, z REAL, rx REAL, ry REAL, rz REAL,
    fx REAL, fy REAL, fz REAL, mx REAL, my REAL, mz REAL,
    f_along REAL, f_side REAL, dist_mm REAL, event TEXT
);
CREATE INDEX IF NOT EXISTS idx_force_stroke ON force_samples (stroke_pk, pass_no, t);

-- 이상 감지 (지금은 line_cut.py가 멈춘 이유를 그대로: level stop, code = 스크립트 결과)
CREATE TABLE IF NOT EXISTS anomalies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stroke_pk INTEGER REFERENCES strokes(stroke_pk) ON DELETE CASCADE,
    pass_no INTEGER,
    level TEXT CHECK (level IN ('normal', 'warn', 'stop')),
    code TEXT, message TEXT, value REAL, threshold REAL,
    t REAL, x REAL, y REAL, fx_at REAL, fy_at REAL, fz_at REAL,
    source TEXT CHECK (source IN ('offline', 'live')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))   -- 웹
);

-- 7번: 표만 만들고 비워 둠
CREATE TABLE IF NOT EXISTS tuning_trials (
    study TEXT, trial_no INTEGER, material_key TEXT, cut_speed_mm_s REAL, step_mm REAL,
    time_s REAL, quality INTEGER, slip INTEGER, feasible INTEGER, state TEXT, is_best INTEGER,
    PRIMARY KEY (study, trial_no)
);
-- 웹: 조건 튜닝에서 로봇에 적용한 끌기 속도 이력 (12-18). 소재마다 가장 최근 줄이 지금 설정, cut_vel_mm_s가 NULL이면 되돌림(= materials.py cut_vel)
CREATE TABLE IF NOT EXISTS cut_speed_settings (
    setting_id INTEGER PRIMARY KEY AUTOINCREMENT,
    material_key TEXT NOT NULL REFERENCES materials(material_key),
    cut_vel_mm_s REAL CHECK (cut_vel_mm_s IS NULL OR cut_vel_mm_s > 0),
    study TEXT, trial_no INTEGER,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE IF NOT EXISTS rls_estimates (
    stroke_pk INTEGER REFERENCES strokes(stroke_pk) ON DELETE CASCADE, pass_no INTEGER, material_key TEXT,
    k_est REAL, a_fixed REAL, k_var REAL, predicted_material TEXT, match INTEGER, created_at TEXT
);

-- 웹: 어느 시점의 보정값 한 벌
CREATE TABLE IF NOT EXISTS calibrations (
    calibration_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    values_json TEXT NOT NULL,
    memo TEXT
);

-- 웹: 흡착판으로 자재를 한 번 옮긴 것
CREATE TABLE IF NOT EXISTS transfers (
    transfer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stroke_pk INTEGER REFERENCES strokes(stroke_pk) ON DELETE CASCADE,
    batch_id INTEGER REFERENCES cut_batches(batch_id) ON DELETE CASCADE,   -- 12-18: 조각은 선이 아니라 타일(묶음)에 딸림
    piece_no INTEGER, piece_total INTEGER,                                 -- 12-18: 옮기기 k/N
    pick_pose TEXT, place_pose TEXT, contact_force_n REAL,
    pick_contact_z_mm REAL, pick_descent_mm REAL, pick_fx REAL, pick_fy REAL, pick_fz REAL,
    place_contact_z_mm REAL, place_descent_mm REAL, place_fx REAL, place_fy REAL, place_fz REAL,
    wait_s REAL, result TEXT, message TEXT, started_at TEXT, ended_at TEXT,
    received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 웹: 일어난 일 하나 (화면 비상정지 등)
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    source TEXT NOT NULL CHECK (source IN ('web', 'robot_script', 'ros')),
    kind TEXT NOT NULL CHECK (kind IN ('stop_command', 'script_abort', 'robot_alarm', 'robot_disconnected',
                                       'signal_lost', 'signal_back', 'estop_pressed', 'operator_abort')),
    reason TEXT,
    success INTEGER CHECK (success IS NULL OR success IN (0, 1)),
    batch_id INTEGER REFERENCES cut_batches(batch_id) ON DELETE SET NULL,
    stroke_pk INTEGER REFERENCES strokes(stroke_pk) ON DELETE SET NULL,
    transfer_id INTEGER REFERENCES transfers(transfer_id) ON DELETE SET NULL,
    detail TEXT
);

-- 로봇 스크립트 기록 (12-18): 로봇 컴퓨터의 logs/cut_log.db(db_log.py runs · passes · samples)를 그대로 받는다.
-- line_cut이 끝날 때마다 로봇이 POST /api/robot/runs로 보냄(웹으로 돌렸든 팀원이 직접 돌렸든). 같은 기록 = host + local_run_id + started_at
CREATE TABLE IF NOT EXISTS robot_runs (
    robot_run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    host TEXT NOT NULL, local_run_id INTEGER NOT NULL,
    received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    started_at TEXT, ended_at TEXT, pid INTEGER,
    x1 REAL, y1 REAL, x2 REAL, y2 REAL, hmi INTEGER, material TEXT, thick REAL, passes INTEGER, cut_vel REAL, mat_clear REAL,
    lead_in REAL, overrun REAL, line_len REAL, batch TEXT, jig_id INTEGER, tcp_name TEXT,
    mat_z REAL, mat_z_reused INTEGER, rot_target REAL, rot_err REAL,
    result TEXT, lift INTEGER, exit_code INTEGER,
    total_s REAL, prep_s REAL, approach_s REAL, cut_s REAL,
    loop_ms_mean REAL, loop_ms_max REAL, samples INTEGER, csv_path TEXT,
    extra TEXT,   -- 위에 없는 열(로봇 코드가 나중에 열을 더하면 여기 JSON으로)
    UNIQUE (host, local_run_id, started_at)
);
CREATE TABLE IF NOT EXISTS robot_passes (
    robot_run_id INTEGER NOT NULL REFERENCES robot_runs(robot_run_id) ON DELETE CASCADE,
    pass_no INTEGER, depth_z REAL, result TEXT,
    start_t REAL, secs REAL, gap_s REAL, dragged_mm REAL, target_mm REAL, len_err_pct REAL, end_err_mm REAL,
    side_dev_max REAL, depth_err_mean REAL, depth_err_max REAL,
    fa_mean REAL, fa_max REAL, fs_max REAL, fz_mean REAL, fz_max REAL, loop_ms_mean REAL, loop_ms_max REAL,
    rls_f REAL, rls_depth REAL, rls_k_pass REAL, rls_k REAL, rls_p REAL,
    extra TEXT
);
-- 샘플 좌표: x · y = 자재 좌표 mm, z = 지그 z (db_log.py가 베이스에서 바꿔 저장. force_samples는 베이스 좌표)
CREATE TABLE IF NOT EXISTS robot_samples (
    robot_run_id INTEGER NOT NULL REFERENCES robot_runs(robot_run_id) ON DELETE CASCADE,
    phase TEXT, t REAL, x REAL, y REAL, z REAL, a REAL, b REAL, c REAL,
    fx REAL, fy REAL, fz REAL, mx REAL, my REAL, mz REAL, f_along REAL, f_side REAL, event TEXT, pass_no INTEGER
);
CREATE INDEX IF NOT EXISTS robot_samples_run ON robot_samples (robot_run_id, t);
CREATE INDEX IF NOT EXISTS robot_passes_run ON robot_passes (robot_run_id, pass_no);

-- 로봇 실행 로그 (12-18): 로봇 컴퓨터 run_log.py가 스크립트마다 화면 출력을 logs/run_*.log로 남기고 보냄(+ 예전 auto_line_*·auto_grip_*).
-- 웹으로 실행했든 직접 실행했든 다 받는다. 같은 파일(host + file)은 덮어씀(커질 때마다 다시 옴)
CREATE TABLE IF NOT EXISTS robot_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    host TEXT NOT NULL, file TEXT NOT NULL,
    size INTEGER, mtime TEXT, live INTEGER NOT NULL DEFAULT 0,   -- live: 보낼 때 아직 쓰는 중
    received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    text TEXT,
    UNIQUE (host, file)
);
-- 로그 하나 = 작업 하나 (받을 때마다 다시 읽어 채움)
CREATE TABLE IF NOT EXISTS robot_jobs (
    log_id INTEGER PRIMARY KEY REFERENCES robot_logs(log_id) ON DELETE CASCADE,
    host TEXT, kind TEXT,          -- auto_process · line_cut · home · material_grip · line_follow · auto_line(자동 공정 자식, 예전) · auto_grip
    source TEXT,                   -- direct(직접 실행) · web:묶음 · unknown(예전 로그)
    web_batch_id INTEGER,          -- source가 web이면 그 묶음 (웹 기록과 같은 작업)
    pid INTEGER, parent_pid INTEGER, covered INTEGER NOT NULL DEFAULT 0,   -- covered: 부모(auto_process) 로그가 있어 그 안에 들어 있음
    argv TEXT, started_at TEXT, ended_at TEXT, duration_s REAL,
    material TEXT, lines INTEGER, pieces INTEGER,
    exit_code TEXT, result TEXT,   -- ok · partial(건너뛴 단계 있음) · failed · stopped(기록이 끝 줄 없이 끊김 = 비상정지·강제 종료) · running · unknown
    message TEXT, stages INTEGER, skips INTEGER
);
CREATE INDEX IF NOT EXISTS robot_jobs_time ON robot_jobs (started_at);
CREATE TABLE IF NOT EXISTS robot_job_steps (
    log_id INTEGER NOT NULL REFERENCES robot_logs(log_id) ON DELETE CASCADE,
    seq INTEGER NOT NULL, t TEXT, kind TEXT, text TEXT,   -- kind: stage · skip · stop · line · end
    PRIMARY KEY (log_id, seq)
);
-- (12-18) 직접 실행 기록을 웹 표에도 옮겨 둔다(robot_logs.mirror_*): cut_batches · strokes에 origin = 'direct' (NULL = HMI)
