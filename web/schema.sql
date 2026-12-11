CREATE TABLE IF NOT EXISTS cut_runs (
    run_id TEXT PRIMARY KEY NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    started_at TEXT,
    sample_id TEXT NOT NULL,
    material TEXT,
    thickness_mm REAL,
    fixture_id TEXT,
    tool_tcp TEXT,
    path_id TEXT,
    cut_speed_mm_s REAL,
    contact_z_mm REAL,
    probe_baseline_force_n REAL,
    probe_peak_delta_force_n REAL,
    cut_peak_force_n REAL,
    cut_duration_s REAL,
    status TEXT NOT NULL CHECK (status IN ('completed', 'aborted')),
    failure_reason TEXT,
    inspection_result TEXT NOT NULL DEFAULT 'pending'
        CHECK (inspection_result IN ('pending', 'complete', 'incomplete', 'unknown')),
    trace_json TEXT NOT NULL CHECK (json_valid(trace_json)),
    CHECK (status != 'aborted' OR length(coalesce(failure_reason, '')) > 0)
);

-- HMI 작업 지시 한 건당 한 줄. 보드 크기는 지시 당시 값을 함께 남긴다.
-- 등분 모드(equal)도 실제로 자를 선 개수(count = 등분 수 - 1)와 계산된 간격(spacing_mm)으로 저장한다.
CREATE TABLE IF NOT EXISTS cut_jobs (
    job_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    mode TEXT NOT NULL CHECK (mode IN ('spacing', 'equal')),
    board_width_mm REAL NOT NULL CHECK (board_width_mm > 0),
    board_height_mm REAL NOT NULL CHECK (board_height_mm > 0),
    h_count INTEGER NOT NULL CHECK (h_count >= 0),
    h_spacing_mm REAL CHECK (h_spacing_mm IS NULL OR h_spacing_mm > 0),
    v_count INTEGER NOT NULL CHECK (v_count >= 0),
    v_spacing_mm REAL CHECK (v_spacing_mm IS NULL OR v_spacing_mm > 0),
    -- not_sent: 로봇 미연결로 미전송, running: 진행 중, completed: 성공, failed: 로봇 에러로 실패, aborted: 비상정지·사람이 멈춤
    status TEXT NOT NULL CHECK (status IN ('not_sent', 'running', 'completed', 'failed', 'aborted')),
    message TEXT,
    CHECK (h_count + v_count > 0),
    CHECK (h_count = 0 OR h_spacing_mm IS NOT NULL),
    CHECK (v_count = 0 OR v_spacing_mm IS NOT NULL)
);
