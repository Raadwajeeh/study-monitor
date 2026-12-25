package com.studymonitor.app

import android.content.Context
import android.graphics.Bitmap
import com.google.mediapipe.framework.image.BitmapImageBuilder
import com.google.mediapipe.tasks.core.BaseOptions
import com.google.mediapipe.tasks.vision.core.RunningMode
import com.google.mediapipe.tasks.vision.facelandmarker.FaceLandmarker
import com.google.mediapipe.tasks.vision.objectdetector.ObjectDetector
import com.google.mediapipe.tasks.vision.poselandmarker.PoseLandmarker
import com.studymonitor.core.Box
import com.studymonitor.core.FaceObservation
import com.studymonitor.core.Landmark
import com.studymonitor.core.ObjectObservation
import com.studymonitor.core.SceneAssembler
import com.studymonitor.core.SceneObservation
import com.studymonitor.core.TrackingSettings

/** Runs the three bundled MediaPipe models on one frame at a time, on the calling thread. */
class SceneDetector(context: Context, private val settings: TrackingSettings) : AutoCloseable {
    private val pose = PoseLandmarker.createFromOptions(
        context,
        PoseLandmarker.PoseLandmarkerOptions.builder()
            .setBaseOptions(model("pose_landmarker_lite.task"))
            .setRunningMode(RunningMode.VIDEO)
            .setNumPoses(2)
            .setMinPoseDetectionConfidence(settings.minPoseConfidence.toFloat())
            .setMinPosePresenceConfidence(settings.minPoseConfidence.toFloat())
            .setMinTrackingConfidence(settings.minPoseConfidence.toFloat())
            .build(),
    )
    private val objects = ObjectDetector.createFromOptions(
        context,
        ObjectDetector.ObjectDetectorOptions.builder()
            .setBaseOptions(model("efficientdet_lite2.tflite"))
            .setRunningMode(RunningMode.VIDEO)
            .setMaxResults(16)
            .setScoreThreshold(
                minOf(settings.minPersonConfidence, settings.phoneMinConfidence, settings.bookMinConfidence, settings.laptopMinConfidence).toFloat(),
            )
            .setCategoryAllowlist(SceneAssembler.CATEGORIES)
            .build(),
    )
    private val face = FaceLandmarker.createFromOptions(
        context,
        FaceLandmarker.FaceLandmarkerOptions.builder()
            .setBaseOptions(model("face_landmarker.task"))
            .setRunningMode(RunningMode.VIDEO)
            .setNumFaces(2)
            .setMinFaceDetectionConfidence(settings.minFaceConfidence.toFloat())
            .setMinFacePresenceConfidence(settings.minFaceConfidence.toFloat())
            .setMinTrackingConfidence(settings.minFaceConfidence.toFloat())
            .build(),
    )
    private var lastTimestamp = -1L
    private var lastFaceAt = Double.NEGATIVE_INFINITY
    private var lastFaces = emptyList<FaceObservation>()

    fun detect(bitmap: Bitmap, now: Double): SceneObservation {
        val image = BitmapImageBuilder(bitmap).build()
        val timestamp = maxOf(lastTimestamp + 1, (now * 1000).toLong())
        lastTimestamp = timestamp

        val poses = pose.detectForVideo(image, timestamp).landmarks().map { points ->
            points.mapIndexed { index, point ->
                val evidence = maxOf(point.visibility().orElse(0f), point.presence().orElse(0f))
                Landmark(index, point.x().toDouble(), point.y().toDouble(), evidence.toDouble())
            }
        }
        val found = objects.detectForVideo(image, timestamp).detections().mapNotNull { detection ->
            val category = detection.categories().firstOrNull() ?: return@mapNotNull null
            val box = detection.boundingBox()
            ObjectObservation(
                category.categoryName().lowercase(),
                Box(
                    share(box.left, bitmap.width), share(box.top, bitmap.height),
                    share(box.right, bitmap.width), share(box.bottom, bitmap.height),
                ),
                category.score().toDouble(),
            )
        }
        // Head direction is supplementary, so the face model runs less often.
        if (now - lastFaceAt >= 1 / settings.faceInferenceFps) {
            lastFaceAt = now
            lastFaces = face.detectForVideo(image, timestamp).faceLandmarks()
                .mapNotNull { points -> SceneAssembler.face(points.map { it.x().toDouble() to it.y().toDouble() }) }
        }
        return SceneAssembler.assemble(poses, found, lastFaces, settings.minPersonConfidence)
    }

    override fun close() {
        pose.close()
        objects.close()
        face.close()
    }

    private fun model(asset: String) = BaseOptions.builder().setModelAssetPath(asset).build()

    private fun share(value: Float, size: Int) = (value.toDouble() / size).coerceIn(0.0, 1.0)
}
