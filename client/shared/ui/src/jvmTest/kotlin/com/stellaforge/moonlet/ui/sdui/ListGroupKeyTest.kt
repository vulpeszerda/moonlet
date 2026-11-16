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
/** 맨 아래를 따라가되 맨 위부터 여는 화면 — 목록을 펴지 않는 예전 구조로 그린다(#600). */
private const val STICK_TOP = ""","stick_bottom":true,"start_top":true"""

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

    private fun sessionRow(id: Int, keyed: Boolean) =
        """{"type":"list_item","headline":"세션 $id","supporting":"방금"${if (keyed) ""","key":"s:$id"""" else ""}}"""

    /** 그리핀 세션 목록과 같은 list_group(서버 nodes.list_group, 줄 key는 cc.session_row처럼 있음/없음). */
    private fun sessionScreen(ids: List<Int>, keyed: Boolean, extra: String = "") = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/repo","params":{"r":"1"},"title":"moonlet"$extra,"body":[{"type":"text","text":"안내","key":"head"},
           {"type":"card","variant":"list","padding":"none","spacing":"none","key":"open",
            "children":[${ids.joinToString(",") { sessionRow(it, keyed) }}]}]}""")

    private fun serverScene(shown: () -> UiScreen, list: LazyListState): ImageComposeScene {
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> })
        return ImageComposeScene(360, 640, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    val s = shown()
                    Surface(Modifier.fillMaxSize()) { ServerScreenContent(s, s.title, scope, list, loading = false, error = null, onBack = {}) }
                }
            }
        }
    }

    /** 예전 구조(목록 한 덩이 = 항목 하나 — 맨 아래를 따라가는 화면은 지금도 그렇다)로 그린 목록 높이. */
    private fun wholeHeight(ids: List<Int>, keyed: Boolean): Int {
        val list = LazyListState()
        val s = serverScene({ sessionScreen(ids, keyed, extra = STICK_TOP) }, list)
        try {
            s.render(0)
            return list.layoutInfo.visibleItemsInfo.first { it.key == "open" }.size
        } finally {
            s.close()
        }
    }

    /**
     * 실제 SDUI 화면의 전폭 목록은 줄마다 LazyColumn 항목이다(#600) — 항목 key = 목록 key + 줄 key(UX-161).
     * 위에 새 줄이 끼어도 옛 줄의 항목 key는 그대로라 제자리에 있고, 줄 key가 없으면(옛 서버) 번호 key다.
     */
    @Test
    fun serverListGroupRowsAreLazyItemsKeyedByRow() {
        for (keyed in listOf(true, false)) {
            var shown by mutableStateOf(sessionScreen(listOf(1, 2, 3), keyed))
            val list = LazyListState()
            val s = serverScene({ shown }, list)
            var t = 0L
            fun frames(n: Int) = repeat(n) { s.render(t); t += 16_000_000L }
            fun keys() = list.layoutInfo.visibleItemsInfo.map { (it.key as String).replace('\u001F', '/') }
            try {
                frames(5)
                if (keyed) assertEquals(listOf("head", "open/s:1", "open/s:2", "open/s:3"), keys())
                else assertEquals(listOf("head", "open/#0", "open/#1", "open/#2"), keys())
                // 모양은 예전 한 덩이와 같다: 줄 항목 높이 합 = 한 덩이 높이 + 덩이 사이 간격 12(첫 줄 위에만, 줄 사이는 구분선뿐)
                val rows = list.layoutInfo.visibleItemsInfo.drop(1)
                assertEquals(rows.last().offset + rows.last().size - rows.first().offset, wholeHeight(listOf(1, 2, 3), keyed) + 12, "keyed=$keyed")
                // 펼친 목록은 항목 사이 간격이 없다 — 덩이 사이 간격 12는 첫 줄 항목 안 위쪽에 있다([bodyEntries] gap)
                val head = list.layoutInfo.visibleItemsInfo[0]
                (listOf(head) + rows).zipWithNext().forEach { (a, b) -> assertEquals(a.offset + a.size, b.offset, "항목 사이 간격 없음 keyed=$keyed") }
                shown = sessionScreen(listOf(4, 1, 2, 3), keyed) // 새 세션이 맨 위에(다시 받기)
                frames(60)
                if (keyed) assertEquals(listOf("head", "open/s:4", "open/s:1", "open/s:2", "open/s:3"), keys())
                else assertEquals(4, keys().size - 1)
            } finally {
                s.close()
            }
        }
    }

    /**
     * 수백 줄 목록(#600): 화면 밖 줄은 처음에 그리지 않는다. 예전 구조(목록 한 덩이 = 항목 하나, 맨 아래를 따라가는 화면은 지금도 그렇다)와
     * 첫 그림 시간을 나란히 적는다 — 기계마다 달라 시간은 확인하지 않고, 그린 줄 수만 확인한다.
     */
    @Test
    fun longListGroupComposesOnlyVisibleRows() {
        val ids = (1..300).toList()
        wholeHeight(listOf(1), keyed = true) // 처음 한 번 데워 둔다(시간을 나란히 볼 수 있게)
        val list = LazyListState()
        val spread = serverScene({ sessionScreen(ids, keyed = true) }, list)
        val t0 = System.nanoTime()
        spread.render(0)
        val spreadMs = (System.nanoTime() - t0) / 1_000_000
        try {
            val info = list.layoutInfo
            assertEquals(1 + ids.size, info.totalItemsCount, "줄마다 항목")
            assertTrue(info.visibleItemsInfo.size < 20, "보이는 줄만 그린다: ${info.visibleItemsInfo.size}")
            assertTrue(info.visibleItemsInfo.all { it.size < 200 }, "목록 한 덩이가 아니다")
        } finally {
            spread.close()
        }
        val whole = LazyListState()
        val before = serverScene({ sessionScreen(ids, keyed = true, extra = STICK_TOP) }, whole)
        val t1 = System.nanoTime()
        before.render(0)
        val wholeMs = (System.nanoTime() - t1) / 1_000_000
        try {
            assertTrue(whole.layoutInfo.visibleItemsInfo.any { it.key == "open" && it.size > 300 * 40 }, "한 덩이 구조는 300줄을 다 잰다")
        } finally {
            before.close()
        }
        println("list_group 300줄 첫 그림: 줄마다 항목 ${spreadMs}ms · 한 덩이 ${wholeMs}ms")
    }
}
