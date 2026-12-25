package com.studymonitor.app.ui

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ProvideTextStyle
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat
import com.studymonitor.app.R
import com.studymonitor.app.ThemeChoice

/** Ground and text colour of a message, a pill or a chip. */
@Immutable
data class ToneColors(val ground: Color, val text: Color)

/** Colour roles of the shared Study Monitor design; the desktop app uses the same values. */
@Immutable
data class Palette(
    val ground: Color,
    val card: Color,
    val bar: Color,
    val quiet: Color,
    val border: Color,
    val track: Color,
    val text: Color,
    val muted: Color,
    val primary: Color,
    val onPrimary: Color,
    /** Bars of other days and tile icons. */
    val accent: Color,
    val heroEnd: Color,
    val good: ToneColors,
    val info: ToneColors,
    val warning: ToneColors,
    val problem: ToneColors,
    val writing: Color,
    val reading: Color,
    val computer: Color,
    val phone: Color,
    val lookingAway: Color,
) {
    val neutral get() = ToneColors(track, text)
}

private val Gold = Color(0xFFD1AF6F)
private val HeroStart = Color(0xFF702440)
private val HeroText = Color(0xFFFFF9F0)
private val HeroMuted = Color(0xFFE6CFD2)
private val Burgundy = Color(0xFF330313)

/** The burgundy surface looks the same in both themes. Use it once per screen. */
object Hero {
    val text = HeroText
    val muted = HeroMuted
    val progress = Gold
    val track = Color.White.copy(alpha = 0.2f)
    val button = HeroText
    val onButton = Burgundy
}

private val LightPalette = Palette(
    ground = Color(0xFFF5F1EB), card = Color.White, bar = Color.White, quiet = Color(0xFFFAF6F1),
    border = Color(0xFFE0D6CC), track = Color(0xFFEDE5DE), text = Color(0xFF1B1114), muted = Color(0xFF665A5E),
    primary = Burgundy, onPrimary = Color.White, accent = Color(0xFFB07287), heroEnd = Burgundy,
    good = ToneColors(Color(0xFFDCFCE7), Color(0xFF14532D)), info = ToneColors(Color(0xFFE0F2FE), Color(0xFF0C4A6E)),
    warning = ToneColors(Color(0xFFFEF3C7), Color(0xFF78350F)), problem = ToneColors(Color(0xFFFEE2E2), Color(0xFF7F1D1D)),
    writing = Color(0xFFA33A63), reading = Color(0xFFB8862B), computer = Color(0xFF1F7FB0), phone = Color(0xFFD2562C),
    lookingAway = Color(0xFF6A55B8),
)

private val DarkPalette = Palette(
    ground = Color(0xFF1A0E12), card = Color(0xFF26161C), bar = Color(0xFF1F1217), quiet = Color(0xFF301D24),
    border = Color(0xFF4A343D), track = Color(0xFF3D2830), text = Color(0xFFF8EFE8), muted = Color(0xFFC4B0B5),
    primary = Gold, onPrimary = Color(0xFF1A0E12), accent = Color(0xFFB07287), heroEnd = Color(0xFF3D0819),
    good = ToneColors(Color(0xFF15351F), Color(0xFF86EFAC)), info = ToneColors(Color(0xFF12323F), Color(0xFF7DD3FC)),
    warning = ToneColors(Color(0xFF42300C), Color(0xFFFCD34D)), problem = ToneColors(Color(0xFF4C1A1D), Color(0xFFFCA5A5)),
    writing = Color(0xFFCF6590), reading = Color(0xFFB98A32), computer = Color(0xFF2E93C9), phone = Color(0xFFD9673F),
    lookingAway = Color(0xFF8C78D8),
)

val heroBrush: Brush
    @Composable get() = Brush.linearGradient(0f to HeroStart, 0.85f to palette.heroEnd)

val LocalPalette = staticCompositionLocalOf { LightPalette }

val palette: Palette
    @Composable get() = LocalPalette.current

private val Jakarta = FontFamily(
    Font(R.font.plus_jakarta_sans_regular, FontWeight.Normal), Font(R.font.plus_jakarta_sans_medium, FontWeight.Medium),
    Font(R.font.plus_jakarta_sans_semibold, FontWeight.SemiBold), Font(R.font.plus_jakarta_sans_bold, FontWeight.Bold),
)

private val PlexArabic = FontFamily(
    Font(R.font.ibm_plex_sans_arabic_regular, FontWeight.Normal), Font(R.font.ibm_plex_sans_arabic_medium, FontWeight.Medium),
    Font(R.font.ibm_plex_sans_arabic_semibold, FontWeight.SemiBold), Font(R.font.ibm_plex_sans_arabic_bold, FontWeight.Bold),
)

private fun typography(family: FontFamily): Typography {
    fun style(size: Int, line: Int, weight: FontWeight) = TextStyle(fontFamily = family, fontSize = size.sp, lineHeight = line.sp, fontWeight = weight)
    return Typography(
        displayLarge = style(60, 72, FontWeight.Bold), // Timer in a session
        displayMedium = style(46, 58, FontWeight.Bold), // Hero figure
        headlineSmall = style(25, 34, FontWeight.Bold), // Page title and tile figure
        titleLarge = style(21, 30, FontWeight.Bold), // Session status
        titleMedium = style(16, 24, FontWeight.SemiBold), // Section title
        titleSmall = style(14, 22, FontWeight.SemiBold),
        bodyLarge = style(14, 22, FontWeight.Normal),
        bodyMedium = style(14, 22, FontWeight.Normal),
        bodySmall = style(13, 20, FontWeight.Normal), // Muted text
        labelLarge = style(14, 22, FontWeight.SemiBold), // Buttons
        labelMedium = style(13, 18, FontWeight.SemiBold), // Pills
        labelSmall = style(12, 16, FontWeight.Medium), // Chart captions
    )
}

private val AppShapes = Shapes(
    small = RoundedCornerShape(12.dp), medium = RoundedCornerShape(14.dp), large = RoundedCornerShape(20.dp), extraLarge = RoundedCornerShape(24.dp),
)

@Composable
fun StudyTheme(choice: ThemeChoice, content: @Composable () -> Unit) {
    val dark = when (choice) {
        ThemeChoice.SYSTEM -> isSystemInDarkTheme()
        ThemeChoice.LIGHT -> false
        ThemeChoice.DARK -> true
    }
    val colors = if (dark) DarkPalette else LightPalette
    val base = if (dark) darkColorScheme() else lightColorScheme()
    val scheme = base.copy(
        primary = colors.primary, onPrimary = colors.onPrimary, primaryContainer = colors.primary, onPrimaryContainer = colors.onPrimary,
        secondaryContainer = colors.primary, onSecondaryContainer = colors.onPrimary, secondary = colors.primary,
        background = colors.ground, onBackground = colors.text, surface = colors.card, onSurface = colors.text,
        surfaceVariant = colors.quiet, onSurfaceVariant = colors.muted, surfaceContainer = colors.card,
        surfaceContainerHigh = colors.card, surfaceContainerHighest = colors.track,
        outline = colors.muted, outlineVariant = colors.border, error = colors.problem.text, onError = colors.problem.ground,
    )
    val arabic = LocalConfiguration.current.locales[0].language == "ar"
    val typography = remember(arabic) { typography(if (arabic) PlexArabic else Jakarta) }
    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = (view.context as? Activity)?.window ?: return@SideEffect
            WindowCompat.getInsetsController(window, view).apply {
                isAppearanceLightStatusBars = !dark
                isAppearanceLightNavigationBars = !dark
            }
        }
    }
    CompositionLocalProvider(LocalPalette provides colors) {
        MaterialTheme(colorScheme = scheme, typography = typography, shapes = AppShapes) {
            // Text without its own style uses the body font as well.
            ProvideTextStyle(typography.bodyLarge, content)
        }
    }
}
