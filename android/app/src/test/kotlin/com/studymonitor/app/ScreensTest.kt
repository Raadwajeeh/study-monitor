package com.studymonitor.app

import android.graphics.Bitmap
import android.graphics.Canvas
import androidx.activity.ComponentActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.ViewRootForTest
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import com.studymonitor.app.ui.SessionLayout
import com.studymonitor.app.ui.StudyMonitorApp
import com.studymonitor.app.ui.StudyTheme
import com.studymonitor.app.ui.palette
import com.studymonitor.core.Activity
import com.studymonitor.core.HeadDirection
import com.studymonitor.core.LiveSnapshot
import com.studymonitor.core.Sensitivity
import com.studymonitor.core.SessionInterval
import com.studymonitor.core.SessionMessage
import com.studymonitor.core.SessionSnapshot
import com.studymonitor.core.SessionState
import com.studymonitor.core.StudyDay
import com.studymonitor.core.StudyIndicators
import com.studymonitor.core.TimeCategory
import com.studymonitor.core.WeeklySchedule
import java.io.File
import java.time.LocalDate
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowLooper

/** Uses the screens like a person does and writes pictures of them to `app/build/screenshots`. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [36], qualifiers = "w393dp-h852dp-xhdpi")
class ScreensTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()

    private val store get() = (RuntimeEnvironment.getApplication() as StudyApplication).store

    /** Made directly, because the default factory keeps the application of the first test. */
    private val model by lazy { AppModel(RuntimeEnvironment.getApplication()) }

    private fun text(id: Int, vararg values: Any): String = rule.activity.getString(id, *values)

    private fun node(id: Int): SemanticsNodeInteraction = rule.onAllNodesWithText(text(id)).onFirst()

    private fun picture(name: String) {
        rule.waitForIdle()
        val view = (rule.onAllNodes(isRoot()).fetchSemanticsNodes().last().root as ViewRootForTest).view
        val bitmap = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888)
        rule.runOnUiThread { view.draw(Canvas(bitmap)) }
        val file = File("build/screenshots/$name.png").apply { parentFile!!.mkdirs() }
        file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    /** The view model works on other threads. */
    private fun waitFor(condition: () -> Boolean) = rule.waitUntil(10_000) {
        ShadowLooper.idleMainLooper()
        condition()
    }

    private fun waitForText(id: Int) = waitFor { rule.onAllNodesWithText(text(id)).fetchSemanticsNodes().isNotEmpty() }

    private fun fill(name: String) {
        val today = LocalDate.now()
        store.saveSchedule(WeeklySchedule.DEFAULT, today)
        store.putSetting(StudyStore.KEY_FIRST_DAY, today.minusDays(9).toString())
        store.prepareDays(today)
        for (offset in 9L downTo 0L) {
            store.setDayGoal(today.minusDays(offset), if (offset == 3L) 0 else 60)
            if (offset == 3L || offset == 5L) continue
            val scale = if (offset == 0L) 0.4 else if (offset == 6L) 0.7 else 1.0
            val id = store.createSession(today.minusDays(offset), today.minusDays(offset).atTime(16, 5).atZone(ZoneId.systemDefault()).toInstant())
            val intervals = INTERVALS.map { it.copy(start = it.start * scale, end = it.end * scale) }
            val seconds = intervals.groupBy { it.category }.mapValues { (_, list) -> list.sumOf { it.duration } }
            store.saveSession(id, SessionSnapshot(SessionState.STOPPED, 3600.0, 0.0, seconds), intervals)
        }
        model.completeSetup(name, PASSWORD, WeeklySchedule.DEFAULT)
        waitFor { model.home.value?.studentName == name && model.recoveryCode.value != null }
        store.setDayGoal(today, 60)
        store.putSetting(StudyStore.KEY_FIRST_DAY, today.minusDays(9).toString())
        model.recoveryCodeWritten()
        model.refresh()
        waitFor { model.home.value?.today?.requiredSeconds == 3600 }
    }

    private fun tour(language: String, theme: ThemeChoice) {
        waitFor { model.page.value == Page.Setup }
        fill(if (language == "ar") "سارة" else "Sara")
        model.setTheme(theme)
        rule.setContent { StudyMonitorApp(model) }
        waitForText(R.string.today_task)
        node(R.string.continue_study).assertIsDisplayed()
        picture("$language-1-today")
        node(R.string.recent_sessions).performScrollTo()
        picture("$language-2-today-end")

        node(R.string.nav_reports).performClick()
        picture("$language-3-reports")
        rule.runOnUiThread { model.openReport(store.sessions(1).single().id) }
        waitForText(R.string.report_title)
        picture("$language-4-report")
        node(R.string.report_share).performScrollTo()
        picture("$language-5-report-end")
        rule.runOnUiThread { model.goHome() }

        node(R.string.nav_parent).performClick()
        picture("$language-6-locked")
        rule.onAllNodes(hasSetTextAction()).onFirst().performTextInput(PASSWORD)
        node(R.string.parent_unlock).performClick()
        waitForText(R.string.parent_sensitivity)
        picture("$language-7-parent")
        node(R.string.sensitivity_high).performScrollTo().performClick()
        waitFor { model.home.value?.sensitivity == Sensitivity.HIGH }
        rule.onNodeWithText(text(R.string.sensitivity_hint, "3", "3")).performScrollTo().assertIsDisplayed()
        picture("$language-8-parent-detection")

        node(R.string.records_delete).performScrollTo()
        picture("$language-10-records")

        node(R.string.nav_settings).performClick()
        rule.waitForIdle()
        assertFalse("Leaving parent mode locks it", model.parentUnlocked.value)
        picture("$language-9-settings")
    }

    @Test @Config(qualifiers = "+ar-ldrtl") fun arabicLight() = tour("ar", ThemeChoice.LIGHT)

    @Test @Config(qualifiers = "+nl") fun dutchDark() = tour("nl", ThemeChoice.DARK)

    @Test @Config(qualifiers = "w320dp-h640dp-xhdpi", fontScale = 1.3f) fun englishOnASmallPhoneWithLargeText() = tour("en", ThemeChoice.LIGHT)

    @Test fun parentDeletesEverything() {
        fill("Sara")
        rule.setContent { StudyMonitorApp(model) }
        node(R.string.nav_parent).performClick()
        rule.onAllNodes(hasSetTextAction()).onFirst().performTextInput(PASSWORD)
        node(R.string.parent_unlock).performClick()
        waitForText(R.string.records_delete)
        node(R.string.records_delete).performScrollTo().performClick()
        rule.onAllNodesWithText(text(R.string.records_delete)).onLast().performClick()
        waitFor { model.page.value == Page.Setup }
        assertNull(store.setting("student_name"))
        assertNull(store.setting("parent_password"))
        assertTrue(store.sessions(10).isEmpty())
    }

    @Test @Config(qualifiers = "+ar-ldrtl") fun setupCreatesTheStudentAndShowsTheRecoveryCode() {
        rule.setContent { StudyMonitorApp(model) }
        waitFor { model.page.value == Page.Setup }
        waitForText(R.string.setup_title)
        for (step in 1..5) {
            if (step == 1) {
                node(R.string.next).performScrollTo().performClick()
                node(R.string.privacy_required).assertIsDisplayed()
                node(R.string.privacy_consent).performScrollTo().performClick()
            }
            val fields = rule.onAllNodes(hasSetTextAction())
            for (index in fields.fetchSemanticsNodes().indices) fields[index].performTextInput("Sara Test 1")
            picture("setup-$step")
            node(if (step < 5) R.string.next else R.string.finish).performScrollTo().performClick()
        }
        waitForText(R.string.recovery_title)
        picture("setup-code")
        assertEquals("Sara Test 1", store.setting("student_name"))
        assertTrue(store.setting("parent_password")!!.length > 40)
        assertTrue(store.setting("privacy_consent")!!.startsWith("1:"))
    }

    @Test @Config(qualifiers = "+ar-ldrtl") fun sessionStates() = session("ar", ThemeChoice.LIGHT)

    @Test @Config(qualifiers = "w852dp-h393dp-land-xhdpi") fun sessionInLandscape() = session("land", ThemeChoice.DARK)

    private fun session(name: String, theme: ThemeChoice) {
        val shown = mutableStateOf(live(SessionMessage.STUDYING))
        var confirmed = 0
        rule.setContent {
            StudyTheme(theme) {
                Ground {
                    SessionLayout(shown.value, StudyDay(LocalDate.now(), 3600, 900), false, { confirmed++ }, {}, {}, {}) { Box(it.background(palette.track)) }
                }
            }
        }
        for (message in SessionMessage.entries) {
            shown.value = live(message)
            picture("session-$name-${message.name.lowercase()}")
        }
        shown.value = live(SessionMessage.RESPOND)
        node(R.string.session_here).performScrollTo().performClick()
        assertEquals(1, confirmed)
    }

    @Composable private fun Ground(content: @Composable () -> Unit) =
        Box(Modifier.background(palette.ground)) { content() }

    private fun live(message: SessionMessage) = LiveSnapshot(
        SessionSnapshot(
            if (message == SessionMessage.PAUSED) SessionState.MANUAL_PAUSE else SessionState.ACTIVE, 3600.0, 900.0, mapOf(TimeCategory.CREDITED to 754.0),
        ),
        message, studentVisible = message in setOf(SessionMessage.STUDYING, SessionMessage.PHONE),
        StudyIndicators(1.0, phoneVisible = message == SessionMessage.PHONE, head = HeadDirection.DOWN, activity = Activity.WRITING),
        promptSecondsLeft = 21.0, promptCount = 1,
    )

    private companion object {
        const val PASSWORD = "Ouder 2026"
        val INTERVALS = listOf(
            SessionInterval(0.0, 20.0, TimeCategory.WAITING_INITIAL_PRESENCE, null),
            SessionInterval(20.0, 1100.0, TimeCategory.CREDITED, Activity.WRITING),
            SessionInterval(1100.0, 1300.0, TimeCategory.ABSENCE, null),
            SessionInterval(1300.0, 2300.0, TimeCategory.CREDITED, Activity.READING),
            SessionInterval(2300.0, 2420.0, TimeCategory.PHONE_USE, null),
            SessionInterval(2420.0, 3300.0, TimeCategory.CREDITED, Activity.COMPUTER),
            SessionInterval(3300.0, 3500.0, TimeCategory.MANUAL_PAUSE, null),
            SessionInterval(3500.0, 3600.0, TimeCategory.CREDITED, Activity.LOOKING_AWAY),
            SessionInterval(3600.0, 4140.0, TimeCategory.CREDITED, Activity.PRESENT),
        )
    }
}
