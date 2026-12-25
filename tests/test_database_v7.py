"""Isolated SQLite V7 migration and V2 ledger compatibility tests."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.database.connection import DatabaseManager
from app.database.migrations import initialize_database
from app.database.repositories import ActivityTimelineRepository
from app.monitoring.session_controller import SessionController
from tests.test_session_controller import decision
from app.vision.human_tracking.presence_engine import PresenceState


class DatabaseV7Tests(unittest.TestCase):
    def test_additive_schema_and_ledger_round_trip(self) -> None:
        with TemporaryDirectory() as directory:
            db = DatabaseManager(Path(directory) / "isolated.db")
            initialize_database(db)
            with db.transaction() as conn:
                version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
                self.assertEqual(version, 7)
                conn.execute(
                    "INSERT INTO student_profile (name, avatar_icon, is_active, created_at, updated_at) VALUES ('Test', 'book', 1, '2026-01-01', '2026-01-01')"
                )
                student_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                conn.execute(
                    "INSERT INTO daily_tasks (student_id, task_date, required_seconds, status, created_at, updated_at) VALUES (?, '2026-12-16', 600, 'IN_PROGRESS', '2026-01-01', '2026-01-01')",
                    (student_id,),
                )
                task_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                conn.execute(
                    "INSERT INTO study_sessions (student_id, daily_task_id, started_at, credited_seconds, total_elapsed_seconds, break_seconds, status, last_autosave_at) VALUES (?, ?, '2026-01-01', 0, 0, 0, 'ACTIVE', '2026-01-01')",
                    (student_id, task_id),
                )
                session_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

            controller = SessionController()
            controller.start(0.0)
            controller.update_presence(decision(PresenceState.RETURN_PENDING, 0.0), 0.0)
            controller.update_presence(decision(PresenceState.PRESENT, 2.0), 2.0)
            controller.tick(5.0)
            repo = ActivityTimelineRepository(db)
            repo.replace_session_ledger(
                session_id,
                controller.intervals,
                sync_activity_segments=True,
                source_camera_ids=["opencv:test:0"],
            )
            rows = repo.list_session_ledger(session_id)
            self.assertEqual(len(rows), len(controller.intervals))
            self.assertAlmostEqual(sum(float(row["duration_seconds"]) for row in rows), 5.0)
            with db.read() as conn:
                historical = conn.execute("SELECT COUNT(*) FROM session_activity_segments WHERE session_id=?", (session_id,)).fetchone()[0]
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            self.assertGreater(historical, 0)
            self.assertEqual(integrity, "ok")


if __name__ == "__main__":
    unittest.main()
