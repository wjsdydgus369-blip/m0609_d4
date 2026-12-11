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
