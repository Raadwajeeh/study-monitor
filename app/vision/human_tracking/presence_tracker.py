"""Short-lived geometric tracks with explicit expiration and target selection."""

from __future__ import annotations

from dataclasses import dataclass
import math

from .detector_interface import HumanDetection, NormalizedBox
from .settings import HumanTrackingSettings


def box_iou(a: NormalizedBox, b: NormalizedBox) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - intersection
    return intersection / union if union > 0 else 0.0


def center_distance(a: NormalizedBox, b: NormalizedBox) -> float:
    ax, ay = (a[0] + a[2]) / 2.0, (a[1] + a[3]) / 2.0
    bx, by = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
    return math.hypot(ax - bx, ay - by)


def location_overlap(box: NormalizedBox, location: NormalizedBox) -> float:
    x1, y1 = max(box[0], location[0]), max(box[1], location[1])
    x2, y2 = min(box[2], location[2]), min(box[3], location[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area = max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])
    return intersection / area if area > 0 else 0.0


def same_person(a: NormalizedBox, b: NormalizedBox) -> bool:
    """True when two boxes are most likely two detections of one body."""
    return box_iou(a, b) >= 0.45 or max(location_overlap(a, b), location_overlap(b, a)) >= 0.75


@dataclass
class _Track:
    track_id: int
    bbox: NormalizedBox
    created_at: float
    last_observed_at: float
    observations: int = 1
    misses: int = 0
    evidence_quality: float = 0.0
    detection: HumanDetection | None = None
    # Last time this body was seen next to the selected student.
    seen_beside_target_at: float | None = None

    def update(self, detection: HumanDetection, now: float) -> None:
        # A small exponential smoothing step reduces box jitter without making
        # old boxes look like fresh detections.
        alpha = 0.65
        self.bbox = tuple(
            alpha * new + (1.0 - alpha) * old
            for old, new in zip(self.bbox, detection.bbox)
        )  # type: ignore[assignment]
        self.last_observed_at = now
        self.observations += 1
        self.misses = 0
        self.evidence_quality = detection.confidence
        self.detection = detection


@dataclass(frozen=True)
class TrackSnapshot:
    track_id: int
    bbox: NormalizedBox
    created_at: float
    last_observed_at: float
    age_seconds: float
    missing_seconds: float
    continuity: float
    evidence_quality: float
    associated_with_study_location: bool
    face_evidence: bool
    face_landmarks: tuple[tuple[float, float], ...]
    face_bbox: NormalizedBox | None
    face_confidence: float
    face_source: str
    head_yaw_deg: float | None
    head_pitch_deg: float | None
    head_roll_deg: float | None
    upper_body_evidence: bool
    landmarks: tuple[tuple[float, float], ...]
    indexed_landmarks: tuple[tuple[int, float, float, float], ...]
    source: str


@dataclass(frozen=True)
class TrackingResult:
    timestamp_monotonic: float
    selected_track: TrackSnapshot | None
    active_tracks: tuple[TrackSnapshot, ...]
    ambiguous: bool
    reason: str
    expired_track_ids: tuple[int, ...] = ()
    expired_tracks: tuple[TrackSnapshot, ...] = ()
    selected_track_changed: bool = False


class TemporalPresenceTracker:
    """Associate detections across frames and retain one study-location target.

    IDs are temporary, process-local integers. A selected target is not replaced
    by a background candidate while its track remains unexpired.
    """

    def __init__(self, settings: HumanTrackingSettings | None = None) -> None:
        self.settings = settings or HumanTrackingSettings()
        self._tracks: dict[int, _Track] = {}
        self._next_track_id = 1
        self._selected_track_id: int | None = None
        self._study_location = self.settings.study_location
        self._location_filter_enabled = self.settings.location_filter_enabled

    def reset(self) -> None:
        self._tracks.clear()
        self._next_track_id = 1
        self._selected_track_id = None

    def set_study_location(self, region: NormalizedBox, enabled: bool) -> None:
        x1, y1, x2, y2 = region
        if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
            raise ValueError("Study location must be a non-empty normalized rectangle")
        self._study_location = region
        self._location_filter_enabled = bool(enabled)

    def update(self, detections: tuple[HumanDetection, ...], now: float) -> TrackingResult:
        previous_selected_id = self._selected_track_id
        expired_tracks = self._expire(now)
        expired_track_ids = tuple(track.track_id for track in expired_tracks)
        unmatched_tracks = set(self._tracks)
        unmatched_detections = set(range(len(detections)))
        candidates: list[tuple[float, int, int]] = []
        for track_id, track in self._tracks.items():
            for detection_index, detection in enumerate(detections):
                iou = box_iou(track.bbox, detection.bbox)
                distance = center_distance(track.bbox, detection.bbox)
                if iou >= self.settings.min_iou_for_association or distance <= self.settings.max_center_distance:
                    candidates.append((iou - 0.35 * distance, track_id, detection_index))
        for _, track_id, detection_index in sorted(candidates, reverse=True):
            if track_id not in unmatched_tracks or detection_index not in unmatched_detections:
                continue
            self._tracks[track_id].update(detections[detection_index], now)
            unmatched_tracks.remove(track_id)
            unmatched_detections.remove(detection_index)
        for track_id in unmatched_tracks:
            self._tracks[track_id].misses += 1
        for detection_index in sorted(unmatched_detections):
            detection = detections[detection_index]
            track = _Track(
                track_id=self._next_track_id,
                bbox=detection.bbox,
                created_at=now,
                last_observed_at=now,
                evidence_quality=detection.confidence,
                detection=detection,
            )
            self._tracks[track.track_id] = track
            self._next_track_id += 1

        observed_in_location = [
            track
            for track in self._tracks.values()
            if track.last_observed_at == now
            and (
                not self._location_filter_enabled
                or location_overlap(track.bbox, self._study_location) >= 0.35
            )
            and track.evidence_quality >= self.settings.min_presence_evidence
        ]
        selected = self._tracks.get(self._selected_track_id) if self._selected_track_id else None
        if self.settings.follow_target_among_others:
            selected, ambiguous = self._follow_target(selected, observed_in_location, now)
        else:
            selected, ambiguous = self._select_only_unambiguous(selected, observed_in_location, now)

        snapshots = tuple(self._snapshot(track, now) for track in sorted(self._tracks.values(), key=lambda item: item.track_id))
        selected_snapshot = self._snapshot(selected, now) if selected else None
        if ambiguous:
            reason = "multiple_people_or_target_replacement_ambiguous"
        elif selected_snapshot is None:
            reason = "only_another_person_visible" if observed_in_location else "no_track_associated_with_study_location"
        elif selected_snapshot.missing_seconds > 0:
            reason = "selected_track_missing"
        else:
            reason = "selected_track_fresh"
        return TrackingResult(
            now,
            selected_snapshot,
            snapshots,
            ambiguous,
            reason,
            expired_track_ids=expired_track_ids,
            expired_tracks=expired_tracks,
            selected_track_changed=previous_selected_id != self._selected_track_id,
        )

    def _select_only_unambiguous(
        self, selected: _Track | None, observed_in_location: list[_Track], now: float
    ) -> tuple[_Track | None, bool]:
        ambiguous = len(observed_in_location) > 1
        if selected is None:
            if len(observed_in_location) == 1:
                selected = observed_in_location[0]
                self._selected_track_id = selected.track_id
            elif len(observed_in_location) > 1:
                # Do not guess identity among equally plausible candidates.
                selected = None
        elif selected.last_observed_at != now:
            # Keep the missing selected track until expiration. This prevents a
            # background entrant from instantly inheriting the student's role.
            ambiguous = ambiguous or bool(observed_in_location)
        return selected, ambiguous

    def _follow_target(
        self, selected: _Track | None, observed_in_location: list[_Track], now: float
    ) -> tuple[_Track | None, bool]:
        """Keep the student as target while other people are visible.

        Somebody seen beside the student does not inherit the role when the
        student leaves; that body is excluded for a while. This is geometric
        bookkeeping, not recognition of a person.
        """
        if selected is not None:
            if selected.last_observed_at == now:
                for track in self._tracks.values():
                    if track is not selected and track.last_observed_at == now and not same_person(track.bbox, selected.bbox):
                        track.seen_beside_target_at = now
            return selected, False
        candidates = [
            track for track in observed_in_location
            if track.seen_beside_target_at is None
            or now - track.seen_beside_target_at > self.settings.other_person_exclusion_seconds
        ]
        if not candidates:
            return None, False
        candidates.sort(key=self._area, reverse=True)
        nearest = candidates[0]
        others = [track for track in candidates[1:] if not same_person(track.bbox, nearest.bbox)]
        # The student sits closest to the camera. Similar sizes stay undecided.
        if others and self._area(nearest) < 1.4 * self._area(others[0]):
            return None, True
        self._selected_track_id = nearest.track_id
        return nearest, False

    @staticmethod
    def _area(track: _Track) -> float:
        return max(0.0, track.bbox[2] - track.bbox[0]) * max(0.0, track.bbox[3] - track.bbox[1])

    def _expire(self, now: float) -> tuple[TrackSnapshot, ...]:
        expired_ids = tuple(
            track_id
            for track_id, track in self._tracks.items()
            if now - track.last_observed_at > self.settings.track_expiration_seconds
        )
        expired = tuple(self._snapshot(self._tracks[track_id], now) for track_id in expired_ids)
        for track_id in expired_ids:
            self._tracks.pop(track_id, None)
            if self._selected_track_id == track_id:
                self._selected_track_id = None
        return expired

    def _snapshot(self, track: _Track, now: float) -> TrackSnapshot:
        detection = track.detection
        missing = max(0.0, now - track.last_observed_at)
        observed_ratio = track.observations / max(1, track.observations + track.misses)
        associated = (
            not self._location_filter_enabled
            or location_overlap(track.bbox, self._study_location) >= 0.35
        )
        return TrackSnapshot(
            track_id=track.track_id,
            bbox=track.bbox,
            created_at=track.created_at,
            last_observed_at=track.last_observed_at,
            age_seconds=max(0.0, now - track.created_at),
            missing_seconds=missing,
            continuity=max(0.0, min(1.0, observed_ratio)),
            evidence_quality=track.evidence_quality,
            associated_with_study_location=associated,
            face_evidence=bool(detection and detection.face_evidence),
            face_landmarks=detection.face_landmarks if detection else (),
            face_bbox=detection.face_bbox if detection else None,
            face_confidence=detection.face_confidence if detection else 0.0,
            face_source=detection.face_source if detection else "none",
            head_yaw_deg=detection.head_yaw_deg if detection else None,
            head_pitch_deg=detection.head_pitch_deg if detection else None,
            head_roll_deg=detection.head_roll_deg if detection else None,
            upper_body_evidence=bool(detection and detection.upper_body_evidence),
            landmarks=detection.landmarks if detection else (),
            indexed_landmarks=detection.indexed_landmarks if detection else (),
            source=detection.source if detection else "unknown",
        )

