"""Deterministic V2 lifecycle, accounting, goal, and ledger validation."""

from __future__ import annotations

from datetime import datetime, timezone
import unittest

from app.monitoring.session_controller import AccountingCategory, SessionController, SessionState
from app.vision.human_tracking.presence_engine import PresenceDecision, PresenceState
from app.vision.human_tracking.settings import HumanTrackingSettings


class FakeClock:
    def __init__(self) -> None:
        self.value = 0.0

    def __call__(self) -> float:
        return self.value


def decision(state: PresenceState, now: float, reason: str | None = None) -> PresenceDecision:
    return PresenceDecision(
        timestamp_monotonic=now,
        state=state,
        timer_should_credit=state == PresenceState.PRESENT,
        timer_is_provisional=state in (PresenceState.ABSENCE_PENDING, PresenceState.PRESENCE_UNCERTAIN),
        reason=reason or state.value.lower(),
        observation_age_seconds=0.0,
        track_id=1 if state in (PresenceState.PRESENT, PresenceState.RETURN_PENDING) else None,
        track_age_seconds=max(0.0, now),
        track_missing_seconds=0.0 if state == PresenceState.PRESENT else 1.0,
        tracking_continuity=1.0 if state == PresenceState.PRESENT else 0.0,
        evidence_quality=0.9 if state == PresenceState.PRESENT else 0.0,
        face_evidence=False,
        upper_body_evidence=state == PresenceState.PRESENT,
        person_detected=state in (PresenceState.PRESENT, PresenceState.RETURN_PENDING),
        multiple_people_ambiguous=state == PresenceState.PRESENCE_UNCERTAIN,
        absence_confirmation_progress=1.0 if state == PresenceState.ABSENT else 0.0,
        return_confirmation_progress=0.0,
        absence_started_monotonic=None,
        camera_available=state != PresenceState.CAMERA_INTERRUPTED,
    )


def controller(goal: float = 0.0, previous: float = 0.0) -> SessionController:
    item = SessionController(
        goal,
        previously_credited_seconds=previous,
        wall_clock=lambda: datetime(2026, 12, 16, tzinfo=timezone.utc),
    )
    item.start(0.0)
    return item


class SessionControllerTests(unittest.TestCase):
    def assert_invariant(self, item: SessionController) -> None:
        snap = item.snapshot()
        self.assertAlmostEqual(snap.elapsed_seconds, snap.credited_seconds + snap.provisional_seconds + snap.non_credited_seconds)
        self.assertAlmostEqual(snap.non_credited_seconds, sum(snap.non_credited_categories.values()))
        intervals = item.intervals
        for left, right in zip(intervals, intervals[1:]):
            self.assertLessEqual(left.end_monotonic, right.start_monotonic + 1e-9)

    def establish(self, item: SessionController) -> None:
        item.update_presence(decision(PresenceState.RETURN_PENDING, 0.0), 0.0)
        item.update_presence(decision(PresenceState.PRESENT, 2.0), 2.0)

    def test_01_session_starts_without_person(self) -> None:
        item = controller(); item.tick(3.0); snap = item.snapshot()
        self.assertEqual(snap.state, SessionState.WAITING_FOR_PRESENCE)
        self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.WAITING_INITIAL_PRESENCE.value], 3.0)

    def test_02_initial_presence_confirmation(self) -> None:
        item = controller(); item.update_presence(decision(PresenceState.RETURN_PENDING, 0.0), 0.0)
        snap = item.update_presence(decision(PresenceState.PRESENT, 2.0), 2.0)
        self.assertEqual(snap.state, SessionState.ACTIVE); self.assertEqual(snap.credited_seconds, 0.0)
        self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.RETURN_CONFIRMATION.value], 2.0)

    def test_03_continuous_presence(self) -> None:
        item = controller(); self.establish(item); snap = item.tick(7.0)
        self.assertAlmostEqual(snap.credited_seconds, 5.0); self.assert_invariant(item)

    def test_04_brief_detection_interruption(self) -> None:
        item = controller(); self.establish(item); item.update_presence(decision(PresenceState.ABSENCE_PENDING, 4.0), 4.0)
        snap = item.update_presence(decision(PresenceState.PRESENT, 5.0, "brief_detection_loss_recovered"), 5.0)
        self.assertEqual(snap.provisional_seconds, 0.0); self.assertAlmostEqual(snap.credited_seconds, 3.0)

    def test_05_confirmed_absence(self) -> None:
        item = controller(); self.establish(item); item.update_presence(decision(PresenceState.ABSENCE_PENDING, 4.0), 4.0)
        snap = item.update_presence(decision(PresenceState.ABSENT, 7.0), 7.0)
        self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.CONFIRMED_ABSENCE.value], 3.0)
        self.assertEqual(snap.provisional_seconds, 0.0)

    def test_06_confirmed_return(self) -> None:
        item = controller(); self.establish(item); item.update_presence(decision(PresenceState.ABSENCE_PENDING, 4.0), 4.0)
        item.update_presence(decision(PresenceState.ABSENT, 7.0), 7.0); item.update_presence(decision(PresenceState.RETURN_PENDING, 8.0), 8.0)
        item.update_presence(decision(PresenceState.PRESENT, 10.0), 10.0); snap = item.tick(12.0)
        # Includes the initial 2-second confirmation and the later return.
        self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.RETURN_CONFIRMATION.value], 4.0)
        self.assertAlmostEqual(snap.credited_seconds, 4.0)

    def test_07_manual_pause_while_present(self) -> None:
        item = controller(); self.establish(item); item.pause(4.0); snap = item.tick(7.0)
        self.assertEqual(snap.state, SessionState.MANUAL_PAUSE)
        self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.MANUAL_PAUSE.value], 3.0)

    def test_08_manual_pause_during_absence(self) -> None:
        item = controller(); self.establish(item); item.update_presence(decision(PresenceState.ABSENCE_PENDING, 4.0), 4.0)
        item.pause(5.0); snap = item.tick(8.0)
        self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.UNRESOLVED_TRACKING_UNCERTAINTY.value], 1.0)
        self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.MANUAL_PAUSE.value], 3.0)

    def test_09_return_while_manually_paused(self) -> None:
        item = controller(); self.establish(item); item.pause(3.0)
        snap = item.update_presence(decision(PresenceState.PRESENT, 5.0), 5.0)
        self.assertEqual(snap.state, SessionState.MANUAL_PAUSE); self.assertEqual(snap.decision_reason, "manual_pause_active")

    def test_10_manual_resume_with_fresh_presence(self) -> None:
        item = controller(); self.establish(item); item.pause(3.0); item.update_presence(decision(PresenceState.PRESENT, 4.0), 4.0)
        self.assertTrue(item.resume(4.1)); self.assertEqual(item.snapshot().state, SessionState.ACTIVE)

    def test_11_manual_resume_without_presence(self) -> None:
        item = controller(); self.establish(item); item.pause(3.0)
        self.assertFalse(item.resume(5.1)); self.assertEqual(item.snapshot().state, SessionState.MANUAL_PAUSE)

    def test_12_camera_interruption(self) -> None:
        item = controller(); self.establish(item)
        snap = item.update_presence(decision(PresenceState.CAMERA_INTERRUPTED, 4.0, "camera_unavailable"), 4.0); item.tick(6.0)
        self.assertEqual(snap.state, SessionState.AUTOMATIC_PAUSE); self.assertEqual(item.snapshot().interruption_count, 1)
        self.assertAlmostEqual(item.snapshot().non_credited_categories[AccountingCategory.CAMERA_INTERRUPTION.value], 2.0)

    def test_13_stale_inference_results(self) -> None:
        item = controller(); self.establish(item); item.update_presence(decision(PresenceState.CAMERA_INTERRUPTED, 4.0, "camera_observation_stale"), 4.0)
        snap = item.tick(6.0)
        self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.STALE_OBSERVATION.value], 2.0)

    def test_14_delayed_watchdog_execution(self) -> None:
        item = controller(); self.establish(item)
        item.update_presence(decision(PresenceState.CAMERA_INTERRUPTED, 4.0, "camera_observation_stale"), 4.0); snap = item.tick(10.0)
        self.assertAlmostEqual(snap.credited_seconds, 2.0); self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.STALE_OBSERVATION.value], 6.0)

    def test_15_repeated_start_and_stop_commands(self) -> None:
        item = controller(); item.start(1.0); self.establish(item); first = item.stop(5.0); second = item.stop(9.0)
        self.assertEqual(first.elapsed_seconds, second.elapsed_seconds); self.assertEqual(second.state, SessionState.STOPPED)

    def test_16_reset_behavior(self) -> None:
        item = controller(); item.tick(1.0)
        with self.assertRaises(ValueError): item.reset(now=1.0)
        snap = item.reset(confirmed=True, now=1.0); self.assertEqual(snap.state, SessionState.IDLE); self.assertEqual(snap.elapsed_seconds, 0.0)

    def test_17_goal_completion(self) -> None:
        item = controller(5.0); self.establish(item); snap = item.tick(7.0)
        self.assertEqual(snap.state, SessionState.COMPLETED); self.assertEqual(snap.completion_count, 1); self.assertEqual(snap.progress_percent, 100.0)

    def test_18_exact_goal_boundary_accounting(self) -> None:
        item = controller(3.0); self.establish(item); snap = item.tick(20.0)
        self.assertAlmostEqual(snap.credited_seconds, 3.0); self.assertAlmostEqual(item.intervals[-1].end_monotonic, 5.0)

    def test_19_no_credit_after_completion(self) -> None:
        item = controller(2.0); self.establish(item); item.tick(4.0); before = item.snapshot(); after = item.tick(100.0)
        self.assertEqual(before.credited_seconds, after.credited_seconds); self.assertEqual(after.completion_count, 1)

    def test_20_termination_during_provisional_time(self) -> None:
        item = controller(); self.establish(item); item.update_presence(decision(PresenceState.ABSENCE_PENDING, 4.0), 4.0); snap = item.stop(5.0)
        self.assertEqual(snap.provisional_seconds, 0.0)
        self.assertAlmostEqual(snap.non_credited_categories[AccountingCategory.UNRESOLVED_TRACKING_UNCERTAINTY.value], 1.0)

    def test_21_multiple_absence_and_return_cycles(self) -> None:
        item = controller(); self.establish(item)
        for start in (4.0, 12.0):
            item.update_presence(decision(PresenceState.ABSENCE_PENDING, start), start)
            item.update_presence(decision(PresenceState.ABSENT, start + 3.0), start + 3.0)
            item.update_presence(decision(PresenceState.RETURN_PENDING, start + 4.0), start + 4.0)
            item.update_presence(decision(PresenceState.PRESENT, start + 6.0), start + 6.0)
        item.tick(20.0); self.assert_invariant(item)

    def test_22_interval_overlap_prevention(self) -> None:
        item = controller(); self.establish(item); item.pause(4.0); item.update_presence(decision(PresenceState.PRESENT, 5.0), 5.0); item.resume(5.0); item.stop(8.0)
        self.assert_invariant(item)

    def test_23_category_reconciliation(self) -> None:
        item = controller(); self.establish(item); item.update_presence(decision(PresenceState.ABSENCE_PENDING, 4.0), 4.0); item.tick(5.0)
        self.assertGreater(item.snapshot().provisional_seconds, 0.0)
        item.update_presence(decision(PresenceState.ABSENT, 7.0), 7.0)
        self.assertFalse(any(row.accounting_category == AccountingCategory.PROVISIONAL for row in item.intervals)); self.assert_invariant(item)

    def test_24_long_simulated_session(self) -> None:
        clock = FakeClock(); item = SessionController(monotonic_clock=clock); item.start(); item.update_presence(decision(PresenceState.PRESENT, 0.0))
        for _ in range(10_000): clock.value += 1.0; item.tick()
        self.assertAlmostEqual(item.snapshot().credited_seconds, 10_000.0); self.assert_invariant(item)

    def test_25_independence_from_gui_refresh_frequency(self) -> None:
        fast, slow = controller(), controller(); self.establish(fast); self.establish(slow)
        for tick in range(3, 21): fast.tick(float(tick))
        slow.tick(20.0)
        self.assertAlmostEqual(fast.snapshot().credited_seconds, slow.snapshot().credited_seconds)

    def test_26_preservation_of_presence_defaults(self) -> None:
        settings = HumanTrackingSettings()
        self.assertEqual(settings.absence_confirmation_seconds, 3.0)
        self.assertEqual(settings.return_confirmation_seconds, 2.0)
        self.assertEqual(settings.max_observation_age_seconds, 2.0)


if __name__ == "__main__":
    unittest.main()
