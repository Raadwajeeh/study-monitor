package com.studymonitor.app.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.studymonitor.app.AppModel
import com.studymonitor.app.BuildConfig
import com.studymonitor.app.HomeData
import com.studymonitor.app.R
import com.studymonitor.app.ThemeChoice
import com.studymonitor.app.UnlockResult
import com.studymonitor.core.ParentSecret
import com.studymonitor.core.Sensitivity
import com.studymonitor.core.TrackingSettings
import com.studymonitor.core.WeeklySchedule
import kotlinx.coroutines.launch

@Composable
fun SettingsScreen(model: AppModel, data: HomeData) {
    val theme by model.theme.collectAsStateWithLifecycle()
    PageColumn {
        PageTitle(stringResource(R.string.nav_settings))
        PanelCard(title = stringResource(R.string.settings_language)) { LanguageChoice() }
        PanelCard(title = stringResource(R.string.settings_theme)) {
            Choice(
                listOf(
                    ThemeChoice.SYSTEM to stringResource(R.string.theme_system),
                    ThemeChoice.LIGHT to stringResource(R.string.theme_light),
                    ThemeChoice.DARK to stringResource(R.string.theme_dark),
                ),
                theme, onSelect = model::setTheme,
            )
        }
        PanelCard {
            SwitchRow(stringResource(R.string.settings_sounds), stringResource(R.string.settings_sounds_hint), data.sounds, model::setSounds)
        }
        PanelCard(title = stringResource(R.string.settings_privacy)) { PrivacyNotice() }
        LicencesCard()
        MutedText(stringResource(R.string.settings_version, BuildConfig.VERSION_NAME))
    }
}

/** Texts of the licences that require a copy inside the app. */
@Composable
private fun LicencesCard() {
    val context = LocalContext.current
    var open by rememberSaveable { mutableStateOf(false) }
    PanelCard(title = stringResource(R.string.settings_licences)) {
        MutedText("Plus Jakarta Sans, IBM Plex Sans Arabic (OFL 1.1), Lucide (ISC), MediaPipe, AndroidX (Apache 2.0)")
        SecondaryButton(stringResource(if (open) R.string.close else R.string.settings_licences)) { open = !open }
        if (open) {
            val texts = remember {
                context.assets.list("licenses").orEmpty().sorted().map { name ->
                    context.assets.open("licenses/$name").bufferedReader().use { it.readText() }
                }
            }
            LeftToRight { for (text in texts) MutedText(text) }
        }
    }
}

@Composable
fun ParentScreen(model: AppModel, data: HomeData) {
    val unlocked by model.parentUnlocked.collectAsStateWithLifecycle()
    if (unlocked) ParentControls(model, data) else ParentLock(model)
}

@Composable
private fun ParentLock(model: AppModel) {
    val scope = rememberCoroutineScope()
    var forgot by rememberSaveable { mutableStateOf(false) }
    var code by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var repeated by remember { mutableStateOf("") }
    var checked by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf<UnlockResult?>(null) }

    fun submit() {
        checked = true
        if (forgot && (password.length < ParentSecret.MIN_PASSWORD_LENGTH || password != repeated)) return
        busy = true
        scope.launch {
            result = if (forgot) model.resetPassword(code, password) else model.unlockParent(password)
            busy = false
        }
    }

    val message = when (val current = result) {
        is UnlockResult.Locked -> stringResource(R.string.parent_wait, current.seconds.toString())
        UnlockResult.Wrong -> stringResource(if (forgot) R.string.parent_wrong_code else R.string.parent_wrong)
        else -> null
    }
    PageColumn {
        PageTitle(stringResource(R.string.nav_parent))
        PanelCard(title = stringResource(if (forgot) R.string.parent_forgot else R.string.parent_locked)) {
            if (forgot) {
                OutlinedTextField(
                    code, { code = it }, Modifier.fillMaxWidth(), label = { Text(stringResource(R.string.parent_code)) },
                    singleLine = true, isError = message != null, supportingText = message?.let { { Text(it) } }, shape = MaterialTheme.shapes.small,
                )
                NewPasswordFields(password, repeated, checked, { password = it }, { repeated = it })
            } else {
                SecretField(password, stringResource(R.string.password), error = message) { password = it }
            }
            MainButton(
                stringResource(if (forgot) R.string.parent_reset else R.string.parent_unlock), Modifier.fillMaxWidth(),
                enabled = !busy && password.isNotEmpty(), onClick = ::submit,
            )
            LinkButton(stringResource(if (forgot) R.string.back else R.string.parent_forgot)) {
                forgot = !forgot
                password = ""
                repeated = ""
                result = null
                checked = false
            }
        }
    }
}

@Composable
private fun ParentControls(model: AppModel, data: HomeData) {
    PageColumn {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            PageTitle(stringResource(R.string.nav_parent), Modifier.weight(1f))
            SecondaryButton(stringResource(R.string.parent_lock), icon = R.drawable.ic_lock, onClick = model::lockParent)
        }
        PanelCard(title = stringResource(R.string.parent_today)) {
            Draft(data.today.requiredSeconds / 60, model::setTodayGoal) { value, change ->
                Stepper(stringResource(R.string.parent_today_goal), value, 15, 0..480, { if (it == 0) stringResource(R.string.rest_day) else minutesText(it) }, change)
            }
            HorizontalDivider(color = palette.track)
            Draft(data.today.creditedSeconds / 60, model::setTodayCredit) { value, change ->
                Stepper(stringResource(R.string.parent_today_credit), value, 5, 0..480, { minutesText(it) }, change)
            }
        }
        PanelCard(title = stringResource(R.string.setup_schedule)) {
            MutedText(stringResource(R.string.schedule_hint))
            Draft(data.schedule, model::saveSchedule) { value: WeeklySchedule, change -> ScheduleEditor(value, change) }
        }
        PanelCard(title = stringResource(R.string.parent_detection)) {
            Text(stringResource(R.string.parent_sensitivity), style = MaterialTheme.typography.titleSmall)
            Choice(
                listOf(
                    Sensitivity.LOW to stringResource(R.string.sensitivity_low),
                    Sensitivity.BALANCED to stringResource(R.string.sensitivity_balanced),
                    Sensitivity.HIGH to stringResource(R.string.sensitivity_high),
                ),
                data.sensitivity, onSelect = model::setSensitivity,
            )
            val effect = TrackingSettings().with(data.sensitivity)
            MutedText(
                stringResource(
                    R.string.sensitivity_hint, effect.phoneConfirmationSeconds.toInt().toString(), effect.absenceConfirmationSeconds.toInt().toString(),
                ),
            )
            HorizontalDivider(color = palette.track)
            SwitchRow(stringResource(R.string.parent_phone_block), stringResource(R.string.parent_phone_block_hint), data.phoneBlocking, model::setPhoneBlocking)
            SwitchRow(stringResource(R.string.parent_stillness), stringResource(R.string.parent_stillness_hint), data.stillnessPrompt, model::setStillnessPrompt)
        }
        PasswordCard(model)
        RecordsCard(model, data)
    }
}

@Composable
private fun RecordsCard(model: AppModel, data: HomeData) {
    var confirm by rememberSaveable { mutableStateOf(false) }
    PanelCard(title = stringResource(R.string.records_title)) {
        Text(stringResource(R.string.records_keep), style = MaterialTheme.typography.titleSmall)
        Choice(
            listOf(3 to stringResource(R.string.records_3_months), 12 to stringResource(R.string.records_12_months), 0 to stringResource(R.string.records_always)),
            data.keepMonths, onSelect = model::setKeepMonths,
        )
        MutedText(stringResource(R.string.records_keep_hint))
        HorizontalDivider(color = palette.track)
        SecondaryButton(stringResource(R.string.records_delete), Modifier.fillMaxWidth()) { confirm = true }
    }
    if (confirm) {
        AlertDialog(
            onDismissRequest = { confirm = false },
            title = { Text(stringResource(R.string.records_delete)) },
            text = { Text(stringResource(R.string.records_delete_confirm)) },
            confirmButton = { TextButton(model::deleteEverything) { Text(stringResource(R.string.records_delete), color = palette.problem.text) } },
            dismissButton = { LinkButton(stringResource(R.string.cancel)) { confirm = false } },
        )
    }
}

/** Edits a value locally until it is saved, so that a tap does not change records by accident. */
@Composable
private fun <T> Draft(saved: T, onSave: (T) -> Unit, editor: @Composable (T, (T) -> Unit) -> Unit) {
    var value by remember(saved) { mutableStateOf(saved) }
    editor(value) { value = it }
    if (value != saved) {
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            MainButton(stringResource(R.string.save), Modifier.weight(1f)) { onSave(value) }
            SecondaryButton(stringResource(R.string.cancel), Modifier.weight(1f)) { value = saved }
        }
    }
}

@Composable
private fun PasswordCard(model: AppModel) {
    var password by remember { mutableStateOf("") }
    var repeated by remember { mutableStateOf("") }
    var checked by remember { mutableStateOf(false) }
    var saved by remember { mutableIntStateOf(0) }
    PanelCard(title = stringResource(R.string.parent_change_password)) {
        NewPasswordFields(password, repeated, checked, { password = it }, { repeated = it })
        MainButton(stringResource(R.string.save), Modifier.fillMaxWidth(), enabled = password.isNotEmpty()) {
            checked = true
            if (password.length >= ParentSecret.MIN_PASSWORD_LENGTH && password == repeated) {
                model.changePassword(password)
                password = ""
                repeated = ""
                checked = false
                saved++
            }
        }
        if (saved > 0 && password.isEmpty()) Pill(stringResource(R.string.saved), palette.good, R.drawable.ic_check)
        SecondaryButton(stringResource(R.string.parent_new_code), Modifier.fillMaxWidth(), onClick = model::renewRecoveryCode)
    }
}
