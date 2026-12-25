"""Reports, daily tasks, parent access, backups and camera selection."""

from __future__ import annotations

from datetime import date, timedelta
import sqlite3
import unittest
import zipfile

from app.database.models import TaskStatus
from app.monitoring.session_controller import SessionController
from app.services.backup_service import BackupService
from app.vision.calibration.profile import default_profile
from app.vision.camera_selection import select_camera, selected_camera_index, session_camera, study_region
from app.vision.camera_manager import canonical_camera_key
from app.vision.human_tracking.presence_engine import PresenceState
from tests.support import DatabaseTestCase
from tests.test_session_controller import decision


class ReportTests(DatabaseTestCase):
    def test_absence_and_return_reach_the_report(self) -> None:
        task = self.task_manager.ensure_today_task(self.student.id)
        session = self.sessions.create_session(self.student.id, task.id)
        controller = SessionController()
        controller.start(0.0)
        for state, now in (
            (PresenceState.PRESENT, 0.0), (PresenceState.ABSENCE_PENDING, 10.0), (PresenceState.ABSENT, 13.0),
            (PresenceState.RETURN_PENDING, 20.0), (PresenceState.PRESENT, 22.0),
        ):
            controller.update_presence(decision(state, now), now)
        controller.tick(30.0)
        self.timeline.replace_session_ledger(session.id, controller.intervals, sync_activity_segments=True)
        report = self.reports.get_session_report(session.id)
        self.assertGreaterEqual(report.absence_seconds, 7)
        self.assertEqual(report.departure_count, 1)
        self.assertEqual(report.return_count, 1)
        self.assertAlmostEqual(report.credited_seconds, 18.0, delta=0.5)

    def test_phone_time_that_stopped_the_timer_is_reported(self) -> None:
        task = self.task_manager.ensure_today_task(self.student.id)
        session = self.sessions.create_session(self.student.id, task.id)
        moment = f"{date.today().isoformat()}T10:00:0"
        self.timeline.record_interval(session.id, moment + "0", moment + "5", 5.0, "READING_LIKELY", 0.8, True)
        self.timeline.record_interval(
            session.id, moment + "5", moment + "9", 4.0, "SMARTPHONE_INTERACTION_LIKELY", 0.8, False, "phone_use"
        )
        self.assertAlmostEqual(self.reports.get_overview(self.student.id, 1, "").phone_seconds, 4.0)
        self.assertAlmostEqual(self.reports.get_week_summary(self.student.id).phone_seconds, 4.0)

    def test_every_day_of_a_period_is_listed(self) -> None:
        task = self.task_manager.ensure_today_task(self.student.id)
        days = self.reports.list_days(self.student.id, 7)
        self.assertEqual([day for day, _ in days], [date.today() - timedelta(days=offset) for offset in range(6, -1, -1)])
        self.assertEqual(days[-1][1].id, task.id)
        self.assertIsNone(days[0][1])

    def test_prompts_are_counted(self) -> None:
        task = self.task_manager.ensure_today_task(self.student.id)
        session = self.sessions.create_session(self.student.id, task.id)
        for state in ("PRESENCE_PROMPT_SHOWN", "PRESENCE_PROMPT_TIMEOUT"):
            self.events.log_event(session.id, state, "test")
        report = self.reports.get_session_report(session.id)
        self.assertEqual(report.prompt_count, 1)


class DailyTaskTests(DatabaseTestCase):
    def _created_days_ago(self, days: int) -> None:
        created = (date.today() - timedelta(days=days)).isoformat()
        with self.db.transaction() as conn:
            conn.execute("UPDATE student_profile SET created_at=?", (f"{created}T08:00:00",))

    def test_missed_days_are_recorded_once(self) -> None:
        self._created_days_ago(3)
        self.task_manager.ensure_today_task(self.student.id)
        self.task_manager.ensure_today_task(self.student.id)
        tasks = self.tasks.list_all(self.student.id)
        self.assertEqual(len(tasks), 4)
        past = [task for task in tasks if task.task_date != date.today().isoformat()]
        self.assertEqual({task.status for task in past}, {TaskStatus.NOT_COMPLETED})

    def test_future_override_leaves_today_open(self) -> None:
        self.task_manager.ensure_today_task(self.student.id)
        tomorrow = date.today() + timedelta(days=1)
        self.schedule.set_date_override(self.student.id, tomorrow.isoformat(), 30, False)
        planned = self.task_manager.sync_today_requirement_if_editable(self.student.id, tomorrow)
        self.assertEqual(planned.required_seconds, 1800)
        today = self.tasks.get_by_date(self.student.id, date.today().isoformat())
        self.assertEqual(today.status, TaskStatus.NOT_STARTED)

    def test_parent_can_excuse_an_empty_past_day(self) -> None:
        self._created_days_ago(1)
        self.task_manager.ensure_today_task(self.student.id)
        yesterday = date.today() - timedelta(days=1)
        self.schedule.set_date_override(self.student.id, yesterday.isoformat(), 0, True)
        updated = self.task_manager.sync_today_requirement_if_editable(self.student.id, yesterday)
        self.assertEqual(updated.status, TaskStatus.REST_DAY)


class ParentAccessTests(DatabaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.auth.set_initial_password("first-password")

    def test_recovery_code_sets_a_new_password_once(self) -> None:
        code = self.auth.create_recovery_code()
        ok, _ = self.auth.reset_password_with_recovery_code(code.lower().replace("-", " "), "second-password")
        self.assertTrue(ok)
        self.auth.lock()
        self.assertFalse(self.auth.verify_password("first-password")[0])
        self.assertTrue(self.auth.verify_password("second-password")[0])
        self.assertFalse(self.auth.has_recovery_code())
        self.assertFalse(self.auth.reset_password_with_recovery_code(code, "third-password")[0])

    def test_code_is_not_stored_in_plain_text(self) -> None:
        code = self.auth.create_recovery_code()
        stored = str(self.settings.get(self.auth.RECOVERY_KEY))
        self.assertNotIn(code.replace("-", ""), stored)
        self.assertTrue(stored.startswith("$argon2id$"))

    def test_wrong_codes_lock_the_password_too(self) -> None:
        self.auth.create_recovery_code()
        remaining = None
        for _ in range(self.auth.MAX_FAILED_ATTEMPTS):
            ok, remaining = self.auth.reset_password_with_recovery_code("AAAA", "second-password")
            self.assertFalse(ok)
        self.assertEqual(remaining, self.auth.LOCKOUT_SECONDS)
        self.assertFalse(self.auth.verify_password("first-password")[0])


class BackupTests(DatabaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.backups = BackupService(self.db)

    def test_restore_keeps_a_copy_of_the_replaced_data(self) -> None:
        self.settings.set("marker", "old")
        archive = self.backups.create_backup(self.folder / "saved.zip")
        self.settings.set("marker", "new")
        ok, message = self.backups.restore_backup(archive)
        self.assertTrue(ok, message)
        self.assertEqual(self.settings.get("marker"), "old")
        copies = list((self.folder / "backups").glob("auto-*.zip"))
        self.assertEqual(len(copies), 1)
        self.assertTrue(self.backups.restore_backup(copies[0])[0])
        self.assertEqual(self.settings.get("marker"), "new")

    def test_newer_or_foreign_archives_change_nothing(self) -> None:
        self.settings.set("marker", "kept")
        archive = self.backups.create_backup(self.folder / "saved.zip")
        with zipfile.ZipFile(archive) as source:
            source.extractall(self.folder / "x")
        newer = self.folder / "x" / "study_monitor.db"
        conn = sqlite3.connect(newer)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(schema_migrations)")]
        values = {name: ("2026-01-01" if name != "version" else 999) for name in columns}
        conn.execute(
            f"INSERT INTO schema_migrations ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
            tuple(values.values()),
        )
        conn.commit(); conn.close()
        with zipfile.ZipFile(self.folder / "newer.zip", "w") as target:
            target.write(newer, "study_monitor.db")
            target.write(self.folder / "x" / "manifest.json", "manifest.json")
        (self.folder / "text.zip").write_text("no archive")
        for name in ("newer.zip", "text.zip", "absent.zip"):
            self.assertFalse(self.backups.restore_backup(self.folder / name)[0], name)
        self.assertEqual(self.settings.get("marker"), "kept")


class CameraSelectionTests(DatabaseTestCase):
    def _calibrate(self, index: int) -> None:
        key = canonical_camera_key(index)
        profile = default_profile(key, index, (1280, 720)).completed(80, {}, (), "good")
        configuration = dict(self.settings.get("camera_configuration", {}) or {})
        configuration.update(resolution="1280x720", calibration_profiles={key: profile.to_dict()})
        self.settings.set("camera_configuration", configuration)

    def test_selected_camera_is_used_by_sessions(self) -> None:
        self.assertEqual(selected_camera_index(self.settings), 0)
        select_camera(self.settings, 2)
        self.assertEqual(session_camera(self.settings).index, 2)

    def test_region_applies_only_to_the_calibrated_camera(self) -> None:
        select_camera(self.settings, 1)
        self.assertIsNone(study_region(self.settings))
        self._calibrate(1)
        self.assertIsNotNone(study_region(self.settings))
        select_camera(self.settings, 0)
        self.assertIsNone(study_region(self.settings))

    def test_changed_resolution_disables_the_region(self) -> None:
        self._calibrate(0)
        configuration = self.settings.get("camera_configuration")
        configuration["resolution"] = "640x480"
        self.settings.set("camera_configuration", configuration)
        self.assertIsNone(study_region(self.settings))


if __name__ == "__main__":
    unittest.main()
