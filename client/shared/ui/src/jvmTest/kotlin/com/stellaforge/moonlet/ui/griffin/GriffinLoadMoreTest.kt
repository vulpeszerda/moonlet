package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject

/**
 * 네이티브 그리핀 대화의 [이전 보기](LEADER-704) — SDUI LoadMoreScrollTest와 같은 약속(LEADER-612·628):
 * 처음 열 때는 부르지 않고, 위로 올려 그 줄이 보이면 한 쪽 더 받고, 위에 옛 대화가 붙어도 보던 줄이 같은 자리에 있다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinLoadMoreTest {
    // 서버(cc_view)처럼 쪽 첫머리에 시각 구분선 time:<첫 번호> — 옛 대화가 붙으면 사라지는 경계 줄(LEADER-628)
    private fun page(from: Int, pages: Int) = GriffinView(
        id = 3, title = "세션", more = true, pages = pages,
        items = listOf(ChatItem("time:$from", "time", label = "오늘 오후 3:00")) +
            (from..60).map { ChatItem("ev:$it", "line", text = "$it. 앞서 한 이야기의 한 줄이에요. 길게 이어지는 대화를 흉내 내요.") },
    )

    /** 1쪽은 바로, 2쪽은 [older]가 채워질 때 준다(받는 동안을 흉내). */
    private class Repo(val first: GriffinView) : GriffinRepository {
        val asked = mutableListOf<Int>()
        val older = CompletableDeferred<GriffinView>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView {
            asked += pages
            return if (pages == 1) first else older.await()
        }
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
    }

    @Test
    fun scrollingUpLoadsOlderWithoutJumping() {
        val repo = Repo(page(31, 1))
        val session = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        runBlocking { session.load() }
        val state = LazyListState()
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        GriffinSessionScreen(session, emptyFlow(), state, "", onBack = {}, onOpen = { _, _ -> }, onOpenUrl = {}, onLeave = {},
                            live = false)
                    }
                }
            }
        }
        var t = 0L
        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun visible() = state.layoutInfo.visibleItemsInfo.associate { it.key to it.offset }
        try {
            frames()
            assertEquals(listOf(1), repo.asked, "처음 열 때(맨 아래부터)는 옛 대화를 부르지 않는다")
            assertTrue(MORE !in visible(), "대화는 맨 아래부터 열린다")
            // 휠로 맨 위까지 올린다 → [이전 보기] 줄이 보이면 부른다
            val mid = Offset(WIDTH * DENSITY / 2f, HEIGHT * DENSITY / 3f)
            scene.sendPointerEvent(PointerEventType.Move, mid)
            repeat(60) {
                if (2 !in repo.asked) scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, -10f))
                frames(4)
            }
            assertEquals(listOf(1, 2), repo.asked)
            frames()
            val before = visible()
            val reading = before.keys.filterIsInstance<String>().first { it.startsWith("ev:") }
            // 응답: 위에 옛 대화 30줄이 붙은 같은 대화(pages=2). 경계 줄 time:31은 사라진다
            repo.older.complete(page(1, 2))
            frames(60)
            val after = visible()
            assertEquals(before[reading], after[reading], "보던 줄($reading)이 같은 자리에 — 위에 붙은 줄이 밀어내지 않는다: $before → $after")
            assertTrue("ev:60" !in after, "맨 아래로 끌려 내려가지 않는다")
        } finally {
            scene.close()
        }
    }

    private companion object {
        const val MORE = "#more"
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
    }
}
