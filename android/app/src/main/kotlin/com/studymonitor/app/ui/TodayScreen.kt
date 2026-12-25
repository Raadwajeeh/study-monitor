package com.studymonitor.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.unit.dp
import com.studymonitor.app.AppModel
import com.studymonitor.app.HomeData
import com.studymonitor.app.R
import com.studymonitor.app.SessionRecord
import com.studymonitor.app.localTime
import com.studymonitor.core.DayStatus
import com.studymonitor.core.PeriodSummary
import com.studymonitor.core.StudyDay
import java.time.LocalDate

@Composable
fun TodayScreen(model: AppModel, data: HomeData) {
    val today = data.today
    val week = PeriodSummary.of(data.week.filter { it.date <= today.date }, today.date)
    val note = stringResource(R.string.week_note)
    PageColumn {
        Column {
            PageTitle(stringResource(R.string.welcome, data.studentName))
            MutedText(longDate(today.date))
        }
        TodayCard(model, today)
        PanelCard(title = stringResource(R.string.this_week), hint = stringResource(R.string.week_hint)) { DayBars(data.week, today.date) }
        TilePair(
            { Tile(R.drawable.ic_clock, stringResource(R.string.completed_time), durationText(week.studySeconds), note, it) },
            { Tile(R.drawable.ic_circle_check, stringResource(R.string.streak), data.streak.toString(), stringResource(R.string.last_days_note), it) },
        )
        TilePair(
            { Tile(R.drawable.ic_user_x, stringResource(R.string.away_total), durationText(data.weekAwaySeconds), note, it) },
            { Tile(R.drawable.ic_smartphone, stringResource(R.string.phone_total), durationText(data.weekPhoneSeconds), stringResource(R.string.estimate_note), it) },
        )
        PanelCard(title = stringResource(R.string.recent_sessions)) { SessionList(data.sessions.take(3), model::openReport) }
    }
}

@Composable
private fun TodayCard(model: AppModel, today: StudyDay) {
    val context = LocalContext.current
    val status = today.status(today.date)
    var askCamera by rememberSaveable { mutableStateOf(false) }
    HeroCard {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.today_task), Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
            StatusPill(status)
        }
        when (status) {
            DayStatus.REST_DAY -> Text(stringResource(R.string.rest_today))
            else -> {
                Column {
                    LeftToRight { Text(clock(today.remainingSeconds.toDouble()), style = MaterialTheme.typography.displayMedium) }
                    Text(stringResource(R.string.remaining), color = Hero.muted)
                }
                HeroProgress(today.progress)
                Text(
                    stringResource(R.string.session_credited, durationText(today.creditedSeconds), durationText(today.requiredSeconds)) +
                        " (${percent(today.progress)})",
                    style = MaterialTheme.typography.bodySmall, color = Hero.muted,
                )
                if (status == DayStatus.COMPLETED) Text(stringResource(R.string.task_done))
                else HeroButton(
                    stringResource(if (today.creditedSeconds > 0) R.string.continue_study else R.string.start_study),
                    Modifier.fillMaxWidth(), R.drawable.ic_play,
                ) { if (context.hasCameraPermission()) model.startSession() else askCamera = true }
            }
        }
    }
    if (askCamera) {
        AlertDialog(
            onDismissRequest = { askCamera = false },
            title = { Text(stringResource(R.string.setup_camera), style = MaterialTheme.typography.titleLarge) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    CameraPermission {
                        askCamera = false
                        model.startSession()
                    }
                }
            },
            confirmButton = { LinkButton(stringResource(R.string.close)) { askCamera = false } },
        )
    }
}

/** The track is the goal of a day and the fill the counted time. */
@Composable
fun DayBars(days: List<StudyDay>, today: LocalDate) {
    val highest = maxOf(60, days.maxOfOrNull { maxOf(it.requiredSeconds, it.creditedSeconds) } ?: 0).toFloat()
    val shape = RoundedCornerShape(8.dp)
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        for (day in days) {
            val current = day.date == today
            val description = "${dayName(day.date.dayOfWeek)}, ${day.status(today).label()}, " +
                stringResource(R.string.session_credited, durationText(day.creditedSeconds), durationText(day.requiredSeconds))
            Column(
                Modifier.weight(1f).clearAndSetSemantics { contentDescription = description },
                horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(if (day.creditedSeconds >= 60) (day.creditedSeconds / 60).toString() else "", style = MaterialTheme.typography.labelSmall)
                Box(Modifier.height(120.dp).widthIn(max = 34.dp).fillMaxWidth(), contentAlignment = Alignment.BottomCenter) {
                    if (day.isRestDay && day.creditedSeconds == 0) {
                        Icon(painterResource(R.drawable.ic_coffee), null, Modifier.size(20.dp), tint = palette.muted)
                    }
                    if (day.requiredSeconds > 0) Box(Modifier.fillMaxWidth().fillMaxHeight(day.requiredSeconds / highest).background(palette.track, shape))
                    if (day.creditedSeconds > 0) {
                        Box(
                            Modifier.fillMaxWidth().fillMaxHeight((day.creditedSeconds / highest).coerceAtLeast(0.04f))
                                .background(if (current) palette.primary else palette.accent, shape),
                        )
                    }
                }
                Text(
                    shortDayName(day.date.dayOfWeek), maxLines = 1, softWrap = false, color = if (current) palette.text else palette.muted,
                    style = if (current) MaterialTheme.typography.labelMedium else MaterialTheme.typography.labelSmall,
                )
            }
        }
    }
}

@Composable
fun SessionList(sessions: List<SessionRecord>, onOpen: (Long) -> Unit) {
    if (sessions.isEmpty()) MutedText(stringResource(R.string.no_sessions))
    sessions.forEachIndexed { index, session ->
        if (index > 0) HorizontalDivider(color = palette.track)
        Row(
            Modifier.fillMaxWidth().clip(MaterialTheme.shapes.small).clickable { onOpen(session.id) }.heightIn(min = 52.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Icon(painterResource(R.drawable.ic_report), null, Modifier.size(20.dp), tint = palette.accent)
            Column(Modifier.weight(1f)) {
                Text(shortDate(session.date), style = MaterialTheme.typography.titleSmall)
                MutedText(clockTime(session.startedAt.localTime()))
            }
            Text(durationText(session.creditedSeconds), style = MaterialTheme.typography.titleSmall)
            Icon(painterResource(R.drawable.ic_chevron_right), null, Modifier.size(18.dp), tint = palette.muted)
        }
    }
}

@Composable
fun percent(share: Float): String = stringResource(R.string.percent_value, (share.coerceIn(0f, 1f) * 100 + 0.001f).toInt().toString())
