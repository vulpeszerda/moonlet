package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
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
        {"route": "admin.cc/repo", "title": "moonlet", "search": {"placeholder": "세션 필터링"},
         "fab": {"type": "button", "label": "새 세션", "action": {"type": "navigate", "route": "admin.cc/new", "params": {"r": "1"}}},
         "body": [
          {"type": "section", "title": "열린 세션"},
          {"type": "card", "padding": "none", "spacing": "none", "children": [
            {"type": "list_item", "headline": "체크리스트 정렬이 이상해, 고쳐 줘", "filter": "체크리스트 정렬이 이상해, 고쳐 줘 moonlet fix/sort opus",
             "action": {"type": "navigate", "route": "admin.cc/session", "params": {"s": "3"}}},
            {"type": "list_item", "headline": "README 첫 줄 읽어 줘", "filter": "README 첫 줄 읽어 줘 moonlet",
             "action": {"type": "navigate", "route": "admin.cc/session", "params": {"s": "2"}}}]},
          {"type": "card", "padding": "none", "spacing": "none", "children": [
            {"type": "list_item", "headline": "보관함", "action": {"type": "navigate", "route": "admin.cc/archive", "params": {"r": "1"}}}]}
         ]}
        """,
    )

    @Test
    fun filterMatchesAllWordsIgnoringCase() {
        val row = screen.body[1].objects("children")[0]
        assertEquals(false, row.filterMatch(filterWords("readme")))  // 다른 줄의 말
        assertEquals(true, row.filterMatch(filterWords("  Fix/SORT  opus ")))  // 브랜치·모델, 대소문자·여백 무시
        assertEquals(false, row.filterMatch(filterWords("체크리스트 readme")))  // 낱말은 모두 들어 있어야
        assertNull(screen.body[2].objects("children")[0].filterMatch(filterWords("보관")))  // filter 없는 줄은 거르기 대상이 아님
        // 본문 덩이: 맞는 줄을 품은 카드만 남고, 머리글·보관함 줄(filter 없음)은 거르는 동안 숨는다
        assertEquals(listOf(false, true, false), screen.body.map { it.keepsFor(filterWords("readme")) })
        assertTrue(filterWords("").isEmpty())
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
    fun fabOpensNewSessionAndHidesWhileSearching() {
        assertEquals(listOf("navigate:admin.cc/new:"), run(ScreenSearchState()) { tap(it, Offset(W - EDGE - 40f, H - BOTTOM - 28f)) })
        // 거르는 동안 [+ 새 세션]은 치운다 — 같은 자리는 [X](닫기)라 눌러도 새 세션이 열리지 않는다
        assertEquals(emptyList(), run(ScreenSearchState(open = true)) { tap(it, Offset(W - EDGE - 28f, H - 8f - 28f)) })
    }

    private fun run(search: ScreenSearchState, act: (ImageComposeScene) -> Unit): List<String> {
        val ran = mutableListOf<String>()
        val scope = RenderScope(baseUrl = "", form = mutableStateMapOf(), onEdit = { _, _ -> },
            onCommands = { cmds ->
                cmds.forEach { c ->
                    ran += c["type"]!!.jsonPrimitive.content + ":" + c["route"]!!.jsonPrimitive.content + ":" +
                        (c["params"]?.jsonObject?.get("s")?.jsonPrimitive?.content ?: "")
                }
            })
        val scene = ImageComposeScene(W.toInt(), H.toInt(), Density(1f)) {
            MoonletTheme {
                ServerScreenContent(screen, "moonlet", scope, LazyListState(), loading = false, error = null, onRefresh = {}, onBack = null, search = search)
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
