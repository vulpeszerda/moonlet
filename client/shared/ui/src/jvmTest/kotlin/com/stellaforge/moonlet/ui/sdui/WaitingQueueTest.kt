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
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.Bitmap
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 그리핀 대기 말풍선(렌더러 25, LEADER-656 — Claude 앱): 답하는 중에 보낸 글은 대화에 끼지 않고 입력창 바로 위에 떠 있고,
 * 그 아래 [지금 보내기]. 대화는 그 뒤로 흐르고 마지막 메시지는 대기 말풍선 위에서 끝난다. 누르면 서버 call로 간다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class WaitingQueueTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.waiting_node 모양. 시험용으로 말풍선 면은 info, [지금 보내기] 자리는 success 띠로 표시한다
    private val queue = """{"type":"column","spacing":"xs","children":[
        {"type":"row","arrange":"end","align":"center","spacing":"xs","width":"fill","padding":["none","none","none","xxl"],"children":[
          {"type":"icon_button","name":"close","description":"대기 메시지 지우기","color":"text_muted","action":{"type":"call","name":"unqueue","args":{"w":7}}},
          {"type":"column","bg":"info","radius":"lg","padding":["sm","md"],"children":[{"type":"text","text":"ㅎㅇㅎㅇ","style":"body_large"}]}]},
        {"type":"row","arrange":"end","width":"fill","children":[
          {"type":"box","bg":"success","width":120,"height":40,"click":{"type":"call","name":"send_now","args":{}}}]}]}"""

    @Test
    fun waitingBubbleSitsAboveComposerAndSendNowCalls() {
        val body = (1..24).joinToString(",") { """{"type":"text","text":"$it. 답이 흘러 들어오는 중이에요."}""" } +
            """,{"type":"box","bg":"danger","height":24,"width":"fill"}"""
        val screen = json.decodeFromString<UiScreen>(
            """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":true,"body":[$body],"queue":$queue,
               "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 대기열에 추가…",
                 "stop":{"type":"call","name":"stop","args":{}}}}""",
        )
        val calls = mutableListOf<String>()
        val scope = RenderScope(
            baseUrl = "", form = mutableStateMapOf<String, JsonElement>(),
            onCommands = { cmds: List<JsonObject> -> cmds.forEach { c -> c["name"]?.jsonPrimitive?.content?.let(calls::add) } },
            onEdit = { _, _ -> },
        )
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                    }
                }
            }
        }
        fun rows(b: Bitmap, color: Int) = (0 until HEIGHT * DENSITY).filter { y -> (0 until WIDTH * DENSITY step 4).any { b.getColor(it, y) == color } }
        fun cols(b: Bitmap, color: Int, y: Int) = (0 until WIDTH * DENSITY).filter { b.getColor(it, y) == color }
        try {
            var t = 0L
            repeat(30) { scene.render(t); t += 16_000_000L }
            val image = scene.render(t)
            System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { dir ->
                java.io.File(dir, "png").apply { mkdirs() }.resolve("cc-waiting-queue.phone.png")
                    .writeBytes(image.encodeToData(org.jetbrains.skia.EncodedImageFormat.PNG)!!.bytes)
            }
            val b = Bitmap.makeFromImage(image)
            val bubble = rows(b, LightMoonletColors.info.toArgb())
            val now = rows(b, LightMoonletColors.success.toArgb())
            val lastEnd = rows(b, LightMoonletColors.danger.toArgb()).last()
            assertTrue(bubble.isNotEmpty() && now.isNotEmpty(), "대기 말풍선과 [지금 보내기]가 보인다")
            assertTrue(lastEnd < bubble.first(), "마지막 메시지($lastEnd)는 대기 말풍선(${bubble.first()}) 위에서 끝난다")
            assertTrue(bubble.last() < now.first(), "[지금 보내기]는 말풍선 아래")
            assertTrue(now.last() < HEIGHT * DENSITY - 56 * DENSITY, "입력창은 그 아래 바닥에")
            val right = cols(b, LightMoonletColors.info.toArgb(), bubble[bubble.size / 2])
            assertTrue(right.last() > WIDTH * DENSITY * 0.9, "말풍선은 오른쪽 정렬")

            val y = (now.first() + now.last()) / 2f
            val x = cols(b, LightMoonletColors.success.toArgb(), now[now.size / 2]).let { (it.first() + it.last()) / 2f }
            scene.sendPointerEvent(PointerEventType.Move, Offset(x, y))
            scene.sendPointerEvent(PointerEventType.Press, Offset(x, y))
            scene.sendPointerEvent(PointerEventType.Release, Offset(x, y))
            scene.render(t + 16_000_000L)
            assertEquals(listOf("send_now"), calls)
        } finally {
            scene.close()
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
    }
}
