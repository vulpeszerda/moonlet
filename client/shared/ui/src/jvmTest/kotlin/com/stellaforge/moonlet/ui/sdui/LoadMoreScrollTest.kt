package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.ui.UiScreen
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 그리핀 대화 [이전 보기] = load_more(렌더러 21, 집주인 지적 LEADER-612): 위로 올려 그 줄이 보이면 같은 화면 안에서 이어 받고,
 * 위에 옛 대화가 붙어도 보던 줄이 같은 자리에 있다(stick_bottom이 맨 아래로 끌어내리지 않는다). 처음 열 때는 부르지 않는다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class LoadMoreScrollTest {
    private val json = Json { ignoreUnknownKeys = true }

    // 서버(cc.chat)처럼 페이지 첫머리에 시각 구분선 time:<첫 번호> — 옛 대화가 붙으면 사라지는 경계 줄(LEADER-628)
    private fun session(from: Int, pages: Int) = json.decodeFromString<UiScreen>(
        """{"route":"admin.cc/session","params":{"s":"3","pages":"$pages"},"title":"세션","stick_bottom":true,
           "body":[{"type":"load_more","key":"more","params":{"pages":"${pages + 1}"},"label":"이전 보기","fallback":{"type":"button","label":"이전 보기"}},
           {"type":"text","text":"오늘 오후 3:00","key":"time:$from"},
           ${(from..60).joinToString(",") { """{"type":"text","text":"$it. 앞서 한 이야기의 한 줄이에요. 길게 이어지는 대화를 흉내 내요.","key":"ev:$it"}""" }}],
           "composer":{"id":"msg","style":"card","send":{"type":"call","name":"send","args":{}},"placeholder":"메시지를 적어요"}}""",
    )

    private class Run(val scene: ImageComposeScene, val state: LazyListState) {
        var t = 0L
        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun visible() = state.layoutInfo.visibleItemsInfo.associate { it.key to it.offset }
    }

    private fun scene(first: UiScreen, onLoad: (JsonObject, (UiScreen) -> Unit) -> Unit): Run {
        var shown by mutableStateOf(first)
        // 앱(ServerScreenViewModel.loadMore)처럼 받는 동안 그 load_more key, 화면이 오면 null
        var loading by mutableStateOf<String?>(null)
        val state = LazyListState()
        val scope = RenderScope(
            baseUrl = "", form = mutableStateMapOf<String, JsonElement>(), onCommands = {}, onEdit = { _, _ -> },
            loadMore = { node ->
                loading = node.str("key")
                onLoad(node) { shown = it; loading = null }
            },
            moreLoading = { loading },
        )
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        ServerScreenContent(shown, shown.title, scope, state, loading = false, error = null, onBack = {})
                    }
                }
            }
        }
        return Run(scene, state)
    }

    @Test
    fun scrollingUpLoadsOlderWithoutJumping() {
        val loads = mutableListOf<JsonObject>()
        var swap: ((UiScreen) -> Unit)? = null
        val run = scene(session(31, 1)) { node, show -> loads += node; swap = show }
        try {
            run.frames()
            assertEquals(0, loads.size, "처음 열 때(맨 아래부터)는 부르지 않는다")
            assertTrue("more" !in run.visible(), "대화는 맨 아래부터 열린다")
            // 사람이 휠로 맨 위까지 올린다 → [이전 보기] 줄이 보이면 부른다
            val mid = Offset(WIDTH * DENSITY / 2f, HEIGHT * DENSITY / 3f)
            run.scene.sendPointerEvent(PointerEventType.Move, mid)
            repeat(60) {
                if (loads.isEmpty()) run.scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, -10f))
                run.frames(4)
            }
            assertEquals(1, loads.size)
            assertEquals("more", loads[0]["key"]!!.let { (it as kotlinx.serialization.json.JsonPrimitive).content })
            run.frames()
            val before = run.visible()
            val reading = before.keys.filterIsInstance<String>().first { it.startsWith("ev:") }
            // 응답: 위에 옛 대화 30줄이 붙은 같은 화면(params pages=2)
            swap!!(session(1, 2))
            run.frames(60)
            val after = run.visible()
            assertEquals(before[reading], after[reading], "보던 줄($reading)이 같은 자리에 — 위에 붙은 줄이 밀어내지 않는다: $before → $after")
            assertTrue("ev:60" !in after, "맨 아래로 끌려 내려가지 않는다")
        } finally {
            run.scene.close()
        }
    }

    @Test
    fun shortConversationLoadsOnTapOnly() {
        val loads = mutableListOf<JsonObject>()
        var swap: ((UiScreen) -> Unit)? = null
        val run = scene(session(58, 1)) { node, show -> loads += node; swap = show }
        try {
            run.frames()
            assertEquals(0, loads.size, "한 화면에 다 보여도 저절로 부르지 않는다")
            // 목록은 상단 바 아래에서 시작한다 — 버튼(가운데) 자리를 위에서부터 4dp씩 눌러 찾는다(글 줄은 눌러도 아무 일 없다)
            for (y in (0 until 240 step 4)) {
                if (loads.isNotEmpty()) break
                val tap = Offset(WIDTH * DENSITY / 2f, (y * DENSITY).toFloat())
                run.scene.sendPointerEvent(PointerEventType.Move, tap)
                run.scene.sendPointerEvent(PointerEventType.Press, tap)
                run.scene.sendPointerEvent(PointerEventType.Release, tap)
                run.frames(2)
            }
            assertEquals(1, loads.size, "[이전 보기]를 누르면 부른다")
            // 누른 뒤 위에 옛 대화가 붙는다(집주인 지적 LEADER-628): 경계 줄(time:58)은 사라져도 보던 대화 줄은 모두 그대로 보이고,
            // 새 덩어리 맨 위([이전 보기] 바로 밑)에 남지 않는다. 한 화면에 다 들어가던 대화라 아래로 더 내릴 것이 없어 맨 아래에서 멈춘다
            run.frames()
            val before = run.visible()
            assertTrue("time:58" in before && "ev:58" in before, "경계 줄과 대화 줄이 한 화면에: $before")
            swap!!(session(28, 2))
            run.frames(60)
            val after = run.visible()
            assertTrue("time:58" !in after, "경계 줄은 새 화면에 없다")
            assertTrue(listOf("ev:58", "ev:59", "ev:60").all { it in after }, "누르기 전 보던 줄이 모두 보인다: $before → $after")
            assertTrue("more" !in after, "새 덩어리 맨 위([이전 보기] 바로 밑)에 머물지 않는다: $after")
            run.frames(60)
            assertEquals(1, loads.size, "붙인 뒤 저절로 또 부르지 않는다")
        } finally {
            run.scene.close()
        }
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
    }
}
