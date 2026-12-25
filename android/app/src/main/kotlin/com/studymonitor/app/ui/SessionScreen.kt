package com.studymonitor.app.ui

import android.content.Context
import android.content.ContextWrapper
import android.view.WindowManager
import androidx.activity.compose.BackHandler
import androidx.annotation.DrawableRes
import androidx.annotation.StringRes
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.studymonitor.app.AppModel
import com.studymonitor.app.HomeData
import com.studymonitor.app.R
import com.studymonitor.app.StudySession
import com.studymonitor.core.Activity
import com.studymonitor.core.HeadDirection
import com.studymonitor.core.LiveSnapshot
import com.studymonitor.core.SessionMessage
import com.studymonitor.core.SessionMessage.Tone
import com.studymonitor.core.SessionState
import com.studymonitor.core.StudyDay
import kotlin.math.ceil
import kotlinx.coroutines.delay

@Composable
fun SessionScreen(model: AppModel, session: StudySession, data: HomeData) {
    val live by session.snapshot.collectAsStateWithLifecycle()
    var confirmEnd by rememberSaveable { mutableStateOf(false) }
    var showPreview by rememberSaveable { mutableStateOf(true) }
    var resumeRefused by remember { mutableStateOf(false) }
    BackHandler { confirmEnd = true }

    val view = LocalView.current
    DisposableEffect(view) {
        view.keepScreenOn = true
        // Android would otherwise keep a picture of the camera view for its list of recent apps.
        val window = view.context.findActivity()?.window
        window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose {
            view.keepScreenOn = false
            window?.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
        }
    }
    if (resumeRefused) LaunchedEffect(Unit) {
        delay(5_000)
        resumeRefused = false
    }

    val camera = remember(session) { PreviewHolder() }
    CameraBinding(session, data.frontCamera, camera)
    SessionLayout(
        live, data.today, resumeRefused,
        onHere = session::confirmPresence, onPause = session::pause,
        onResume = { session.resume { resumed -> resumeRefused = !resumed } }, onEnd = { confirmEnd = true },
    ) { modifier ->
        CameraPanel(camera, showPreview, modifier, { showPreview = !showPreview }) { model.setFrontCamera(!data.frontCamera) }
    }

    if (confirmEnd) {
        AlertDialog(
            onDismissRequest = { confirmEnd = false },
            title = { Text(stringResource(R.string.session_end)) },
            text = { Text(stringResource(R.string.session_end_confirm)) },
            confirmButton = {
                LinkButton(stringResource(R.string.session_end)) {
                    confirmEnd = false
                    session.end()
                }
            },
            dismissButton = { LinkButton(stringResource(R.string.cancel)) { confirmEnd = false } },
        )
    }
}

/** Everything on the session screen apart from the camera itself. */
@Composable
internal fun SessionLayout(
    snapshot: LiveSnapshot?, today: StudyDay, resumeRefused: Boolean,
    onHere: () -> Unit, onPause: () -> Unit, onResume: () -> Unit, onEnd: () -> Unit, preview: @Composable (Modifier) -> Unit,
) {
    val landscape = LocalConfiguration.current.let { it.screenWidthDp > it.screenHeightDp }
    val status = @Composable { StatusCard(snapshot, resumeRefused, onHere) }
    val timer = @Composable { TimerCard(snapshot, today, landscape && !cramped, onPause, onResume, onEnd) }
    if (landscape) {
        Row(Modifier.fillMaxSize().safeDrawingPadding().padding(16.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                preview(Modifier.fillMaxWidth().weight(1f))
                LiveChips(snapshot)
            }
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                status()
                timer()
            }
        }
    } else {
        Box(Modifier.fillMaxSize().safeDrawingPadding(), contentAlignment = Alignment.TopCenter) {
            Column(
                Modifier.widthIn(max = 600.dp).verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                status()
                preview(Modifier.fillMaxWidth().aspectRatio(4f / 3f))
                LiveChips(snapshot)
                timer()
                MutedText(stringResource(R.string.camera_on))
            }
        }
    }
}

private tailrec fun Context.findActivity(): android.app.Activity? = this as? android.app.Activity ?: (this as? ContextWrapper)?.baseContext?.findActivity()

private class PreviewHolder {
    var view by mutableStateOf<PreviewView?>(null)
}

/** Opens the camera, and opens it again after a camera change or a turned phone. */
@Composable
private fun CameraBinding(session: StudySession, front: Boolean, holder: PreviewHolder) {
    val owner = LocalLifecycleOwner.current
    val configuration = LocalConfiguration.current
    val rotation = LocalView.current.display?.rotation ?: android.view.Surface.ROTATION_0
    LaunchedEffect(session, owner, front, holder.view, configuration.orientation, rotation) {
        holder.view?.let { session.bindCamera(owner, it.surfaceProvider, front, rotation) }
    }
}

@Composable
private fun CameraPanel(holder: PreviewHolder, visible: Boolean, modifier: Modifier, onToggle: () -> Unit, onSwitch: () -> Unit) {
    Box(modifier.clip(MaterialTheme.shapes.medium).background(palette.track)) {
        AndroidView(
            factory = { context ->
                PreviewView(context).apply {
                    // Clips to the rounded card, which a separate surface would ignore.
                    implementationMode = PreviewView.ImplementationMode.COMPATIBLE
                    holder.view = this
                }
            },
            modifier = Modifier.fillMaxSize(),
        )
        if (!visible) {
            Box(Modifier.fillMaxSize().background(palette.quiet).padding(24.dp), contentAlignment = Alignment.Center) {
                Text(stringResource(R.string.session_preview_hidden), color = palette.muted, textAlign = TextAlign.Center)
            }
        }
        Row(Modifier.align(Alignment.BottomEnd).padding(8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val toggle = if (visible) R.string.session_hide_preview else R.string.session_show_preview
            PreviewButton(if (visible) R.drawable.ic_camera_off else R.drawable.ic_camera, toggle, onToggle)
            PreviewButton(R.drawable.ic_refresh, R.string.session_switch_camera, onSwitch)
        }
    }
}

@Composable
private fun PreviewButton(@DrawableRes icon: Int, @StringRes label: Int, onClick: () -> Unit) {
    Surface(onClick, Modifier.size(48.dp), shape = CircleShape, color = palette.card, contentColor = palette.text) {
        Box(contentAlignment = Alignment.Center) { Icon(painterResource(icon), stringResource(label), Modifier.size(20.dp)) }
    }
}

/** What the camera sees now: the student, the head, the activity and a phone. */
@Composable
private fun LiveChips(live: LiveSnapshot?) {
    val indicators = live?.indicators
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (live?.studentVisible != true || indicators == null) {
            Pill(stringResource(R.string.session_not_visible), palette.neutral, R.drawable.ic_user_x)
            return@FlowRow
        }
        Pill(stringResource(R.string.session_visible), palette.good, R.drawable.ic_user_check)
        val head = when (indicators.head) {
            HeadDirection.DOWN -> R.string.head_down
            HeadDirection.FORWARD -> R.string.head_forward
            HeadDirection.AWAY -> R.string.head_away
            HeadDirection.UNKNOWN -> null
        }
        if (head != null) Pill(stringResource(head), palette.neutral, R.drawable.ic_eye)
        if (indicators.activity in SHOWN_ACTIVITIES) Pill(indicators.activity.label(), palette.info, indicators.activity.icon())
        if (indicators.phoneVisible) Pill(stringResource(R.string.phone_visible), palette.warning, R.drawable.ic_smartphone)
    }
}

/** The others already have a chip of their own. */
private val SHOWN_ACTIVITIES = setOf(Activity.WRITING, Activity.READING, Activity.COMPUTER)

@Composable
private fun StatusCard(live: LiveSnapshot?, resumeRefused: Boolean, onHere: () -> Unit) {
    val message = live?.message ?: SessionMessage.STARTING
    val tone = when (message.tone) {
        Tone.GOOD -> palette.good
        Tone.NEUTRAL -> palette.info
        Tone.WARNING -> palette.warning
        Tone.PROBLEM -> palette.problem
    }
    Surface(Modifier.fillMaxWidth(), shape = MaterialTheme.shapes.large, color = tone.ground, contentColor = tone.text) {
        Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Icon(painterResource(message.icon()), null, Modifier.padding(top = 2.dp).size(28.dp))
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                // Announced when the state changes, not on each countdown step.
                Text(stringResource(message.title()), Modifier.semantics { liveRegion = LiveRegionMode.Polite }, style = MaterialTheme.typography.titleLarge)
                val seconds = ceil(live?.promptSecondsLeft ?: 0.0).toInt().toString()
                Text(
                    when {
                        resumeRefused && message == SessionMessage.PAUSED -> stringResource(R.string.resume_refused)
                        message == SessionMessage.RESPOND -> stringResource(R.string.msg_respond_hint, seconds)
                        else -> stringResource(message.hint())
                    },
                )
                if (message == SessionMessage.SIT_DOWN) Text(stringResource(R.string.session_placement))
                if (message == SessionMessage.RESPOND || message == SessionMessage.RESPOND_EXPIRED) {
                    MainButton(stringResource(R.string.session_here), Modifier.fillMaxWidth(), icon = R.drawable.ic_hand, onClick = onHere)
                }
            }
        }
    }
}

@Composable
private fun TimerCard(
    live: LiveSnapshot?, today: StudyDay, sideBySide: Boolean, onPause: () -> Unit, onResume: () -> Unit, onEnd: () -> Unit,
) {
    val studied = live?.session?.dayCreditedSeconds ?: today.creditedSeconds.toDouble()
    val goal = live?.session?.goalSeconds ?: today.requiredSeconds.toDouble()
    HeroCard {
        Text(stringResource(R.string.remaining), style = MaterialTheme.typography.titleMedium)
        LeftToRight { Text(clock(goal - studied, roundUp = true), style = MaterialTheme.typography.displayLarge, maxLines = 1, softWrap = false) }
        HeroProgress(if (goal > 0) (studied / goal).toFloat() else 0f)
        Text(stringResource(R.string.session_credited, clock(studied), clock(goal)), style = MaterialTheme.typography.bodySmall, color = Hero.muted)
        val paused = live?.session?.state == SessionState.MANUAL_PAUSE
        val main: @Composable (Modifier) -> Unit = {
            if (paused) HeroButton(stringResource(R.string.session_resume), it, R.drawable.ic_play, onResume)
            else HeroButton(stringResource(R.string.session_pause), it, R.drawable.ic_pause, onPause)
        }
        val end: @Composable (Modifier) -> Unit = { HeroOutlineButton(stringResource(R.string.session_end), it, R.drawable.ic_square, onEnd) }
        // A turned phone is too low for two buttons below each other.
        if (sideBySide) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                main(Modifier.weight(1f))
                end(Modifier.weight(1f))
            }
        } else {
            main(Modifier.fillMaxWidth())
            end(Modifier.fillMaxWidth())
        }
    }
}

@Composable
fun DoneScreen(model: AppModel, sessionId: Long, data: HomeData) {
    BackHandler(onBack = model::goHome)
    Box(Modifier.fillMaxSize().safeDrawingPadding().padding(24.dp), contentAlignment = Alignment.Center) {
        Column(
            Modifier.widthIn(max = 480.dp).verticalScroll(rememberScrollState()),
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Box(Modifier.size(112.dp).background(palette.good.ground, CircleShape), contentAlignment = Alignment.Center) {
                Icon(painterResource(R.drawable.ic_check), null, Modifier.size(56.dp), tint = palette.good.text)
            }
            PageTitle(stringResource(R.string.done_title))
            Text(stringResource(R.string.done_body, durationText(data.today.creditedSeconds)), color = palette.muted, textAlign = TextAlign.Center)
            MainButton(stringResource(R.string.view_report), Modifier.fillMaxWidth()) { model.openReport(sessionId) }
            SecondaryButton(stringResource(R.string.close), Modifier.fillMaxWidth(), onClick = model::goHome)
        }
    }
}

@StringRes
private fun SessionMessage.title(): Int = when (this) {
    SessionMessage.STARTING -> R.string.msg_starting
    SessionMessage.SIT_DOWN -> R.string.msg_sit_down
    SessionMessage.CONFIRMING -> R.string.msg_confirming
    SessionMessage.STUDYING -> R.string.msg_studying
    SessionMessage.NOT_SEEN -> R.string.msg_not_seen
    SessionMessage.AWAY -> R.string.msg_away
    SessionMessage.SEVERAL_PEOPLE -> R.string.msg_several_people
    SessionMessage.PHONE -> R.string.msg_phone
    SessionMessage.RESPOND, SessionMessage.RESPOND_EXPIRED -> R.string.msg_respond
    SessionMessage.PAUSED -> R.string.msg_paused
    SessionMessage.COMPLETED -> R.string.msg_completed
    SessionMessage.CAMERA_UNAVAILABLE -> R.string.msg_camera_unavailable
    SessionMessage.CAMERA_SLOW -> R.string.msg_camera_slow
    SessionMessage.MODELS_FAILED -> R.string.msg_models_failed
}

@StringRes
private fun SessionMessage.hint(): Int = when (this) {
    SessionMessage.STARTING -> R.string.msg_starting_hint
    SessionMessage.SIT_DOWN -> R.string.msg_sit_down_hint
    SessionMessage.CONFIRMING -> R.string.msg_confirming_hint
    SessionMessage.STUDYING -> R.string.msg_studying_hint
    SessionMessage.NOT_SEEN -> R.string.msg_not_seen_hint
    SessionMessage.AWAY -> R.string.msg_away_hint
    SessionMessage.SEVERAL_PEOPLE -> R.string.msg_several_people_hint
    SessionMessage.PHONE -> R.string.msg_phone_hint
    SessionMessage.RESPOND, SessionMessage.RESPOND_EXPIRED -> R.string.msg_respond_expired_hint
    SessionMessage.PAUSED -> R.string.msg_paused_hint
    SessionMessage.COMPLETED -> R.string.task_done
    SessionMessage.CAMERA_UNAVAILABLE -> R.string.msg_camera_unavailable_hint
    SessionMessage.CAMERA_SLOW -> R.string.msg_camera_slow_hint
    SessionMessage.MODELS_FAILED -> R.string.msg_models_failed_hint
}

@DrawableRes
private fun SessionMessage.icon(): Int = when (tone) {
    Tone.GOOD -> R.drawable.ic_circle_check
    Tone.NEUTRAL -> if (this == SessionMessage.PAUSED) R.drawable.ic_pause else R.drawable.ic_timer
    Tone.WARNING, Tone.PROBLEM -> R.drawable.ic_alert
}
