package com.stellaforge.moonlet.ui.theme

import androidx.compose.material3.AlertDialogDefaults
import androidx.compose.material3.MenuDefaults
import androidx.compose.material3.surfaceColorAtElevation
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.ui.components.Elevation
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/**
 * 색 토큰의 대비(WCAG 2.x). 글자 짝은 4.5:1, 그림 짝(상태 점)은 3:1 이상이어야 한다 — 라이트·다크 모두.
 * 카드/바탕(1.07~1.10)·떠 있는 탭 바/바탕(다크 1.24)은 3:1보다 낮아 검사하지 않는다 — 층을 색이 아니라
 * 띄움(그림자·떨어진 모양)과 카드 모양으로 나누기로 집주인이 정했다(moonlet #181, UP-166).
 */
class ContrastTest {
    private val themes = mapOf("라이트" to LightMoonletColors, "다크" to DarkMoonletColors)

    private fun MoonletColors.textPairs(): Map<String, Pair<Color, Color>> = mapOf(
        "text/bg" to (text to bg),
        "text/surface" to (text to surface),
        "text/surface_raised" to (text to surfaceRaised),
        "text_muted/bg" to (textMuted to bg),
        "text_muted/surface" to (textMuted to surface),
        // 떠 있는 탭 바(surface_raised)의 안 고른 탭 아이콘·이름, 카드 화면 묶음 바탕(bg_grouped) 위 앱 바 제목·섹션 머리(#181),
        // 입력창 알약(surface_raised) 안 안내 글(#257 — text_faint는 3.0:1이라 글자에 못 쓴다)·입력어 추천 흐린 글(LEADER-973·UX-267)
        "text_muted/surface_raised" to (textMuted to surfaceRaised),
        "text/bg_grouped" to (text to bgGrouped),
        "text_muted/bg_grouped" to (textMuted to bgGrouped),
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
        // Claude '남은 사용량' 줄: 흰 카드(surface) 위 상태색 글자(moonlet #204)
        "status_live_text/surface" to (statusLiveText to surface),
        "status_human_text/surface" to (statusHumanText to surface),
        "status_blocked_text/surface" to (statusBlockedText to surface),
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
        // 꺼진 스위치(moonlet #528): 손잡이 text_muted ↔ 트랙(Material surfaceContainerHighest = 다크 line_strong·라이트 line)
        "text_muted/스위치 꺼짐 트랙" to (textMuted to (if (isDark) lineStrong else line)),
        // 고른 칩(text 면)이 놓이는 카드·안 고른 칩과 구별되는지(moonlet #180). 답하기 카드 = surface(#181).
        "text/surface(고른 칩/답하기 카드)" to (text to surface),
        "text/status_human_bg(고른 칩/결정 카드)" to (text to statusHumanBg),
        "text/track(고른 칩/안 고른 칩)" to (text to track),
        // 하단 탭(moonlet #180): 고른 칸 = text, 안 고른 칸 = text_muted, 바 = 떠 있는 알약 surface_raised(#181)
        "text/surface_raised(고른 탭)" to (text to surfaceRaised),
        // 결정 답하기 입력창(LEADER-920 안 B) 칩 테두리 — 입력창 면 surface_raised 위. line은 1.36(다크 1.08)이라 못 쓴다(DV-1211 UX 판정).
        "text_muted/surface_raised(답하기 칩 테두리)" to (textMuted to surfaceRaised),
        "accent/surface_raised(추천 칩 테두리)" to (accent to surfaceRaised),
    )

    @Test
    fun textPairsReachFourPointFive() = check(4.5) { textPairs() }

    @Test
    fun graphicPairsReachThree() = check(3.0) { graphicPairs() }

    // 테두리 없는 안 고른 칩(track 면)이 놓이는 바탕과 같은 색이면 칩으로 안 보인다(moonlet #190 — 대화상자 바탕이
    // track이라 1.00:1). 앱 전체 칩 모습(흰 카드 위 회색 알약, 라이트 1.16)은 집주인이 골랐으니 3:1이 아니라 "다른 색"만 본다.
    private fun MoonletColors.distinctPairs(): Map<String, Pair<Color, Color>> = mapOf(
        "track/surface(안 고른 칩/카드·대화상자)" to (track to surface),
    )

    @Test
    fun unselectedChipStandsOutFromItsBackground() = check(1.1) { distinctPairs() }

    // 다크 띄운 면(LEADER-802): 테마 surfaceTint(text)가 높이만큼 섞인 면 위 글자. 6dp(스낵바·툴팁)의 text_muted는 4.45라 쓰지 않는다.
    @Test
    fun raisedSurfacesKeepTextReadable() {
        val dark = DarkMoonletColors
        val scheme = dark.materialScheme()
        val menu = scheme.surfaceColorAtElevation(Elevation.MENU)
        val overlay = scheme.surfaceColorAtElevation(Elevation.OVERLAY)
        // 바텀시트(LEADER-850·857): 면 0dp · 안 카드·타일 3dp · 안 원형 아이콘 면 line_strong
        val sheet = scheme.surfaceColorAtElevation(Elevation.SHEET)
        val sheetCard = scheme.surfaceColorAtElevation(Elevation.SHEET_CARD)
        val iconFace = dark.lineStrong
        val pairs = mapOf(
            "text/메뉴 3dp" to contrast(dark.text, menu),
            "text_muted/메뉴 3dp" to contrast(dark.textMuted, menu),
            "text/스낵바·툴팁 6dp" to contrast(dark.text, overlay),
            "text/시트 아이콘 면" to contrast(dark.text, iconFace),
        ) + listOf("시트 면 0dp" to sheet, "시트 카드 3dp" to sheetCard).flatMap { (name, face) ->
            listOf("text" to dark.text, "text_muted" to dark.textMuted, "accent" to dark.accent, "danger" to dark.danger)
                .map { (fg, color) -> "$fg/$name" to contrast(color, face) }
        }
        val failures = pairs.filterValues { it < 4.5 }
        assertTrue(failures.isEmpty(), "대비 부족(기준 4.5): $failures")
        // 위로 갈수록 밝다: 카드 surface < 떠 있는 입력창 surface_raised < 메뉴 < 스낵바·툴팁
        assertTrue(luminance(dark.surface) < luminance(dark.surfaceRaised) && luminance(dark.surfaceRaised) < luminance(menu) && luminance(menu) < luminance(overlay))
        // 시트: 바탕 < 시트 면 < 시트 카드 < 시트 아이콘 면, 시트 카드 위 구분선(line_strong)이 카드와 구별된다
        assertTrue(luminance(dark.bg) < luminance(sheet) && luminance(sheet) < luminance(sheetCard) && luminance(sheetCard) < luminance(iconFace))
        assertTrue(contrast(dark.lineStrong, sheetCard) > contrast(dark.line, dark.surface), "시트 카드 구분선이 화면 카드 구분선보다 흐리다")
        // 실제 값(결과 보고용 — 공식이 바뀌면 여기서 드러난다)
        assertEquals(listOf("#161B22", "#272C33", "#3D444D"), listOf(sheet, sheetCard, iconFace).map(::hex))
        // 멤버 대화상자(LEADER-850): Material 대화상자는 높이를 주지 않아(0dp) 다크 바탕을 surface_raised로 직접 칠한다
        assertEquals(0.dp, AlertDialogDefaults.TonalElevation)
        assertTrue(contrast(dark.track, dark.surfaceRaised) >= 1.1, "다크 멤버 대화상자 위 안 고른 칩이 안 보인다(moonlet #190)")
    }

    // 다크에서 면 위에 다른 면이 놓이는 쌍(아래 → 위)은 CIE 명도 L*가 5 이상 달라야 한다(LEADER-857). WCAG 대비비는 1.1~1.3 근처 면 차이를 잘 못 가른다.
    // 근거: 시트 면 1dp/안 카드 3dp가 ΔL* 2.8이라 집주인 폰에서 "구분이 어려움" · Material 다크 0dp → 1dp(#121212 → #1E1E1E)가 ΔL* ≈ 5.8.
    // 카드를 올려 벌리면 3dp 위 accent·danger·text_muted가 4.5 아래(8dp에서 accent 4.04)라, 시트 면을 0dp로 내리고 bg를 한 단계 어둡게 했다.
    // 선·글자는 위 대비 시험이 맡는다.
    @Test
    fun darkLayersDifferByLStar() {
        val dark = DarkMoonletColors
        val scheme = dark.materialScheme()
        val sheet = scheme.surfaceColorAtElevation(Elevation.SHEET)
        val sheetCard = scheme.surfaceColorAtElevation(Elevation.SHEET_CARD)
        val menu = scheme.surfaceColorAtElevation(Elevation.MENU)
        val overlay = scheme.surfaceColorAtElevation(Elevation.OVERLAY)
        val scrimmedBg = scheme.scrim.copy(alpha = 0.32f).compositeOver(dark.bg) // M3 BottomSheetDefaults.ScrimColor
        val pairs = mapOf(
            "bg → 카드 surface" to (dark.bg to dark.surface),
            "bg → 탭 바·입력창 surface_raised" to (dark.bg to dark.surfaceRaised),
            "카드 surface → 원형 아이콘 면(IconBadge)" to (dark.surface to scheme.surfaceContainerHigh),
            "bg → 인용·도구 상자 surface_container_high" to (dark.bg to scheme.surfaceContainerHigh),
            "시트 면 → 시트 안 카드·타일" to (sheet to sheetCard),
            "시트 안 카드 → 원형 아이콘 면" to (sheetCard to dark.lineStrong),
            "시트 면 → 원형 아이콘 면" to (sheet to dark.lineStrong),
            "시트 면 → 시트 안 surface_raised" to (sheet to dark.surfaceRaised),
            "스크림 아래 바탕 → 시트 면" to (scrimmedBg to sheet),
            "카드 surface → 메뉴 3dp" to (dark.surface to menu),
            "bg → 스낵바·툴팁 6dp" to (dark.bg to overlay),
        )
        val failures = pairs.mapValues { (_, p) -> lStar(p.second) - lStar(p.first) }.filterValues { it < 5.0 }
            .map { (name, d) -> "$name ΔL* ${(d * 10).toInt() / 10.0}" }
        assertTrue(failures.isEmpty(), "다크 겹친 면 명도 차 부족(기준 ΔL* 5): $failures")
    }

    // 차트 색(UP-324) — 그림 짝 3:1. 회색 묶음 바탕(#F6F8FA)에서는 노랑·보라가 못 미쳐 서버가 카드에 담는다(ui/figure.py place).
    @Test
    fun chartColorsReachThreeOnEveryFace() {
        themes.forEach { (theme, c) ->
            val sheetCard = if (c.isDark) c.materialScheme().surfaceColorAtElevation(Elevation.SHEET_CARD) else c.surface
            for ((name, face) in listOf("bg" to c.bg, "surface" to c.surface, "surface_raised" to c.surfaceRaised, "시트 카드" to sheetCard)) c.chart.forEachIndexed { i, color ->
                val r = contrast(color, face)
                assertTrue(r >= 3.0, "$theme chart_${i + 1}/$name = $r")
            }
        }
        assertTrue(contrast(LightMoonletColors.chart[3], LightMoonletColors.bgGrouped) < 3.0, "바탕 규칙의 까닭(회색 바탕 노랑)이 사라졌다")
    }

    // 색 순서 고정: 원에서 이웃(1-2 … 6-1)이 보통 눈에 갈리고(ΔE76 15 이상), 녹색약·적색약에서 거의 같아지는 초록(2)과 노랑(4)·주황(6)은 이웃하지 않는다.
    @Test
    fun chartOrderKeepsNeighborsApart() {
        assertEquals(listOf("#9085E9", "#0CA30C", "#D55181", "#C98500", "#199E70", "#D95926"), LightMoonletColors.chart.map(::hex))
        assertEquals(LightMoonletColors.chart, DarkMoonletColors.chart)
        val chart = LightMoonletColors.chart
        for (i in chart.indices) {
            val d = deltaE(chart[i], chart[(i + 1) % chart.size])
            assertTrue(d >= 15, "chart_${i + 1} 이웃 ΔE $d")
        }
    }

    private fun deltaE(a: Color, b: Color): Double {
        fun lab(c: Color): DoubleArray {
            fun lin(v: Float): Double = if (v <= 0.04045f) v / 12.92 else ((v + 0.055) / 1.055).pow(2.4)
            fun f(t: Double): Double = if (t > 0.008856) t.pow(1.0 / 3) else 7.787 * t + 16.0 / 116
            val (r, g, bl) = listOf(lin(c.red), lin(c.green), lin(c.blue))
            val x = f((0.4124 * r + 0.3576 * g + 0.1805 * bl) / 0.95047)
            val y = f(0.2126 * r + 0.7152 * g + 0.0722 * bl)
            val z = f((0.0193 * r + 0.1192 * g + 0.9505 * bl) / 1.08883)
            return doubleArrayOf(116 * y - 16, 500 * (x - y), 200 * (y - z))
        }
        val p = lab(a)
        val q = lab(b)
        return (0..2).sumOf { (p[it] - q[it]).pow(2) }.pow(0.5)
    }

    private fun lStar(c: Color): Double {
        val y = luminance(c)
        return if (y > 0.008856) 116 * y.pow(1.0 / 3) - 16 else 903.3 * y
    }

    private fun hex(c: Color): String = "#" + (c.toArgb() and 0xFFFFFF).toString(16).padStart(6, '0').uppercase()

    // 라이트는 tint를 전처럼 끈 채(Transparent)다(LEADER-802 — 라이트에서 물들면 깨진 것). 라이트 메뉴·스낵바·툴팁은 높이를 새로 주지 않는다:
    // Transparent도 Material 공식에선 "검정 0%"라 surfaceColorAtElevation이 흰 면을 회색으로 만든다(6dp → #E4E4E4).
    @Test
    fun lightSurfacesDoNotTint() {
        val scheme = LightMoonletColors.materialScheme()
        assertEquals(Color.Transparent, scheme.surfaceTint)
        // Material 메뉴 기본 높이는 0 — tint만 켜서는 메뉴가 안 밝아져 MoonletDropdownMenu가 다크에서 높이를 준다
        assertEquals(0.dp, MenuDefaults.TonalElevation)
    }

    @Test
    fun everyTokenNameResolvesInBothThemes() {
        themes.forEach { (theme, colors) ->
            MoonletColors.TOKEN_NAMES.forEach { assertNotNull(colors.token(it), "$theme: $it") }
        }
    }

    // 데스크톱 만화 뷰어 막대(UX-416): 늘 다크로 그린다. 작은 분할 버튼 고른 칸 = accent_fill 면 + on_accent 글,
    // 막대 = COMIC_BAR 92% — 만화가 흰 쪽이면 그 위에 겹치니 흰 바탕에 섞은 색 위에서 잰다.
    @Test
    fun desktopComicBarReadable() {
        val d = DarkMoonletColors
        val bar = ReaderColors.COMIC_BAR.copy(alpha = 0.92f).compositeOver(Color.White)
        val graphic = mapOf("accent_fill/track(작은 분할 버튼 고른 칸)" to (d.accentFill to d.track))
        val text = mapOf(
            "on_accent/accent_fill(작은 분할 버튼 고른 글)" to (d.onAccent to d.accentFill),
            "COMIC_TEXT/COMIC_BAR 92% over 흰색(쪽수)" to (ReaderColors.COMIC_TEXT to bar),
            "COMIC_BAR_TEXT/COMIC_BAR 92% over 흰색(막대 글)" to (ReaderColors.COMIC_BAR_TEXT to bar),
        )
        val failures = graphic.filter { (_, p) -> contrast(p.first, p.second) < 3.0 }.keys +
            text.filter { (_, p) -> contrast(p.first, p.second) < 4.5 }.keys
        assertTrue(failures.isEmpty(), "대비 부족: $failures " + (graphic + text).mapValues { (_, p) -> (contrast(p.first, p.second) * 100).toInt() / 100.0 })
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
