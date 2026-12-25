"""Translations, session messages, and an off-screen walk through the window."""

from __future__ import annotations

import json
import os
import re
import string
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.config import (
    ICONS_DIR, LOCALIZATION_DIR, PROJECT_ROOT, SUPPORTED_LANGUAGES, DetectionThresholds, matching_sensitivity,
    upgrade_stored_thresholds,
)
from app.localization import get_i18n
from app.monitoring.session_controller import AccountingCategory, SessionState
from app.ui.components.widgets import AVATAR_ICONS, TASK_STATUS_STYLE
from app.ui.main_window import MainWindow
from app.ui.screens.study_session_screen import StudySessionScreen
from app.ui.session_status import describe_session
from app.ui.themes.theme import DARK_PALETTE, LIGHT_PALETTE
from app.vision.human_tracking.presence_engine import PresenceState
from tests.support import unnamed_controls
from tests.test_human_tracking_phase1_1 import CoordinatorHarness

CATALOGS = {
    code: json.loads((LOCALIZATION_DIR / f"{code}.json").read_text(encoding="utf-8")) for code in SUPPORTED_LANGUAGES
}


class TranslationTests(unittest.TestCase):
    def test_catalogs_have_the_same_keys_and_placeholders(self) -> None:
        reference = CATALOGS["en"]
        for code, catalog in CATALOGS.items():
            self.assertEqual(set(catalog), set(reference), code)
            for key, text in catalog.items():
                fields = {item[1] for item in string.Formatter().parse(text) if item[1]}
                expected = {item[1] for item in string.Formatter().parse(reference[key]) if item[1]}
                self.assertEqual(fields, expected, f"{code}: {key}")

    def test_every_literal_key_in_the_source_exists(self) -> None:
        missing = set()
        for path in (PROJECT_ROOT / "app").rglob("*.py"):
            for key in re.findall(r'\btr\(\s*"([^"{]+)"\s*[,)]', path.read_text(encoding="utf-8")):
                if key not in CATALOGS["en"]:
                    missing.add(f"{path.name}: {key}")
        self.assertFalse(missing)

    def test_generated_keys_exist(self) -> None:
        keys = {f"category.{item.value}" for item in AccountingCategory}
        keys |= {f"presence.{item.value}" for item in PresenceState}
        for path in (PROJECT_ROOT / "app").rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            keys |= {f"audit.{name}" for name in re.findall(r'audit_repo\.log\(\s*"(\w+)"', source)}
            keys |= {f"session.msg.{name}" for name in re.findall(r'SessionMessage\("(\w+)"', source)}
        self.assertFalse(keys - set(CATALOGS["en"]))


class SensitivityTests(unittest.TestCase):
    def test_balanced_level_equals_the_defaults(self) -> None:
        self.assertEqual(matching_sensitivity(vars(DetectionThresholds())), "balanced")

    def test_former_defaults_follow_the_new_balanced_level(self) -> None:
        former = {
            "phone_min_confidence": 0.34, "book_min_confidence": 0.25, "laptop_min_confidence": 0.30,
            "phone_interaction_confirmation_seconds": 5.0, "absence_confirmation_seconds": 3.0, "stillness_prompt_seconds": 200.0,
        }
        upgraded = upgrade_stored_thresholds(former)
        self.assertEqual(upgraded["absence_confirmation_seconds"], 5.0)
        self.assertEqual(upgraded["stillness_prompt_seconds"], 200.0)

    def test_values_a_parent_chose_are_kept(self) -> None:
        chosen = {"phone_min_confidence": 0.5}
        self.assertEqual(upgrade_stored_thresholds(chosen), chosen)
        saved = {"absence_confirmation_seconds": 3.0, "sensitivity": "custom"}
        self.assertEqual(upgrade_stored_thresholds(saved), saved)


class ThemeTests(unittest.TestCase):
    @staticmethod
    def _contrast(first: str, second: str) -> float:
        def luminance(colour: str) -> float:
            parts = [int(colour[index:index + 2], 16) / 255 for index in (1, 3, 5)]
            red, green, blue = [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]
            return 0.2126 * red + 0.7152 * green + 0.0722 * blue

        dark, light = sorted((luminance(first), luminance(second)))
        return (light + 0.05) / (dark + 0.05)

    def test_text_is_readable_on_every_ground(self) -> None:
        for palette in (LIGHT_PALETTE, DARK_PALETTE):
            pairs = [(palette.text, ground) for ground in (palette.bg, palette.surface, palette.surface_alt, palette.track)]
            pairs += [(palette.text_muted, ground) for ground in (palette.bg, palette.surface, palette.surface_alt, palette.track)]
            pairs += [(palette.on_primary, palette.primary), (palette.on_primary, palette.primary_hover)]
            pairs += [(ink, ground) for ink in (palette.hero_text, palette.hero_muted) for ground in (palette.hero_from, palette.hero_to)]
            pairs += [
                (palette.success, palette.success_bg), (palette.warning, palette.warning_bg),
                (palette.danger, palette.danger_bg), (palette.info, palette.info_bg),
            ]
            for text, ground in pairs:
                self.assertGreaterEqual(self._contrast(text, ground), 4.5, f"{palette.name}: {text} on {ground}")

    def test_every_named_icon_is_bundled(self) -> None:
        bundled = {path.stem for path in (ICONS_DIR / "lucide").glob("*.svg")}
        used = set(AVATAR_ICONS.values()) | {name for _, name in TASK_STATUS_STYLE.values()} | set(MainWindow.NAV_ICONS.values())
        used |= set(StudySessionScreen.MESSAGE_ICONS.values()) | set(StudySessionScreen.ACTIVITY_ICONS.values())
        for path in (PROJECT_ROOT / "app" / "ui").rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            used |= set(re.findall(r'(?:StatTile|icon_pixmap)\("([\w-]+)"', source))
            used |= set(re.findall(r'set_button_icon\([\w.]+, "([\w-]+)"', source))
        self.assertFalse(used - bundled)


class SessionMessageTests(unittest.TestCase):
    def test_message_follows_the_session(self) -> None:
        self.assertEqual(describe_session(None).key, "starting")
        self.assertEqual(describe_session(None, camera_status="camera_open_failed").key, "camera_unavailable")
        self.assertEqual(describe_session(None, models_ok=False).key, "models_missing")
        harness = CoordinatorHarness()
        harness.establish()
        self.assertEqual(describe_session(harness.coordinator.snapshot(2.1)).key, "studying")
        for now in (3.0, 4.0, 5.0, 6.0, 7.0):
            harness.coordinator.accept_observation(harness.packet(now, ()), now + 0.05)
        self.assertEqual(describe_session(harness.coordinator.snapshot(7.1)).key, "away")
        harness.coordinator.manual_pause(7.2)
        snapshot = harness.coordinator.snapshot(7.3)
        self.assertEqual(snapshot.session.state, SessionState.MANUAL_PAUSE)
        self.assertEqual(describe_session(snapshot).key, "paused")


class WindowTests(unittest.TestCase):
    """Opens every screen in every language without a camera or models."""

    def test_every_screen_opens(self) -> None:
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"STUDY_MONITOR_DATA_DIR": folder}), \
                mock.patch("app.application.configure_logging"), \
                mock.patch("cv2.VideoCapture", side_effect=AssertionError("a test must not open a camera")), \
                mock.patch("app.application.QApplication", lambda _args: QApplication.instance() or QApplication([])):
            from app.application import StudyMonitorApplication

            application = StudyMonitorApplication()
            student = application.student_repo.create_student("Test", "book")
            application.auth_manager.set_initial_password("test-password")
            application.auth_manager.create_recovery_code()
            application.schedule_manager.save_weekly_schedule(student.id, {day: (60, False) for day in range(7)})
            application._launch_main_window()
            window = application.main_window
            self.addCleanup(get_i18n().set_language, get_i18n().language)
            for language in SUPPORTED_LANGUAGES:
                for theme in ("light", "dark"):
                    application.settings_repo.set("language", language)
                    application.settings_repo.set("theme", theme)
                    window.apply_preferences_and_refresh()
                    for key in window.NAV_KEYS:
                        if key != "study_session":
                            if key == "parent_mode":
                                self.assertFalse(application.auth_manager.is_unlocked())
                                self.assertTrue(application.auth_manager.verify_password("test-password")[0])
                            window.navigate_to(key)
                            application.qt_app.processEvents()
                            self.assertIs(window.stack.currentWidget(), window._screens[key])
            self.assertEqual(unnamed_controls(window), [])
            self._check_detection_settings(window)
            self._check_sensitivity_switch(window)
            window.close()

    def _check_sensitivity_switch(self, window) -> None:
        """One click changes the numbers, and one changed number is no longer a level."""
        window.settings_repo.set("thresholds", {})
        panel = window.parent_screen.detection_panel
        panel.load()
        self.assertEqual(panel.level_control.value(), "balanced")
        panel._apply_level("high")
        panel.save()
        self.assertEqual(window._load_thresholds().phone_min_confidence, 0.28)
        panel.fields["phone_min_confidence"].setValue(0.6)
        self.assertIsNone(panel.level_control.value())
        self.assertEqual(panel.save()["sensitivity"], "custom")

    def _check_detection_settings(self, window) -> None:
        """A changed setting must reach the values a session starts with."""
        window.settings_repo.set("thresholds", {"absence_confirmation_seconds": 7, "phone_blocking_enabled": False})
        thresholds = window._load_thresholds()
        self.assertEqual(thresholds.absence_confirmation_seconds, 7.0)
        from app.ui.screens.study_session_screen import build_tracking_settings
        from app.vision.camera_selection import session_camera

        region = (0.1, 0.1, 0.8, 0.9)
        tracking = build_tracking_settings(thresholds, session_camera(window.settings_repo), region)
        self.assertEqual(tracking.absence_confirmation_seconds, 7.0)
        self.assertFalse(tracking.phone_blocking_enabled)
        self.assertEqual(tracking.study_location, region)
        self.assertTrue(tracking.location_filter_enabled)
        self.assertTrue(build_tracking_settings(DetectionThresholds(), session_camera(window.settings_repo), None).phone_blocking_enabled)


if __name__ == "__main__":
    unittest.main()
