package com.studymonitor.app

import android.content.Context
import android.database.sqlite.SQLiteException
import android.graphics.Bitmap
import android.os.Build
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import android.util.Size
import androidx.camera.core.CameraSelector
import androidx.camera.core.CameraState
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import com.studymonitor.core.GrayFrame
import com.studymonitor.core.LiveSnapshot
import com.studymonitor.core.SessionCoordinator
import com.studymonitor.core.SessionMessage
import com.studymonitor.core.SessionState
import com.studymonitor.core.StudyDay
import com.studymonitor.core.TrackingSettings
import java.util.concurrent.Executor
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/**
 * One study session from start to end.
 *
 * Detection, time accounting and saving share a single worker thread, so none of
 * them needs a lock. When detection is slow the clock runs late, and the
 * coordinator then limits credit to the last fresh observation. Public methods
 * must be called on the main thread.
 */
class StudySession(
    context: Context,
    private val store: StudyStore,
    private val sessionId: Long,
    day: StudyDay,
    private val settings: TrackingSettings,
    private val onMessage: (previous: SessionMessage?, current: SessionMessage) -> Unit,
    private val onFinished: (sessionId: Long, completed: Boolean) -> Unit,
) {
    private val context = context.applicationContext
    private val main = ContextCompat.getMainExecutor(context)
    private val power = context.getSystemService(PowerManager::class.java)
    private val worker = Executors.newSingleThreadScheduledExecutor()

    /** CameraX may still deliver a frame after the worker was shut down. */
    private val frames = Executor { task ->
        try {
            worker.execute(task)
        } catch (_: RejectedExecutionException) {
            Log.d(TAG, "Frame arrived after the session ended")
        }
    }
    private val coordinator = SessionCoordinator(settings, day.requiredSeconds.toDouble(), day.creditedSeconds.toDouble())
    private val live = MutableStateFlow<LiveSnapshot?>(null)
    val snapshot: StateFlow<LiveSnapshot?> = live

    // Main thread only.
    private var provider: ProcessCameraProvider? = null
    private var analysis: ImageAnalysis? = null
    private var bindRequest = 0
    private var ended = false

    // Worker thread only.
    private var detector: SceneDetector? = null
    private var cameraRunning = false
    private var inForeground = true
    private var finished = false
    private var nextFrameAt = 0.0
    private var savedAt = 0.0
    private var failures = 0
    private var analysisSeconds = 0.0

    init {
        worker.execute {
            coordinator.start(now())
            savedAt = now()
            publish()
            try {
                detector = SceneDetector(context, settings)
            } catch (error: RuntimeException) {
                failModels(error)
            } catch (error: UnsatisfiedLinkError) {
                failModels(error)
            }
        }
        worker.scheduleWithFixedDelay(::tick, TICK_MILLIS, TICK_MILLIS, TimeUnit.MILLISECONDS)
    }

    // ------------------------------------------------------------------ camera

    fun bindCamera(owner: LifecycleOwner, surface: Preview.SurfaceProvider, preferFront: Boolean, rotation: Int) {
        if (ended) return
        val request = ++bindRequest
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener({
            if (ended || request != bindRequest) return@addListener
            try {
                bind(future.get(), owner, surface, preferFront, rotation)
            } catch (error: Exception) {
                Log.e(TAG, "Camera could not be opened", error)
                worker.execute { cameraFailed() }
            }
        }, main)
    }

    private fun bind(
        cameras: ProcessCameraProvider, owner: LifecycleOwner, surface: Preview.SurfaceProvider, preferFront: Boolean, rotation: Int,
    ) {
        provider = cameras
        cameras.unbindAll()
        val order = listOf(CameraSelector.DEFAULT_FRONT_CAMERA, CameraSelector.DEFAULT_BACK_CAMERA)
            .let { if (preferFront) it else it.reversed() }
        val selector = order.firstOrNull(cameras::hasCamera) ?: error("This device has no camera")
        val preview = Preview.Builder().setTargetRotation(rotation).build().apply { surfaceProvider = surface }
        val frameSize = ResolutionStrategy(Size(640, 480), ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER)
        val analysis = ImageAnalysis.Builder()
            .setTargetRotation(rotation)
            .setResolutionSelector(ResolutionSelector.Builder().setResolutionStrategy(frameSize).build())
            .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_RGBA_8888)
            .setOutputImageRotationEnabled(true)
            .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
            .build()
        analysis.setAnalyzer(frames, ::analyse)
        this.analysis = analysis
        worker.execute { cameraRunning = false }
        val camera = cameras.bindToLifecycle(owner, selector, preview, analysis)
        camera.cameraInfo.cameraState.removeObservers(owner)
        camera.cameraInfo.cameraState.observe(owner) { state: CameraState ->
            if (state.error != null && !ended) worker.execute { cameraFailed() }
        }
    }

    fun setForeground(visible: Boolean) {
        if (ended) return
        worker.execute {
            inForeground = visible
            if (!visible && !finished) {
                cameraRunning = false
                coordinator.appLeft(now())
                save()
            }
            publish()
        }
    }

    private fun cameraFailed() {
        if (finished || !inForeground) return
        cameraRunning = false
        coordinator.cameraFailed(now())
        publish()
    }

    private fun analyse(image: ImageProxy) {
        image.use {
            val capturedAt = now()
            val detector = detector
            if (finished || !inForeground || detector == null || capturedAt < nextFrameAt) return
            nextFrameAt = capturedAt + frameInterval()
            if (!cameraRunning) {
                // Announced on the first real frame: only that proves the camera works.
                cameraRunning = true
                coordinator.cameraOpened(capturedAt)
            }
            try {
                val bitmap = image.toBitmap()
                coordinator.observe(detector.detect(bitmap, capturedAt), grayFrame(bitmap), capturedAt, now())
                failures = 0
                analysisSeconds = 0.8 * analysisSeconds + 0.2 * (now() - capturedAt)
            } catch (error: RuntimeException) {
                Log.e(TAG, "Frame could not be analysed", error)
                if (++failures >= MAX_FAILURES) failModels(error)
            }
            publish()
        }
    }

    private fun grayFrame(bitmap: Bitmap): GrayFrame {
        val pixels = IntArray(bitmap.width * bitmap.height)
        bitmap.getPixels(pixels, 0, bitmap.width, 0, 0, bitmap.width, bitmap.height)
        return GrayFrame.fromArgb(pixels, bitmap.width, bitmap.height)
    }

    /**
     * A slow phone rests between two frames, and a hot phone analyses only one per
     * second, which still keeps the timer reliable.
     */
    private fun frameInterval(): Double {
        val hot = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && power.currentThermalStatus >= PowerManager.THERMAL_STATUS_SEVERE
        return if (hot) 1.0 else maxOf(1 / settings.inferenceFps, 1.4 * analysisSeconds).coerceAtMost(1.0)
    }

    // ----------------------------------------------------------------- control

    fun confirmPresence() = control { coordinator.confirmPresence(it) }

    fun pause() = control {
        coordinator.pause(it)
        save()
    }

    /** Reports false when the student is not visible, because a break then continues. */
    fun resume(onResult: (Boolean) -> Unit) = control {
        val resumed = coordinator.resume(it)
        main.execute { onResult(resumed) }
    }

    fun end() {
        releaseCamera()
        if (!worker.isShutdown) {
            worker.execute {
                coordinator.stop(now())
                finish(completed = false)
            }
        }
    }

    private fun control(action: (Double) -> Unit) {
        if (ended) return
        worker.execute {
            if (!finished) {
                action(now())
                publish()
            }
        }
    }

    // ------------------------------------------------------------------ worker

    private fun tick() {
        if (finished) return
        val time = now()
        coordinator.tick(time)
        if (time - savedAt >= AUTOSAVE_SECONDS) save()
        publish()
    }

    private fun failModels(error: Throwable) {
        Log.e(TAG, "Detection models failed", error)
        coordinator.modelsFailed(now())
        publish()
    }

    private fun publish() {
        if (finished) return
        val previous = live.value?.message
        val current = coordinator.snapshot(now())
        live.value = current
        if (previous != current.message) main.execute { onMessage(previous, current.message) }
        if (current.session.state == SessionState.COMPLETED) finish(completed = true)
    }

    private fun save() {
        val time = now()
        savedAt = time
        try {
            store.saveSession(sessionId, coordinator.snapshot(time).session, coordinator.intervals)
        } catch (error: SQLiteException) {
            // For example a full disk; the next autosave writes everything again.
            Log.e(TAG, "Session could not be saved", error)
        }
    }

    private fun finish(completed: Boolean) {
        if (finished) return
        save()
        finished = true
        detector?.close()
        detector = null
        worker.shutdown()
        main.execute {
            releaseCamera()
            onFinished(sessionId, completed)
        }
    }

    private fun releaseCamera() {
        if (ended) return
        ended = true
        analysis?.clearAnalyzer()
        provider?.unbindAll()
    }

    /** Monotonic, and it keeps counting while the phone sleeps. */
    private fun now() = SystemClock.elapsedRealtimeNanos() / 1e9

    private companion object {
        const val TAG = "StudySession"
        const val TICK_MILLIS = 250L
        const val AUTOSAVE_SECONDS = 15.0
        const val MAX_FAILURES = 5
    }
}
