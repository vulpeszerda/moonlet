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
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 그리핀 대화를 위로 올려 읽는 중에 뜨는 "맨 아래로"(↓) 버튼(LEADER-542). 입력창 카드(LEADER-532)와 같은 떠 있는 면이어야 한다 —
 * 진한 회색 선 없이 흰(불투명) 면 + 부드러운 그림자, 다크는 바탕보다 밝은 면. 사람이 직접 올려야 뜨는 버튼이라 화면 스냅샷에는 안 잡혀
 * 여기서 휠로 올려 그리고, [MOONLET_UI_SNAPSHOT_DIR]이 있으면 `jump-to-bottom.{phone,dark.phone}.png`로 남긴다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class JumpToBottomSnapshotTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py 세션 화면 모양: 긴 답(본문 글이 버튼 뒤로 지나간다) + 카드 입력창
    private val screen = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3"},"title":"세션","stick_bottom":true,
           "body":[${(1..24).joinToString(",") { """{"type":"text","text":"$it. 용량을 비우셨는데도 배포가 안 나간 건, 실패 직후에 걸어 둔 고정 대기 타이머 때문이에요. 이 대기는 GitHub 용량을 다시 확인하지 않고 정해진 시간만 기다려요."}""" }}],
           "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
    )

    private fun draw(dark: Boolean): Image {
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(if (dark) ThemeMode.DARK else ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    // 앱 뿌리처럼 bg 면 + 글자색(다크에서 본문 글이 밝게)
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onRefresh = {}, onBack = {})
                    }
                }
            }
        }
        try {
            var t = 0L
            fun frames() = repeat(30) { scene.render(t); t += 16_000_000L }
            frames()
            // 사람이 휠로 위로 올린다(프로그램이 옮긴 스크롤은 따라가기를 끄지 않는다)
            val mid = Offset(WIDTH * DENSITY / 2f, HEIGHT * DENSITY / 2f)
            scene.sendPointerEvent(PointerEventType.Move, mid)
            repeat(6) { scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, -10f)); frames() }
            return scene.render(t)
        } finally {
            scene.close()
        }
    }

    @Test
    fun jumpButtonIsOpaqueFloatingSurface() {
        for (dark in listOf(false, true)) {
            val image = draw(dark)
            // 그림은 판정 전에 남긴다 — 고치기 전 코드로 돌려 "전" 그림을 얻을 때도 쓴다
            System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { dir ->
                val out = File(dir, "png").apply { mkdirs() }
                File(out, "jump-to-bottom.${if (dark) "dark." else ""}phone.png")
                    .writeBytes(image.encodeToData(EncodedImageFormat.PNG)!!.bytes)
            }
            val c = if (dark) DarkMoonletColors else LightMoonletColors
            val bitmap = org.jetbrains.skia.Bitmap.makeFromImage(image)
            val face = c.surfaceRaised.toArgb()
            // 화살표(가운데 약 ±7dp) 옆 세로줄 x = 가운데 + 12dp에서, 버튼 안 한 점부터 위아래로 면 색이 이어지는 끝을 찾는다.
            val x = (WIDTH / 2 + 12) * DENSITY
            val inside = JUMP_Y_GUESS * DENSITY
            assertEquals(face, bitmap.getColor(x, inside), "↓ 버튼 면은 불투명 — 뒤의 본문 글이 비치지 않는다(dark=$dark)")
            var top = inside
            while (bitmap.getColor(x, top - 1) == face) top--
            var bottom = inside
            while (bitmap.getColor(x, bottom + 1) == face) bottom++
            assertTrue(bottom - top > 24 * DENSITY, "↓ 버튼 면이 그 줄에서 이어진다(dark=$dark, ${top}~${bottom})")
            if (!dark) {
                // 면이 끝나는 바로 위 3픽셀(이 줄에서 1dp 선이 지나는 두께) = 테두리. 예전 진한 회색 선(line_strong #AFB8C1)이면
                // 가장 어두운 빨강 채널이 0xD0 밑, 아주 옅은 선이면 그 위.
                val edge = (1..3).minOf { bitmap.getColor(x, top - it) shr 16 and 0xFF }
                assertTrue(edge > 0xD0, "↓ 버튼 가장자리에 진한 회색 선 없음(빨강 0x${Integer.toHexString(edge)})")
            }
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
        /** ↓ 버튼 안의 한 줄 y(dp): 입력창(약 74dp) 위 8dp에 뜬 40dp 원의 가운데 근처. 정확한 끝은 그림에서 찾는다. */
        const val JUMP_Y_GUESS = 536
    }
}
