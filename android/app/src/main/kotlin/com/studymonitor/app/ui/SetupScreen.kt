package com.studymonitor.app.ui

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatDelegate
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.Checkbox
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.core.os.LocaleListCompat
import com.studymonitor.app.AppModel
import com.studymonitor.app.R
import com.studymonitor.core.ParentSecret
import com.studymonitor.core.WeeklySchedule

private const val STEPS = 5

@Composable
fun SetupScreen(model: AppModel) {
    var step by rememberSaveable { mutableIntStateOf(1) }
    var agreed by rememberSaveable { mutableStateOf(false) }
    var name by rememberSaveable { mutableStateOf("") }
    // Passwords are deliberately not written to the saved state.
    var password by remember { mutableStateOf("") }
    var repeated by remember { mutableStateOf("") }
    var schedule by rememberSaveable { mutableStateOf(WeeklySchedule.DEFAULT.encode()) }
    var checked by rememberSaveable { mutableStateOf(false) }

    fun go(to: Int) {
        checked = false
        step = to
    }
    BackHandler(step > 1) { go(step - 1) }

    PageColumn(Modifier.safeDrawingPadding()) {
        PageTitle(stringResource(R.string.setup_title))
        MutedText(stringResource(R.string.setup_step, step.toString(), STEPS.toString()))
        LinearProgressIndicator(
            { step / STEPS.toFloat() }, Modifier.fillMaxWidth(), color = palette.primary, trackColor = palette.track, gapSize = 0.dp, drawStopIndicator = {},
        )
        val valid = when (step) {
            1 -> agreed
            2 -> name.isNotBlank()
            3 -> password.length >= ParentSecret.MIN_PASSWORD_LENGTH && password == repeated
            else -> true
        }
        when (step) {
            1 -> {
                PanelCard(title = stringResource(R.string.settings_language)) { LanguageChoice() }
                PanelCard(title = stringResource(R.string.settings_privacy)) {
                    PrivacyNotice()
                    Row(
                        Modifier.fillMaxWidth().toggleable(agreed, role = Role.Checkbox) { agreed = it }.heightIn(min = 48.dp),
                        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Checkbox(agreed, null)
                        Text(stringResource(R.string.privacy_consent), Modifier.weight(1f), style = MaterialTheme.typography.titleSmall)
                    }
                    if (checked && !valid) Text(stringResource(R.string.privacy_required), color = palette.problem.text)
                }
            }
            2 -> PanelCard(title = stringResource(R.string.setup_student)) {
                OutlinedTextField(
                    name, { name = it.take(40) }, Modifier.fillMaxWidth(), label = { Text(stringResource(R.string.student_name)) },
                    singleLine = true, isError = checked && !valid, shape = MaterialTheme.shapes.small,
                    supportingText = if (checked && !valid) { { Text(stringResource(R.string.error_name)) } } else null,
                )
            }
            3 -> PanelCard(title = stringResource(R.string.setup_password)) {
                MutedText(stringResource(R.string.password_hint))
                NewPasswordFields(password, repeated, checked, { password = it }, { repeated = it })
            }
            4 -> PanelCard(title = stringResource(R.string.setup_schedule)) {
                MutedText(stringResource(R.string.schedule_hint))
                ScheduleEditor(WeeklySchedule.decode(schedule)) { schedule = it.encode() }
            }
            else -> PanelCard(title = stringResource(R.string.setup_camera)) { CameraPermission() }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            if (step > 1) SecondaryButton(stringResource(R.string.back), Modifier.weight(1f)) { go(step - 1) }
            MainButton(stringResource(if (step < STEPS) R.string.next else R.string.finish), Modifier.weight(1f)) {
                when {
                    !valid -> checked = true
                    step < STEPS -> go(step + 1)
                    // The password is lost when Android ended the app during the setup.
                    password.isEmpty() -> go(3)
                    else -> model.completeSetup(name, password, WeeklySchedule.decode(schedule))
                }
            }
        }
    }
}

/** What the app does with data; the README and the version number of the consent belong to it. */
@Composable
fun PrivacyNotice() {
    for (paragraph in listOf(R.string.privacy_camera, R.string.privacy_stored, R.string.privacy_network, R.string.privacy_estimates, R.string.privacy_rights)) {
        Text(stringResource(paragraph))
    }
}

@Composable
fun NewPasswordFields(
    password: String, repeated: String, checked: Boolean, onPassword: (String) -> Unit, onRepeated: (String) -> Unit,
) {
    val tooShort = checked && password.length < ParentSecret.MIN_PASSWORD_LENGTH
    val different = checked && !tooShort && password != repeated
    SecretField(password, stringResource(R.string.password_new), error = if (tooShort) stringResource(R.string.error_password_short) else null, onChange = onPassword)
    SecretField(repeated, stringResource(R.string.password_repeat), error = if (different) stringResource(R.string.error_password_repeat) else null, onChange = onRepeated)
}

@Composable
fun LanguageChoice() {
    val current = LocalConfiguration.current.locales[0].language.let { if (it == "ar" || it == "nl") it else "en" }
    Choice(listOf("ar" to "العربية", "nl" to "Nederlands", "en" to "English"), current) {
        AppCompatDelegate.setApplicationLocales(LocaleListCompat.forLanguageTags(it))
    }
}

fun Context.hasCameraPermission() =
    ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED

/** Explains the camera and asks for it; [onGranted] runs directly after permission was given. */
@Composable
fun CameraPermission(onGranted: () -> Unit = {}) {
    val context = LocalContext.current
    var granted by remember { mutableStateOf(context.hasCameraPermission()) }
    var denied by rememberSaveable { mutableStateOf(false) }
    val request = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        granted = it
        denied = !it
        if (it) onGranted()
    }
    Text(stringResource(R.string.camera_why))
    when {
        granted -> Pill(stringResource(R.string.camera_allowed), palette.good, R.drawable.ic_check)
        else -> MainButton(stringResource(R.string.camera_allow), icon = R.drawable.ic_camera) { request.launch(Manifest.permission.CAMERA) }
    }
    if (denied && !granted) {
        Text(stringResource(R.string.camera_denied), color = palette.problem.text)
        SecondaryButton(stringResource(R.string.open_settings)) {
            context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null)))
        }
    }
}
