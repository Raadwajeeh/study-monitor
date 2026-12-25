package com.studymonitor.app.ui

import androidx.annotation.DrawableRes
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import com.studymonitor.app.R
import com.studymonitor.core.DayStatus
import com.studymonitor.core.WeeklySchedule
import java.time.DayOfWeek

/** Scrolling page body with a readable width on tablets. */
@Composable
fun PageColumn(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Box(modifier.fillMaxWidth(), contentAlignment = Alignment.TopCenter) {
        Column(
            Modifier.widthIn(max = 720.dp).fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
            content = content,
        )
    }
}

@Composable
fun PanelCard(modifier: Modifier = Modifier, title: String? = null, hint: String? = null, content: @Composable ColumnScope.() -> Unit) {
    Surface(modifier = modifier.fillMaxWidth(), shape = MaterialTheme.shapes.large, color = palette.card, contentColor = palette.text) {
        Column(Modifier.padding(horizontal = 18.dp, vertical = 18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (title != null) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(title, style = MaterialTheme.typography.titleMedium)
                    if (hint != null) MutedText(hint)
                }
            }
            content()
        }
    }
}

@Composable
fun MutedText(text: String, modifier: Modifier = Modifier) =
    Text(text, modifier, style = MaterialTheme.typography.bodySmall, color = palette.muted)

@Composable
fun PageTitle(text: String, modifier: Modifier = Modifier) =
    Text(text, modifier, style = MaterialTheme.typography.headlineSmall, color = palette.text)

/** The one burgundy surface of a screen. */
@Composable
fun HeroCard(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier.fillMaxWidth().clip(MaterialTheme.shapes.extraLarge).background(heroBrush).padding(22.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) { CompositionLocalProvider(LocalContentColor provides Hero.text) { content() } }
}

@Composable
fun HeroProgress(progress: Float) {
    Box(Modifier.fillMaxWidth().height(10.dp).background(Hero.track, CircleShape)) {
        if (progress > 0f) {
            Box(Modifier.fillMaxWidth(progress.coerceIn(0f, 1f)).widthIn(min = 10.dp).height(10.dp).background(Hero.progress, CircleShape))
        }
    }
}

@Composable
fun HeroButton(text: String, modifier: Modifier = Modifier, @DrawableRes icon: Int, onClick: () -> Unit) {
    Button(
        onClick, modifier.heightIn(min = 52.dp), shape = CircleShape,
        colors = ButtonDefaults.buttonColors(containerColor = Hero.button, contentColor = Hero.onButton),
    ) { ButtonContent(text, icon) }
}

@Composable
fun HeroOutlineButton(text: String, modifier: Modifier = Modifier, @DrawableRes icon: Int, onClick: () -> Unit) {
    OutlinedButton(
        onClick, modifier.heightIn(min = 52.dp), shape = CircleShape, border = BorderStroke(1.dp, Hero.muted),
        colors = ButtonDefaults.outlinedButtonColors(contentColor = Hero.text),
    ) { ButtonContent(text, icon) }
}

/** Icon and name, one figure, and one line that explains it. */
@Composable
fun Tile(@DrawableRes icon: Int, label: String, value: String, note: String, modifier: Modifier = Modifier) {
    Surface(modifier.semantics(mergeDescendants = true) {}, shape = MaterialTheme.shapes.large, color = palette.card, contentColor = palette.text) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Icon(painterResource(icon), null, Modifier.size(20.dp), tint = palette.accent)
                MutedText(label)
            }
            Text(value, style = MaterialTheme.typography.titleLarge)
            MutedText(note)
        }
    }
}

/** Two tiles of equal height beside each other. */
@Composable
fun TilePair(first: @Composable (Modifier) -> Unit, second: @Composable (Modifier) -> Unit) {
    if (cramped) {
        first(Modifier.fillMaxWidth())
        second(Modifier.fillMaxWidth())
        return
    }
    Row(Modifier.fillMaxWidth().height(IntrinsicSize.Max), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        first(Modifier.weight(1f).fillMaxHeight())
        second(Modifier.weight(1f).fillMaxHeight())
    }
}

@Composable
fun Pill(text: String, tone: ToneColors, @DrawableRes icon: Int? = null) {
    Row(
        Modifier.clip(CircleShape).background(tone.ground).padding(horizontal = 12.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        if (icon != null) Icon(painterResource(icon), null, Modifier.size(16.dp), tint = tone.text)
        Text(text, style = MaterialTheme.typography.labelMedium, color = tone.text)
    }
}

@DrawableRes
fun DayStatus.icon(): Int = when (this) {
    DayStatus.NOT_STARTED -> R.drawable.ic_clock
    DayStatus.IN_PROGRESS -> R.drawable.ic_timer
    DayStatus.COMPLETED -> R.drawable.ic_check
    DayStatus.NOT_COMPLETED -> R.drawable.ic_close
    DayStatus.REST_DAY -> R.drawable.ic_coffee
}

@Composable
fun DayStatus.label(): String = stringResource(
    when (this) {
        DayStatus.NOT_STARTED -> R.string.status_not_started
        DayStatus.IN_PROGRESS -> R.string.status_in_progress
        DayStatus.COMPLETED -> R.string.status_completed
        DayStatus.NOT_COMPLETED -> R.string.status_not_completed
        DayStatus.REST_DAY -> R.string.status_rest_day
    },
)

@Composable
fun StatusPill(status: DayStatus) {
    val tone = when (status) {
        DayStatus.COMPLETED -> palette.good
        DayStatus.IN_PROGRESS -> palette.info
        DayStatus.NOT_COMPLETED -> palette.problem
        DayStatus.NOT_STARTED, DayStatus.REST_DAY -> palette.neutral
    }
    Pill(status.label(), tone, status.icon())
}

@Composable
private fun ButtonContent(text: String, @DrawableRes icon: Int?) {
    if (icon != null) Icon(painterResource(icon), null, Modifier.padding(end = 8.dp).size(20.dp))
    Text(text, style = MaterialTheme.typography.labelLarge, textAlign = TextAlign.Center)
}

@Composable
fun MainButton(text: String, modifier: Modifier = Modifier, enabled: Boolean = true, @DrawableRes icon: Int? = null, onClick: () -> Unit) {
    Button(onClick, modifier.heightIn(min = 48.dp), enabled = enabled, shape = CircleShape) { ButtonContent(text, icon) }
}

@Composable
fun SecondaryButton(text: String, modifier: Modifier = Modifier, @DrawableRes icon: Int? = null, onClick: () -> Unit) {
    OutlinedButton(
        onClick, modifier.heightIn(min = 48.dp), shape = CircleShape, border = BorderStroke(1.dp, palette.border),
        colors = ButtonDefaults.outlinedButtonColors(contentColor = palette.text),
    ) { ButtonContent(text, icon) }
}

@Composable
fun SwitchRow(title: String, hint: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().toggleable(checked, role = Role.Switch, onValueChange = onChange).padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            MutedText(hint)
        }
        Switch(checked, onCheckedChange = null)
    }
}

/** Segmented control for a few exclusive options. */
@Composable
fun <T> Choice(options: List<Pair<T, String>>, selected: T, modifier: Modifier = Modifier, onSelect: (T) -> Unit) {
    val choices: @Composable (Modifier) -> Unit = { size ->
        for ((value, label) in options) {
            val active = value == selected
            Box(
                size.clip(CircleShape).background(if (active) palette.primary else Color.Transparent)
                    .selectable(active, role = Role.RadioButton) { onSelect(value) }.heightIn(min = 44.dp).padding(horizontal = 6.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    label, style = MaterialTheme.typography.labelLarge, textAlign = TextAlign.Center,
                    color = if (active) palette.onPrimary else palette.text,
                )
            }
        }
    }
    if (cramped) {
        Column(modifier.fillMaxWidth().background(palette.track, MaterialTheme.shapes.extraLarge).padding(4.dp).selectableGroup()) {
            choices(Modifier.fillMaxWidth())
        }
    } else {
        Row(modifier.fillMaxWidth().background(palette.track, CircleShape).padding(4.dp).selectableGroup()) { choices(Modifier.weight(1f)) }
    }
}

/** Number with large minus and plus buttons; a keyboard is not needed. */
@Composable
fun Stepper(label: String, value: Int, step: Int, range: IntRange, format: @Composable (Int) -> String, onChange: (Int) -> Unit) {
    val controls = @Composable {
        // Snaps to the grid, so that 47 becomes 50 or 45 and not 52.
        StepButton(R.drawable.ic_minus, stringResource(R.string.less) + ", " + label, value > range.first) {
            onChange(((value - 1).floorDiv(step) * step).coerceIn(range))
        }
        Text(format(value), Modifier.widthIn(min = 88.dp), style = MaterialTheme.typography.titleSmall, textAlign = TextAlign.Center)
        StepButton(R.drawable.ic_plus, stringResource(R.string.more) + ", " + label, value < range.last) {
            onChange(((value.floorDiv(step) + 1) * step).coerceIn(range))
        }
    }
    if (cramped) {
        Column(Modifier.fillMaxWidth()) {
            Text(label)
            Row(verticalAlignment = Alignment.CenterVertically) { controls() }
        }
    } else {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(label, Modifier.weight(1f))
            controls()
        }
    }
}

@Composable
private fun StepButton(@DrawableRes icon: Int, description: String, enabled: Boolean, onClick: () -> Unit) {
    Surface(
        onClick, Modifier.size(48.dp).padding(2.dp).semantics { contentDescription = description }, enabled = enabled,
        shape = CircleShape, color = palette.quiet, border = BorderStroke(1.dp, palette.border),
    ) {
        Box(contentAlignment = Alignment.Center) {
            Icon(painterResource(icon), null, Modifier.size(18.dp), tint = if (enabled) palette.text else palette.border)
        }
    }
}

@Composable
fun ScheduleEditor(schedule: WeeklySchedule, onChange: (WeeklySchedule) -> Unit) {
    for (day in DayOfWeek.entries) {
        Stepper(dayName(day), schedule.minutesFor(day), 15, 0..480, { if (it == 0) stringResource(R.string.rest_day) else minutesText(it) }) {
            onChange(WeeklySchedule(schedule.minutes + (day to it)))
        }
    }
}

@Composable
fun SecretField(value: String, label: String, modifier: Modifier = Modifier, error: String? = null, onChange: (String) -> Unit) {
    OutlinedTextField(
        value, onChange, modifier.fillMaxWidth(), label = { Text(label) }, singleLine = true, isError = error != null,
        supportingText = error?.let { { Text(it) } }, visualTransformation = PasswordVisualTransformation(),
        keyboardOptions = PasswordKeyboard, shape = MaterialTheme.shapes.small,
    )
}

@Composable
fun LinkButton(text: String, onClick: () -> Unit) = TextButton(onClick) { Text(text, color = palette.primary) }

/** Codes and clocks keep their order in Arabic. */
@Composable
fun LeftToRight(content: @Composable () -> Unit) =
    CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr, content = content)
