"""Local backup creation, validation, restore, and full data reset."""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from app.config import APP_VERSION, DB_SCHEMA_VERSION, clear_logs
from app.localization import tr
from app.database.connection import DatabaseManager
from app.database.migrations import initialize_database
from app.database.repositories import SettingsRepository

logger = logging.getLogger(__name__)


class BackupService:
    """Handles safe SQLite hot backups, zip validation, restore, and reset."""

    REQUIRED_TABLES = {
        "student_profile",
        "parent_authentication",
        "application_settings",
        "weekly_schedule",
        "daily_tasks",
        "study_sessions",
    }

    def __init__(self, db_manager: DatabaseManager) -> None:
        self.db_manager = db_manager

    MAX_DATABASE_BYTES = 512 * 1024 * 1024
    MAX_MANIFEST_BYTES = 64 * 1024
    MAIL_ROUTE_KEYS = ("smtp_server", "smtp_port", "smtp_encryption", "smtp_username", "parent_email")

    # Automatic copies made before a restore.
    SAFETY_COPIES_KEPT = 5

    def create_safety_backup(self, reason: str) -> Path:
        """Copy the live database next to it before it gets replaced."""
        folder = self.db_manager.db_path.parent / "backups"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        saved = self.create_backup(folder / f"auto-{stamp}-before-{reason}.zip")
        for outdated in sorted(folder.glob("auto-*.zip"))[:-self.SAFETY_COPIES_KEPT]:
            outdated.unlink(missing_ok=True)
        return saved

    def create_backup(self, destination_zip: Path) -> Path:
        destination_zip.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_db = Path(tmpdir) / "study_monitor.db"
            # Consistent SQLite online backup
            src_conn = self.db_manager.connect()
            try:
                dst_conn = sqlite3.connect(str(tmp_db))
                try:
                    src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
            finally:
                src_conn.close()

            manifest = {
                "app": "Study Monitor",
                "app_version": APP_VERSION,
                "schema_version": DB_SCHEMA_VERSION,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            manifest_path = Path(tmpdir) / "manifest.json"
            manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

            with zipfile.ZipFile(destination_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(tmp_db, arcname="study_monitor.db")
                zf.write(manifest_path, arcname="manifest.json")

        logger.info("Created backup at %s", destination_zip)
        return destination_zip

    def restore_backup(self, source_zip: Path) -> tuple[bool, str]:
        if not source_zip.exists() or not zipfile.is_zipfile(source_zip):
            return False, tr("backup.err_not_zip")

        with tempfile.TemporaryDirectory() as tmpdir:
            try:
                with zipfile.ZipFile(source_zip, "r") as zf:
                    names = set(zf.namelist())
                    if "study_monitor.db" not in names or "manifest.json" not in names:
                        return False, tr("backup.err_missing_files")
                    if (
                        zf.getinfo("study_monitor.db").file_size > self.MAX_DATABASE_BYTES
                        or zf.getinfo("manifest.json").file_size > self.MAX_MANIFEST_BYTES
                    ):
                        return False, tr("backup.err_too_large")
                    zf.extract("study_monitor.db", tmpdir)
                    zf.extract("manifest.json", tmpdir)
            except Exception as exc:
                return False, tr("backup.err_unreadable", error=exc)

            extracted_db = Path(tmpdir) / "study_monitor.db"
            try:
                conn = sqlite3.connect(str(extracted_db))
                try:
                    integrity = conn.execute("PRAGMA integrity_check;").fetchone()
                    if not integrity or integrity[0] != "ok":
                        return False, tr("backup.err_integrity")
                    tables = {
                        r[0]
                        for r in conn.execute(
                            "SELECT name FROM sqlite_master WHERE type='table'"
                        ).fetchall()
                    }
                    if not self.REQUIRED_TABLES.issubset(tables):
                        return False, tr("backup.err_tables")
                    if conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger', 'view')").fetchone():
                        # The application creates neither, so this is not its own file.
                        return False, tr("backup.err_tables")
                    version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] or 0
                    if int(version) > DB_SCHEMA_VERSION:
                        return False, tr("backup.err_newer")
                finally:
                    conn.close()
            except Exception as exc:
                return False, tr("backup.err_validation", error=exc)

            try:
                self.create_safety_backup("restore")
            except Exception as exc:
                logger.exception("Safety backup before restore failed")
                return False, tr("backup.err_safety_copy", error=exc)

            mail_route = self._mail_route()

            # Remove WAL/SHM sidecar files before replacing live DB
            for suffix in ("-wal", "-shm"):
                sidecar = Path(str(self.db_manager.db_path) + suffix)
                if sidecar.exists():
                    sidecar.unlink()

            shutil.copy2(extracted_db, self.db_manager.db_path)
            initialize_database(self.db_manager)
            if self._mail_route() != mail_route:
                # The stored mail password must not go to a server from a file
                # before the parent has looked at the settings.
                SettingsRepository(self.db_manager).set("email_enabled", False)

        logger.info("Restored backup from %s", source_zip)
        return True, ""

    def _mail_route(self) -> tuple[object, ...]:
        settings = SettingsRepository(self.db_manager)
        return tuple(settings.get(key) for key in self.MAIL_ROUTE_KEYS)

    def reset_all_data(self) -> None:
        """Permanently delete everything, automatic copies and logs included."""
        db_path = self.db_manager.db_path
        for copy in (db_path.parent / "backups").glob("auto-*.zip"):
            copy.unlink(missing_ok=True)
        for suffix in ("", "-wal", "-shm"):
            target = Path(str(db_path) + suffix)
            if target.exists():
                target.unlink()
        clear_logs(db_path.parent / "logs")
        initialize_database(self.db_manager)
        logger.warning("All local Study Monitor database data was reset.")
