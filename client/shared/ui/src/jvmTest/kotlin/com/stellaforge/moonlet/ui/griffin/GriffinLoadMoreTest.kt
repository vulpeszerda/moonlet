package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.TextLink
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
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.Bitmap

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

    /**
     * 보낸 말풍선 안 답 참조를 누르면(LEADER-754) 그 답으로 간다. 아직 안 받은 옛 답이면 [이전 보기]처럼 앞 대화를 받아 찾고(받는 동안 다시 눌러도 겹쳐 부르지 않는다),
     * 그 답 첫 줄이 목록 맨 위로 오고 답 덩어리 뒤가 잠깐 accent_soft로 칠해졌다가 사라진다.
     */
    @Test
    fun tappingAnswerReferenceLoadsOlderAndScrollsThere() {
        val ref = "moonlet://griffin/3?m=9"
        val recent = listOf(ChatItem("ev:31", "user", text = "다음 질문")) +
            (32..58).map { ChatItem("ev:$it", "line", text = "$it. 요즘 이야기의 한 줄이에요. 길게 이어지는 대화를 흉내 내요.") } +
            listOf(ChatItem("copy:59", "copy", text = "요즘 답"), ChatItem("ev:60", "user", text = "왜? 첫 답 앞 열두 글자…", links = listOf(TextLink("첫 답 앞 열두 글자…", ref))))
        val old = listOf(ChatItem("ev:1", "user", text = "첫 질문")) +
            (2..8).map { ChatItem("ev:$it", "line", text = "$it. 첫 답의 한 줄이에요.") } + listOf(ChatItem("copy:9", "copy", text = "첫 답"))
        val repo = Repo(GriffinView(id = 3, title = "세션", more = true, pages = 1, items = recent))
        val session = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        runBlocking { session.load() }
        val state = LazyListState()
        var bg = 0
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                bg = MoonletTheme.colors.bg.toArgb()
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        GriffinSessionScreen(session, emptyFlow(), state, "", onBack = {}, onOpen = { _, _ -> error("같은 대화 참조는 화면을 열지 않는다") },
                            onOpenUrl = { error("브라우저로 가지 않는다") }, onLeave = {}, live = false)
                    }
                }
            }
        }
        var t = 0L
        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun row(key: String) = state.layoutInfo.visibleItemsInfo.first { it.key == key }
        // 줄의 화면 y: 목록은 앱바 아래에서 화면 맨 아래(입력창 밑)까지, 줄 offset은 위 여백 다음부터 센다
        fun screenTop(key: String) = state.layoutInfo.let { HEIGHT * DENSITY - it.viewportSize.height + row(key).offset - it.viewportStartOffset }
        fun tap(at: Offset) {
            // 화면 시계와 같은 시각을 실어야 누르기로 알아본다(GriffinBubbleTest Harness와 같다)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t / 1_000_000L, type = PointerType.Touch)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t / 1_000_000L, type = PointerType.Touch)
            frames(10)
        }
        fun shot(name: String) = java.io.File("build/griffin-bubble").apply { mkdirs() }.resolve("griffin-bubble-$name.png")
            .writeBytes(scene.render(t).encodeToData(org.jetbrains.skia.EncodedImageFormat.PNG)!!.bytes)
        try {
            // 그림용: 입력창 맨 앞 참조 칩(답 [인용]을 누른 것과 같다) + 쓰던 글
            session.text = androidx.compose.ui.text.input.TextFieldValue("이건 왜 그래?")
            session.quote("moonlet://griffin/3?m=59", "요즘 이야기의 한 줄이에요…")
            frames()
            shot("13-reference-before-tap")
            // 말풍선 끝 글자들 = 링크 라벨(말풍선은 오른쪽 정렬)
            val at = Offset(WIDTH * DENSITY - (16 + 12 + 20) * DENSITY.toFloat(), screenTop("ev:60") + (8 + 12) * DENSITY.toFloat())
            tap(at)
            assertEquals(listOf(1, 2), repo.asked, "받은 대화에 없는 답이라 앞 대화를 받는다")
            tap(at)
            assertEquals(listOf(1, 2), repo.asked, "받는 동안 다시 눌러도 겹쳐 부르지 않는다")
            repo.older.complete(GriffinView(id = 3, title = "세션", more = false, pages = 2, items = old + recent))
            frames(20)
            val first = state.layoutInfo.visibleItemsInfo.first { it.index == state.firstVisibleItemIndex }
            assertEquals("ev:2", first.key, "그 답 첫 줄(내 말 다음 줄)이 맨 위")
            shot("14-reference-jumped-flash")
            val y = screenTop("ev:4") + row("ev:4").size / 2
            val painted = Bitmap.makeFromImage(scene.render(t)).getColor(2, y)
            assertTrue(painted != bg, "답 덩어리 뒤를 칠한다")
            frames(100)
            assertEquals(bg, Bitmap.makeFromImage(scene.render(t)).getColor(2, y), "약 1.2초 뒤 사라진다")
        } finally {
            scene.close()
        }
    }

    /**
     * 도구 이벤트가 많아 한 쪽이 몇 줄뿐이면(issue #572) 스크롤하지 않아도 화면이 찰 때까지 앞을 받는다.
     * 서버가 more를 끄면(앞이 없음) 멈추고 [이전 보기]도 사라진다 — 무한히 부르지 않는다.
     */
    @Test
    fun shortConversationFillsWithoutScrolling() {
        val asked = mutableListOf<Int>()
        // 쪽마다 줄 둘(도구 묶음 + 답) — 3쪽까지가 대화 전부
        fun short(pages: Int) = GriffinView(
            id = 3, title = "세션", more = pages < 3, pages = pages,
            items = (pages downTo 1).flatMap { p -> listOf(ChatItem("tools:$p", "line", text = "파일 읽기 · 검색 $p"), ChatItem("ev:$p", "line", text = "답 $p")) },
        )
        val repo = object : GriffinRepository {
            override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView = short(pages).also { asked += pages }
            override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        }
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
        try {
            repeat(120) { scene.render(t); t += 16_000_000L }
            assertEquals(listOf(1, 2, 3), asked, "화면이 덜 찼으면 앞을 한 쪽씩, 앞이 없을 때까지만")
            assertTrue(state.layoutInfo.visibleItemsInfo.none { it.key == MORE }, "앞이 없으면 [이전 보기]가 없다")
            assertTrue(state.layoutInfo.visibleItemsInfo.any { it.key == "ev:1" }, "맨 앞 대화까지 보인다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun missingAnswerShowsNotice() {
        val repo = Repo(GriffinView(id = 3, more = false, items = listOf(ChatItem("ev:1", "user", text = "질문"), ChatItem("copy:2", "copy", text = "답"))))
        val session = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        runBlocking { session.load() }
        session.goToAnswer(2)
        assertEquals("copy:2", session.jump?.first, "받은 대화에 있으면 바로 그 답으로")
        session.goToAnswer(99)
        val e = runBlocking { session.events.first() }
        assertEquals(GriffinEvent.Toast("그 답을 찾지 못했어요"), e, "맨 처음까지 없으면 알림 — 자리는 그대로")
        assertEquals("copy:2", session.jump?.first)
        assertEquals(listOf(1), repo.asked)
    }

    private companion object {
        const val MORE = "#more"
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
    }
}
