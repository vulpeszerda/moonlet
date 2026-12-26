package com.stellaforge.moonlet.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ButtonColors
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.sp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.components.PulseProvider

/**
 * Moonlet 색 토큰(docs/design-system.md). 라이트·다크 묶음의 이름이 같고, 화면·컴포넌트는 이 이름만 쓴다.
 * 서버 화면(SDUI)은 같은 이름을 snake_case로 보낸다([token]).
 */
@Immutable
data class MoonletColors(
    val isDark: Boolean,
    val accent: Color, val accentFill: Color, val onAccent: Color, val accentSoft: Color, val onAccentSoft: Color,
    val bg: Color, val bgGrouped: Color, val surface: Color, val surfaceRaised: Color,
    val nav: Color, val onNav: Color, val track: Color,
    val text: Color, val textMuted: Color, val textFaint: Color, val line: Color, val lineStrong: Color,
    val success: Color, val warning: Color, val warningBg: Color, val danger: Color, val info: Color,
    val statusLive: Color, val statusLiveText: Color, val statusLiveBg: Color,
    val statusHuman: Color, val statusHumanText: Color, val statusHumanBg: Color, val statusHumanFill: Color, val onStatusHuman: Color,
    val statusBlocked: Color, val statusBlockedText: Color, val statusBlockedBg: Color,
    val statusIdle: Color, val statusIdleText: Color, val statusIdleBg: Color,
    val statusDone: Color, val statusDoneText: Color, val statusDoneBg: Color,
    val avatars: List<Color>,
    /** chart_1~6 — 차트·그림 안에서만 쓴다(글자로는 4.5:1이 안 된다). 순서를 바꾸지 않는다: 원에서 초록이 노랑·주황과 이웃하지 않게(UP-324). */
    val chart: List<Color>,
) {
    /** 서버 화면의 색 이름 → 색. 모르는 이름이면 null(호출하는 쪽이 Material 이름을 찾는다). */
    fun token(name: String): Color? = when (name) {
        "accent" -> accent
        "accent_fill" -> accentFill
        "on_accent" -> onAccent
        "accent_soft" -> accentSoft
        "on_accent_soft" -> onAccentSoft
        "bg" -> bg
        "bg_grouped" -> bgGrouped
        "surface" -> surface
        "surface_raised" -> surfaceRaised
        "nav" -> nav
        "on_nav" -> onNav
        "track" -> track
        "text" -> text
        "text_muted" -> textMuted
        "text_faint" -> textFaint
        "line" -> line
        "line_strong" -> lineStrong
        "success" -> success
        "warning" -> warning
        "warning_bg" -> warningBg
        "danger" -> danger
        "info" -> info
        "status_human_fill" -> statusHumanFill
        "on_status_human" -> onStatusHuman
        else -> when {
            name.startsWith("status_") -> status(name.removePrefix("status_").substringBefore('_'))?.let { s ->
                when (name.substringAfter("status_").substringAfter('_', "")) {
                    "" -> s.dot
                    "text" -> s.text
                    "bg" -> s.bg
                    else -> null
                }
            }
            name.startsWith("chart_") -> name.removePrefix("chart_").toIntOrNull()?.let { chart.getOrNull(it - 1) }
            name.startsWith("avatar_") -> name.removePrefix("avatar_").toIntOrNull()?.let { avatars.getOrNull(it - 1) }
            else -> null
        }
    }

    /** 상태 tone(live·human·blocked·idle·done) → 점·글자·바탕 색. */
    fun status(tone: String): StatusColors? = when (tone) {
        "live" -> StatusColors(statusLive, statusLiveText, statusLiveBg)
        "human" -> StatusColors(statusHuman, statusHumanText, statusHumanBg)
        "blocked" -> StatusColors(statusBlocked, statusBlockedText, statusBlockedBg)
        "idle" -> StatusColors(statusIdle, statusIdleText, statusIdleBg)
        "done" -> StatusColors(statusDone, statusDoneText, statusDoneBg)
        else -> null
    }

    /** 사용자 id → 아바타 바탕(가족마다 늘 같은 색). */
    fun avatar(seed: Int): Color = avatars[((seed % avatars.size) + avatars.size) % avatars.size]

    companion object {
        /** 서버 화면이 쓸 수 있는 색 이름 전부(ContrastTest가 모두 찾아지는지 본다). */
        val TOKEN_NAMES: List<String> = listOf(
            "accent", "accent_fill", "on_accent", "accent_soft", "on_accent_soft",
            "bg", "bg_grouped", "surface", "surface_raised", "nav", "on_nav", "track",
            "text", "text_muted", "text_faint", "line", "line_strong",
            "success", "warning", "warning_bg", "danger", "info",
            "status_human_fill", "on_status_human",
        ) + listOf("live", "human", "blocked", "idle", "done").flatMap { listOf("status_$it", "status_${it}_text", "status_${it}_bg") } +
            (1..4).map { "avatar_$it" } + (1..6).map { "chart_$it" }
    }
}

data class StatusColors(val dot: Color, val text: Color, val bg: Color)

private val FamilyColors = listOf(Color(0xFFB5482F), Color(0xFF2F6DA8), Color(0xFF7550B8), Color(0xFF1F7A70))

/** 보라·초록·분홍·노랑·청록·주황(집주인 결정 UP-324) — 라이트·다크 같은 값. */
private val ChartColors = listOf(0xFF9085E9, 0xFF0CA30C, 0xFFD55181, 0xFFC98500, 0xFF199E70, 0xFFD95926).map { Color(it) }

val LightMoonletColors = MoonletColors(
    isDark = false,
    accent = Color(0xFF0969DA), accentFill = Color(0xFF0969DA), onAccent = Color(0xFFFFFFFF),
    accentSoft = Color(0xFFDDF4FF), onAccentSoft = Color(0xFF0550AE),
    bg = Color(0xFFFFFFFF), bgGrouped = Color(0xFFF6F8FA), surface = Color(0xFFFFFFFF), surfaceRaised = Color(0xFFFFFFFF),
    nav = Color(0xFF24292F), onNav = Color(0xFFD0D7DE), track = Color(0xFFEAEEF2),
    text = Color(0xFF1F2328), textMuted = Color(0xFF59636E), textFaint = Color(0xFF8C959F),
    line = Color(0xFFD8DEE4), lineStrong = Color(0xFFAFB8C1),
    success = Color(0xFF1E7A50), warning = Color(0xFFA35400), warningBg = Color(0xFFFFF0E0), danger = Color(0xFFC0303D), info = Color(0xFF0969DA),
    statusLive = Color(0xFF2F9E6B), statusLiveText = Color(0xFF1E7A50), statusLiveBg = Color(0xFFE3F5EC),
    statusHuman = Color(0xFFB37F00), statusHumanText = Color(0xFF8A6200), statusHumanBg = Color(0xFFFFF4D6),
    statusHumanFill = Color(0xFFF2C14E), onStatusHuman = Color(0xFF3F2E00),
    statusBlocked = Color(0xFFD9434F), statusBlockedText = Color(0xFFC0303D), statusBlockedBg = Color(0xFFFDE8EA),
    statusIdle = Color(0xFF8C959F), statusIdleText = Color(0xFF59636E), statusIdleBg = Color(0xFFEFF2F5),
    statusDone = Color(0xFF1F8A8A), statusDoneText = Color(0xFF17706F), statusDoneBg = Color(0xFFE0F3F3),
    avatars = FamilyColors,
    chart = ChartColors,
)

val DarkMoonletColors = MoonletColors(
    isDark = true,
    accent = Color(0xFF4493F8), accentFill = Color(0xFF1F6FEB), onAccent = Color(0xFFFFFFFF),
    accentSoft = Color(0xFF172A45), onAccentSoft = Color(0xFFCAE8FF),
    // bg는 카드 surface와 ΔL* 5 이상 떨어지게 #0D1117에서 한 단계 내림(LEADER-857 — ContrastTest darkLayersDifferByLStar)
    bg = Color(0xFF0B0F14), bgGrouped = Color(0xFF0B0F14), surface = Color(0xFF161B22), surfaceRaised = Color(0xFF21262D),
    nav = Color(0xFF010409), onNav = Color(0xFF9198A1), track = Color(0xFF010409),
    text = Color(0xFFE6EDF3), textMuted = Color(0xFF9198A1), textFaint = Color(0xFF6E7681),
    line = Color(0xFF262C36), lineStrong = Color(0xFF3D444D),
    success = Color(0xFF4CC38A), warning = Color(0xFFF0A35E), warningBg = Color(0xFF5C3410), danger = Color(0xFFF16A72), info = Color(0xFF4493F8),
    statusLive = Color(0xFF4CC38A), statusLiveText = Color(0xFF4CC38A), statusLiveBg = Color(0xFF1D4A36),
    statusHuman = Color(0xFFF2C14E), statusHumanText = Color(0xFFF2C14E), statusHumanBg = Color(0xFF4A3B12),
    statusHumanFill = Color(0xFFF2C14E), onStatusHuman = Color(0xFF3F2E00),
    statusBlocked = Color(0xFFF16A72), statusBlockedText = Color(0xFFF16A72), statusBlockedBg = Color(0xFF4D1F27),
    statusIdle = Color(0xFF6E7681), statusIdleText = Color(0xFF9198A1), statusIdleBg = Color(0xFF21262D),
    statusDone = Color(0xFF9AE6F0), statusDoneText = Color(0xFF9AE6F0), statusDoneBg = Color(0xFF1F4A55),
    avatars = FamilyColors,
    chart = ChartColors,
)

/** 글 안 링크(text runs·links)에 밑줄을 긋는가. 색은 늘 accent — 읽는 글 화면([ReadingText])만 참. */
val LocalLinkUnderline = staticCompositionLocalOf { false }

/**
 * [enabled]면 [content]를 넉넉한 본문(body_large 17/28sp — 기본 16/24)·그보다 큰 ### 제목(title_medium 19)·밑줄 링크로 그린다.
 * 긴 답을 읽는 그리핀 대화 화면과 그 위 시트가 쓴다(DV-455 — Claude 앱의 글 모양만 참고).
 * 색은 바꾸지 않는다: 바탕·면·글자·링크 모두 Moonlet 테마 그대로(LEADER-505 "기존 문렛 테마를 적용해야지").
 */
@Composable
fun ReadingText(enabled: Boolean, content: @Composable () -> Unit) {
    if (!enabled) return content()
    val type = MaterialTheme.typography
    CompositionLocalProvider(LocalLinkUnderline provides true) {
        MaterialTheme(
            colorScheme = MaterialTheme.colorScheme,
            typography = type.copy(
                bodyLarge = type.bodyLarge.copy(fontSize = 17.sp, lineHeight = 28.sp),
                titleMedium = type.titleMedium.copy(fontSize = 19.sp, lineHeight = 26.sp),  // ### 제목이 본문(17)보다 크게
            ),
            shapes = MaterialTheme.shapes,
            content = content,
        )
    }
}

/** Material 이름도 같은 값에서 만든다 — 지금 서버 화면이 쓰는 이름(primary, surface_container_high …)이 그대로 산다. */
internal fun MoonletColors.materialScheme(): ColorScheme {
    val base = if (isDark) darkColorScheme() else lightColorScheme()
    return base.copy(
        primary = accent,
        onPrimary = if (isDark) nav else onAccent,
        primaryContainer = accentSoft,
        onPrimaryContainer = onAccentSoft,
        inversePrimary = if (isDark) Color(0xFFCAE8FF) else Color(0xFFB6E3FF),
        secondary = success,
        onSecondary = if (isDark) nav else onAccent,
        secondaryContainer = statusDoneBg,
        onSecondaryContainer = statusDoneText,
        tertiary = statusHumanFill,
        onTertiary = onStatusHuman,
        tertiaryContainer = statusHumanBg,
        onTertiaryContainer = statusHumanText,
        error = danger,
        onError = if (isDark) nav else onAccent,
        errorContainer = statusBlockedBg,
        onErrorContainer = statusBlockedText,
        background = bg,
        onBackground = text,
        surface = surface,
        onSurface = text,
        surfaceVariant = track,
        onSurfaceVariant = textMuted,
        // 다크는 높이 뜬 면을 M2 막처럼 밝게(중립 text 색을 높이만큼 섞음, LEADER-802), 라이트는 끔(그림자로 뜨고, 섞으면 흰 면이 물든다)
        surfaceTint = if (isDark) text else Color.Transparent,
        inverseSurface = if (isDark) surfaceRaised else nav,
        inverseOnSurface = if (isDark) text else onAccent,
        outline = lineStrong,
        outlineVariant = line,
        surfaceContainerLowest = if (isDark) nav else surface,
        surfaceContainerLow = bgGrouped,
        surfaceContainer = if (isDark) surface else Color(0xFFF6F8FA),
        surfaceContainerHigh = if (isDark) surfaceRaised else track,
        surfaceContainerHighest = if (isDark) lineStrong else line,
    )
}

val LocalMoonletColors = staticCompositionLocalOf { DarkMoonletColors }

/** 화면·컴포넌트에서 `MoonletTheme.colors.accent`처럼 쓴다. */
object MoonletTheme {
    val colors: MoonletColors
        @Composable get() = LocalMoonletColors.current
}

private val MoonletShapes = Shapes(
    small = RoundedCornerShape(Radius.SM),
    medium = RoundedCornerShape(Radius.MD),
    large = RoundedCornerShape(Radius.LG),
)

/**
 * 앱 테마. [mode]가 SYSTEM이면 기기 설정을 따르고, [textScale]은 기기 글자 배율에 곱한다(기본 1.0 = 지금 크기).
 */
@Composable
fun MoonletTheme(mode: ThemeMode = ThemeMode.SYSTEM, textScale: Float = 1f, content: @Composable () -> Unit) {
    val dark = when (mode) {
        ThemeMode.SYSTEM -> isSystemInDarkTheme()
        ThemeMode.LIGHT -> false
        ThemeMode.DARK -> true
    }
    val colors = if (dark) DarkMoonletColors else LightMoonletColors
    val density = LocalDensity.current
    CompositionLocalProvider(
        LocalMoonletColors provides colors,
        LocalDensity provides Density(density.density, density.fontScale * textScale),
    ) {
        // 깜빡이는 진행 점들이 함께 읽는 공통 시계(LEADER-1473).
        PulseProvider {
            MaterialTheme(colorScheme = colors.materialScheme(), typography = moonletTypography(), shapes = MoonletShapes, content = content)
        }
    }
}

/** 채운 버튼 색. 다크에서 primary(글자용 accent)가 아니라 accent_fill + 흰 글자로 칠한다(둘 다 4.5:1 이상). */
@Composable
fun moonletButtonColors(): ButtonColors =
    ButtonDefaults.buttonColors(containerColor = MoonletTheme.colors.accentFill, contentColor = MoonletTheme.colors.onAccent)
