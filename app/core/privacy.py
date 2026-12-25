"""Consent, optional usage metrics, and the storage period of study records."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from app.database.connection import DatabaseManager
from app.database.repositories import AuditLogRepository, SettingsRepository

# Raise this when the notice changes in a way that needs a new decision.
PRIVACY_NOTICE_VERSION = 1

RETENTION_CHOICES = (0, 90, 180, 365)  # days; 0 keeps everything
DEFAULT_RETENTION_DAYS = 365           # for new installations only


class PrivacyManager:
    CONSENT_KEY = "privacy_consent"
    METRICS_KEY = "share_usage_metrics"
    RETENTION_KEY = "retention_days"
    HISTORY_START_KEY = "history_start"

    def __init__(self, db: DatabaseManager, settings_repo: SettingsRepository, audit_repo: AuditLogRepository) -> None:
        self.db = db
        self.settings_repo = settings_repo
        self.audit_repo = audit_repo

    # ------------------------------------------------------------- consent
    def has_consent(self) -> bool:
        record = self.settings_repo.get(self.CONSENT_KEY)
        return isinstance(record, dict) and record.get("version") == PRIVACY_NOTICE_VERSION

    def give_consent(self, share_metrics: bool) -> None:
        self.settings_repo.set(self.CONSENT_KEY, {
            "version": PRIVACY_NOTICE_VERSION, "accepted_at": datetime.now().isoformat(timespec="seconds"),
        })
        self.settings_repo.set(self.METRICS_KEY, bool(share_metrics))
        self.audit_repo.log("privacy_consent_given", f"notice={PRIVACY_NOTICE_VERSION}, metrics={bool(share_metrics)}")

    def withdraw_consent(self) -> None:
        self.settings_repo.set(self.CONSENT_KEY, None)
        self.settings_repo.set(self.METRICS_KEY, False)
        self.audit_repo.log("privacy_consent_withdrawn", "")

    def metrics_allowed(self) -> bool:
        return self.has_consent() and self.settings_repo.get(self.METRICS_KEY, False) is True

    def set_metrics_allowed(self, allowed: bool) -> None:
        if allowed != self.metrics_allowed():
            self.settings_repo.set(self.METRICS_KEY, bool(allowed))
            self.audit_repo.log("privacy_settings_changed", f"metrics={bool(allowed)}")

    # ------------------------------------------------------ storage period
    def retention_days(self) -> int:
        value = self.settings_repo.get(self.RETENTION_KEY, 0)
        return value if value in RETENTION_CHOICES else 0

    def set_retention_days(self, days: int) -> None:
        if days not in RETENTION_CHOICES:
            raise ValueError(f"Unsupported storage period: {days}")
        if days != self.retention_days():
            self.settings_repo.set(self.RETENTION_KEY, days)
            self.audit_repo.log("privacy_settings_changed", f"retention_days={days}")

    def count_expired_days(self, days: int, today: date | None = None) -> int:
        """Number of recorded days that this storage period would delete."""
        if days <= 0:
            return 0
        cutoff = ((today or date.today()) - timedelta(days=days)).isoformat()
        with self.db.read() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM daily_tasks WHERE task_date < ?", (cutoff,)).fetchone()[0])

    def delete_expired_records(self, today: date | None = None) -> int:
        """Delete records older than the chosen period; returns the deleted days."""
        days = self.retention_days()
        if days <= 0:
            return 0
        cutoff = ((today or date.today()) - timedelta(days=days)).isoformat()
        with self.db.transaction() as conn:
            # Sessions, activities, events and ledgers go with their day.
            deleted = conn.execute("DELETE FROM daily_tasks WHERE task_date < ?", (cutoff,)).rowcount
            conn.execute("DELETE FROM schedule_overrides WHERE task_date < ?", (cutoff,))
            conn.execute("DELETE FROM parent_reset_events WHERE affected_date < ?", (cutoff,))
            conn.execute("DELETE FROM notification_history WHERE created_at < ?", (cutoff,))
            conn.execute("DELETE FROM administrative_audit_log WHERE created_at < ?", (cutoff,))
        # Deleted days must not come back as missed days.
        self.settings_repo.set(self.HISTORY_START_KEY, cutoff)
        self._delete_old_copies(self.db.db_path.parent / "backups", cutoff)
        return deleted

    @staticmethod
    def _delete_old_copies(folder: Path, cutoff: str) -> None:
        for copy in folder.glob("auto-*.zip"):
            if date.fromtimestamp(copy.stat().st_mtime).isoformat() < cutoff:
                copy.unlink(missing_ok=True)
