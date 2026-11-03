package com.stellaforge.moonlet.ui.theme

import androidx.compose.ui.graphics.Color
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.test.Test
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** 색 토큰의 대비(WCAG 2.x). 글자 짝은 4.5:1, 그림 짝(상태 점)은 3:1 이상이어야 한다 — 라이트·다크 모두. */
class ContrastTest {
    private val themes = mapOf("라이트" to LightMoonletColors, "다크" to DarkMoonletColors)

    private fun MoonletColors.textPairs(): Map<String, Pair<Color, Color>> = mapOf(
        "text/bg" to (text to bg),
        "text/surface" to (text to surface),
        "text/surface_raised" to (text to surfaceRaised),
        "text_muted/bg" to (textMuted to bg),
        "text_muted/surface" to (textMuted to surface),
        "accent/bg" to (accent to bg),
        "accent/surface" to (accent to surface),
        "on_accent/accent_fill" to (onAccent to accentFill),
        "on_accent_soft/accent_soft" to (onAccentSoft to accentSoft),
        "text/accent_soft" to (text to accentSoft),
        "on_nav/nav" to (onNav to nav),
        "danger/bg" to (danger to bg),
        "danger/surface" to (danger to surface),
        "success/surface" to (success to surface),
        "warning/warning_bg" to (warning to warningBg),
        "on_status_human/status_human_fill" to (onStatusHuman to statusHumanFill),
        "status_live_text/bg" to (statusLiveText to statusLiveBg),
        "status_human_text/bg" to (statusHumanText to statusHumanBg),
        "status_blocked_text/bg" to (statusBlockedText to statusBlockedBg),
        "status_idle_text/bg" to (statusIdleText to statusIdleBg),
        "status_done_text/bg" to (statusDoneText to statusDoneBg),
        "text/status_idle_bg" to (text to statusIdleBg),
        // 칩(moonlet #180): 고른 칩 글자 = bg on text, 안 고른 칩 글자 = text on track
        "bg/text(고른 칩 글자)" to (bg to text),
        "text/track(안 고른 칩 글자)" to (text to track),
    ) + avatars.mapIndexed { i, c -> "on_accent/avatar_${i + 1}" to (onAccent to c) }

    // 쉼(idle) 점은 늘 글과 함께 쓰는 흐린 표시라 3:1 대상에서 뺀다.
    private fun MoonletColors.graphicPairs(): Map<String, Pair<Color, Color>> = mapOf(
        "status_live/surface" to (statusLive to surface),
        "status_human/surface" to (statusHuman to surface),
        "status_blocked/surface" to (statusBlocked to surface),
        "status_done/surface" to (statusDone to surface),
        "text_muted/surface(빈 둥근 체크 테두리)" to (textMuted to surface),
        // 고른 칩(text 면)이 놓이는 카드·안 고른 칩과 구별되는지(moonlet #180). 답하기 카드 = surface_container_high.
        "text/surface_container_high(고른 칩/답하기 카드)" to (text to materialScheme().surfaceContainerHigh),
        "text/status_human_bg(고른 칩/결정 카드)" to (text to statusHumanBg),
        "text/track(고른 칩/안 고른 칩)" to (text to track),
        // 하단 탭(moonlet #180): 고른 칸 = text, 안 고른 칸 = text_muted, 바 = surface
        "text/surface(고른 탭)" to (text to surface),
    )

    @Test
    fun textPairsReachFourPointFive() = check(4.5) { textPairs() }

    @Test
    fun graphicPairsReachThree() = check(3.0) { graphicPairs() }

    @Test
    fun everyTokenNameResolvesInBothThemes() {
        themes.forEach { (theme, colors) ->
            MoonletColors.TOKEN_NAMES.forEach { assertNotNull(colors.token(it), "$theme: $it") }
        }
    }

    private fun check(min: Double, pairs: MoonletColors.() -> Map<String, Pair<Color, Color>>) {
        val failures = themes.flatMap { (theme, colors) ->
            colors.pairs().mapNotNull { (name, pair) ->
                val ratio = contrast(pair.first, pair.second)
                if (ratio < min) "$theme $name = ${(ratio * 100).toInt() / 100.0}" else null
            }
        }
        assertTrue(failures.isEmpty(), "대비 부족(기준 $min): $failures")
    }

    private fun luminance(c: Color): Double {
        fun channel(v: Float): Double = if (v <= 0.03928f) v / 12.92 else ((v + 0.055) / 1.055).pow(2.4)
        return 0.2126 * channel(c.red) + 0.7152 * channel(c.green) + 0.0722 * channel(c.blue)
    }

    private fun contrast(a: Color, b: Color): Double {
        val la = luminance(a)
        val lb = luminance(b)
        return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)
    }
}
