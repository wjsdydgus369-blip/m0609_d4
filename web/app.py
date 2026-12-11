"""Flask API for collecting one SQLite row per robot cutting run."""

import json
import math
import os
from pathlib import Path
import re
import sqlite3

from flask import Flask, abort, g, jsonify, render_template, request, url_for
from werkzeug.exceptions import HTTPException


TEXT_FIELDS = ("started_at", "material", "fixture_id", "tool_tcp", "path_id", "failure_reason")
NUMBER_FIELDS = (
    "thickness_mm", "cut_speed_mm_s", "contact_z_mm", "probe_baseline_force_n",
    "probe_peak_delta_force_n", "cut_peak_force_n", "cut_duration_s",
)
NONNEGATIVE_FIELDS = {
    "thickness_mm", "cut_speed_mm_s", "probe_peak_delta_force_n", "cut_duration_s",
}
SUMMARY_COLUMNS = (
    "run_id, created_at, started_at, sample_id, material, thickness_mm, fixture_id, "
    "tool_tcp, path_id, cut_speed_mm_s, contact_z_mm, probe_baseline_force_n, "
    "probe_peak_delta_force_n, cut_peak_force_n, cut_duration_s, status, failure_reason, "
    "inspection_result"
)
RUN_ID_PATTERN = re.compile(r"[a-zA-Z0-9_-]{1,80}")


def text_value(value, field, *, required=False):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > 240:
        abort(400, description=f"{field} must be a non-empty string of up to 240 characters.")
    return value.strip()


def number_value(value, field, *, nonnegative=False):
    if type(value) not in (int, float):
        abort(400, description=f"{field} must be a finite number.")
    try:
        number = float(value)
    except OverflowError:
        abort(400, description=f"{field} must be a finite number.")
    if not math.isfinite(number) or (nonnegative and number < 0):
        requirement = "a non-negative finite number" if nonnegative else "a finite number"
        abort(400, description=f"{field} must be {requirement}.")
    return number


def validate_trace(value, status):
    phases = ("probe", "cut")
    if not isinstance(value, dict) or value.keys() - set(phases):
        abort(400, description="trace must be an object with probe and cut arrays.")
    trace = {}
    for phase in phases:
        points = value.get(phase, [])
        if not isinstance(points, list) or (status == "completed" and not points):
            abort(400, description=f"trace.{phase} must be an array; completed runs need points in both phases.")
        last_time = -1.0
        trace[phase] = []
        for index, point in enumerate(points):
            label = f"trace.{phase}[{index}]"
            if not isinstance(point, list) or len(point) != 3:
                abort(400, description=f"{label} must be [elapsed_s, displacement_mm, force_n].")
            elapsed = number_value(point[0], f"{label}.elapsed_s", nonnegative=True)
            if elapsed < last_time:
                abort(400, description=f"{label} is out of time order.")
            displacement = number_value(point[1], f"{label}.displacement_mm")
            force = number_value(point[2], f"{label}.force_n")
            trace[phase].append([elapsed, displacement, force])
            last_time = elapsed
    return trace


def validate_run(data):
    if not isinstance(data, dict):
        abort(400, description="Send a JSON object.")
    unknown = data.keys() - {"sample_id", "status", "trace", *TEXT_FIELDS, *NUMBER_FIELDS}
    if unknown:
        abort(400, description=f"Unknown fields: {', '.join(sorted(unknown))}.")
    status = data.get("status")
    if status not in ("completed", "aborted"):
        abort(400, description="status must be completed or aborted.")
    run = {"sample_id": text_value(data.get("sample_id"), "sample_id", required=True), "status": status}
    for field in TEXT_FIELDS:
        run[field] = text_value(data.get(field), field, required=field == "failure_reason" and status == "aborted")
    for field in NUMBER_FIELDS:
        value = data.get(field)
        run[field] = None if value is None else number_value(value, field, nonnegative=field in NONNEGATIVE_FIELDS)
    trace = validate_trace(data.get("trace", {}), status)
    run["trace_json"] = json.dumps(trace, allow_nan=False, separators=(",", ":"))
    return run


def run_details(row):
    details = dict(row)
    details["trace"] = json.loads(details.pop("trace_json"))
    return details


def create_app():
    app = Flask(__name__)
    db_path = Path(os.environ.get("CUTTING_DB_PATH") or Path(app.instance_path) / "cutting.db")
    app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
    db_path.parent.mkdir(parents=True, exist_ok=True)

    def database():
        if "db" not in g:
            g.db = sqlite3.connect(db_path, timeout=5)
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_database(_error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    with app.app_context():
        schema = Path(app.root_path) / "schema.sql"
        database().executescript(schema.read_text(encoding="utf-8"))

    @app.errorhandler(HTTPException)
    def json_error(error):
        response = error.get_response()
        response.set_data(app.json.dumps({"error": error.description}))
        response.content_type = "application/json"
        return response

    def find_run(run_id):
        row = database().execute("SELECT * FROM cut_runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            abort(404, description="Run not found.")
        return row

    @app.get("/")
    @app.get("/hmi")
    def operator_monitor():
        return render_template("monitor.html", mode="hmi")

    @app.get("/analysis")
    def analysis_monitor():
        return render_template("monitor.html", mode="analysis")

    @app.get("/health")
    def health():
        database().execute("SELECT 1 FROM cut_runs LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.put("/api/runs/<run_id>")
    def save_run(run_id):
        if not RUN_ID_PATTERN.fullmatch(run_id):
            abort(400, description="Run ID must use 1–80 letters, digits, hyphens or underscores.")
        run = validate_run(request.get_json())
        fields = ", ".join(run)
        placeholders = ", ".join("?" for _ in run)
        with database() as connection:
            inserted = connection.execute(
                f"INSERT INTO cut_runs (run_id, {fields}) VALUES (?, {placeholders}) "
                "ON CONFLICT(run_id) DO NOTHING",
                (run_id, *run.values()),
            ).rowcount
            row = find_run(run_id)
            if not inserted and any(row[field] != value for field, value in run.items()):
                abort(409, description="This run ID already has different measurement data.")
        response = jsonify(run_details(row))
        response.status_code = 201 if inserted else 200
        response.headers["Location"] = url_for("get_run", run_id=run_id)
        return response

    @app.get("/api/runs")
    def list_runs():
        try:
            limit = int(request.args.get("limit", 50))
            offset = int(request.args.get("offset", 0))
        except ValueError:
            abort(400, description="limit and offset must be integers.")
        if not 1 <= limit <= 200 or not 0 <= offset <= 2**63 - 1:
            abort(400, description="Use limit between 1 and 200 and a valid non-negative offset.")
        rows = database().execute(
            f"SELECT {SUMMARY_COLUMNS} FROM cut_runs ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return {"runs": [dict(row) for row in rows], "limit": limit, "offset": offset}

    @app.get("/api/runs/<run_id>")
    def get_run(run_id):
        return run_details(find_run(run_id))

    @app.patch("/api/runs/<run_id>/inspection")
    def set_inspection(run_id):
        data = request.get_json()
        if (
            not isinstance(data, dict) or data.keys() != {"inspection_result"}
            or data["inspection_result"] not in ("pending", "complete", "incomplete", "unknown")
        ):
            abort(400, description="Send inspection_result as pending, complete, incomplete or unknown.")
        with database() as connection:
            updated = connection.execute(
                "UPDATE cut_runs SET inspection_result = ? WHERE run_id = ?",
                (data["inspection_result"], run_id),
            ).rowcount
            if not updated:
                abort(404, description="Run not found.")
            row = find_run(run_id)
        return run_details(row)

    return app
