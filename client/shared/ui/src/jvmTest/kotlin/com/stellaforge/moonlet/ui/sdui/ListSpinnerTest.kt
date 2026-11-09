package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import org.jetbrains.skia.Rect
import org.jetbrains.skia.Surface as SkSurface
import java.io.File
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * 그리핀 세션 목록 '진행 중'(LEADER-586): 정지된 회전 화살표 대신 아이콘 크기(m 20dp)의 얇은 스피너가 실제로 돈다.
 * 줄의 다른 상태 아이콘(⚠·●·✔)과 같은 칸·크기다. 옛 앱(16 이하)은 서버가 정지 아이콘 pending을 보낸다.
 * [MOONLET_UI_SNAPSHOT_DIR]이 있으면 목록을 시간 순으로 이은 `list-spinner.{phone,dark.phone}.png`를 남긴다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ListSpinnerTest {
    private val json = Json { ignoreUnknownKeys = true }

    private fun row(title: String, leading: String) =
        """{"type":"list_item","headline":"$title","supporting":"방금","leading":$leading,
           "trailing":{"type":"icon_button","path":"M12,8c1.1,0 2,-0.9 2,-2s-0.9,-2 -2,-2 -2,0.9 -2,2 0.9,2 2,2zM12,10c-1.1,0 -2,0.9 -2,2s0.9,2 2,2 2,-0.9 2,-2 -0.9,-2 -2,-2zM12,16c-1.1,0 -2,0.9 -2,2s0.9,2 2,2 2,-0.9 2,-2 -0.9,-2 -2,-2z","action":{"type":"reload"}}}"""

    // 서버 cc.py session_row(렌더러 17)의 왼쪽 아이콘 4종
    private val screen = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/repo","params":{"r":"2"},"title":"image-gen","body":[{"type":"card","padding":"none","spacing":"none","children":[
           ${row("이미지 생성 로그 정리", """{"type":"icon","name":"warning","path":"M1,21h22L12,2 1,21z","size":"m","color":"error"}""")},
           ${row("이미지 썸네일 크기 맞춰 줘", """{"type":"progress","variant":"circular","size":"m","color":"accent","description":"진행 중"}""")},
           ${row("사진 올리기가 느린 이유 찾아 줘", """{"type":"icon","name":"state_new","path":"M12,0.5a11.5,11.5 0 1,1 0,23a11.5,11.5 0 1,1 0,-23zM12,2.6a9.4,9.4 0 1,0 0,18.8a9.4,9.4 0 1,0 0,-18.8zM12,6.5a5.5,5.5 0 1,1 0,11a5.5,5.5 0 1,1 0,-11z","size":"m","color":"accent"}""")},
           ${row("알림 문구 다듬어 줘", """{"type":"icon","name":"state_idle","path":"M12,0.5a11.5,11.5 0 1,1 0,23a11.5,11.5 0 1,1 0,-23zM12,1.7a10.3,10.3 0 1,0 0,20.6a10.3,10.3 0 1,0 0,-20.6z","size":"m","color":"line_strong"}""")}
           ]}]}""",
    )

    // 렌더러 16 이하 앱이 받는 '진행 중': 서버 icons.py pending(원 안의 점 세 개) 정지 아이콘 — 보고용 그림만
    private val legacy = json.decodeFromString<UiScreen>(
        json.encodeToString(UiScreen.serializer(), screen).replace(
            """{"type":"progress","variant":"circular","size":"m","color":"accent","description":"진행 중"}""",
            """{"type":"icon","name":"pending","size":"m","color":"accent","path":"M12,2C6.48,2 2,6.48 2,12s4.48,10 10,10 10,-4.48 10,-10S17.52,2 12,2zM12,20c-4.42,0 -8,-3.58 -8,-8s3.58,-8 8,-8 8,3.58 8,8 -3.58,8 -8,8zM7,10.5a1.5,1.5 0 1,0 0,3a1.5,1.5 0 1,0 0,-3zM12,10.5a1.5,1.5 0 1,0 0,3a1.5,1.5 0 1,0 0,-3zM17,10.5a1.5,1.5 0 1,0 0,3a1.5,1.5 0 1,0 0,-3z"}""",
        ),
    )

    private fun frames(dark: Boolean, times: List<Long>, screen: UiScreen = this.screen): List<Image> {
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(if (dark) ThemeMode.DARK else ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onRefresh = {}, onBack = {})
                    }
                }
            }
        }
        try {
            // 애니메이션은 첫 프레임부터 시간을 센다 — 프레임을 이어 그리다 고른 시각의 그림을 남긴다
            var t = 0L
            return times.map { at ->
                while (t < at) scene.render(t).also { t += FRAME }
                scene.render(at)
            }
        } finally {
            scene.close()
        }
    }

    /** 왼쪽 아이콘 칸(x 0~[ICON_COL]dp)에서 바탕과 다른 픽셀의 (y, 색) 묶음 — 줄마다 아이콘 모양. */
    private fun iconColumn(image: Image): List<Int> {
        val bitmap = Bitmap.makeFromImage(image)
        return (0 until HEIGHT * DENSITY).flatMap { y -> (0 until ICON_COL * DENSITY).map { x -> bitmap.getColor(x, y) } }
    }

    @Test
    fun spinnerTurnsAndStaysIconSized() {
        val shots = frames(dark = true, times = listOf(1_000_000_000L, 1_250_000_000L, 1_500_000_000L))
        val cols = shots.map(::iconColumn)
        assertTrue(cols.zipWithNext().all { (a, b) -> a != b }, "진행 중 스피너는 시간이 지나면 모양이 바뀐다(돈다)")
        // 바뀐 픽셀은 스피너 자리(아이콘 m 20dp 상자) 안에만 있다 — 다른 아이콘은 정지
        val w = ICON_COL * DENSITY
        val changed = cols[0].indices.filter { cols[0][it] != cols[1][it] || cols[1][it] != cols[2][it] }
        val ys = changed.map { it / w }
        val xs = changed.map { it % w }
        assertTrue(ys.max() - ys.min() <= 20 * DENSITY && xs.max() - xs.min() <= 20 * DENSITY,
            "스피너는 아이콘 크기 안에서 돈다: ${xs.min()}..${xs.max()} × ${ys.min()}..${ys.max()}")
    }

    @Test
    fun framesForReport() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return
        for (dark in listOf(false, true)) {
            val shots = frames(dark, REPORT_TIMES)
            File(dir, "png").mkdirs()
            File(dir, "png/list-spinner.${if (dark) "dark.phone" else "phone"}.png").writeBytes(strip(shots))
            File(dir, "png/list-spinner.legacy.${if (dark) "dark.phone" else "phone"}.png")
                .writeBytes(strip(frames(dark, REPORT_TIMES.take(1), legacy)))
        }
    }

    /** 목록 카드 자리(위 [CROP]dp)만 잘라 왼쪽부터 시간 순으로 잇는다. */
    private fun strip(frames: List<Image>): ByteArray {
        val w = WIDTH * DENSITY
        val h = CROP * DENSITY
        val surface = SkSurface.makeRasterN32Premul(w * frames.size + GAP * (frames.size - 1), h)
        surface.canvas.clear(0xFF888888.toInt())
        frames.forEachIndexed { i, image ->
            val x = (i * (w + GAP)).toFloat()
            surface.canvas.drawImageRect(image, Rect.makeXYWH(0f, 0f, w.toFloat(), h.toFloat()), Rect.makeXYWH(x, 0f, w.toFloat(), h.toFloat()))
        }
        return surface.makeImageSnapshot().encodeToData(EncodedImageFormat.PNG)!!.bytes
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 480
        const val DENSITY = 2
        const val ICON_COL = 64
        const val CROP = 420
        const val GAP = 8
        const val FRAME = 16_000_000L
        val REPORT_TIMES = listOf(1_000_000_000L, 1_200_000_000L, 1_400_000_000L)
    }
}
