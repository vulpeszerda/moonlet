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
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 그리핀 세션 목록 상태 표시(렌더러 22, 집주인 지시 LEADER-629): 넓은 아이콘 칸 대신 좁은 표시 칸(leading_style "mark").
 * 표시는 10dp 안팎으로 작고, 제목은 줄 왼쪽 약 30dp에서 시작하며, 끝남(표시 없음) 줄도 제목이 같은 선에 선다.
 * [MOONLET_UI_SNAPSHOT_DIR]이 있으면 `list-mark.{phone,dark.phone}.png`를 남긴다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ListMarkTest {
    private val json = Json { ignoreUnknownKeys = true }

    private fun row(title: String, leading: String?) =
        """{"type":"list_item","headline":"$title","supporting":"worktree · 방금","leading_style":"mark"${leading?.let { ""","leading":$it""" } ?: ""},
           "trailing":{"type":"icon_button","path":"M12,8c1.1,0 2,-0.9 2,-2s-0.9,-2 -2,-2 -2,0.9 -2,2 0.9,2 2,2zM12,10c-1.1,0 -2,0.9 -2,2s0.9,2 2,2 2,-0.9 2,-2 -0.9,-2 -2,-2zM12,16c-1.1,0 -2,0.9 -2,2s0.9,2 2,2 2,-0.9 2,-2 -0.9,-2 -2,-2z","action":{"type":"reload"}}}"""

    // 서버 cc.py state_mark(렌더러 24)의 표시: 에러 ⚠ · 진행 중 깜빡이는 초록 점(LEADER-645) · 새 답 파랑 점 · 끝남 없음
    private val screen = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/repo","params":{"r":"2"},"title":"image-gen","body":[{"type":"card","variant":"list","padding":"none","spacing":"none","children":[
           ${row("이미지 생성 로그 정리", """{"type":"icon","name":"warning","path":"M1,21h22L12,2 1,21zM13,18h-2v-2h2v2zM13,14h-2v-4h2v4z","size":12,"color":"error"}""")},
           ${row("이미지 썸네일 크기 맞춰 줘", """{"type":"icon","name":"dot","path":"M12,12m-10,0a10,10 0 1,1 20,0a10,10 0 1,1 -20,0","size":12,"color":"status_live","pulse":true,"description":"진행 중"}""")},
           ${row("사진 올리기가 느린 이유 찾아 줘 — 제목이 길면 두 줄까지 보이고 넘치면 말줄임", """{"type":"icon","name":"dot","path":"M12,12m-10,0a10,10 0 1,1 20,0a10,10 0 1,1 -20,0","size":12,"color":"accent"}""")},
           ${row("알림 문구 다듬어 줘", null)}
           ]}]}""",
    )

    private fun render(dark: Boolean): Image = renderAt(dark, listOf(1_000_000_000L)).single()

    /** 같은 장면을 [times](나노초) 차례로 그린다 — 깜빡임(애니메이션)을 시각마다 본다. */
    private fun renderAt(dark: Boolean, times: List<Long>): List<Image> {
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(if (dark) ThemeMode.DARK else ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg, contentColor = MoonletTheme.colors.text) {
                        ServerScreenContent(screen, screen.title, scope, LazyListState(), loading = false, error = null, onBack = {})
                    }
                }
            }
        }
        try {
            return times.map { scene.render(it) }
        } finally {
            scene.close()
        }
    }

    @Test
    fun runningDotPulsesOthersStayStill() {
        // LEADER-645: 진행 중 점만 깜빡인다(1.2초 주기) — 0.1초 간격으로 1.3초를 그리면 진행 중 점의 색은 여러 가지, ⚠·새 답 점은 한 가지.
        // 애니메이션은 첫 그림 다음 프레임부터 돌아 시작 시각을 맞출 수 없으니, 정확한 위상 대신 "변한다/안 변한다"만 본다.
        val frames = renderAt(dark = false, (0..13).map { it * 100_000_000L }).map { Bitmap.makeFromImage(it) }
        val bands = markBands(frames.first())
        assertEquals(3, bands.size, "표시 셋: $bands")
        fun pixels(b: Bitmap, band: IntRange) = band.flatMap { y -> (12 * DENSITY..24 * DENSITY).map { x -> b.getColor(x, y) } }
        val running = frames.map { pixels(it, bands[1]) }.distinct()
        assertTrue(running.size >= 3, "진행 중 점의 색이 시간에 따라 바뀐다(${running.size}가지)")
        for (still in listOf(bands[0], bands[2])) assertEquals(1, frames.map { pixels(it, still) }.distinct().size, "⚠·새 답 점은 가만히 있다")
    }

    /** 표시 칸의 표시마다 세로 범위(px). */
    private fun markBands(bitmap: Bitmap): List<IntRange> =
        inked(bitmap, 0 until 28 * DENSITY).map { it.second }.distinct().sorted().fold(mutableListOf<IntRange>()) { acc, y ->
            if (acc.isNotEmpty() && y - acc.last().last <= 1) acc[acc.lastIndex] = acc.last().first..y else acc += y..y
            acc
        }

    /** x(px) 범위에서 바탕과 다른 픽셀의 (x, y) 목록(목록 자리 [TOP]~[CROP]dp만, 줄 사이 구분선 줄은 뺀다). */
    private fun inked(bitmap: Bitmap, xs: IntRange, ys: IntRange = TOP * DENSITY until CROP * DENSITY): List<Pair<Int, Int>> {
        val bg = bitmap.getColor(WIDTH * DENSITY / 2, (CROP - 2) * DENSITY)
        // 구분선은 줄 오른쪽 끝(⋮ 버튼 너머)까지 이어진다 — 그 자리에 잉크가 있는 y는 구분선
        val rows = ys.filter { y -> bitmap.getColor(WIDTH * DENSITY - 4, y) == bg }
        return rows.flatMap { y -> xs.filter { x -> bitmap.getColor(x, y) != bg }.map { x -> x to y } }
    }

    @Test
    fun marksAreSmallAndTitlesStartNearTheEdge() {
        val bitmap = Bitmap.makeFromImage(render(dark = false))
        // 표시 칸(제목 앞, x < 28dp): 픽셀은 12~24dp 사이 작은 표시뿐
        val marks = inked(bitmap, 0 until 28 * DENSITY)
        assertTrue(marks.isNotEmpty(), "표시가 그려진다")
        assertTrue(marks.all { (x, _) -> x in 12 * DENSITY..24 * DENSITY }, "표시는 12~24dp 칸 안: ${marks.minOf { it.first }}..${marks.maxOf { it.first }}")
        // 표시는 세 개(⚠ · 진행 중 점 · 새 답 점), 각 12dp 이하 — 끝남 줄에는 없다
        val bands = markBands(bitmap)
        assertEquals(3, bands.size, "표시 셋(끝남 줄은 비어 있음): $bands")
        assertTrue(bands.all { it.last - it.first <= 12 * DENSITY }, "표시 높이 12dp 이하: $bands")
        // 제목 글은 28~34dp에서 시작한다(아이콘 칸일 때 52dp)
        val text = inked(bitmap, 28 * DENSITY until 80 * DENSITY)
        val start = text.minOf { it.first } / DENSITY
        assertTrue(start in 28..34, "제목 시작 ${start}dp")
    }

    @Test
    fun framesForReport() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR") ?: return
        File(dir, "png").mkdirs()
        for (dark in listOf(false, true)) {
            File(dir, "png/list-mark.${if (dark) "dark.phone" else "phone"}.png")
                .writeBytes(render(dark).encodeToData(EncodedImageFormat.PNG)!!.bytes)
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 480
        const val DENSITY = 2
        const val TOP = 72 // 상단 바 아래
        const val CROP = 420
    }
}
