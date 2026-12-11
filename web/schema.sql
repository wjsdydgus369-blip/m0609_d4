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

-- 사람이 잰 절단 결과. 작업 한 건당 한 줄(작업 전체 결과로 본다). 로봇이 실제로 움직인 작업(성공·실패·중단)에만 입력한다.
-- cut_result: full 완전 분리, partial 일부 잘림, none 안 잘림. 고칠 수 있으며 updated_at에 마지막으로 고친 시각을 남긴다.
CREATE TABLE IF NOT EXISTS cut_measurements (
    job_id INTEGER PRIMARY KEY REFERENCES cut_jobs(job_id) ON DELETE CASCADE,
    cut_result TEXT NOT NULL CHECK (cut_result IN ('full', 'partial', 'none')),
    depth_mm REAL NOT NULL CHECK (depth_mm >= 0),
    memo TEXT,
    measured_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
