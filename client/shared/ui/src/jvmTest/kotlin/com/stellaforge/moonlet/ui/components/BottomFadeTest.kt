package com.stellaforge.moonlet.ui.components

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.sdui.RenderScope
import com.stellaforge.moonlet.ui.sdui.ServerScreenContent
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 아래 떠 있는 요소 뒤 fade(LEADER-862, UX-216, LEADER-875): 떠 있는 묶음 위 끝(stackTop) − 16dp 위는 본문 그대로, stackTop + 24dp 아래는 바탕색 100%.
 * 떠 있는 것이 없거나 탭 바가 다 숨으면 fade가 없다. 목록을 맨 끝까지 내리면 마지막 줄 아래 끝이 fade 시작 자리 위에 있다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class BottomFadeTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun fadeIsClearAboveAndSolidBelow() {
        val red = Color(0xFFFF0000)
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Box(Modifier.fillMaxSize()) { BottomFade(red, 0.dp, STACK.dp) }
                }
            }
        }
        try {
            val b = Bitmap.makeFromImage(scene.render())
            val x = WIDTH * DENSITY / 2
            val start = (HEIGHT - STACK - 16) * DENSITY
            val solid = (HEIGHT - STACK + 24) * DENSITY
            assertEquals(0, b.getColor(x, start - 2) ushr 24, "stackTop − 16dp 위는 투명")
            assertEquals(red.toArgb(), b.getColor(x, solid + 1), "stackTop + 24dp 아래는 바탕색 100%")
            assertEquals(red.toArgb(), b.getColor(x, HEIGHT * DENSITY - 1), "맨 아래까지 바탕색")
            val mid = b.getColor(x, (start + solid) / 2) ushr 24
            assertTrue(mid in 90..165, "띠 가운데는 반쯤 짙다($mid)")
        } finally {
            scene.close()
        }
    }

    @Test
    fun tabBarAloneFadesOutWhenHidden() {
        // 탭 바가 다 숨어 내비게이션 바(24dp)만 남았다 — 다른 떠 있는 것이 없으면 fade가 없다
        assertEquals(0f, bottomStack(24.dp, 24.dp, 0.dp).second)
        // 탭 바가 다 보인다(64 + 12 + 24) — 탭 바 위 끝 기준으로 다 짙다
        assertEquals(100.dp to 1f, bottomStack(100.dp, 24.dp, 0.dp))
        // 반쯤 숨었다 — 짙기도 따라 옅어진다
        assertTrue(bottomStack(44.dp, 24.dp, 0.dp).second in 0.4f..0.6f)
        // FAB가 있으면 탭 바가 숨어도 FAB 위 끝 기준, 다 짙다
        assertEquals(96.dp to 1f, bottomStack(24.dp, 24.dp, 96.dp))
        // 겹치면 더 높은 것 하나(한 겹)
        assertEquals(172.dp to 1f, bottomStack(100.dp, 24.dp, 172.dp))
    }

    /** SDUI 목록(FAB + 탭 바 자리 [BAR]dp): 맨 끝까지 내려도 마지막 줄은 fade 위에서 끝나고, FAB 옆·아래로 줄이 비치지 않는다. */
    @Test
    fun sduiListWithFabEndsAboveFadeAndHidesRowsBehind() {
        for (dark in listOf(false, true)) {
            val colors = if (dark) DarkMoonletColors else LightMoonletColors
            val rows = (1..30).joinToString(",") { """{"type":"box","bg":"warning","height":40,"width":"fill"}""" } +
                """,{"type":"box","bg":"danger","height":24,"width":"fill"}"""
            val screen = json.decodeFromString<UiScreen>(
                """{"route":"admin.cc/repo","title":"목록","fab":{"type":"button","label":"새 세션","action":{"type":"navigate","route":"x"}},"body":[$rows]}""",
            )
            val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
            val list = LazyListState()
            val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
                MoonletTheme(if (dark) ThemeMode.DARK else ThemeMode.LIGHT, 1f) {
                    CompositionLocalProvider(LocalBottomBarInset provides BAR.dp) {
                        Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                            ServerScreenContent(screen, screen.title, scope, list, loading = false, error = null, onBack = null)
                        }
                    }
                }
            }
            try {
                var t = 0L
                repeat(20) { scene.render(t); t += FRAME }
                kotlinx.coroutines.runBlocking { list.scrollToItem(list.layoutInfo.totalItemsCount - 1) }
                repeat(10) { scene.render(t); t += FRAME }
                val image = scene.render(t)
                System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { dir ->
                    java.io.File(dir, "png").apply { mkdirs() }.resolve("bottom-fade-list-end${if (dark) ".dark" else ""}.phone.png")
                        .writeBytes(image.encodeToData(EncodedImageFormat.PNG)!!.bytes)
                }
                val b = Bitmap.makeFromImage(image)
                val stackTop = BAR + 16 + 56
                val fadeStart = (HEIGHT - stackTop - 16) * DENSITY
                val lastEnd = (0 until HEIGHT * DENSITY).last { y -> b.getColor(30 * DENSITY, y) == colors.danger.toArgb() }
                assertTrue(lastEnd < fadeStart, "dark=$dark: 마지막 줄 끝($lastEnd)은 fade 시작($fadeStart) 위 — 옅어지지 않는다")
                // FAB 왼쪽(x=30dp), stackTop + 24dp 아래는 바탕색 — 위로 올려 둔 줄이 비치지 않는다
                kotlinx.coroutines.runBlocking { list.scrollToItem(5) }
                repeat(10) { scene.render(t); t += FRAME }
                val image2 = scene.render(t)
                System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { dir ->
                    java.io.File(dir, "png").apply { mkdirs() }.resolve("bottom-fade-list-mid${if (dark) ".dark" else ""}.phone.png")
                        .writeBytes(image2.encodeToData(EncodedImageFormat.PNG)!!.bytes)
                }
                val b2 = Bitmap.makeFromImage(image2)
                val solid = (HEIGHT - stackTop + 24) * DENSITY
                val leaks = (solid until HEIGHT * DENSITY).filter { b2.getColor(30 * DENSITY, it) != colors.bg.toArgb() }
                assertTrue(leaks.isEmpty(), "dark=$dark: FAB·탭 바 뒤로 줄이 비치지 않는다(${leaks.take(5)})")
                assertTrue((0 until fadeStart).any { b2.getColor(30 * DENSITY, it) == colors.warning.toArgb() }, "dark=$dark: fade 위는 줄이 그대로 보인다")
            } finally {
                scene.close()
            }
        }
    }

    /**
     * 탭 바 없이 열린(뒤로 가기로 들어간) SDUI 화면 — fab만 · fab + 거르기, 제스처 막대 24·48dp(DV-1427, LEADER-971 점검).
     * 앱 Shell처럼 barInset = 제스처 막대 높이. 끝까지 내리면 마지막 줄 아래 끝이 버튼 위 끝보다 16dp 이상 위.
     */
    @Test
    fun pushedSduiListEndClearsButtons() {
        for (search in listOf(false, true)) for (safe in listOf(24, 48)) {
            val rows = (1..30).joinToString(",") { """{"type":"box","bg":"warning","height":40,"width":"fill"}""" } +
                """,{"type":"box","bg":"danger","height":24,"width":"fill"}"""
            val searchJson = if (search) """"search":{"placeholder":"거르기","action":"search"},""" else ""
            val screen = json.decodeFromString<UiScreen>(
                """{"route":"admin.cc/repo","title":"목록",$searchJson"fab":{"type":"button","label":"새 세션","action":{"type":"navigate","route":"x"}},"body":[$rows]}""",
            )
            val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
            val list = LazyListState()
            val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
                CompositionLocalProvider(com.stellaforge.moonlet.ui.common.LocalExtraInsets provides androidx.compose.foundation.layout.WindowInsets(bottom = safe.dp)) {
                    MoonletTheme(ThemeMode.LIGHT, 1f) {
                        CompositionLocalProvider(LocalBottomBarInset provides safe.dp) {
                            Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                                ServerScreenContent(screen, screen.title, scope, list, loading = false, error = null, onBack = {})
                            }
                        }
                    }
                }
            }
            try {
                var t = 0L
                repeat(20) { scene.render(t); t += FRAME }
                kotlinx.coroutines.runBlocking { list.scrollToItem(list.layoutInfo.totalItemsCount - 1) }
                repeat(10) { scene.render(t); t += FRAME }
                val b = Bitmap.makeFromImage(scene.render(t))
                val buttonTop = safe + 16 + 56  // searchBottom(탭 바 없음) = 제스처 막대 + 16dp, 버튼 56dp
                val limit = (HEIGHT - buttonTop - 16) * DENSITY
                val lastEnd = (0 until HEIGHT * DENSITY).last { y -> b.getColor(30 * DENSITY, y) == LightMoonletColors.danger.toArgb() } + 1
                assertTrue(lastEnd <= limit, "search=$search safe=$safe: 마지막 줄 끝 ${lastEnd / DENSITY}dp ≤ 버튼 위 끝 − 16dp ${limit / DENSITY}dp")
            } finally {
                scene.close()
            }
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
        const val STACK = 100
        const val BAR = 100
        const val FRAME = 16_000_000L
    }
}
