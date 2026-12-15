-- m0609_d4 작업 기록 DB (2026-12-15 적용). 설계: docs/DB 설계.md
-- 시각은 모두 UTC 'YYYY-MM-DDTHH:MM:SS.sssZ'. 좌표는 mm, 화면 좌표는 왼쪽 위 원점·X →·Y ↓.
-- 원칙: 받은 값은 바꾸지 않고 넣는다. 지금 실제 작업(재단·옮기기)에서 나오는 값만 둔다(로봇팔 검토 반영).
PRAGMA foreign_keys = ON;

-- 주문서: ① 주문 넣기에서 "확인"을 누른 것 한 건
CREATE TABLE IF NOT EXISTS orders (
    order_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    total_tiles INTEGER NOT NULL CHECK (total_tiles BETWEEN 2 AND 8),
    -- received 접수 / running 작업 중 / completed 완료 (기계 작업 연결 전이라 지금은 received만 생김)
    status TEXT NOT NULL DEFAULT 'received' CHECK (status IN ('received', 'running', 'completed')),
    message TEXT
);

-- 주문서의 모양 한 줄. 자르는 선(cuts_json)은 주문 당시 tile.json 값을 그대로 남긴다.
CREATE TABLE IF NOT EXISTS order_items (
    order_id INTEGER NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    tile_type TEXT NOT NULL,
    count INTEGER NOT NULL CHECK (count BETWEEN 1 AND 5),
    cuts_json TEXT NOT NULL,
    PRIMARY KEY (order_id, tile_type)
);

-- HMI "작업 시작" 한 번 = 대기열 한 묶음
CREATE TABLE IF NOT EXISTS cut_batches (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    board_width_mm REAL NOT NULL CHECK (board_width_mm > 0),
    board_height_mm REAL NOT NULL CHECK (board_height_mm > 0),
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'aborted')),
    message TEXT
);

-- 대기열의 선 하나. 화면 좌표와 로봇 스크립트에 넘긴 지그 좌표(지금 규칙 (x, -y))를 둘 다 남긴다.
CREATE TABLE IF NOT EXISTS cut_lines (
    line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES cut_batches(batch_id) ON DELETE CASCADE,
    seq INTEGER NOT NULL CHECK (seq >= 1),
    x1_mm REAL NOT NULL, y1_mm REAL NOT NULL, x2_mm REAL NOT NULL, y2_mm REAL NOT NULL,
    jig_x1_mm REAL NOT NULL, jig_y1_mm REAL NOT NULL, jig_x2_mm REAL NOT NULL, jig_y2_mm REAL NOT NULL,
    -- waiting 대기 / running 작업 중 / completed 완료 / failed 실패 / aborted 비상정지·사람이 멈춤
    status TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'running', 'completed', 'failed', 'aborted')),
    message TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    started_at TEXT,
    ended_at TEXT,
    UNIQUE (batch_id, seq)
);

-- 어느 시점의 보정값 한 벌 (직전 줄과 내용이 같으면 그 줄을 다시 씀)
CREATE TABLE IF NOT EXISTS calibrations (
    calibration_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    values_json TEXT NOT NULL,
    memo TEXT
);

-- 선 하나를 로봇이 실제로 자른 실행 한 번 (공중 따라가기는 넣지 않음, 사용자·로봇팔 결정)
CREATE TABLE IF NOT EXISTS cut_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    line_id INTEGER NOT NULL REFERENCES cut_lines(line_id) ON DELETE CASCADE,
    pass_no INTEGER NOT NULL CHECK (pass_no >= 1),
    mode TEXT NOT NULL CHECK (mode IN ('cut_height')),
    speed_mm_s REAL,
    op_speed_pct REAL,
    move_speed_pct REAL,
    contact_force_n REAL,
    side_limit_n REAL,
    z_limit_n REAL,
    max_descent_mm REAL,
    tool_name TEXT,
    tcp_name TEXT,
    calibration_id INTEGER REFERENCES calibrations(calibration_id),
    result TEXT,
    status TEXT NOT NULL CHECK (status IN ('completed', 'failed', 'aborted')),
    message TEXT,
    contact_z_mm REAL,
    started_at TEXT,
    ended_at TEXT,
    received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 실행 중 한 순간 (서버가 20 Hz로 고른 줄)
CREATE TABLE IF NOT EXISTS run_samples (
    run_id INTEGER NOT NULL REFERENCES cut_runs(run_id) ON DELETE CASCADE,
    t_s REAL NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('air', 'approach', 'cut', 'abort')),
    x REAL NOT NULL, y REAL NOT NULL, z REAL NOT NULL, a REAL NOT NULL, b REAL NOT NULL, c REAL NOT NULL,
    fx REAL NOT NULL, fy REAL NOT NULL, fz REAL NOT NULL, mx REAL NOT NULL, my REAL NOT NULL, mz REAL NOT NULL,
    event TEXT
);
CREATE INDEX IF NOT EXISTS run_samples_run ON run_samples (run_id, t_s);

-- 흡착판으로 자재를 한 번 옮긴 것 (선 하나마다 한 번)
CREATE TABLE IF NOT EXISTS transfers (
    transfer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    line_id INTEGER REFERENCES cut_lines(line_id) ON DELETE CASCADE,
    pick_pose TEXT,
    place_pose TEXT,
    contact_force_n REAL,
    pick_contact_z_mm REAL, pick_descent_mm REAL, pick_fx REAL, pick_fy REAL, pick_fz REAL,
    place_contact_z_mm REAL, place_descent_mm REAL, place_fx REAL, place_fy REAL, place_fz REAL,
    wait_s REAL,
    result TEXT,
    message TEXT,
    started_at TEXT,
    ended_at TEXT,
    received_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- 일어난 일 하나 (정지·중단·알람·신호 끊김·화면 비상정지)
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    source TEXT NOT NULL CHECK (source IN ('web', 'robot_script', 'ros')),
    kind TEXT NOT NULL CHECK (kind IN ('stop_command', 'script_abort', 'robot_alarm', 'robot_disconnected',
                                       'signal_lost', 'signal_back', 'estop_pressed', 'operator_abort')),
    reason TEXT,
    success INTEGER CHECK (success IS NULL OR success IN (0, 1)),
    batch_id INTEGER REFERENCES cut_batches(batch_id) ON DELETE SET NULL,
    line_id INTEGER REFERENCES cut_lines(line_id) ON DELETE SET NULL,
    run_id INTEGER REFERENCES cut_runs(run_id) ON DELETE SET NULL,
    transfer_id INTEGER REFERENCES transfers(transfer_id) ON DELETE SET NULL,
    detail TEXT
);

-- 사람이 잰 절단 결과 (선 하나에 하나, 실제로 자른 실행이 끝난 선만)
CREATE TABLE IF NOT EXISTS cut_measurements (
    line_id INTEGER PRIMARY KEY REFERENCES cut_lines(line_id) ON DELETE CASCADE,
    cut_result TEXT NOT NULL CHECK (cut_result IN ('full', 'partial', 'none')),
    depth_mm REAL NOT NULL CHECK (depth_mm >= 0),
    memo TEXT,
    measured_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
