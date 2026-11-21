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
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 렌더러 29(LEADER-902): row 안 자식의 height "fill"은 그 줄 높이다 — tf 티켓 상세 상태 카드의 하위 티켓 사슬 세로선.
 * 화면 본문은 스크롤 목록(LazyColumn)이라 높이 제약이 무한이어서, 전에는 fill인 선이 0dp가 돼 안 보였다.
 * 서버 tf.py `_rail`과 같은 모양(레일 column 20dp·fill 안에 점 + 2dp 선 fill)에 선만 빨강, 옆 글 칸만 파랑으로 칠해 높이를 잰다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class RowFillHeightTest {
    private val json = Json { ignoreUnknownKeys = true }

    private val screen = json.decodeFromString<UiScreen>(
        """{"route":"tf/ticket","params":{},"title":"LEADER-849","body":[
           {"type":"row","spacing":"md","align":"top","width":"fill","children":[
             {"type":"column","align":"center","width":20,"height":"fill","children":[
               {"type":"column","padding":["xs","none","none","none"],"children":[{"type":"status","label":"","tone":"idle","style":"dot"}]},
               {"type":"column","width":2,"height":"fill","bg":"$RED"}]},
             {"type":"column","spacing":"xs","weight":1,"bg":"$BLUE","padding":["none","none","md","none"],"children":[
               {"type":"text","text":"DV-1036 · 구축·운영","style":"label_small"},
               {"type":"text","text":"PR #661이 실린 Android 배포 뒤, 푸시 종류별 도착을 전후 비교","style":"body_medium","max_lines":1},
               {"type":"text","text":"↓ 이걸 기다려요","style":"label_small"}]}]}]}""",
    )

    /**
     * 상태 카드 사슬의 '지금 여기' 단계(DV-1424, 집주인 "지금진행 티켓 텍스트 하단 잘린다"): 머리 줄이 wrap row라 알약이 둘째 줄로
     * 내려가는 단계. [rail]이 true면 서버 `_rail`처럼 세로선 칸이 height fill, false면 같은 칸을 고정 높이로(줄 높이 = 글 칸의 제 높이).
     */
    private fun lastStep(rail: Boolean): UiScreen {
        val railHeight = if (rail) "\"fill\"" else "10"
        return json.decodeFromString(
            """{"route":"tf/ticket","params":{},"title":"LEADER-969","body":[
               {"type":"row","spacing":"md","align":"top","width":"fill","children":[
                 {"type":"column","align":"center","width":20,"height":$railHeight,"children":[
                   {"type":"column","padding":["xs","none","none","none"],"children":[{"type":"status","label":"","tone":"live","style":"dot"}]}]},
                 {"type":"column","spacing":"xs","weight":1,"bg":"$BLUE","padding":["none","none","md","none"],"children":[
                   {"type":"row","spacing":"xs","align":"center","wrap":true,"children":[
                     {"type":"text","text":"지금 여기 ·","style":"label_small","font_weight":"semibold","max_lines":1},
                     {"type":"text","text":"moonlet.AW-265 · 자동 대기","style":"label_small","max_lines":1},
                     {"type":"status","label":"처리 중","tone":"live"}]},
                   {"type":"text","text":"자동 대기 중 · 조건이 맞으면 저절로 이어져요 · 3분 전","style":"body_small","max_lines":2}]},
                 {"type":"icon","name":"chevron_right","size":"m"}]}]}""",
        )
    }

    @Test
    fun wrappedHeadLineIsNotClipped() {
        // 폭 260dp: 알약이 둘째 줄로 내려가는 폭(집주인 화면처럼)
        val clipped = rows(render(lastStep(rail = true), 260), BLUE_ARGB)
        val natural = rows(render(lastStep(rail = false), 260), BLUE_ARGB)
        assertTrue(natural != null && clipped != null, "글 칸이 그려진다: $natural · $clipped")
        assertEquals(natural.last - natural.first, clipped.last - clipped.first, "세로선이 있어도 글 칸은 제 높이 그대로(잘리지 않음)")
    }

    private fun render(screen: UiScreen = this.screen, width: Int = WIDTH): Bitmap {
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val scene = ImageComposeScene(width * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                    }
                }
            }
        }
        try {
            return Bitmap.makeFromImage(scene.render())
        } finally {
            scene.close()
        }
    }

    /** 그 색 픽셀이 있는 줄(y)의 처음·끝 — 없으면 null. */
    private fun rows(bitmap: Bitmap, color: Int): IntRange? {
        val ys = (0 until bitmap.height).filter { y -> (0 until bitmap.width).any { x -> bitmap.getColor(x, y) == color } }
        return if (ys.isEmpty()) null else ys.first()..ys.last()
    }

    @Test
    fun fillChildTakesRowHeight() {
        val bitmap = render()
        val text = rows(bitmap, BLUE_ARGB)
        val line = rows(bitmap, RED_ARGB)
        assertTrue(text != null && text.last - text.first > 40 * DENSITY, "글 칸이 그려진다: $text")
        assertTrue(line != null, "row 안 height fill 선이 0dp가 아니다")
        // 선은 점 아래에서 시작해 글 칸 바닥까지 — 바닥이 같고, 점(약 8dp)+위 여백(4dp)만큼만 짧다
        assertEquals(text.last, line.last, "선 끝 = 줄 바닥")
        assertTrue(line.first - text.first in 1..(20 * DENSITY), "선은 점 바로 아래에서 시작: 글 $text · 선 $line")
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 300
        const val DENSITY = 2
        const val RED = "#FF0000"
        const val BLUE = "#0000FF"
        const val RED_ARGB = 0xFFFF0000.toInt()
        const val BLUE_ARGB = 0xFF0000FF.toInt()
    }
}
