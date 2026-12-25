"""Local estimates of what a present student appears to be doing.

Everything here is an observation about visible objects, head angle and
movement. None of it measures attention, comprehension or learning, and the
thresholds are engineering defaults rather than scientifically validated values.
"""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, replace
import math

import cv2
import numpy as np

from .detector_interface import NormalizedBox, SceneObjectDetection
from .presence_tracker import TrackSnapshot, TrackingResult
from .settings import HumanTrackingSettings


ACTIVITY_PRESENT = "PRESENCE_CONFIRMED"
ACTIVITY_PHONE = "SMARTPHONE_INTERACTION_LIKELY"
ACTIVITY_WRITING = "WRITING_LIKELY"
ACTIVITY_READING = "READING_LIKELY"
ACTIVITY_COMPUTER = "KEYBOARD_INTERACTION_LIKELY"
ACTIVITY_LOOKING_AWAY = "LOOKING_AWAY"

HEAD_UNKNOWN = "unknown"
HEAD_DOWN = "down"
HEAD_FORWARD = "forward"
HEAD_AWAY = "away"

HANDS_NOT_VISIBLE = "not_visible"
HANDS_STILL = "still"
HANDS_MOVING = "moving"

NOSE, LEFT_EAR, RIGHT_EAR = 0, 7, 8
LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_WRIST, RIGHT_WRIST = 11, 12, 15, 16


@dataclass(frozen=True)
class StudyIndicators:
    """One stabilised estimate for the selected student."""

    timestamp_monotonic: float
    phone_visible: bool = False
    phone_in_use: bool = False
    phone_confidence: float = 0.0
    book_visible: bool = False
    laptop_visible: bool = False
    head_direction: str = HEAD_UNKNOWN
    hands: str = HANDS_NOT_VISIBLE
    activity: str = ACTIVITY_PRESENT
    # Time since the last visible movement of the student; ``None`` when there
    # is no tracked student to observe.
    still_seconds: float | None = None


class MotionMonitor:
    """Measure whether pixels inside the student's box change over time.

    A printed photo or a frozen camera image shows sensor noise only. Frames are
    blurred to suppress that noise and the median difference is removed so that
    automatic exposure changes do not count as movement.
    """

    WIDTH = 160
    HEIGHT = 120
    COMPARISON_SECONDS = 1.0

    def __init__(self, pixel_threshold: float, min_moving_fraction: float) -> None:
        self.pixel_threshold = float(pixel_threshold)
        self.min_moving_fraction = float(min_moving_fraction)
        self._history: deque[tuple[float, np.ndarray]] = deque()
        self._last_motion_at: float | None = None

    def reset(self) -> None:
        self._history.clear()
        self._last_motion_at = None

    def update(self, frame_rgb: np.ndarray, box: NormalizedBox | None, now: float) -> float | None:
        """Return seconds without movement, or ``None`` without a student."""
        small = cv2.resize(frame_rgb, (self.WIDTH, self.HEIGHT), interpolation=cv2.INTER_AREA)
        gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), (5, 5), 0)
        self._history.append((now, gray))
        # Keep the newest frame that is at least COMPARISON_SECONDS old.
        while len(self._history) > 1 and now - self._history[1][0] >= self.COMPARISON_SECONDS:
            self._history.popleft()
        if box is None:
            self._last_motion_at = None
            return None
        if self._last_motion_at is None:
            self._last_motion_at = now
        reference_time, reference = self._history[0]
        if now - reference_time >= self.COMPARISON_SECONDS and self._moving_fraction(gray, reference, box) >= self.min_moving_fraction:
            self._last_motion_at = now
        return max(0.0, now - self._last_motion_at)

    def _moving_fraction(self, current: np.ndarray, reference: np.ndarray, box: NormalizedBox) -> float:
        x1, x2 = int(box[0] * self.WIDTH), max(int(box[0] * self.WIDTH) + 1, int(math.ceil(box[2] * self.WIDTH)))
        y1, y2 = int(box[1] * self.HEIGHT), max(int(box[1] * self.HEIGHT) + 1, int(math.ceil(box[3] * self.HEIGHT)))
        difference = current[y1:y2, x1:x2].astype(np.int16) - reference[y1:y2, x1:x2].astype(np.int16)
        if difference.size == 0:
            return 0.0
        difference = np.abs(difference - int(np.median(difference)))
        return float(np.count_nonzero(difference > self.pixel_threshold)) / difference.size


class StudyIndicatorEstimator:
    """Turn per-frame evidence into a stable, explainable activity estimate."""

    HAND_WINDOW_SECONDS = 1.5
    ACTIVITY_WINDOW_SECONDS = 6.0
    ACTIVITY_MIN_HOLD_SECONDS = 10.0
    # The model misses about a quarter of the visible phones in single images,
    # so a phone in use is rarely seen in every frame of the window.
    PHONE_OBSERVED_RATIO = 0.4
    MAX_GAP_SECONDS = 3.0

    def __init__(self, settings: HumanTrackingSettings) -> None:
        self.settings = settings
        self._motion = MotionMonitor(settings.motion_pixel_threshold, settings.motion_min_fraction)
        self._reset_student()

    def _reset_student(self) -> None:
        self._track_id: int | None = None
        self._phone_history: deque[tuple[float, bool]] = deque()
        self._activity_history: deque[tuple[float, str]] = deque()
        self._wrists: dict[int, deque[tuple[float, float, float]]] = {LEFT_WRIST: deque(), RIGHT_WRIST: deque()}
        self._activity = ACTIVITY_PRESENT
        self._activity_since = -1e9
        self._last_seen: float | None = None

    def update(
        self,
        frame_rgb: np.ndarray,
        scene_objects: tuple[SceneObjectDetection, ...],
        tracking: TrackingResult,
        now: float,
    ) -> StudyIndicators:
        track = tracking.selected_track
        if track is not None and track.missing_seconds > 0:
            track = None
        still_seconds = self._motion.update(frame_rgb, track.bbox if track else None, now)
        if track is None:
            if self._last_seen is not None and now - self._last_seen > self.MAX_GAP_SECONDS:
                self._reset_student()
            return StudyIndicators(now)
        if self._track_id is not None and self._track_id != track.track_id:
            self._reset_student()
        self._track_id, self._last_seen = track.track_id, now

        phone = self._best(scene_objects, "cell phone", self.settings.phone_min_confidence, track)
        phone_visible = self.settings.phone_detection_enabled and phone is not None
        phone_in_use = self._confirm_phone(phone_visible, now)
        book_visible = self._best(scene_objects, "book", self.settings.book_min_confidence, track) is not None
        laptop_visible = self._best(scene_objects, "laptop", self.settings.laptop_min_confidence, track) is not None
        indicators = StudyIndicators(
            timestamp_monotonic=now,
            phone_visible=phone_visible,
            phone_in_use=phone_in_use,
            phone_confidence=phone.confidence if phone_visible and phone else 0.0,
            book_visible=book_visible,
            laptop_visible=laptop_visible,
            head_direction=self._head_direction(track),
            hands=self._hands(track, now),
            still_seconds=still_seconds,
        )
        return replace(indicators, activity=self._stabilise(self.classify(indicators), now))

    @staticmethod
    def classify(indicators: StudyIndicators) -> str:
        """Label one observation; the order expresses which cue wins."""
        if indicators.phone_in_use:
            return ACTIVITY_PHONE
        if indicators.head_direction == HEAD_AWAY:
            return ACTIVITY_LOOKING_AWAY
        moving = indicators.hands == HANDS_MOVING
        if indicators.laptop_visible and moving:
            return ACTIVITY_COMPUTER
        if indicators.head_direction == HEAD_DOWN and moving:
            return ACTIVITY_WRITING
        if indicators.head_direction == HEAD_DOWN or indicators.book_visible:
            return ACTIVITY_READING
        return ACTIVITY_PRESENT

    @staticmethod
    def _best(
        objects: tuple[SceneObjectDetection, ...], category: str, minimum: float, track: TrackSnapshot
    ) -> SceneObjectDetection | None:
        """Strongest matching object that touches the student's surroundings."""
        x1, y1, x2, y2 = track.bbox
        margin_x, margin_y = 0.25 * (x2 - x1), 0.25 * (y2 - y1)
        area = (x1 - margin_x, y1 - margin_y, x2 + margin_x, y2 + margin_y)
        matches = [
            item for item in objects
            if item.category == category and item.confidence >= minimum
            and area[0] <= (item.bbox[0] + item.bbox[2]) / 2 <= area[2]
            and area[1] <= (item.bbox[1] + item.bbox[3]) / 2 <= area[3]
        ]
        return max(matches, key=lambda item: item.confidence, default=None)

    def _confirm_phone(self, visible: bool, now: float) -> bool:
        window = max(0.5, self.settings.phone_confirmation_seconds)
        self._phone_history.append((now, visible))
        # Retain one sample from before the window to prove it is fully covered.
        while len(self._phone_history) > 1 and now - self._phone_history[1][0] >= window:
            self._phone_history.popleft()
        if now - self._phone_history[0][0] < window:
            return False
        return sum(seen for _, seen in self._phone_history) / len(self._phone_history) >= self.PHONE_OBSERVED_RATIO

    def _head_direction(self, track: TrackSnapshot) -> str:
        if track.head_yaw_deg is None or track.head_pitch_deg is None:
            return self._head_direction_from_pose(track)
        if abs(track.head_yaw_deg) >= self.settings.head_away_yaw_degrees:
            return HEAD_AWAY
        return HEAD_DOWN if track.head_pitch_deg >= self.settings.head_down_pitch_degrees else HEAD_FORWARD

    def _head_direction_from_pose(self, track: TrackSnapshot) -> str:
        """Recognise a head turned so far that the face model finds no face."""
        points = {index: (x, y) for index, x, y, _ in track.indexed_landmarks}
        if not {NOSE, LEFT_EAR, RIGHT_EAR, LEFT_SHOULDER, RIGHT_SHOULDER} <= points.keys():
            return HEAD_UNKNOWN
        shoulders = abs(points[LEFT_SHOULDER][0] - points[RIGHT_SHOULDER][0])
        if shoulders < 0.05:
            return HEAD_UNKNOWN
        offset = points[NOSE][0] - (points[LEFT_EAR][0] + points[RIGHT_EAR][0]) / 2
        return HEAD_AWAY if abs(offset) / shoulders >= self.settings.head_away_nose_ratio else HEAD_UNKNOWN

    def _hands(self, track: TrackSnapshot, now: float) -> str:
        points = {index: (x, y) for index, x, y, evidence in track.indexed_landmarks if evidence >= 0.5}
        if LEFT_SHOULDER in points and RIGHT_SHOULDER in points:
            left, right = points[LEFT_SHOULDER], points[RIGHT_SHOULDER]
            scale = math.hypot(left[0] - right[0], left[1] - right[1])
        else:
            scale = 0.5 * (track.bbox[2] - track.bbox[0])
        scale = max(0.05, scale)
        visible = moving = False
        for index, history in self._wrists.items():
            if index in points:
                visible = True
                history.append((now, *points[index]))
            while history and now - history[0][0] > self.HAND_WINDOW_SECONDS:
                history.popleft()
            if len(history) >= 3:
                spread = math.hypot(
                    float(np.std([item[1] for item in history])), float(np.std([item[2] for item in history]))
                )
                moving = moving or spread / scale >= self.settings.hand_movement_ratio
        if not visible:
            return HANDS_NOT_VISIBLE
        return HANDS_MOVING if moving else HANDS_STILL

    def _stabilise(self, observed: str, now: float) -> str:
        """Change the label only for a sustained majority, to keep reports readable."""
        self._activity_history.append((now, observed))
        while self._activity_history and now - self._activity_history[0][0] > self.ACTIVITY_WINDOW_SECONDS:
            self._activity_history.popleft()
        label, count = Counter(item for _, item in self._activity_history).most_common(1)[0]
        covered = now - self._activity_history[0][0] >= 0.5 * self.ACTIVITY_WINDOW_SECONDS
        held = now - self._activity_since >= self.ACTIVITY_MIN_HOLD_SECONDS
        # A confirmed phone is already sustained evidence and is shown at once.
        if observed == ACTIVITY_PHONE:
            label, accepted = observed, True
        else:
            accepted = covered and held and count * 2 > len(self._activity_history)
        if accepted and label != self._activity:
            self._activity, self._activity_since = label, now
        return self._activity
