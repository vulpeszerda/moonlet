package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 화면 search(렌더러 15, DV-570): 그리핀 세션 목록 왼쪽 아래 거르기와 오른쪽 아래 [+ 새 세션]. */
@OptIn(ExperimentalComposeUiApi::class)
class ScreenSearchTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버 cc.py repo_sessions가 내려 주는 모양(줄여서): 머리글 · 세션 카드(줄마다 filter) · 보관함 줄 · fab · search
    private val screen: UiScreen = json.decodeFromString(
        """
        {"route": "admin.cc/repo", "title": "moonlet", "search": {"placeholder": "세션 필터링", "action": "search"},
         "fab": {"type": "button", "label": "새 세션", "action": {"type": "navigate", "route": "admin.cc/new", "params": {"r": "1"}}},
         "body": [
          {"type": "section", "title": "열린 세션"},
          {"type": "card", "padding": "none", "spacing": "none", "children": [
            {"type": "list_item", "headline": "체크리스트 정렬이 이상해, 고쳐 줘", "filter": "체크리스트 정렬이 이상해, 고쳐 줘 moonlet fix/sort opus", "search_key": "3",
             "action": {"type": "navigate", "route": "admin.cc/session", "params": {"s": "3"}}},
            {"type": "list_item", "headline": "README 첫 줄 읽어 줘", "filter": "README 첫 줄 읽어 줘 moonlet", "search_key": "2",
             "action": {"type": "navigate", "route": "admin.cc/session", "params": {"s": "2"}}}]},
          {"type": "card", "padding": "none", "spacing": "none", "children": [
            {"type": "list_item", "headline": "보관함", "action": {"type": "navigate", "route": "admin.cc/archive", "params": {"r": "1"}}}]}
         ]}
        """,
    )

    @Test
    fun filterMatchesAllWordsIgnoringCase() {
        val row = screen.body[1].objects("children")[0]
        fun f(q: String) = SearchFilter(filterWords(q))
        assertEquals(false, row.filterMatch(f("readme")))  // 다른 줄의 말
        assertEquals(true, row.filterMatch(f("  Fix/SORT  opus ")))  // 브랜치·모델, 대소문자·여백 무시
        assertEquals(false, row.filterMatch(f("체크리스트 readme")))  // 낱말은 모두 들어 있어야
        assertNull(screen.body[2].objects("children")[0].filterMatch(f("보관")))  // filter 없는 줄은 거르기 대상이 아님
        // 본문 덩이: 맞는 줄을 품은 카드만 남고, 머리글·보관함 줄(filter 없음)은 거르는 동안 숨는다
        assertEquals(listOf(false, true, false), screen.body.map { it.keepsFor(f("readme")) })
        assertTrue(filterWords("").isEmpty())
    }

    @Test
    fun serverHitsKeepRowsFoundInConversation() {
        // 렌더러 16(DV-577): 제목에 없는 "가이드"도 서버가 대화에서 찾은 세션(search_key 2)이면 남는다
        val hits = SearchFilter(filterWords("가이드"), mapOf("2" to "…첫 줄은 ‘# Moonlet — 작업 가이드’예요"))
        assertEquals(listOf(false, true, false), screen.body.map { it.keepsFor(hits) })
        assertEquals(false, screen.body[1].objects("children")[0].filterMatch(hits))
        assertEquals("…첫 줄은 ‘# Moonlet — 작업 가이드’예요", screen.body[1].objects("children")[1].searchSnippet(hits))
    }

    @Test
    fun hitsCarryOverOnlyWhileTypingMore() {
        val state = ScreenSearchState(open = true, query = "가이", hits = SearchHits(listOf("가이"), mapOf("2" to "가이드")))
        assertEquals(mapOf("2" to "가이드"), state.filter.hits)
        state.query = "가이드"  // 더 써 넣는 중: 새 결과가 올 때까지 앞 결과(줄기만 한다)
        assertEquals(mapOf("2" to "가이드"), state.filter.hits)
        state.query = "정렬"  // 다른 말: 앞 결과는 버리고 filter로만
        assertEquals(emptyMap(), state.filter.hits)
        state.close()
        assertNull(state.hits)
    }

    @Test
    fun highlightMarksEveryWordIgnoringCase() {
        val style = androidx.compose.ui.text.SpanStyle(fontWeight = androidx.compose.ui.text.font.FontWeight.Bold)
        val text = highlightWords("README와 readme 가이드", listOf("readme", "가이드"), style)
        assertEquals(listOf(0 to 6, 8 to 14, 15 to 18), text.spanStyles.map { it.start to it.end })
    }

    @Test
    fun typingAsksServerAfterPauseAndShowsFoundSession() {
        // 입력을 멈추면 서버에 묻고(DV-577), 대화에서 찾은 README 세션만 남는다 — 맨 윗줄을 누르면 s=2
        val asked = mutableListOf<Pair<String, String>>()
        val ran = run(ScreenSearchState(open = true, query = "가이드"), find = { action, q ->
            asked += action to q
            mapOf("2" to "…첫 줄은 ‘# Moonlet — 작업 가이드’예요")
        }) { scene ->
            Thread.sleep(SEARCH_DELAY_MS + 200)
            frames(scene, 400, 800)
            tap(scene, Offset(100f, 120f), start = 800)
        }
        assertEquals(listOf("search" to "가이드"), asked)
        assertEquals(listOf("navigate:admin.cc/session:2"), ran)
    }

    @Test
    fun searchButtonOpensAndCloseClears() {
        val state = ScreenSearchState()
        run(state) { scene ->
            tap(scene, Offset(EDGE + 28f, H - BOTTOM - 28f))  // 왼쪽 아래 둥근 돋보기(56dp)
            assertTrue(state.open)
            state.query = "readme"
            frames(scene, 500, 800)
            tap(scene, Offset(W - EDGE - 28f, H - 8f - 28f), start = 900)  // 열린 칸 오른쪽 [X]
            assertFalse(state.open)
            assertEquals("", state.query)
        }
    }

    @Test
    fun filteredListShowsOnlyMatchingSessions() {
        // "readme"로 거르면 맨 윗줄이 README 세션(s=2)이다 — 머리글·첫 세션·보관함은 그리지 않는다
        val ran = run(ScreenSearchState(open = true, query = "readme")) { tap(it, Offset(100f, 120f)) }
        assertEquals(listOf("navigate:admin.cc/session:2"), ran)
    }

    @Test
    fun filteredListGroupDrawsNoDividersForHiddenRows() {
        // DV-656: 전폭 목록(list_group)은 줄 앞에 구분선을 긋는다. 숨은 줄 몫의 선이 쌓이면 회색 띠가 됐다 —
        // 앞에 3줄·뒤에 20줄이 걸러진 목록은 맞은 두 줄만 있는 목록과 높이가 같아야 한다
        fun item(i: Int, name: String) = """{"type": "list_item", "headline": "$name $i", "filter": "$name $i"}"""
        fun group(items: List<String>) = json.decodeFromString<JsonObject>(
            """{"type": "card", "variant": "list", "children": [${items.joinToString(",")}]}""",
        )
        val mixed = group((1..3).map { item(it, "세션") } + (1..2).map { item(it, "디바이스") } + (4..23).map { item(it, "세션") })
        val only = group((1..2).map { item(it, "디바이스") })
        assertEquals(height(only, SearchFilter()), height(mixed, SearchFilter(filterWords("디바이"))))
    }

    private fun height(node: JsonObject,filter: SearchFilter): Int {
        var h = -1
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onEdit = { _, _ -> }, onCommands = {})
        val scene = ImageComposeScene(W.toInt(), 4000, Density(1f)) {
            MoonletTheme {
                CompositionLocalProvider(LocalSearchFilter provides filter) {
                    Box(Modifier.onSizeChanged { h = it.height }) {
                        UiNode(node, scope)
                    }
                }
            }
        }
        try { frames(scene, 0, 100) } finally { scene.close() }
        return h
    }

    @Test
    fun fabOpensNewSessionAndHidesWhileSearching() {
        assertEquals(listOf("navigate:admin.cc/new:"), run(ScreenSearchState()) { tap(it, Offset(W - EDGE - 40f, H - BOTTOM - 28f)) })
        // 거르는 동안 [+ 새 세션]은 치운다 — 같은 자리는 [X](닫기)라 눌러도 새 세션이 열리지 않는다
        assertEquals(emptyList(), run(ScreenSearchState(open = true)) { tap(it, Offset(W - EDGE - 28f, H - 8f - 28f)) })
    }

    private fun run(
        search: ScreenSearchState,
        find: (suspend (String, String) -> Map<String, String>?)? = null,
        act: (ImageComposeScene) -> Unit,
    ): List<String> {
        val ran = mutableListOf<String>()
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onEdit = { _, _ -> }, search = find,
            onCommands = { cmds ->
                cmds.forEach { c ->
                    ran += c["type"]!!.jsonPrimitive.content + ":" + c["route"]!!.jsonPrimitive.content + ":" +
                        (c["params"]?.jsonObject?.get("s")?.jsonPrimitive?.content ?: "")
                }
            })
        val scene = ImageComposeScene(W.toInt(), H.toInt(), Density(1f)) {
            MoonletTheme {
                ServerScreenContent(screen, "moonlet", scope, LazyListState(), loading = false, error = null, onBack = null, search = search)
            }
        }
        try {
            frames(scene, 0, 400)
            act(scene)
        } finally {
            scene.close()
        }
        return ran
    }

    private fun frames(scene: ImageComposeScene, fromMs: Long, toMs: Long) {
        var t = fromMs
        while (t < toMs) { t += 16; scene.render(t * 1_000_000L) }
    }

    private fun tap(scene: ImageComposeScene, at: Offset, start: Long = 400) {
        scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = start)
        scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = start + 10)
        scene.render((start + 30) * 1_000_000L)
        scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = start + 60)
        frames(scene, start + 60, start + 400)
    }

    private companion object {
        const val W = 360f
        const val H = 640f
        const val BOTTOM = 16f  // Space.LG — 떠 있는 버튼 아래 여백(탭 바 없음)
        const val EDGE = 20f  // 화면 옆 여백
    }
}
