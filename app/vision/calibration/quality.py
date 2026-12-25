"""Evidence-labelled camera-quality assessment, separate from timer policy."""

from __future__ import annotations

from dataclasses import dataclass

from .scene_analyzer import SceneAnalysis


# Visibility weights apply only to dimensions with available evidence. Missing
# values are excluded and the remaining weights are normalized.
WEIGHTS = {
    "face_coverage": 30,
    "body_framing_evidence": 30,
    "workspace_visual_evidence": 25,
    "study_material_evidence": 15,
}


@dataclass(frozen=True)
class CameraQualityAssessment:
    overall_score: int | None
    visibility_score: int | None
    image_score: int | None
    dimension_scores: dict[str, int]
    dimension_states: dict[str, str]
    contributions: dict[str, str]
    warnings: tuple[str, ...]
    explanations: dict[str, str]
    status: str


class CameraQualityAssessor:
    """Scores only camera visibility; never authorizes or denies study credit."""

    def assess(self, scene: SceneAnalysis) -> CameraQualityAssessment:
        face = scene.face_quality.coverage
        body = self._fresh_score(scene.body_quality.framing_score, scene.body_quality.freshness)
        workspace = self._fresh_score(scene.workspace_quality.visual_evidence, scene.workspace_quality.freshness)
        material = self._material_score(scene)
        available = {
            key: value for key, value in {
                "face_coverage": face,
                "body_framing_evidence": body,
                "workspace_visual_evidence": workspace,
                "study_material_evidence": material,
            }.items() if value is not None
        }
        weight_total = sum(WEIGHTS[key] for key in available)
        visibility = None
        contributions: dict[str, str] = {}
        if weight_total:
            visibility = int(round(sum(available[key] * WEIGHTS[key] for key in available) / weight_total))
            for key, value in available.items():
                normalized_weight = WEIGHTS[key] / weight_total
                contributions[key] = f"{value}% × {normalized_weight:.1%} = {value * normalized_weight:.1f} points"

        image_score = None
        if not scene.image_quality.obstructed and scene.image_quality.freshness > 0:
            raw_image_score = int(round((scene.image_quality.lighting_score + scene.image_quality.sharpness_score) / 2))
            image_score = self._fresh_score(raw_image_score, scene.image_quality.freshness)

        core_available = sum(value is not None for value in (face, body, workspace))
        sufficient = core_available >= 2 and visibility is not None and image_score is not None
        overall = int(round(0.80 * visibility + 0.20 * image_score)) if sufficient else None
        if sufficient:
            contributions["visibility_component"] = f"{visibility}% × 80%"
            contributions["image_component"] = f"{image_score}% × 20%"

        scores: dict[str, int] = dict(available)
        if image_score is not None:
            scores["image_quality"] = image_score
        wrist_values = [value for value in (scene.hand_quality.left_wrist_visibility, scene.hand_quality.right_wrist_visibility) if value is not None]
        if wrist_values:
            scores["wrist_visibility"] = int(round(sum(wrist_values) / len(wrist_values)))

        states = {
            "face_detection": "detected" if scene.face_quality.detected else "not_detected",
            "face_model_confidence": "unavailable" if scene.face_quality.model_confidence is None else "available",
            "body_landmarks": "available" if body is not None else "not_detected",
            "hand_detection": "unsupported",
            "finger_landmarks": "unsupported",
            "workspace_visual_evidence": scene.workspace_quality.state,
            "study_materials": scene.material_quality.state,
            "devices": scene.device_quality.state,
        }

        explanations = {
            "face_coverage": self._explain(face, scene.face_quality.reasons),
            "body_framing_evidence": self._explain(body, scene.body_quality.reasons),
            "workspace_visual_evidence": self._explain(workspace, scene.workspace_quality.reasons),
            "study_material_evidence": self._explain(material, scene.material_quality.reasons),
            "wrist_visibility": "Pose wrist evidence only; it is not hand or finger detection.",
            "devices": "Device presence is informational and does not add camera-quality or study-material points.",
            "image_quality": "Arithmetic mean of lighting and sharpness, reported separately from visual evidence.",
        }
        warnings: list[str] = []
        for label, value, threshold in (
            ("Face coverage", face, 50),
            ("Upper-body landmark coverage", body, 50),
            ("Workspace visual evidence", workspace, 40),
            ("Image quality", image_score, 45),
        ):
            if value is None:
                warnings.append(f"{label}: insufficient evidence.")
            elif value < threshold:
                warnings.append(f"{label} is low ({value}%).")
        if scene.workspace_quality.work_zone_overlap < 70:
            warnings.append("Workspace Polygon and Work Zone substantially disagree; the polygon is the configured surface and the zone constrains evaluation.")
        warnings.extend(reason for reason in scene.face_quality.reasons if "stale" in reason.lower())
        if scene.image_quality.obstructed:
            warnings.insert(0, "The image appears uniform or obstructed; camera quality cannot be established.")

        if overall is None:
            status = "insufficient_evidence"
        elif overall >= 80:
            status = "good"
        elif overall >= 65:
            status = "acceptable"
        else:
            status = "needs_improvement"
        return CameraQualityAssessment(
            overall, visibility, image_score, scores, states, contributions,
            tuple(dict.fromkeys(warnings)), explanations, status,
        )

    @staticmethod
    def _material_score(scene: SceneAnalysis) -> int | None:
        model = scene.material_quality.book_model_confidence
        if scene.material_quality.book_model_state != "detected" or scene.material_quality.book_position != "inside_workspace":
            model = None
        geometry = scene.material_quality.document_geometry_quality
        values = [
            value for value in (
                CameraQualityAssessor._fresh_score(model, scene.material_quality.model_freshness),
                CameraQualityAssessor._fresh_score(geometry, scene.material_quality.geometry_freshness),
            ) if value is not None
        ]
        return max(values, default=None)

    @staticmethod
    def _fresh_score(value: int | None, freshness: int) -> int | None:
        return int(round(value * freshness / 100.0)) if value is not None and freshness > 0 else None

    @staticmethod
    def _explain(value: int | None, reasons: tuple[str, ...]) -> str:
        prefix = "Insufficient evidence." if value is None else f"Evidence score: {value}%."
        return " ".join((prefix, *reasons)).strip()
