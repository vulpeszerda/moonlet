package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.jsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 전폭 목록 줄 key(UX-161, LEADER-779 2단계): 다시 받아도 key가 같은 줄은 그대로, 새 줄은 펼쳐지며 나타나고, 빠진 줄은 접히며 사라진다.
 * key가 없는 옛 서버 응답은 예전처럼 순서대로 한 번에 그린다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class ListGroupKeyTest {
    private val json = Json { ignoreUnknownKeys = true }

    private fun obj(s: String) = json.parseToJsonElement(s).jsonObject

    @Test
    fun rowKeysUseKeyThenIdAndNumberTheRest() {
        val rows = listOf("""{"key":"s:1"}""", """{"id":"x"}""", """{}""", """{"key":"s:1"}""", """{"key":"#3"}""").map(::obj)
        assertEquals(listOf("s:1", "x", "#2", "#3", "#4"), rowKeys(rows), "없거나 겹치거나 #으로 시작하면 번호")
    }

    /** 줄마다 높이 40dp, 줄이 처음 생길 때 [made]를 센다(같은 key면 다시 만들지 않는다), 사라지면 [gone]. */
    private class Rows {
        var keys by mutableStateOf(listOf("a", "b", "c"))
        val made = mutableMapOf<String, Int>()
        val gone = mutableListOf<String>()
        var height = 0
    }

    private fun scene(r: Rows, keyed: Boolean) = ImageComposeScene(360, 640, Density(1f)) {
        MoonletTheme(ThemeMode.LIGHT, 1f) {
            ListGroup(r.keys.map { k ->
                k to @Composable {
                    remember { r.made[k] = (r.made[k] ?: 0) + 1 }
                    DisposableEffect(Unit) { onDispose { r.gone += k } }
                    Text(k, Modifier.height(40.dp))
                }
            }, Modifier.onSizeChanged { r.height = it.height }, keyed = keyed)
        }
    }

    @Test
    fun keyedRowsStayNewRowGrowsInRemovedRowShrinksOut() {
        val r = Rows()
        val s = scene(r, keyed = true)
        var t = 0L
        fun frames(n: Int) = repeat(n) { s.render(t); t += 16_000_000L }
        try {
            frames(2)
            val three = r.height
            assertTrue(three >= 120, "처음 그릴 때는 펼친 채(움직이지 않음): $three")
            r.keys = listOf("x", "a", "b", "c")
            frames(2)
            assertTrue(r.height in (three + 1) until three + 40, "새 줄은 펼쳐지는 중: ${r.height}")
            frames(60)
            val four = r.height
            assertTrue(four >= three + 40, "다 펼침: $four")
            assertEquals(mapOf("a" to 1, "b" to 1, "c" to 1, "x" to 1), r.made, "위에 줄이 끼어도 옛 줄은 다시 만들지 않는다")
            r.keys = listOf("x", "a", "c")
            frames(5) // 접힘 목표는 그린 뒤에 바뀌어 한 프레임 늦게 시작한다
            assertTrue(r.height in (three + 1) until four, "빠진 줄은 접히는 중(옛 자리에 남아 있다): ${r.height}")
            assertTrue("b" !in r.gone)
            frames(60)
            assertEquals(three, r.height, "다 접히면 줄 셋 높이")
            assertEquals(listOf("b"), r.gone, "접힌 줄만 사라진다")
            r.keys = listOf("b", "x", "a", "c")
            frames(60)
            assertEquals(2, r.made["b"], "다시 온 줄은 새로 만든다")
            assertEquals(four, r.height)
        } finally {
            s.close()
        }
    }

    @Test
    fun unkeyedRowsRedrawAtOnceLikeBefore() {
        val r = Rows()
        val s = scene(r, keyed = false)
        try {
            s.render(0)
            val three = r.height
            r.keys = listOf("x", "a", "b", "c")
            s.render(16_000_000L)
            assertTrue(r.height >= three + 40, "key가 없으면(옛 서버) 움직임 없이 바로: ${r.height}")
        } finally {
            s.close()
        }
    }

    /**
     * tf 메뉴 묶음 카드(DV-934 — 서버 tf._group: column 안에 줄과 divider를 번갈아, 줄 key `asks/<티켓>`·선 key `<줄>:line`).
     * key가 있으면 더한 줄(과 그 위 선)만 펼쳐지고 빠진 줄은 접히며, 남은 줄은 다시 만들지 않는다. key가 없으면 예전처럼 한 번에.
     * card(variant 기본, tf 홈 카드)도 같은 규칙이다.
     */
    @Test
    fun serverColumnAndCardAnimateOnlyChangedKeyedChildren() {
        fun row(id: String, keyed: Boolean) =
            """{"type":"row","padding":["md","md"],"width":"fill","children":[{"type":"text","text":"티켓 $id"}]${if (keyed) ""","key":"asks/$id"""" else ""}}"""
        fun line(id: String, keyed: Boolean) =
            """{"type":"divider","color":"line","padding":["none","md"]${if (keyed) ""","key":"asks/$id:line"""" else ""}}"""
        fun kids(ids: List<String>, keyed: Boolean) = ids.mapIndexed { i, id -> (if (i > 0) line(id, keyed) + "," else "") + row(id, keyed) }.joinToString(",")
        fun screen(type: String, ids: List<String>, keyed: Boolean) = json.decodeFromString<UiScreen>(
            """{"route":"tf/node","title":"tf","body":[{"type":"$type","spacing":"none","bg":"surface","radius":"lg","width":"fill",
               "key":"asks","children":[${kids(ids, keyed)}]}]}""")
        for (type in listOf("column", "card")) for (keyed in listOf(true, false)) {
            var shown by mutableStateOf(screen(type, listOf("A", "B"), keyed))
            val list = LazyListState()
            val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
            val s = ImageComposeScene(360, 640, Density(1f)) {
                MoonletTheme(ThemeMode.LIGHT, 1f) {
                    CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                        Surface(Modifier.fillMaxSize()) { ServerScreenContent(shown, shown.title, scope, list, loading = false, error = null, onBack = {}) }
                    }
                }
            }
            var t = 0L
            fun frames(n: Int) = repeat(n) { s.render(t); t += 16_000_000L }
            fun height() = list.layoutInfo.visibleItemsInfo.first { it.key == "asks" }.size
            val what = "$type keyed=$keyed"
            try {
                frames(5)
                val two = height()
                shown = screen(type, listOf("A", "B", "C"), keyed) // 새 결정 요청이 왔다(다시 받기)
                frames(2)
                val grow = height()
                frames(60)
                val three = height()
                assertTrue(three > two, "$what 줄 셋: $two → $three")
                if (keyed) assertTrue(grow in (two + 1) until three, "$what 새 줄만 펼쳐지며 나타난다: $two → $grow → $three")
                else assertEquals(three, grow, "$what key가 없으면 예전처럼 한 번에")
                shown = screen(type, listOf("A", "C"), keyed) // B를 확인해 빠졌다
                frames(5)
                val shrink = height()
                frames(60)
                assertEquals(two, height(), "$what 다시 줄 둘")
                if (keyed) assertTrue(shrink in (two + 1) until three, "$what 빠진 줄은 접히며 사라진다: $three → $shrink → $two")
            } finally {
                s.close()
            }
        }
    }

    /** 실제 SDUI 화면(그리핀 세션 목록과 같은 list_group, 서버 cc.session_row처럼 줄 key가 있음/없음) — 목록 항목 높이를 본다. */
    @Test
    fun serverListGroupAnimatesOnlyWhenRowsHaveKeys() {
        fun row(id: Int, keyed: Boolean) =
            """{"type":"list_item","headline":"세션 $id","supporting":"방금"${if (keyed) ""","key":"s:$id"""" else ""}}"""
        fun screen(ids: List<Int>, keyed: Boolean) = json.decodeFromString<UiScreen>(
            """{"route":"admin.cc/repo","params":{"r":"1"},"title":"moonlet","body":[{"type":"card","variant":"list","padding":"none",
               "spacing":"none","key":"open","children":[${ids.joinToString(",") { row(it, keyed) }}]}]}""")
        for (keyed in listOf(true, false)) {
            var shown by mutableStateOf(screen(listOf(1, 2, 3), keyed))
            val list = LazyListState()
            val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
            val s = ImageComposeScene(360, 640, Density(1f)) {
                MoonletTheme(ThemeMode.LIGHT, 1f) {
                    CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                        Surface(Modifier.fillMaxSize()) { ServerScreenContent(shown, shown.title, scope, list, loading = false, error = null, onBack = {}) }
                    }
                }
            }
            var t = 0L
            fun frames(n: Int) = repeat(n) { s.render(t); t += 16_000_000L }
            fun height() = list.layoutInfo.visibleItemsInfo.first { it.key == "open" }.size
            try {
                frames(5)
                val three = height()
                shown = screen(listOf(4, 1, 2, 3), keyed) // 새 세션이 맨 위에(다시 받기)
                frames(2)
                val mid = height()
                frames(60)
                val four = height()
                assertTrue(four > three, "줄 넷: $three → $four")
                if (keyed) assertTrue(mid in (three + 1) until four, "key가 있으면 새 줄이 펼쳐지며 나타난다: $three → $mid → $four")
                else assertEquals(four, mid, "key가 없으면 예전처럼 한 번에")
            } finally {
                s.close()
            }
        }
    }
}
