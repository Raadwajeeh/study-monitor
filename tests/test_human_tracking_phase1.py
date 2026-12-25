"""Deterministic, non-GUI, non-camera validation for V2 Phase 1."""

from __future__ import annotations

import unittest

from app.monitoring.session_controller import SessionController
from app.vision.human_tracking.detector_interface import HumanDetection
from app.vision.human_tracking.presence_engine import PresenceEngine, PresenceFrame, PresenceState
from app.vision.human_tracking.presence_tracker import TemporalPresenceTracker
from app.vision.human_tracking.settings import HumanTrackingSettings


def human(
    bbox: tuple[float, float, float, float] = (0.25, 0.15, 0.70, 0.95),
    *,
    face: bool = True,
    body: bool = True,
    confidence: float = 0.85,
) -> HumanDetection:
    return HumanDetection(
        bbox=bbox,
        confidence=confidence,
        pose_confidence=confidence if body else 0.0,
        person_confidence=confidence,
        landmarks=((0.45, 0.2), (0.35, 0.4), (0.58, 0.4)) if body else (),
        face_evidence=face,
        upper_body_evidence=body,
        source="synthetic",
    )


class Harness:
    def __init__(self) -> None:
        self.settings = HumanTrackingSettings()
        self.tracker = TemporalPresenceTracker(self.settings)
        self.engine = PresenceEngine(self.settings)
        self.timer = SessionController()

    def observe(
        self,
        now: float,
        detections: tuple[HumanDetection, ...] = (),
        *,
        camera_available: bool = True,
        frame_fresh: bool = True,
        frame_timestamp: float | None = None,
    ):
        tracking = self.tracker.update(detections, now) if camera_available else None
        frame = PresenceFrame(
            timestamp_monotonic=now if frame_timestamp is None else frame_timestamp,
            camera_available=camera_available,
            frame_fresh=frame_fresh,
            tracking=tracking,
            camera_reason="synthetic_camera_interruption" if not camera_available else "",
        )
        decision = self.engine.update(frame, now)
        snapshot = self.timer.update_presence(decision, now)
        return decision, snapshot

    def establish_presence(self, start: float = 0.0) -> float:
        self.observe(start, (human(),))
        confirmed = start + self.settings.return_confirmation_seconds
        decision, _ = self.observe(confirmed, (human(),))
        assert decision.state == PresenceState.PRESENT
        return confirmed


class Phase1PresenceTests(unittest.TestCase):
    def test_01_no_person_at_startup(self) -> None:
        h = Harness()
        decision, _ = h.observe(0.0)
        self.assertEqual(decision.state, PresenceState.WAITING)
        self.assertFalse(decision.timer_should_credit)

    def test_02_confirmed_presence(self) -> None:
        h = Harness()
        first, _ = h.observe(0.0, (human(),))
        confirmed, _ = h.observe(2.0, (human(),))
        self.assertEqual(first.state, PresenceState.RETURN_PENDING)
        self.assertEqual(confirmed.state, PresenceState.PRESENT)

    def test_03_stationary_presence_remains_tracked(self) -> None:
        h = Harness()
        h.establish_presence()
        decision = None
        for timestamp in (3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0):
            decision, _ = h.observe(timestamp, (human(),))
        assert decision is not None
        self.assertEqual(decision.state, PresenceState.PRESENT)
        self.assertEqual(decision.track_id, 1)

    def test_04_partial_face_visibility_is_supplementary(self) -> None:
        h = Harness()
        h.observe(0.0, (human(face=False),))
        decision, _ = h.observe(2.0, (human(face=False),))
        self.assertEqual(decision.state, PresenceState.PRESENT)
        self.assertFalse(decision.face_evidence)

    def test_05_missing_face_with_body_evidence(self) -> None:
        h = Harness()
        h.observe(0.0, (human(face=False, body=True),))
        decision, _ = h.observe(2.0, (human(face=False, body=True),))
        self.assertTrue(decision.timer_should_credit)
        self.assertTrue(decision.upper_body_evidence)

    def test_06_brief_detection_loss_is_reconciled(self) -> None:
        h = Harness()
        h.timer.start(0.0)
        confirmed_at = h.establish_presence()
        h.observe(confirmed_at + 1.0, (human(),))
        pending, _ = h.observe(confirmed_at + 1.5)
        _, pending_timer = h.observe(confirmed_at + 1.75)
        recovered, recovered_timer = h.observe(confirmed_at + 2.0, (human(),))
        self.assertEqual(pending.state, PresenceState.ABSENCE_PENDING)
        self.assertGreater(pending_timer.provisional_seconds, 0.0)
        self.assertEqual(recovered.state, PresenceState.PRESENT)
        self.assertEqual(recovered_timer.provisional_seconds, 0.0)

    def test_07_complete_absence_backdates_to_first_missing(self) -> None:
        h = Harness()
        confirmed_at = h.establish_presence()
        first_missing, _ = h.observe(confirmed_at + 1.0)
        absent, _ = h.observe(confirmed_at + 4.0)
        self.assertEqual(first_missing.state, PresenceState.ABSENCE_PENDING)
        self.assertEqual(absent.state, PresenceState.ABSENT)
        self.assertEqual(absent.absence_started_monotonic, confirmed_at + 1.0)

    def test_08_expired_tracking_cannot_authorize_time(self) -> None:
        h = Harness()
        confirmed_at = h.establish_presence()
        decision, _ = h.observe(confirmed_at + h.settings.track_expiration_seconds + 0.1)
        self.assertIsNone(decision.track_id)
        self.assertFalse(decision.timer_should_credit)

    def test_09_stale_cached_observation_is_camera_interruption(self) -> None:
        h = Harness()
        confirmed_at = h.establish_presence()
        decision = h.engine.update(None, confirmed_at + h.settings.max_observation_age_seconds + 0.1)
        self.assertEqual(decision.state, PresenceState.CAMERA_INTERRUPTED)
        self.assertFalse(decision.timer_should_credit)

    def test_10_confirmed_return_requires_fresh_interval(self) -> None:
        h = Harness()
        confirmed_at = h.establish_presence()
        h.observe(confirmed_at + 1.0)
        h.observe(confirmed_at + 4.0)
        returning, _ = h.observe(confirmed_at + 5.0, (human(),))
        returned, _ = h.observe(confirmed_at + 7.0, (human(),))
        self.assertEqual(returning.state, PresenceState.RETURN_PENDING)
        self.assertFalse(returning.timer_should_credit)
        self.assertEqual(returned.state, PresenceState.PRESENT)

    def test_11_camera_interruption_is_not_absence(self) -> None:
        h = Harness()
        confirmed_at = h.establish_presence()
        decision, _ = h.observe(confirmed_at + 1.0, camera_available=False)
        self.assertEqual(decision.state, PresenceState.CAMERA_INTERRUPTED)
        self.assertIsNone(decision.absence_started_monotonic)

    def test_12_multiple_person_ambiguity_is_not_guessed(self) -> None:
        h = Harness()
        confirmed_at = h.establish_presence()
        second = human((0.72, 0.15, 0.97, 0.90))
        decision, _ = h.observe(confirmed_at + 0.5, (human(), second))
        self.assertEqual(decision.state, PresenceState.PRESENCE_UNCERTAIN)
        self.assertTrue(decision.multiple_people_ambiguous)
        self.assertFalse(decision.timer_should_credit)

    def test_13_background_person_does_not_immediately_replace_target(self) -> None:
        h = Harness()
        confirmed_at = h.establish_presence()
        background = human((0.72, 0.12, 0.98, 0.92))
        decision, _ = h.observe(confirmed_at + 0.5, (background,))
        self.assertEqual(decision.track_id, 1)
        self.assertFalse(decision.timer_should_credit)
        self.assertIn(decision.state, (PresenceState.PRESENCE_UNCERTAIN, PresenceState.ABSENCE_PENDING))

    def test_14_timer_interval_correction_discards_confirmed_absence(self) -> None:
        h = Harness()
        h.timer.start(0.0)
        confirmed_at = h.establish_presence()
        h.observe(confirmed_at + 3.0, (human(),))
        h.observe(confirmed_at + 4.0)
        _, snapshot = h.observe(confirmed_at + 7.0)
        self.assertEqual(snapshot.provisional_seconds, 0.0)
        self.assertAlmostEqual(snapshot.non_credited_seconds, 5.0)
        self.assertAlmostEqual(
            snapshot.elapsed_seconds,
            snapshot.credited_seconds + snapshot.provisional_seconds + snapshot.non_credited_seconds,
        )

    def test_15_timer_reconciliation_promotes_brief_loss(self) -> None:
        h = Harness()
        h.timer.start(0.0)
        confirmed_at = h.establish_presence()
        h.observe(confirmed_at + 2.0, (human(),))
        h.observe(confirmed_at + 2.5)
        _, snapshot = h.observe(confirmed_at + 3.0, (human(),))
        self.assertEqual(snapshot.provisional_seconds, 0.0)
        self.assertGreater(snapshot.credited_seconds, 0.0)
        self.assertAlmostEqual(
            snapshot.elapsed_seconds,
            snapshot.credited_seconds + snapshot.non_credited_seconds,
        )

    def test_16_repeated_absence_return_cycles_do_not_double_count(self) -> None:
        h = Harness()
        h.timer.start(0.0)
        h.establish_presence()
        h.observe(4.0, (human(),))
        h.observe(5.0)
        h.observe(8.0)
        h.observe(9.0, (human(),))
        h.observe(11.0, (human(),))
        h.observe(13.0, (human(),))
        h.observe(14.0)
        h.observe(17.0)
        h.observe(18.0, (human(),))
        _, snapshot = h.observe(20.0, (human(),))
        self.assertEqual(snapshot.provisional_seconds, 0.0)
        self.assertAlmostEqual(
            snapshot.elapsed_seconds,
            snapshot.credited_seconds + snapshot.non_credited_seconds,
        )
        self.assertLess(snapshot.credited_seconds, snapshot.elapsed_seconds)


if __name__ == "__main__":
    unittest.main()

