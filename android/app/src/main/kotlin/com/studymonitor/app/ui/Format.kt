package com.studymonitor.app.ui

import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import com.studymonitor.app.R
import java.time.DayOfWeek
import java.time.LocalDate
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.format.TextStyle
import java.util.Locale
import kotlin.math.roundToInt

val PasswordKeyboard = KeyboardOptions(keyboardType = KeyboardType.Password, autoCorrectEnabled = false)

private val locale: Locale
    @Composable get() = LocalConfiguration.current.locales[0]

/** True when a narrow screen or large text leaves no room for two columns. */
val cramped: Boolean
    @Composable get() = LocalConfiguration.current.let { it.screenWidthDp / it.fontScale < 330 }

@Composable
fun dayName(day: DayOfWeek): String = day.getDisplayName(TextStyle.FULL_STANDALONE, locale)

@Composable
fun shortDayName(day: DayOfWeek): String =
    day.getDisplayName(if (cramped) TextStyle.NARROW_STANDALONE else TextStyle.SHORT_STANDALONE, locale).removeSuffix(".")

@Composable
fun longDate(date: LocalDate): String = date.format(DateTimeFormatter.ofLocalizedDate(FormatStyle.FULL).withLocale(locale))

@Composable
fun shortDate(date: LocalDate): String = date.format(DateTimeFormatter.ofPattern("d MMM", locale))

@Composable
fun clockTime(time: LocalTime): String = time.format(DateTimeFormatter.ofPattern("HH:mm", Locale.ROOT))

@Composable
fun minutesText(minutes: Int): String = stringResource(R.string.minutes_value, minutes.toString())

/** Rounded text for reports: "1 h 20 min", "20 min" or "40 s". */
@Composable
fun durationText(seconds: Int): String {
    if (seconds in 1..59) return stringResource(R.string.duration_s, seconds.toString())
    val minutes = (seconds / 60.0).roundToInt()
    return when {
        minutes < 60 -> stringResource(R.string.duration_m, minutes.toString())
        minutes % 60 == 0 -> stringResource(R.string.duration_h, (minutes / 60).toString())
        else -> stringResource(R.string.duration_hm, (minutes / 60).toString(), (minutes % 60).toString())
    }
}

/** Exact running clock, "1:20:05" or "20:05". */
fun clock(seconds: Double, roundUp: Boolean = false): String {
    val total = (if (roundUp) kotlin.math.ceil(seconds - 1e-6) else kotlin.math.floor(seconds + 1e-6)).toInt().coerceAtLeast(0)
    val hours = total / 3600
    return if (hours > 0) String.format(Locale.ROOT, "%d:%02d:%02d", hours, total / 60 % 60, total % 60)
    else String.format(Locale.ROOT, "%02d:%02d", total / 60, total % 60)
}
