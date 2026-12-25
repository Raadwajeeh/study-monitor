package com.studymonitor.app.ui

import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.annotation.DrawableRes
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.unit.dp
import com.studymonitor.app.AppModel
import com.studymonitor.app.HomeData
import com.studymonitor.app.R
import com.studymonitor.app.SessionRecord
import com.studymonitor.app.localTime
import com.studymonitor.core.Activity
import com.studymonitor.core.PeriodSummary
import com.studymonitor.core.SessionInterval
import com.studymonitor.core.TimeCategory

@Composable
fun ReportsScreen(model: AppModel, data: HomeData) {
    var period by rememberSaveable { mutableIntStateOf(7) }
    val today = data.today.date
    val days = data.month.filter { it.date > today.minusDays(period.toLong()) }
    val summary = PeriodSummary.of(days, today)
    val name = stringResource(if (period == 7) R.string.last_7_days else R.string.last_30_days)
    PageColumn {
        PageTitle(stringResource(R.string.nav_reports))
        Choice(listOf(7 to stringResource(R.string.last_7_days), 30 to stringResource(R.string.last_30_days)), period) { period = it }
        Tile(R.drawable.ic_clock, stringResource(R.string.total_time), durationText(summary.studySeconds), name, Modifier.fillMaxWidth())
        TilePair(
            {
                Tile(
                    R.drawable.ic_circle_check, stringResource(R.string.completed_days),
                    stringResource(R.string.days_of, summary.completedDays.toString(), summary.studyDays.toString()), name, it,
                )
            },
            {
                val rate = if (summary.studyDays > 0) percent(summary.completionRate) else "–"
                Tile(R.drawable.ic_target, stringResource(R.string.completion_rate), rate, name, it)
            },
        )
        PanelCard(title = stringResource(R.string.last_7_days), hint = stringResource(R.string.week_hint)) { DayBars(data.month.takeLast(7), today) }
        PanelCard(title = stringResource(R.string.all_sessions)) { SessionList(data.sessions, model::openReport) }
    }
}

@Composable
fun ReportScreen(model: AppModel, record: SessionRecord, data: HomeData) {
    BackHandler(onBack = model::goHome)
    val context = LocalContext.current
    val rows = rowsOf(record)
    val counted = rows.filter { it.counted }
    val lost = rows.filterNot { it.counted }
    val shared = stringResource(
        R.string.report_share_text, data.studentName, longDate(record.date), durationText(record.creditedSeconds),
        durationText(record.elapsedSeconds), record.absences.toString(),
    )
    PageColumn(Modifier.safeDrawingPadding()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(model::goHome) { Icon(painterResource(R.drawable.ic_chevron_left), stringResource(R.string.back), tint = palette.text) }
            Column {
                PageTitle(stringResource(R.string.report_title))
                MutedText("${longDate(record.date)}, ${clockTime(record.startedAt.localTime())}")
            }
        }
        val length = stringResource(R.string.report_elapsed) + ": " + durationText(record.elapsedSeconds)
        TilePair(
            { Tile(R.drawable.ic_clock, stringResource(R.string.report_credited), durationText(record.creditedSeconds), length, it) },
            {
                val away = stringResource(R.string.report_absences) + ": " + record.absences
                Tile(R.drawable.ic_user_x, stringResource(R.string.report_not_credited), durationText(lost.sumOf { row -> row.seconds }.toInt()), away, it)
            },
        )
        if (counted.isNotEmpty()) {
            PanelCard(title = stringResource(R.string.report_activity), hint = stringResource(R.string.report_disclaimer)) { ShareRows(counted) }
        }
        if (lost.isNotEmpty()) PanelCard(title = stringResource(R.string.report_categories)) { ShareRows(lost) }
        if (rows.isNotEmpty()) {
            PanelCard(title = stringResource(R.string.report_timeline), hint = stringResource(R.string.timeline_hint)) { Timeline(record, rows) }
        }
        SecondaryButton(stringResource(R.string.report_share), Modifier.fillMaxWidth(), icon = R.drawable.ic_share) {
            val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, shared)
            context.startActivity(Intent.createChooser(send, null))
        }
    }
}

private class ReportRow(val label: String, val color: Color, val counted: Boolean, val intervals: List<SessionInterval>) {
    val seconds = intervals.sumOf { it.duration }
}

/** One row per estimated activity, then one per reason for time that did not count. */
@Composable
private fun rowsOf(record: SessionRecord): List<ReportRow> {
    val (counted, lost) = record.intervals.partition { it.category == TimeCategory.CREDITED }
    val activities = counted.groupBy { it.activity ?: Activity.PRESENT }
        .map { (activity, intervals) -> ReportRow(activity.label(), activity.color(), true, intervals) }
    val reasons = lost.groupBy { it.category }.map { (category, intervals) ->
        ReportRow(category.label(), if (category == TimeCategory.PHONE_USE) palette.phone else palette.muted, false, intervals)
    }
    return activities.sortedByDescending { it.seconds } + reasons.sortedByDescending { it.seconds }
}

/** Clock time runs from left to right in every language. */
@Composable
private fun Timeline(record: SessionRecord, rows: List<ReportRow>) {
    val total = record.intervals.last().end
    for (row in rows) {
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            MutedText(row.label)
            val track = palette.track
            Canvas(Modifier.fillMaxWidth().height(16.dp).clearAndSetSemantics {}) {
                val radius = CornerRadius(4.dp.toPx())
                drawRoundRect(track, cornerRadius = radius)
                for (interval in row.intervals) {
                    // Short intervals stay visible.
                    val width = (interval.duration / total * size.width).toFloat().coerceAtLeast(2.dp.toPx())
                    val left = (interval.start / total * size.width).toFloat().coerceAtMost(size.width - width)
                    if (row.counted) drawRect(row.color, Offset(left, 0f), Size(width, size.height))
                    else drawRect(row.color, Offset(left + 1, 1f), Size(width - 2, size.height - 2), style = Stroke(1.5.dp.toPx()))
                }
            }
        }
    }
    LeftToRight {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            for (time in listOf(record.startedAt, record.startedAt.plusSeconds(total.toLong()))) {
                Text(clockTime(time.localTime()), style = MaterialTheme.typography.labelSmall, color = palette.muted)
            }
        }
    }
}

/** Named durations, longest first, with a bar for their share. */
@Composable
private fun ShareRows(rows: List<ReportRow>) {
    val total = rows.sumOf { it.seconds }.coerceAtLeast(1.0)
    for (row in rows) {
        val share = (row.seconds / total).toFloat()
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(Modifier.fillMaxWidth()) {
                Text(row.label, Modifier.weight(1f).padding(end = 8.dp))
                MutedText("${durationText(row.seconds.toInt())} (${percent(share)})")
            }
            Box(Modifier.fillMaxWidth().height(10.dp).background(palette.track, CircleShape)) {
                Box(Modifier.fillMaxWidth(share.coerceIn(0f, 1f)).widthIn(min = 4.dp).height(10.dp).background(row.color, CircleShape))
            }
        }
    }
}

@Composable
fun Activity.color(): Color = when (this) {
    Activity.WRITING -> palette.writing
    Activity.READING -> palette.reading
    Activity.COMPUTER -> palette.computer
    Activity.PHONE -> palette.phone
    Activity.LOOKING_AWAY -> palette.lookingAway
    Activity.PRESENT -> palette.muted
}

@DrawableRes
fun Activity.icon(): Int = when (this) {
    Activity.WRITING -> R.drawable.ic_pencil
    Activity.READING -> R.drawable.ic_book
    Activity.COMPUTER -> R.drawable.ic_laptop
    Activity.PHONE -> R.drawable.ic_smartphone
    Activity.LOOKING_AWAY -> R.drawable.ic_eye
    Activity.PRESENT -> R.drawable.ic_activity
}

@Composable
fun Activity.label(): String = stringResource(
    when (this) {
        Activity.PRESENT -> R.string.activity_present
        Activity.WRITING -> R.string.activity_writing
        Activity.READING -> R.string.activity_reading
        Activity.COMPUTER -> R.string.activity_computer
        Activity.LOOKING_AWAY -> R.string.activity_looking_away
        Activity.PHONE -> R.string.activity_phone
    },
)

@Composable
private fun TimeCategory.label(): String = stringResource(
    when (this) {
        TimeCategory.CREDITED -> R.string.report_credited
        TimeCategory.PROVISIONAL -> R.string.category_provisional
        TimeCategory.WAITING_INITIAL_PRESENCE -> R.string.category_waiting
        TimeCategory.ABSENCE -> R.string.category_absence
        TimeCategory.RETURN_CONFIRMATION -> R.string.category_return
        TimeCategory.MANUAL_PAUSE -> R.string.category_break
        TimeCategory.CAMERA_INTERRUPTION -> R.string.category_camera
        TimeCategory.STALE_OBSERVATION -> R.string.category_stale
        TimeCategory.UNRESOLVED -> R.string.category_unresolved
        TimeCategory.PHONE_USE -> R.string.category_phone
        TimeCategory.UNCONFIRMED_PRESENCE -> R.string.category_unconfirmed
        TimeCategory.APP_LEFT -> R.string.category_app_left
    },
)
