"""Automatic SQLite schema creation and versioned migrations."""

from __future__ import annotations

import logging

from app.config import DB_SCHEMA_VERSION
from app.database.connection import DatabaseManager

logger = logging.getLogger(__name__)


SCHEMA_V1_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS student_profile (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    avatar_icon TEXT NOT NULL DEFAULT 'book',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS parent_authentication (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    password_hash TEXT NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS application_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS weekly_schedule (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES student_profile(id) ON DELETE CASCADE,
    day_of_week INTEGER NOT NULL CHECK (day_of_week BETWEEN 0 AND 6),
    required_minutes INTEGER NOT NULL CHECK (required_minutes >= 0),
    is_rest_day INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    UNIQUE(student_id, day_of_week)
);

CREATE TABLE IF NOT EXISTS schedule_overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES student_profile(id) ON DELETE CASCADE,
    task_date TEXT NOT NULL,
    required_minutes INTEGER NOT NULL CHECK (required_minutes >= 0),
    is_rest_day INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(student_id, task_date)
);

CREATE TABLE IF NOT EXISTS daily_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES student_profile(id) ON DELETE CASCADE,
    task_date TEXT NOT NULL,
    required_seconds INTEGER NOT NULL CHECK (required_seconds >= 0),
    credited_seconds INTEGER NOT NULL DEFAULT 0 CHECK (credited_seconds >= 0),
    total_session_seconds INTEGER NOT NULL DEFAULT 0 CHECK (total_session_seconds >= 0),
    break_seconds INTEGER NOT NULL DEFAULT 0 CHECK (break_seconds >= 0),
    session_count INTEGER NOT NULL DEFAULT 0 CHECK (session_count >= 0),
    status TEXT NOT NULL,
    is_rest_day INTEGER NOT NULL DEFAULT 0,
    completed_at TEXT,
    completion_notified INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(student_id, task_date)
);

CREATE INDEX IF NOT EXISTS idx_daily_tasks_student_date
    ON daily_tasks(student_id, task_date DESC);

CREATE TABLE IF NOT EXISTS study_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES student_profile(id) ON DELETE CASCADE,
    daily_task_id INTEGER NOT NULL REFERENCES daily_tasks(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    credited_seconds INTEGER NOT NULL DEFAULT 0 CHECK (credited_seconds >= 0),
    total_elapsed_seconds INTEGER NOT NULL DEFAULT 0 CHECK (total_elapsed_seconds >= 0),
    break_seconds INTEGER NOT NULL DEFAULT 0 CHECK (break_seconds >= 0),
    status TEXT NOT NULL,
    end_reason TEXT NOT NULL DEFAULT '',
    last_autosave_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_study_sessions_task
    ON study_sessions(daily_task_id, started_at DESC);

CREATE TABLE IF NOT EXISTS activity_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES study_sessions(id) ON DELETE CASCADE,
    timestamp TEXT NOT NULL,
    state TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_activity_events_session
    ON activity_events(session_id, timestamp DESC);

CREATE TABLE IF NOT EXISTS notification_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL REFERENCES student_profile(id) ON DELETE CASCADE,
    daily_task_id INTEGER REFERENCES daily_tasks(id) ON DELETE SET NULL,
    channel TEXT NOT NULL,
    recipient TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_notification_history_created
    ON notification_history(created_at DESC);

CREATE TABLE IF NOT EXISTS administrative_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_log_created
    ON administrative_audit_log(created_at DESC);
"""


SCHEMA_V2_SQL = """
CREATE TABLE IF NOT EXISTS camera_configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_key TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    camera_index INTEGER NOT NULL DEFAULT 0,
    role TEXT NOT NULL DEFAULT 'front',
    is_primary INTEGER NOT NULL DEFAULT 0,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    resolution_width INTEGER NOT NULL DEFAULT 1280,
    resolution_height INTEGER NOT NULL DEFAULT 720,
    target_fps INTEGER NOT NULL DEFAULT 20,
    roi_json TEXT NOT NULL DEFAULT '{}',
    is_calibrated INTEGER NOT NULL DEFAULT 0,
    calibrated_at TEXT,
    calibration_status TEXT NOT NULL DEFAULT 'calibration_required',
    mirror_horizontal INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
"""

SCHEMA_V3_SQL = """
CREATE TABLE IF NOT EXISTS camera_diagnostic_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES study_sessions(id) ON DELETE CASCADE,
    timestamp TEXT NOT NULL,
    camera_id TEXT NOT NULL,
    category TEXT NOT NULL,
    evidence_quality REAL NOT NULL DEFAULT 0,
    decision_reason TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_camera_diagnostics_session ON camera_diagnostic_events(session_id, timestamp DESC);
"""

SCHEMA_V4_SQL = """
CREATE TABLE IF NOT EXISTS session_activity_segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES study_sessions(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    duration_seconds REAL NOT NULL DEFAULT 0 CHECK (duration_seconds >= 0),
    primary_activity TEXT NOT NULL,
    evidence_quality REAL NOT NULL DEFAULT 0,
    credited INTEGER NOT NULL DEFAULT 0,
    non_credit_reason TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_activity_segments_session
    ON session_activity_segments(session_id, started_at ASC);

CREATE TABLE IF NOT EXISTS session_activity_summaries (
    session_id INTEGER PRIMARY KEY REFERENCES study_sessions(id) ON DELETE CASCADE,
    summary_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS parent_reset_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reset_uid TEXT NOT NULL UNIQUE,
    student_id INTEGER NOT NULL REFERENCES student_profile(id) ON DELETE CASCADE,
    reset_type TEXT NOT NULL,
    affected_date TEXT NOT NULL,
    affected_session_ids TEXT NOT NULL DEFAULT '',
    previous_effective_progress INTEGER NOT NULL DEFAULT 0,
    new_effective_progress INTEGER NOT NULL DEFAULT 0,
    previous_goal INTEGER NOT NULL DEFAULT 0,
    new_goal INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_parent_resets_student_date
    ON parent_reset_events(student_id, affected_date DESC, id DESC);
"""


SCHEMA_V7_SQL = """
CREATE TABLE IF NOT EXISTS session_interval_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES study_sessions(id) ON DELETE CASCADE,
    sequence_no INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT NOT NULL,
    duration_seconds REAL NOT NULL DEFAULT 0 CHECK (duration_seconds >= 0),
    accounting_category TEXT NOT NULL,
    presence_state TEXT NOT NULL,
    decision_reason TEXT NOT NULL DEFAULT '',
    temporary_track_id INTEGER,
    UNIQUE(session_id, sequence_no)
);
CREATE INDEX IF NOT EXISTS idx_session_interval_ledger_time
    ON session_interval_ledger(session_id, sequence_no);
"""


def _utc_now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def initialize_database(db: DatabaseManager) -> None:
    """Ensure the SQLite schema exists and apply backward-compatible migrations."""
    # executescript() manages its own transaction in Python's sqlite3 module.
    with db.read() as conn:
        conn.executescript(SCHEMA_V1_SQL)
        conn.executescript(SCHEMA_V2_SQL)
        conn.executescript(SCHEMA_V3_SQL)
        conn.executescript(SCHEMA_V4_SQL)
        conn.executescript(SCHEMA_V7_SQL)

    with db.transaction() as conn:
        row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        current_version = int(row["v"]) if row and row["v"] is not None else 0

        if current_version < 1:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (1, _utc_now_iso()),
            )
            logger.info("Initialized Study Monitor SQLite schema at version 1")

        if current_version < 2:
            cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(study_sessions)").fetchall()
            }
            if "unverified_seconds" not in cols:
                conn.execute(
                    "ALTER TABLE study_sessions ADD COLUMN unverified_seconds INTEGER NOT NULL DEFAULT 0"
                )
            if "paused_seconds" not in cols:
                conn.execute(
                    "ALTER TABLE study_sessions ADD COLUMN paused_seconds INTEGER NOT NULL DEFAULT 0"
                )
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (2, _utc_now_iso()),
            )
            logger.info("Migrated Study Monitor SQLite schema to version %d", DB_SCHEMA_VERSION)

        if current_version < 3:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (3, _utc_now_iso()),
            )
            logger.info("Migrated Study Monitor SQLite schema to version 3")

        if current_version < 4:
            session_cols = {r["name"] for r in conn.execute("PRAGMA table_info(study_sessions)").fetchall()}
            if "effective_contribution_seconds" not in session_cols:
                conn.execute("ALTER TABLE study_sessions ADD COLUMN effective_contribution_seconds INTEGER NOT NULL DEFAULT 0")
                conn.execute("UPDATE study_sessions SET effective_contribution_seconds = credited_seconds")
            if "contribution_invalidated" not in session_cols:
                conn.execute("ALTER TABLE study_sessions ADD COLUMN contribution_invalidated INTEGER NOT NULL DEFAULT 0")
            if "reset_status" not in session_cols:
                conn.execute("ALTER TABLE study_sessions ADD COLUMN reset_status TEXT NOT NULL DEFAULT ''")
            if "required_seconds_snapshot" not in session_cols:
                conn.execute("ALTER TABLE study_sessions ADD COLUMN required_seconds_snapshot INTEGER NOT NULL DEFAULT 0")
                conn.execute("UPDATE study_sessions SET required_seconds_snapshot = COALESCE((SELECT required_seconds FROM daily_tasks WHERE daily_tasks.id = study_sessions.daily_task_id), 0)")
            task_cols = {r["name"] for r in conn.execute("PRAGMA table_info(daily_tasks)").fetchall()}
            if "completion_revision" not in task_cols:
                conn.execute("ALTER TABLE daily_tasks ADD COLUMN completion_revision INTEGER NOT NULL DEFAULT 0")
            if "manual_effective_adjustment_seconds" not in task_cols:
                conn.execute("ALTER TABLE daily_tasks ADD COLUMN manual_effective_adjustment_seconds INTEGER NOT NULL DEFAULT 0")
                conn.execute("UPDATE daily_tasks SET manual_effective_adjustment_seconds = credited_seconds - COALESCE((SELECT SUM(credited_seconds) FROM study_sessions WHERE study_sessions.daily_task_id = daily_tasks.id), 0)")
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (4, _utc_now_iso()),
            )
            logger.info("Migrated Study Monitor SQLite schema to version 4")

        if current_version < 5:
            segment_cols = {r["name"] for r in conn.execute("PRAGMA table_info(session_activity_segments)").fetchall()}
            if "source_camera_ids_json" not in segment_cols:
                conn.execute("ALTER TABLE session_activity_segments ADD COLUMN source_camera_ids_json TEXT NOT NULL DEFAULT '[]'")
            if "classification_timestamp" not in segment_cols:
                conn.execute("ALTER TABLE session_activity_segments ADD COLUMN classification_timestamp TEXT NOT NULL DEFAULT ''")
            if "evidence_tags_json" not in segment_cols:
                conn.execute("ALTER TABLE session_activity_segments ADD COLUMN evidence_tags_json TEXT NOT NULL DEFAULT '[]'")
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (5, _utc_now_iso()),
            )
            logger.info("Migrated Study Monitor SQLite schema to version 5")

        if current_version < 6:
            # Historical prompt outcomes reuse activity_events. Only an index
            # was required; historical rows are never rewritten.
            conn.execute("CREATE INDEX IF NOT EXISTS idx_activity_events_state ON activity_events(session_id, state, timestamp DESC)")
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (6, _utc_now_iso()),
            )
            logger.info("Migrated Study Monitor SQLite schema to version 6")

        if current_version < 7:
            conn.executescript(SCHEMA_V7_SQL)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (7, _utc_now_iso()),
            )
            logger.info("Migrated Study Monitor SQLite schema to version 7")
