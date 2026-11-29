package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 노드 grid(렌더러 43, UX-351 — 결정 UP-357): 열 수 · 목록 항목으로 펴기 · 같은 줄 높이 맞춤. */
class GridTest {
    private fun obj(s: String): JsonObject = Json.parseToJsonElement(s).jsonObject

    /** 칸 폭(창의 본문 칸) → 화면 좌우 여백 16dp씩을 뺀 폭의 열 수. */
    private fun columnsFor(pane: Int) = gridColumns((pane - 32).dp)

    @Test
    fun columnsByPaneWidth() {
        // 폰 360 · 1100dp 창의 본문 840 · 1600 창의 본문 1340 · 아주 넓은 2000 (UX-351 확인 방법)
        assertEquals(listOf(1, 2, 3, 3), listOf(360, 840, 1340, 2000).map(::columnsFor))
        // 경계: 열 둘 = 340 + 12 + 340 = 692dp부터
        assertEquals(1, gridColumns(691.dp))
        assertEquals(2, gridColumns(692.dp))
        // 서버 값(min_column·max_columns)을 따른다
        assertEquals(2, obj("""{"type":"grid","min_column":340,"max_columns":2}""").gridColumnsAt(1308.dp))
        assertEquals(1, obj("""{"type":"grid","max_columns":0}""").gridColumnsAt(1308.dp))
    }

    private val screenBody = listOf(
        obj("""{"type":"row","key":"head","children":[]}"""),
        obj("""{"type":"grid","key":"grid-1-big","min_column":340,"max_columns":3,"children":[""" +
            (1..5).joinToString(",") { """{"type":"card","key":"news-$it","children":[]}""" } + "]}"),
        obj("""{"type":"load_more","key":"more"}"""),
    )

    @Test
    fun oneColumnIsSameAsFlatCards() {
        val keys = bodyKeys(screenBody)
        val phone = bodyEntries(screenBody, keys, SearchFilter(), spread = true, width = 328.dp)
        // 폰: 카드마다 한 항목, key도 평평하게 보낼 때와 같다(옛 앱 화면과 같은 자리·움직임)
        assertEquals(listOf("head", "news-1", "news-2", "news-3", "news-4", "news-5", "more"), phone.map { it.key })
        assertTrue(phone.all { it.cells == null && !it.joined && !it.edge })
        assertEquals(listOf("card"), phone.slice(1..5).map { it.node["type"].toString().trim('"') }.distinct())
    }

    @Test
    fun wideSplitsIntoRows() {
        val keys = bodyKeys(screenBody)
        val wide = bodyEntries(screenBody, keys, SearchFilter(), spread = true, width = 1308.dp)
        assertEquals(4, wide.size)  // 머리 · 3장 줄 · 2장 줄(남은 칸은 비움) · 더 보기
        assertEquals(listOf(3, 2), wide.slice(1..2).map { it.cells!!.size })
        assertEquals(listOf("news-1", "news-2", "news-3"), wide[1].cellKeys)
        assertTrue(wide.slice(1..2).all { it.columns == 3 && it.moves })
        assertNull(wide[0].cells)
        // 폭을 모르면(대화 화면 등) grid는 한 덩이 — UiGrid가 스스로 잰다
        assertEquals(3, bodyEntries(screenBody, keys, SearchFilter(), spread = true).size)
    }

    @Test
    fun rowCardsShareTallestHeight() {
        // 글이 한 줄인 카드와 다섯 줄인 카드를 한 줄에 놓으면 둘 다 높은 쪽 높이다(나란한 칸 높이가 어긋나면 고장처럼 보인다)
        val short = obj("""{"type":"card","children":[{"type":"text","text":"짧음"},{"type":"text","text":"아랫줄"}]}""")
        val tall = obj("""{"type":"card","children":[{"type":"text","text":"하나\n둘\n셋\n넷\n다섯"},{"type":"text","text":"아랫줄"}]}""")
        val heights = IntArray(2)
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onCommands = {}, onEdit = { _, _ -> })
        val scene = ImageComposeScene(900 * 2, 600 * 2, Density(2f)) {
            MoonletTheme(ThemeMode.LIGHT) {
                Box(Modifier.width(808.dp)) {
                    GridRow(listOf(short, tall), listOf("a", "b"), columns = 3) { cell ->
                        val i = if (cell === short) 0 else 1
                        Box(Modifier.onSizeChanged { heights[i] = it.height }) { UiNode(cell, scope) }
                    }
                }
            }
        }
        try {
            repeat(3) { scene.render(it * 16_000_000L) }
        } finally {
            scene.close()
        }
        assertTrue(heights[1] > 0)
        assertEquals(heights[1], heights[0])
    }
}
