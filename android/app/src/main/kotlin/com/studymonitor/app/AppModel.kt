package com.studymonitor.app

import android.app.Application
import android.media.MediaPlayer
import android.os.SystemClock
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.studymonitor.core.AttemptLimiter
import com.studymonitor.core.ParentSecret
import com.studymonitor.core.PeriodSummary
import com.studymonitor.core.Sensitivity
import com.studymonitor.core.SessionMessage
import com.studymonitor.core.StudyDay
import com.studymonitor.core.TimeCategory
import com.studymonitor.core.TrackingSettings
import com.studymonitor.core.WeeklySchedule
import java.time.Instant
import java.time.LocalDate
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

enum class ThemeChoice { SYSTEM, LIGHT, DARK }

/** Everything the screens show outside a running session. */
data class HomeData(
    val studentName: String,
    val today: StudyDay,
    val week: List<StudyDay>,
    /** The last 30 days, oldest first. */
    val month: List<StudyDay>,
    val streak: Int,
    val weekAwaySeconds: Int,
    val weekPhoneSeconds: Int,
    val sessions: List<SessionRecord>,
    val schedule: WeeklySchedule,
    val sounds: Boolean,
    val frontCamera: Boolean,
    val phoneBlocking: Boolean,
    val stillnessPrompt: Boolean,
    val sensitivity: Sensitivity,
    /** Older records are deleted; 0 keeps everything. */
    val keepMonths: Int,
)

sealed interface Page {
    data object Loading : Page
    data object Setup : Page
    data object Home : Page
    data class Session(val session: StudySession) : Page
    data class Done(val sessionId: Long) : Page
    data class Report(val record: SessionRecord) : Page
}

sealed interface UnlockResult {
    data object Ok : UnlockResult
    data object Wrong : UnlockResult
    data class Locked(val seconds: Int) : UnlockResult
}

class AppModel(application: Application) : AndroidViewModel(application) {
    private val store = (application as StudyApplication).store

    /** Password attempts are checked one after another, so that they cannot be raced. */
    private val secretLock = Mutex()

    private val _page = MutableStateFlow<Page>(Page.Loading)
    val page: StateFlow<Page> = _page
    private val _home = MutableStateFlow<HomeData?>(null)
    val home: StateFlow<HomeData?> = _home
    private val _theme = MutableStateFlow(ThemeChoice.SYSTEM)
    val theme: StateFlow<ThemeChoice> = _theme
    private val _parentUnlocked = MutableStateFlow(false)
    val parentUnlocked: StateFlow<Boolean> = _parentUnlocked

    /** Shown once after it was created; only its hash is stored. */
    private val _recoveryCode = MutableStateFlow<String?>(null)
    val recoveryCode: StateFlow<String?> = _recoveryCode

    private var starting = false
    private var lastWarningAt = 0L

    init {
        viewModelScope.launch {
            val ready = io {
                store.setting(KEY_THEME)?.let { _theme.value = ThemeChoice.valueOf(it) }
                store.setting(KEY_STUDENT) != null
            }
            if (ready) load()
            _page.value = if (ready) Page.Home else Page.Setup
        }
    }

    // --------------------------------------------------------------- data flow

    fun refresh() {
        viewModelScope.launch { if (_home.value != null) load() }
    }

    private suspend fun load() {
        _home.value = io {
            val today = LocalDate.now()
            val keepMonths = store.setting(KEY_KEEP_MONTHS)?.toInt() ?: DEFAULT_KEEP_MONTHS
            if (keepMonths > 0) store.deleteBefore(today.minusMonths(keepMonths.toLong()))
            store.prepareDays(today)
            val month = store.days(today.minusDays(29), today)
            val week = store.week(today)
            val lost = store.categorySeconds(week.first().date, today)
            HomeData(
                studentName = store.setting(KEY_STUDENT).orEmpty(),
                today = store.day(today),
                week = week,
                month = month,
                streak = PeriodSummary.streak(store.days(today.minusDays(366), today), today),
                weekAwaySeconds = lost[TimeCategory.ABSENCE]?.toInt() ?: 0,
                weekPhoneSeconds = lost[TimeCategory.PHONE_USE]?.toInt() ?: 0,
                sessions = store.sessions(MAX_SESSIONS),
                schedule = store.schedule(),
                sounds = flag(KEY_SOUNDS),
                frontCamera = flag(KEY_FRONT_CAMERA),
                phoneBlocking = flag(KEY_PHONE_BLOCKING),
                stillnessPrompt = flag(KEY_STILLNESS),
                sensitivity = store.setting(KEY_SENSITIVITY)?.let(Sensitivity::valueOf) ?: Sensitivity.BALANCED,
                keepMonths = keepMonths,
            )
        }
    }

    private fun flag(key: String) = store.setting(key) != "false"

    private fun change(block: () -> Unit) {
        viewModelScope.launch {
            io(block)
            if (_home.value != null) load()
        }
    }

    private suspend fun <T> io(block: suspend () -> T): T = withContext(Dispatchers.IO) { block() }

    fun setTheme(choice: ThemeChoice) {
        _theme.value = choice
        change { store.putSetting(KEY_THEME, choice.name) }
    }

    fun setSounds(on: Boolean) = change { store.putSetting(KEY_SOUNDS, on.toString()) }

    fun setFrontCamera(front: Boolean) = change { store.putSetting(KEY_FRONT_CAMERA, front.toString()) }

    // ------------------------------------------------------------------- setup

    fun completeSetup(studentName: String, password: String, schedule: WeeklySchedule) {
        if (starting) return
        starting = true
        viewModelScope.launch {
            io {
                val today = LocalDate.now()
                // The setup only gets here after a parent agreed to the privacy notice.
                store.putSetting(KEY_CONSENT, "$PRIVACY_NOTICE_VERSION:${Instant.now()}")
                store.saveSchedule(schedule, today)
                store.putSetting(StudyStore.KEY_FIRST_DAY, today.toString())
                storePassword(password)
                createRecoveryCode()
                // Written last: its presence means that the setup is complete.
                store.putSetting(KEY_STUDENT, studentName.trim())
            }
            load()
            starting = false
            _page.value = Page.Home
        }
    }

    fun recoveryCodeWritten() {
        _recoveryCode.value = null
    }

    // ----------------------------------------------------------------- session

    fun startSession() {
        if (starting || _page.value is Page.Session) return
        starting = true
        viewModelScope.launch {
            load() // Midnight may have passed since the screen was drawn.
            val data = _home.value
            if (data != null && !data.today.isRestDay && data.today.remainingSeconds > 0) {
                val id = io { store.createSession(data.today.date, Instant.now()) }
                val settings = TrackingSettings().with(data.sensitivity).copy(
                    phoneBlockingEnabled = data.phoneBlocking,
                    stillnessPromptEnabled = data.stillnessPrompt,
                )
                lockParent()
                _page.value = Page.Session(
                    StudySession(getApplication(), store, id, data.today, settings, ::playCue, ::sessionFinished),
                )
            }
            starting = false
        }
    }

    private fun sessionFinished(sessionId: Long, completed: Boolean) {
        if (completed) play(R.raw.complete)
        viewModelScope.launch {
            load()
            _page.value = if (completed) Page.Done(sessionId) else Page.Home
        }
    }

    private fun playCue(previous: SessionMessage?, current: SessionMessage) {
        when (current) {
            SessionMessage.AWAY, SessionMessage.RESPOND, SessionMessage.PHONE,
            SessionMessage.CAMERA_UNAVAILABLE, SessionMessage.MODELS_FAILED,
            -> {
                val now = SystemClock.elapsedRealtime()
                if (lastWarningAt == 0L || now - lastWarningAt >= WARNING_COOLDOWN_MILLIS) {
                    lastWarningAt = now
                    play(R.raw.warning)
                }
            }
            SessionMessage.STUDYING -> if (previous in RESUMED_FROM) play(R.raw.resume)
            else -> Unit
        }
    }

    private fun play(sound: Int) {
        if (_home.value?.sounds != true) return
        MediaPlayer.create(getApplication(), sound)?.apply {
            setOnCompletionListener { it.release() }
            start()
        }
    }

    fun openReport(sessionId: Long) {
        viewModelScope.launch { io { store.session(sessionId) }?.let { _page.value = Page.Report(it) } }
    }

    fun goHome() {
        if (_page.value !is Page.Session) _page.value = Page.Home
    }

    // ------------------------------------------------------------------ parent

    suspend fun unlockParent(password: String): UnlockResult =
        attempt { ParentSecret.matches(password, store.setting(KEY_PASSWORD).orEmpty()) }
            .also { if (it == UnlockResult.Ok) _parentUnlocked.value = true }

    fun lockParent() {
        _parentUnlocked.value = false
    }

    /** A used code becomes invalid and is replaced by a new one. */
    suspend fun resetPassword(code: String, password: String): UnlockResult {
        val result = attempt { ParentSecret.matches(ParentSecret.normalizeCode(code), store.setting(KEY_RECOVERY).orEmpty()) }
        if (result == UnlockResult.Ok) {
            io {
                storePassword(password)
                createRecoveryCode()
            }
            _parentUnlocked.value = true
        }
        return result
    }

    fun changePassword(password: String) = change { storePassword(password) }

    fun renewRecoveryCode() = change { createRecoveryCode() }

    /** Wrong codes count towards the same limit as wrong passwords. */
    private suspend fun attempt(check: () -> Boolean): UnlockResult = secretLock.withLock {
        io {
            // Wall-clock time, so that restarting the app does not lift the lock.
            val now = System.currentTimeMillis()
            val (failures, until) = store.setting(KEY_ATTEMPTS)?.split(":") ?: listOf("0", "0")
            val limiter = AttemptLimiter(failures.toInt(), until.toLong())
            val wait = limiter.secondsLocked(now)
            when {
                wait > 0 -> UnlockResult.Locked(wait)
                check() -> UnlockResult.Ok.also { store.putSetting(KEY_ATTEMPTS, "0:0") }
                else -> {
                    val next = limiter.afterFailure(now)
                    store.putSetting(KEY_ATTEMPTS, "${next.failures}:${next.lockedUntilMillis}")
                    next.secondsLocked(now).let { if (it > 0) UnlockResult.Locked(it) else UnlockResult.Wrong }
                }
            }
        }
    }

    private fun storePassword(password: String) = store.putSetting(KEY_PASSWORD, ParentSecret.hash(password))

    private fun createRecoveryCode() {
        val code = ParentSecret.newRecoveryCode()
        store.putSetting(KEY_RECOVERY, ParentSecret.hash(ParentSecret.normalizeCode(code)))
        _recoveryCode.update { code }
    }

    fun saveSchedule(schedule: WeeklySchedule) = change { store.saveSchedule(schedule, LocalDate.now()) }

    fun setTodayGoal(minutes: Int) = change { store.setDayGoal(LocalDate.now(), minutes) }

    fun setTodayCredit(minutes: Int) = change { store.setCreditedMinutes(LocalDate.now(), minutes) }

    fun setPhoneBlocking(on: Boolean) = change { store.putSetting(KEY_PHONE_BLOCKING, on.toString()) }

    fun setStillnessPrompt(on: Boolean) = change { store.putSetting(KEY_STILLNESS, on.toString()) }

    fun setSensitivity(sensitivity: Sensitivity) = change { store.putSetting(KEY_SENSITIVITY, sensitivity.name) }

    fun setKeepMonths(months: Int) = change { store.putSetting(KEY_KEEP_MONTHS, months.toString()) }

    /** Everything on this phone, including the password and the consent. */
    fun deleteEverything() {
        viewModelScope.launch {
            io(store::deleteAll)
            lockParent()
            _recoveryCode.value = null
            _theme.value = ThemeChoice.SYSTEM
            _home.value = null
            _page.value = Page.Setup
        }
    }

    override fun onCleared() {
        (_page.value as? Page.Session)?.session?.end()
    }

    private companion object {
        const val KEY_STUDENT = "student_name"
        const val KEY_THEME = "theme"
        const val KEY_SOUNDS = "sounds"
        const val KEY_FRONT_CAMERA = "front_camera"
        const val KEY_PASSWORD = "parent_password"
        const val KEY_RECOVERY = "parent_recovery"
        const val KEY_ATTEMPTS = "parent_attempts"
        const val KEY_PHONE_BLOCKING = "phone_blocking"
        const val KEY_STILLNESS = "stillness_prompt"
        const val KEY_SENSITIVITY = "sensitivity"
        const val KEY_KEEP_MONTHS = "keep_months"
        const val KEY_CONSENT = "privacy_consent"

        /** Raise it when the privacy notice changes in substance. */
        const val PRIVACY_NOTICE_VERSION = 1
        const val DEFAULT_KEEP_MONTHS = 12
        const val MAX_SESSIONS = 100
        const val WARNING_COOLDOWN_MILLIS = 30_000L
        val RESUMED_FROM = setOf(
            SessionMessage.AWAY, SessionMessage.CONFIRMING, SessionMessage.RESPOND, SessionMessage.RESPOND_EXPIRED, SessionMessage.PHONE,
        )
    }
}
