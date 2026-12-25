"""Consent, storage period, usage metrics, access protection and accessible names."""

from __future__ import annotations

from datetime import date, timedelta
import importlib.util
import json
import os
import sqlite3
import unittest
from unittest import mock
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.config import LEGAL_DIR, PROJECT_ROOT, SUPPORTED_LANGUAGES
from app.core import usage_metrics
from app.core.privacy import PrivacyManager
from app.database.repositories import clean_name
from app.localization import get_i18n
from app.services.backup_service import BackupService
from app.services.email_service import EmailService, SmtpConfig
from app.services.report_service import plain_cell
from app.ui.dialogs.first_launch_wizard import FirstLaunchWizard
from app.ui.dialogs.privacy_dialogs import LegalTextDialog, PrivacyConsentDialog
from app.ui.themes.theme import DARK_PALETTE, LIGHT_PALETTE
from tests.support import DatabaseTestCase, unnamed_controls
from tests.test_interface import ThemeTests


class PrivacyTests(DatabaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.privacy = PrivacyManager(self.db, self.settings, self.audit)

    def test_consent_is_separate_from_metrics_and_can_be_withdrawn(self) -> None:
        self.assertFalse(self.privacy.has_consent())
        self.settings.set(PrivacyManager.METRICS_KEY, True)
        self.assertFalse(self.privacy.metrics_allowed())
        self.privacy.give_consent(False)
        self.assertTrue(self.privacy.has_consent())
        self.assertFalse(self.privacy.metrics_allowed())
        self.privacy.set_metrics_allowed(True)
        self.assertTrue(self.privacy.metrics_allowed())
        self.privacy.withdraw_consent()
        self.assertFalse(self.privacy.has_consent() or self.privacy.metrics_allowed())

    def test_changed_notice_asks_again(self) -> None:
        self.privacy.give_consent(False)
        with mock.patch("app.core.privacy.PRIVACY_NOTICE_VERSION", 2):
            self.assertFalse(self.privacy.has_consent())

    def test_expired_days_are_deleted_and_stay_deleted(self) -> None:
        old = date.today() - timedelta(days=200)
        with self.db.transaction() as conn:
            conn.execute("UPDATE student_profile SET created_at = ?", (f"{old.isoformat()}T08:00:00",))
        self.task_manager.ensure_today_task(self.student.id)
        before = len(self.tasks.list_recent(self.student.id, 1000))
        self.assertGreater(before, 150)
        self.assertEqual(self.privacy.delete_expired_records(), 0)  # nothing is deleted without a choice
        self.privacy.set_retention_days(90)
        expected = self.privacy.count_expired_days(90)
        self.assertGreater(expected, 0)
        self.assertEqual(self.privacy.delete_expired_records(), expected)
        self.task_manager.ensure_today_task(self.student.id)
        self.assertEqual(self.privacy.count_expired_days(90), 0)
        self.assertEqual(len(self.tasks.list_recent(self.student.id, 1000)), before - expected)

    def test_legal_texts_exist_in_every_language(self) -> None:
        self.addCleanup(get_i18n().set_language, get_i18n().language)
        application = QApplication.instance() or QApplication([])
        self.assertIsNotNone(application)
        for language in SUPPORTED_LANGUAGES:
            get_i18n().set_language(language)
            for kind in ("privacy", "terms"):
                self.assertTrue((LEGAL_DIR / f"{kind}.{language}.md").is_file())
                dialog = LegalTextDialog(kind)
                self.assertGreater(len(dialog.view.toPlainText()), 1000)
        json.loads((LEGAL_DIR / "publisher.json").read_text(encoding="utf-8"))


class UsageMetricsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(usage_metrics.set_allowed, False)

    def test_metrics_are_held_back_until_allowed(self) -> None:
        usage_metrics.set_allowed(True)
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://proxy.example:8080", "NO_PROXY": "*"}):
            usage_metrics.set_allowed(False)
            self.assertEqual(os.environ["HTTPS_PROXY"], usage_metrics.CLOSED_PROXY)
            self.assertNotIn("NO_PROXY", os.environ)
            with usage_metrics.original_environment():
                self.assertEqual(os.environ["HTTPS_PROXY"], "http://proxy.example:8080")
            self.assertEqual(os.environ["HTTPS_PROXY"], usage_metrics.CLOSED_PROXY)
            usage_metrics.set_allowed(True)
            self.assertEqual(os.environ["HTTPS_PROXY"], "http://proxy.example:8080")
            self.assertEqual(os.environ["NO_PROXY"], "*")


class AccessTests(DatabaseTestCase):
    def test_lockouts_become_longer_and_end_with_the_right_password(self) -> None:
        self.auth.set_initial_password("a-long-password")
        waits = []
        for _ in range(3):
            for _ in range(self.auth.MAX_FAILED_ATTEMPTS):
                result = self.auth.verify_password("wrong")
            waits.append(result[1])
            self.auth.auth_repo.update_attempts(0, None)  # the waiting time is over
        self.assertEqual(waits, [60, 120, 240])
        self.assertTrue(self.auth.verify_password("a-long-password")[0])
        self.assertEqual(self.auth._lockout_count(), 0)

    def test_short_new_password_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.auth.set_initial_password("1234567")

    def test_password_is_not_stored_readable(self) -> None:
        self.auth.set_initial_password("a-long-password")
        self.assertTrue(self.auth.auth_repo.get().password_hash.startswith("$argon2id$"))

    def test_mail_without_encryption_is_refused(self) -> None:
        config = SmtpConfig(enabled=True, server="mail.example", encryption="NONE", sender_email="a@b.example",
                            recipient_email="c@d.example")
        with mock.patch("smtplib.SMTP") as smtp, mock.patch("smtplib.SMTP_SSL") as smtp_ssl:
            ok, _ = EmailService.send_email(config, "", "subject", "body")
        self.assertFalse(ok)
        smtp.assert_not_called()
        smtp_ssl.assert_not_called()

    def test_free_text_is_harmless(self) -> None:
        self.assertEqual(plain_cell("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(plain_cell("read chapter 2"), "read chapter 2")
        self.assertEqual(clean_name(" <b>Sara</b>\nAli "), "bSara/b Ali")

    def test_model_with_another_checksum_is_refused(self) -> None:
        spec = importlib.util.spec_from_file_location("setup_models", PROJECT_ROOT / "scripts" / "setup_models.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        changed = self.folder / "model.task"
        changed.write_bytes(b"x" * 100)
        self.assertFalse(module.is_genuine(changed, module.MODELS[0]))


class RestoreTests(DatabaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.backups = BackupService(self.db)
        self.archive = self.folder / "copy.zip"

    def test_mail_is_switched_off_when_the_route_changes(self) -> None:
        self.settings.set("smtp_server", "other.example")
        self.settings.set("email_enabled", True)
        self.backups.create_backup(self.archive)
        self.settings.set("smtp_server", "mail.example")
        self.assertEqual(self.backups.restore_backup(self.archive), (True, ""))
        self.assertEqual(self.settings.get("smtp_server"), "other.example")
        self.assertFalse(self.settings.get("email_enabled"))

    def test_foreign_trigger_and_oversized_file_are_refused(self) -> None:
        with mock.patch.object(BackupService, "MAX_DATABASE_BYTES", 10):
            self.backups.create_backup(self.archive)
            self.assertFalse(self.backups.restore_backup(self.archive)[0])
        with zipfile.ZipFile(self.archive) as source:
            source.extractall(self.folder / "changed")
        database = self.folder / "changed" / "study_monitor.db"
        connection = sqlite3.connect(database)
        connection.execute("CREATE TRIGGER t AFTER INSERT ON daily_tasks BEGIN DELETE FROM daily_tasks; END")
        connection.commit()
        connection.close()
        with zipfile.ZipFile(self.archive, "w") as target:
            for name in ("study_monitor.db", "manifest.json"):
                target.write(self.folder / "changed" / name, name)
        self.assertFalse(self.backups.restore_backup(self.archive)[0])


class AccessibilityTests(unittest.TestCase):
    def test_field_borders_and_focus_rings_are_visible(self) -> None:
        contrast = ThemeTests._contrast
        for palette in (LIGHT_PALETTE, DARK_PALETTE):
            for ground in (palette.bg, palette.surface, palette.surface_alt):
                self.assertGreaterEqual(contrast(palette.field_border, ground), 3, f"{palette.name}: {ground}")
                self.assertGreaterEqual(contrast(palette.primary, ground), 3, f"{palette.name}: {ground}")
            self.assertGreaterEqual(contrast(palette.focus_on_primary, palette.primary), 3, palette.name)

    def test_consent_starts_unticked_and_is_required(self) -> None:
        application = QApplication.instance() or QApplication([])
        dialog = PrivacyConsentDialog()
        self.assertFalse(dialog.panel.is_accepted() or dialog.panel.metrics_allowed() or dialog.accept_btn.isEnabled())
        dialog.panel.consent_cb.setChecked(True)
        self.assertTrue(dialog.accept_btn.isEnabled())
        self.assertEqual(unnamed_controls(dialog), [])
        self.assertIsNotNone(application)

    def test_wizard_stops_at_the_privacy_page_without_consent(self) -> None:
        application = QApplication.instance() or QApplication([])
        self.assertIsNotNone(application)
        wizard = FirstLaunchWizard()
        self.assertEqual(unnamed_controls(wizard), [])
        wizard.stack.setCurrentIndex(FirstLaunchWizard.PRIVACY)
        with mock.patch("app.ui.dialogs.first_launch_wizard.QMessageBox.warning") as warning:
            wizard._go_next()
            self.assertEqual(wizard.stack.currentIndex(), FirstLaunchWizard.PRIVACY)
            warning.assert_called_once()
            wizard.consent.consent_cb.setChecked(True)
            wizard._go_next()
        self.assertEqual(wizard.stack.currentIndex(), FirstLaunchWizard.PASSWORD)


if __name__ == "__main__":
    unittest.main()
