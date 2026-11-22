package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.news.NewsScreens
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * SDUI icon_button glyph(렌더러 34, LEADER-987 ③ PR-5 · UX-274): 브리핑 홈 앱 바 [노바][⋮].
 * glyph="nova"면 그리핀 NovaButton과 같은 노바 문양(그라데이션, 물들이지 않음 — color "accent"를 줘도 무시)이 [⋮] 왼쪽에 서고,
 * 누르면 서버가 준 명령(chat/new)을 보낸다. 모르는 glyph 이름이면 지금처럼 path를 테마 색으로 그린다.
 * 브리핑 메뉴 스택은 chat/new를 앱 대화 화면으로 연다(브리핑 route는 SDUI 그대로).
 * [MOONLET_UI_SNAPSHOT_DIR]이 있으면 `glyph-button.{phone,dark.phone}.png`를 남긴다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class GlyphButtonTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val chatPath = "M20,2H4c-1.1,0 -2,0.9 -2,2v18l4,-4h14c1.1,0 2,-0.9 2,-2V4c0,-1.1 -0.9,-2 -2,-2zM20,16H6l-2,2V4h16v12z"
    private val morePath = "M12,8c1.1,0 2,-0.9 2,-2s-0.9,-2 -2,-2 -2,0.9 -2,2 0.9,2 2,2zM12,10c-1.1,0 -2,0.9 -2,2s0.9,2 2,2 2,-0.9 2,-2 -0.9,-2 -2,-2zM12,16c-1.1,0 -2,0.9 -2,2s0.9,2 2,2 2,-0.9 2,-2 -0.9,-2 -2,-2z"

    // 서버 news.py _nova_button이 렌더러 34 집주인에게 보내는 꼴(color를 일부러 넣어 무시되는지 본다)
    private fun screen(glyph: String) = json.decodeFromString<UiScreen>(
        """{"route":"news","params":{},"title":"브리핑","bg":"bg_grouped","body":[{"type":"text","text":"본문"}],"actions":[
           {"type":"icon_button","path":"$chatPath","glyph":"$glyph","color":"accent","description":"노바에게 묻기",
            "action":{"type":"navigate","route":"chat/new","params":{"scope":"nova","target":"news"}}},
           {"type":"icon_button","path":"$morePath","description":"메뉴","action":{"type":"reload"}}]}""",
    )

    private class Run(val scene: ImageComposeScene, val got: MutableList<JsonObject>)

    private fun open(dark: Boolean, glyph: String = "nova"): Run {
        val got = mutableListOf<JsonObject>()
        val s = screen(glyph)
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = { got += it }, onEdit = { _, _ -> })
        val scene = ImageComposeScene(WIDTH * D, HEIGHT * D, Density(D.toFloat())) {
            MoonletTheme(if (dark) ThemeMode.DARK else ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(s, s.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                    }
                }
            }
        }
        return Run(scene, got)
    }

    /** 앱 바(0~64dp)에서 노바 그라데이션 색(가운데 #E433FF 자홍 ~ 끝 #6842FF 보라 — 파랑이 세고 초록이 약함)인 픽셀의 x(px). 테마 글자색(검정·흰색)은 안 걸린다. */
    private fun logoXs(b: Bitmap): List<Int> = (0 until 64 * D).flatMap { y ->
        (0 until WIDTH * D).filter { x ->
            val c = b.getColor(x, y)
            val r = (c shr 16) and 0xFF; val g = (c shr 8) and 0xFF; val bl = c and 0xFF
            bl > 200 && r > 90 && g < 110
        }
    }

    /** 앱 바 오른쪽 끝 48dp([⋮] 칸)에서 바탕과 다른 픽셀의 x(px). */
    private fun moreXs(b: Bitmap): List<Int> {
        val bg = b.getColor((WIDTH - 2) * D, 2 * D)
        return (8 * D until 56 * D).flatMap { y -> ((WIDTH - 48) * D until WIDTH * D).filter { x -> b.getColor(x, y) != bg } }
    }

    @Test
    fun novaGlyphStandsLeftOfMoreUntintedAndOpensNewChat() {
        for (dark in listOf(false, true)) {
            val run = open(dark)
            try {
                val b = Bitmap.makeFromImage(run.scene.render(1_000_000_000L))
                val logo = logoXs(b)
                assertTrue(logo.size > 50, "$dark: 노바 그라데이션 색이 그대로(물들지 않음 — color accent 무시): ${logo.size}px")
                // 문양은 [⋮] 바로 왼쪽 48dp 칸 안, 24dp 안팎 폭
                val xs = logo.map { it / D }
                val more = moreXs(b).map { it / D }
                assertTrue(more.isNotEmpty() && xs.max() < more.min() && more.min() - xs.max() < 48, "$dark: 문양 ${xs.min()}..${xs.max()}dp · ⋮ ${more.min()}dp")
                assertTrue(xs.max() - xs.min() in 14..24, "$dark: 문양 폭 ${xs.max() - xs.min()}dp")
                // 누르면 chat/new(늘 새 대화)
                val at = Offset((xs.min() + xs.max()) / 2f * D, 32f * D)
                run.scene.sendPointerEvent(PointerEventType.Move, at)
                run.scene.sendPointerEvent(PointerEventType.Press, at)
                run.scene.sendPointerEvent(PointerEventType.Release, at)
                (2..5).forEach { run.scene.render(it * 1_000_000_000L) }
                assertEquals(1, run.got.size, "$dark: 명령 하나")
                assertEquals(JsonPrimitive("chat/new"), run.got.single()["route"])
                assertEquals(JsonPrimitive("news"), (run.got.single()["params"] as JsonObject)["target"])
            } finally {
                run.scene.close()
            }
        }
    }

    @Test
    fun unknownGlyphFallsBackToTintedPath() {
        val run = open(dark = false, glyph = "someday")
        try {
            val b = Bitmap.makeFromImage(run.scene.render(1_000_000_000L))
            assertTrue(logoXs(b).size < 10, "모르는 이름이면 노바 문양이 아니라 path(테마 색)")
            assertTrue(moreXs(b).isNotEmpty())
        } finally {
            run.scene.close()
        }
    }

    @Test
    fun newsStackOpensChatScreensNatively() {
        assertNotNull(NewsScreens.kind("chat/new", mapOf("scope" to "nova", "target" to "news")), "브리핑 스택의 노바 새 대화는 앱 화면")
        assertNotNull(NewsScreens.kind("chat/session", mapOf("s" to "3")), "보낸 뒤 대화도 앱 화면")
        assertNotNull(NewsScreens.kind("news/article", mapOf("id" to "1")), "기사 상세 그대로")
        for (route in listOf("news", "news/saved")) assertNull(NewsScreens.kind(route, emptyMap()), "$route 은 SDUI 그대로")
    }

    @Test
    fun framesForReport() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return
        File(dir, "png").mkdirs()
        for (dark in listOf(false, true)) {
            val run = open(dark)
            try {
                File(dir, "png/glyph-button.${if (dark) "dark.phone" else "phone"}.png")
                    .writeBytes(run.scene.render(1_000_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes)
            } finally {
                run.scene.close()
            }
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 200
        const val D = 2
    }
}
