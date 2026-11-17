package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import com.stellaforge.moonlet.ui.common.LocalKeyboardInsets
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.shell.PhoneFrame
import com.stellaforge.moonlet.ui.common.ChromeVisibility
import com.stellaforge.moonlet.ui.common.LocalChromeVisibility
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.DocBlock
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.LiveStatus
import com.stellaforge.moonlet.core.griffin.LiveTurn
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.TextRun
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.EncodedImageFormat

/**
 * 보낸 직후 내 말풍선을 맨 위에 붙이기(LEADER-643·686, 네이티브 그리핀 — 집주인 지시 LEADER-729).
 * 보내자마자 띄운 말풍선(pending)을 붙이는 스크롤이 도는 동안 서버의 내 말 줄이 오면 붙임이 그 줄로 넘어간다 — 그때 스크롤이 끊겨
 * 한 줄쯤 덜 올라간 채 멈추면, 앞 턴 끝 줄("턴 끝 · …")이 맨 위에 비치고 아래는 빈 칸뿐인데 [↓]가 떴다.
 * 데이터는 서버가 가짜 엔진으로 낸 대화(resources/griffin/list-session.json)에 턴 끝 줄을 붙인 것. 그림은 build/griffin-pin/.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class GriffinPinTest {
    private val out = File("build/griffin-pin").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val served = json.decodeFromString(GriffinView.serializer(), javaClass.getResource("/griffin/list-session.json")!!.readText())

    /** 턴이 끝난 대화: 서버 줄 끝에 턴 끝 줄(cc_view.py 꼴). [turns]만큼 앞 턴을 더해 화면보다 길게도. [lastAt]은 서버 last_at(앞 이벤트 시각). */
    private fun before(turns: Int, lastAt: Double? = NOW - 60): GriffinView {
        val older = (1..turns).flatMap { n ->
            listOf(
                ChatItem("old:u$n", "user", text = "$n 번째 질문이에요"),
                ChatItem("old:a$n", "answer", doc = listOf(DocBlock(runs = listOf(TextRun("$n 번째 답이에요. 한 줄보다 조금 긴 답이라 두 줄로 넘어가요."))))),
            )
        }
        return served.copy(
            items = older + served.items + ChatItem("ev:90", "line", text = "턴 끝 · 2초 · 컨텍스트 95% 남음"),
            live = null, asks = emptyList(), waiting = null, band = null, pin = served.items.last { it.type == "user" }.key,
            lastAt = lastAt,
        )
    }

    /** 서버가 받은 뒤: (앞 이벤트와 30분 넘게 벌어졌으면 시간 구분선 `time:91` +) 내 말 줄 + 생각 중, 새 pin = 그 줄. */
    private fun after(v: GriffinView, text: String, divider: String? = null) = v.copy(
        seq = v.seq + 2,
        items = v.items + listOfNotNull(divider?.let { ChatItem("time:91", "time", label = it) }) + ChatItem("ev:91", "user", text = text),
        live = LiveTurn(status = LiveStatus("생각 중 · 1초", working = true)),
        pin = "ev:91",
        lastAt = NOW,
    )

    /** 답이 스트리밍되는 중: 지금 턴 줄([LIVE])에 [lines]문단 답. */
    private fun streaming(v: GriffinView, lines: Int) = v.copy(
        seq = v.seq + 1,
        live = LiveTurn(doc = paragraphs(lines), status = LiveStatus("답하는 중 · 3초", working = true)),
    )

    /** 답 끝: 지금 턴 줄이 끝난 답 줄(짧게 정리됨) + 턴 끝 줄로 바뀐다 — 내 말부터 목록 끝까지가 화면보다 짧아진다. */
    private fun finished(v: GriffinView, lines: Int) = v.copy(
        seq = v.seq + 2,
        items = v.items + ChatItem("ev:93", "answer", doc = paragraphs(lines)) + ChatItem("ev:94", "line", text = "턴 끝 · 9초"),
        live = null,
    )

    private fun paragraphs(n: Int) = (1..n).map { DocBlock(runs = listOf(TextRun("$it. 답 문단이에요. 한 줄보다 조금 긴 글이라 두 줄로 넘어가요."))) }

    private class Repo(var view: GriffinView) : GriffinRepository {
        var gate = CompletableDeferred<Unit>()
        val sent = mutableListOf<String>()
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            if (name == "send") {
                sent += name
                gate.await() // 서버 답을 시험이 정한 때 돌려준다
            }
            return OpResult()
        }
    }

    private inner class Phone(val session: GriffinSession, val fullFrame: Boolean = false) : AutoCloseable {
        val list = LazyListState()
        val scroll = GriffinScroll(list, following = true)
        private var t = 0L

        /** 화면 키보드 높이(dp) — 앱 뿌리(MoonletApp)처럼 본문은 키보드 위에서 끝난다. */
        var keyboard by mutableStateOf(0)
        val spot = SnackbarSpot()
        val chrome = ChromeVisibility(48f)
        val scene = ImageComposeScene(W * D, H * D, Density(D.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                val topBar = remember { TopBarState() }
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp, LocalKeyboardInsets provides WindowInsets(bottom = keyboard.dp),
                    LocalSnackbar provides spot) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        val content: @Composable () -> Unit = {
                            CompositionLocalProvider(LocalTopBar provides topBar, LocalChromeVisibility provides (if (fullFrame) chrome else null)) {
                                GriffinSessionScreen(session, emptyFlow(), list, "", onBack = {}, onOpen = { _, _ -> },
                                    onOpenUrl = {}, onLeave = {}, live = false, scroll = scroll)
                            }
                        }
                        Column(Modifier.windowInsetsPadding(keyboardInsets)) {
                            if (fullFrame) PhoneFrame(topBar = { MoonletTopBar(topBar) }, bottomBar = {}, chrome = chrome, snackbar = spot) { content() }
                            else { MoonletTopBar(topBar); content() }
                        }
                    }
                }
            }
        }

        /** 붙인 줄 위끝 — 보이는 줄 가운데 [keys]에 든 맨 위 줄의 목록 위끝에서 px. */
        fun topOf(keys: Set<String>): Int {
            val info = list.layoutInfo
            return conversationRows(list, scroll.turn).first { it.key in keys }.offset - info.viewportStartOffset
        }

        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }

        fun tap(x: Float, y: Float) {
            val at = Offset(x * D, y * D)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(10)
        }

        /** 손가락으로 짧게 누른다 — 폰처럼 뗀 바로 다음 프레임에 키보드가 움직이기 시작하게 프레임을 거의 넘기지 않는다. */
        fun press(x: Float, y: Float) {
            val at = Offset(x * D, y * D)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(1)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(1)
        }

        fun enter() {
            for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) {
                scene.sendKeyEvent(KeyEvent(Key.Enter, type))
                frames(1)
            }
        }

        fun wheel(dy: Float) {
            val mid = Offset(W * D / 2f, H * D / 3f)
            scene.sendPointerEvent(PointerEventType.Move, mid, timeMillis = t / 1_000_000L)
            repeat(3) { scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, dy), timeMillis = t / 1_000_000L); frames(2) }
        }

        /**
         * 휠 스크롤이 끝날 때까지 프레임을 그린다. 데스크톱 휠 스크롤은 끝나는 때를 실제 시계로 정해, 프레임 수만 넘기면
         * 기계가 바쁠 때 덜 끝난 휠이 뒤 단계(내용 축소 등)에 사용자 몸짓으로 섞인다(#664).
         */
        fun settleWheel() {
            val until = System.nanoTime() + 5_000_000_000L
            while (list.isScrollInProgress && System.nanoTime() < until) { Thread.sleep(16); frames(1) }
            assertFalse(list.isScrollInProgress, "휠 스크롤이 5초 안에 끝나지 않았다")
        }

        fun touch(type: PointerEventType, y: Float) {
            scene.sendPointerEvent(type, Offset(180f * D, y * D), timeMillis = t / 1_000_000L, type = PointerType.Touch)
            frames(1)
        }

        fun save(name: String) = File(out, "$name.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)

        /** 붙인 줄 [key] 위끝이 목록 위끝(위 여백 포함)에서 몇 px · 그 위 줄이 목록 위끝 아래에 조금이라도 보이나. */
        fun pinnedAt(key: String): Pair<Int, Boolean> {
            val info = list.layoutInfo
            val rows = conversationRows(list, scroll.turn)
            val pin = rows.first { it.key == key }
            val above = rows.any { it.offset < pin.offset && it.offset + it.size > info.viewportStartOffset }
            return pin.offset - info.viewportStartOffset to above
        }

        /** 실패 메시지용 위치: 첫 줄 번호/안쪽 px · 줄 수 · 턴 높이/최소. */
        fun at() = "first=${list.firstVisibleItemIndex}/${list.firstVisibleItemScrollOffset} total=${list.layoutInfo.totalItemsCount} " +
            "turn=${scroll.turn?.contentHeight}/${scroll.turn?.minimum} mode=${scroll.mode}"

        override fun close() = scene.close()
    }

    /** 보내기: 입력창을 눌러 고르고, 글을 넣고 Enter(이 기기는 Enter가 보내기). */
    private fun Phone.send(repo: Repo, text: String) {
        tap(W / 3f, H - 60f)
        session.text = TextFieldValue(text)
        frames(5)
        enter()
        assertEquals(listOf("send"), repo.sent, "Enter로 보냈다")
    }

    @Test
    fun sentBubbleSitsAtTheTopWhenTheServerLineArrives() {
        // 서버 답이 오는 때: 붙이는 스크롤 도중(폰 실측처럼 금방) · 다 붙은 뒤. 글: 한 줄 · 입력창을 여러 줄로 키운 긴 글. 대화: 짧은 · 긴
        val texts = listOf("짧은 글", "근데 지금보내기했을때 이전 메시지가 좀 보이는 이슈가 있네. 입력창이 여러 줄로 커졌다가 보내면 줄어요.")
        for (turns in listOf(0, 8)) for (wait in listOf(4, 60)) for (text in texts) {
            val name = "t$turns-w$wait-${if (text.length > 10) "long" else "short"}"
            val repo = Repo(before(turns))
            val session = session(repo)
            Phone(session).use { s ->
                s.frames(40)
                s.send(repo, text)
                s.frames(wait)
                repo.view = after(repo.view, text)
                repo.gate.complete(Unit) // 서버가 받고, 다시 받은 데이터에 내 말 줄이 실린다
                s.frames(80)
                s.save(name)
                val gap = 12 * D // 내 말 위에는 줄 간격만(LEADER-686) — 앞 턴 끝 줄은 목록 위끝 위로 다 밀려난다
                assertEquals(gap to false, s.pinnedAt("ev:91"), "보낸 직후 내 말이 맨 위, 앞 턴 끝 줄은 안 보인다($name)")
                assertTrue(s.onlyBlankBelow(), "아래는 빈 칸뿐이다 — [↓]가 뜨지 않는다($name)")
            }
        }
    }

    /** 서버가 늘 [NOW]로 아는 세션 — 보낼 때 시간 구분선 판단이 시험마다 같게. */
    private fun session(repo: Repo) =
        GriffinSession(repo, served.id, CoroutineScope(Dispatchers.Unconfined), now = { NOW }).also { runBlocking { it.load() } }

    /** 실제 내용 끝이 보이는 영역 안에 있으면 그 아래에는 읽을 내용이 없다. */
    private fun Phone.onlyBlankBelow(): Boolean {
        val info = list.layoutInfo
        val end = conversationRows(list, scroll.turn).lastOrNull() ?: return false
        return end.offset + end.size <= info.viewportEndOffset - info.afterContentPadding + 1
    }

    /**
     * 보낸 내 말이 스크롤 없이 움직이지 않는다(집주인 지시 LEADER-780, UX-157): 보내기 → 말풍선 붙음 → 서버 줄 도착(30분 넘게 벌어졌으면
     * 시간 구분선과 함께) → 답이 화면보다 길게 스트리밍 → 끝난 답 줄로 바뀌며 짧아짐. 모든 프레임에서 붙인 줄(구분선 또는 내 말) 위끝이 같다.
     * 예전에는 서버 구분선이 말풍선 자리에 끼어 40dp 밀렸다가 다시 올라갔고("덜컥"), 답이 줄면 목록 끝이 모자라 내 말이 아래로 끌려왔다.
     * 프레임마다 y는 build/griffin-pin/still-*.txt에 남긴다.
     */
    @Test
    fun sentMessageStaysPutThroughDividerAndShrinkingAnswer() {
        for (gap in listOf(3600.0, 60.0)) { // 앞 이벤트와 1시간(구분선 있음) · 1분(구분선 없음)
            val divided = gap > 1800
            val name = if (divided) "divider" else "no-divider"
            val repo = Repo(before(8, lastAt = NOW - gap))
            val session = session(repo)
            Phone(session).use { s ->
                s.frames(40)
                s.send(repo, "질문")
                val p = session.pending.single()
                assertEquals(divided, p.divider != null, "서버와 같은 조건으로 말풍선 위 구분선($name)")
                s.frames(60) // 말풍선이 맨 위에 다 붙었다
                val pinned = setOf(p.dividerKey, p.key, "time:91", "ev:91")
                val ys = mutableListOf<Pair<String, Int>>()
                fun record(phase: String, n: Int) = repeat(n) { s.frames(1); ys += phase to s.topOf(pinned) }
                record("말풍선 붙음", 5)
                repo.view = after(repo.view, "질문", divider = p.divider)
                repo.gate.complete(Unit)
                record("서버 줄 도착", 40)
                s.save("still-$name-1-server")
                repo.view = streaming(repo.view, 40)
                runBlocking { session.load() }
                record("답 스트리밍(화면보다 김)", 40)
                s.save("still-$name-2-streaming")
                repo.view = finished(repo.view, 2)
                runBlocking { session.load() }
                record("답 끝(짧아짐)", 60)
                s.save("still-$name-3-finished")
                File(out, "still-$name.txt").writeText(ys.joinToString("\n") { (phase, y) -> "$phase\t$y" })
                val top = ys.first().second
                assertEquals(12 * D, top, "구분선(또는 내 말) 위에는 줄 간격만($name)")
                val moved = ys.filter { (_, y) -> kotlin.math.abs(y - top) > 1 }
                assertTrue(moved.isEmpty(), "붙인 줄은 한 프레임도 움직이지 않는다($name): ${moved.take(5)}")
                if (divided) assertEquals(top, s.topOf(setOf("time:91")), "서버 구분선이 말풍선 위 구분선 자리 그대로")
                assertTrue(s.onlyBlankBelow(), "답이 짧아진 뒤 아래는 빈 칸뿐 — [↓]가 뜨지 않는다($name)")
            }
        }
    }

    @Test
    fun scrollingDownToReadIsLeftWhereThePersonPutIt() {
        // 사람이 내려 읽은 뒤(붙인 줄이 화면 위로 나감)에는 답이 바뀌어도 붙인 자리로 되돌리지 않는다
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "내려 읽기")
            repo.view = after(repo.view, "내려 읽기")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = streaming(repo.view, 40)
            runBlocking { session.load() }
            s.frames(30)
            assertEquals(12 * D to false, s.pinnedAt("ev:91"))
            s.wheel(3f) // 사람이 내려 읽는다
            s.frames(30)
            val read = s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset
            repo.view = streaming(repo.view, 41) // 답이 조금 더 온다
            runBlocking { session.load() }
            s.frames(60)
            assertEquals(read, s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset, "내려 읽던 자리 그대로")
        }
    }

    @Test
    fun scrollingBackToAShortTurnKeepsTheSentMessageAtItsOriginalTop() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "앞 대화를 읽고 돌아오기")
            repo.view = after(repo.view, "앞 대화를 읽고 돌아오기")
            repo.gate.complete(Unit)
            s.frames(80)
            val top = s.topOf(setOf("ev:91"))
            assertEquals(12 * D, top)
            // 생각 중인 짧은 턴과 짧게 답변을 마친 턴 모두, 아래 빈 공간도 원래 위치의 일부다.
            for (done in listOf(false, true)) {
                if (done) {
                    repo.view = finished(repo.view, 2)
                    runBlocking { session.load() }
                    s.frames(30)
                }
                repeat(2) {
                    s.wheel(-15f)
                    s.frames(30)
                    s.wheel(10000f)
                    s.frames(60)
                    assertEquals(top, s.topOf(setOf("ev:91")), "앞 대화를 보고 하단으로 돌아와도 질문은 처음 위치(done=$done)")
                    assertTrue(s.onlyBlankBelow(), "질문을 위에 두는 빈 공간을 유지한다")
                }
            }
        }
    }

    @Test
    fun reachingBottomAfterSendingResumesFollowingStreamingAndNewMessages() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "하단에서 따라가기")
            repo.view = after(repo.view, "하단에서 따라가기")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = streaming(repo.view, 40)
            runBlocking { session.load() }
            s.frames(30)
            s.wheel(10000f) // ↓ 버튼 대신 직접 맨 아래로 내려 읽는다
            s.frames(60)
            assertFalse(s.list.canScrollForward, "직접 하단에 도착했다")
            assertEquals(GriffinScrollMode.Following, s.scroll.mode, "긴 답변 끝에 도착하면 추종한다")
            for (lines in listOf(41, 44, 50)) {
                repo.view = streaming(repo.view, lines)
                runBlocking { session.load() }
                s.frames(60)
                assertFalse(s.list.canScrollForward, "같은 답변의 높이가 늘어도 하단을 따라간다: $lines")
            }
            repo.view = finished(repo.view, 50)
            runBlocking { session.load() }
            s.frames(60)
            assertFalse(s.list.canScrollForward, "완료 메시지가 추가되어도 하단을 따라간다")
            s.wheel(-20f)
            s.frames(30)
            assertTrue(s.list.canScrollForward, "앞 내용을 읽으러 올라갔다")
            val read = s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset
            repo.view = repo.view.copy(items = repo.view.items + ChatItem("ev:95", "line", text = "새 소식"))
            runBlocking { session.load() }
            s.frames(60)
            assertEquals(read, s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset, "앞 내용을 읽는 중에는 새 메시지가 와도 자리를 유지한다")
        }
    }

    @Test
    fun openingAtBottomKeepsFollowingRepeatedStreamingUpdates() {
        val repo = Repo(streaming(before(8), 40))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(60)
            assertFalse(s.list.canScrollForward)
            for (lines in listOf(41, 42, 48)) {
                repo.view = streaming(repo.view, lines)
                runBlocking { session.load() }
                s.frames(60)
                assertFalse(s.list.canScrollForward, "하단에서 가만히 있으면 스트리밍을 계속 따라간다: $lines")
            }
        }
    }

    @Test
    fun incomingStreamingDoesNotInterruptAnActiveScroll() {
        val repo = Repo(streaming(before(8), 40))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(60)
            s.scroll.userScroll() // 아래 scroll 블록은 포인터 대신 지속 중인 사용자 이동을 모사한다.
            val released = CompletableDeferred<Unit>()
            val scroll = CoroutineScope(Dispatchers.Unconfined).launch {
                s.list.scroll {
                    scrollBy(-200f)
                    released.await()
                }
            }
            try {
                s.frames(10)
                assertTrue(s.list.isScrollInProgress)
                val read = s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset
                repo.view = streaming(repo.view, 45)
                runBlocking { session.load() }
                s.frames(60)
                assertTrue(s.list.isScrollInProgress, "새 답변이 사용자 스크롤을 끊지 않는다")
                assertEquals(read, s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset)
                released.complete(Unit)
                s.frames(30)
                assertEquals(read, s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset, "하단에서 벗어나 멈추면 그 자리에서 읽는다")
            } finally {
                scroll.cancel()
            }
        }
    }

    /**
     * 입력창 접힘·펼침이 키보드 슬라이드와 함께 움직인다(집주인 지시 LEADER-782, UX-157 추가 명세). 키보드 높이를 프레임마다 20dp씩
     * 300 → 0으로 줄이면 첫 감소 프레임부터 접히기 시작해 0인 프레임에 다 접힌다. 다시 올리면 같은 비율로 펼친다. 붙인 내 말 y는 그대로.
     * 펼침 정도는 입력창 칸 높이(접힘 h0 ~ 펼침 h1)에서 읽는다. 프레임 값은 build/griffin-pin/keyboard.txt.
     */
    @Test
    fun composerFoldsWithTheKeyboardSlide() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "키보드")
            repo.view = after(repo.view, "키보드")
            repo.gate.complete(Unit)
            s.frames(80)
            val pinTop = s.topOf(setOf("ev:91"))
            s.tap(W / 2f, H / 3f) // 빈 곳 탭 — 포커스를 놓아 접는다(Enter로 보낸 뒤라 포커스가 남아 있다)
            s.frames(30)
            val h0 = s.spot.composerHeight.value
            s.tap(W / 3f, H - 60f) // 입력창을 누른다 — 처음 한 번은 다 올라온 높이를 몰라 200ms로 펼친다
            for (kb in 20..300 step 20) { s.keyboard = kb; s.frames(1) }
            s.frames(30)
            val h1 = s.spot.composerHeight.value
            assertTrue(h1 > h0 + 20, "펼쳤다: $h0 → $h1")
            val openOf = { ((s.spot.composerHeight.value - h0) / (h1 - h0)) }
            val log = mutableListOf<String>()
            val ys = mutableListOf<Int>()
            fun slide(range: IntProgression, label: String): List<Float> = range.map { kb ->
                s.keyboard = kb
                s.frames(1)
                ys += s.topOf(setOf("ev:91"))
                openOf().also { log += "$label\t$kb\t${"%.2f".format(it)}" }
            }
            val down = slide(280 downTo 0 step 20, "내림")
            s.frames(30)
            assertTrue(down.first() < 0.99f, "키보드가 줄기 시작한 첫 프레임부터 접힌다: ${down.first()}")
            assertTrue(down.last() < 0.02f, "키보드가 0에 닿는 프레임에 다 접힌다: ${down.last()}")
            assertTrue(down.zipWithNext().all { (a, b) -> b <= a + 0.01f }, "접힘은 되돌아가지 않는다: $down")
            s.press(W / 3f, H - 60f) // 다시 누른다 — 이번엔 다 올라온 높이를 알아 그 비율로 펼친다. 키보드는 누른 바로 다음 프레임부터 오른다
            val up = slide(20..300 step 20, "올림")
            s.frames(30)
            File(out, "keyboard.txt").writeText(log.joinToString("\n"))
            assertTrue(up.first() in 0.01f..0.3f, "키보드가 오르기 시작한 첫 프레임에 조금만 펼친다: ${up.first()}")
            assertTrue(up.last() > 0.98f, "키보드가 다 올라온 프레임에 다 펼친다: ${up.last()}")
            assertTrue(ys.all { kotlin.math.abs(it - pinTop) <= 1 }, "키보드가 오르내려도 붙인 내 말은 그대로: $pinTop → ${ys.distinct()}")
        }
    }

    @Test
    fun scrollingUpWhilePinnedStaysWhereThePersonPutIt() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "올려 읽기")
            repo.view = after(repo.view, "올려 읽기")
            repo.gate.complete(Unit)
            s.frames(80)
            assertEquals(12 * D to false, s.pinnedAt("ev:91"))
            s.wheel(-3f) // 사람이 위로 올려 앞 대화를 본다
            s.frames(60)
            val (top, above) = s.pinnedAt("ev:91")
            assertTrue(top > 12 * D && above, "사람이 올린 자리는 다시 붙이지 않는다: $top")
        }
    }

    @Test
    fun fullPhoneFrameKeepsQuestionStillAcrossRepeatedGrowthAndShrinkage() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session, fullFrame = true).use { s ->
            s.frames(40)
            s.send(repo, "높이가 줄어도 질문 유지")
            repo.view = after(repo.view, "높이가 줄어도 질문 유지")
            repo.gate.complete(Unit)
            s.frames(80)
            val top = s.topOf(setOf("ev:91"))
            val bar = s.chrome.hidden
            for (lines in listOf(2, 40, 1, 45, 0, 30, 2)) {
                repo.view = streaming(repo.view, lines)
                runBlocking { session.load() }
                repeat(65) {
                    s.frames(1)
                    assertEquals(top, s.topOf(setOf("ev:91")), "매 프레임 질문 위치 유지: $lines")
                    assertEquals(bar, s.chrome.hidden, "답변 갱신이 상단 바를 움직이지 않는다")
                }
                assertEquals(lines >= 30, s.scroll.more, "실제 내용만으로 화살표 판단: $lines")
                assertEquals(GriffinScrollMode.Question, s.scroll.mode)
            }
            s.save("full-phone-grow-shrink")
            s.wheel(-20f)
            s.frames(30)
            runBlocking { s.scroll.jump() }
            s.frames(60)
            val row = conversationRows(s.list, s.scroll.turn).first { it.key == "ev:91" }
            assertEquals(-8, row.offset, "짧은 턴으로 돌아오면 상단 여백에서 4dp 올린 질문 위치")
            assertFalse(s.scroll.more)
        }
    }

    @Test
    fun followingCanShrinkBelowOneScreenThenGrowAgain() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "줄어드는 답변 따라가기")
            repo.view = after(repo.view, "줄어드는 답변 따라가기")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = streaming(repo.view, 40)
            runBlocking { session.load() }
            s.frames(70)
            runBlocking { s.scroll.jump() }
            s.frames(30)
            assertEquals(GriffinScrollMode.Following, s.scroll.mode)
            repo.view = streaming(repo.view, 1)
            runBlocking { session.load() }
            repeat(10) {
                s.frames(1)
                assertEquals(12 * D, s.topOf(setOf("ev:91")), "줄어드는 첫 프레임부터 빈 공간 확보")
            }
            assertFalse(s.scroll.more)
            repo.view = streaming(repo.view, 45)
            runBlocking { session.load() }
            s.frames(90)
            assertFalse(s.list.canScrollForward, "다시 길어져도 선택한 추종을 유지")
        }
    }

    @Test
    fun touchDoesNotResumeFollowingInTheMiddleOfAnAnswer() {
        val repo = Repo(streaming(before(8), 40))
        val session = session(repo)
        Phone(session, fullFrame = true).use { s ->
            s.frames(60)
            fun touch(type: PointerEventType, y: Float) {
                s.scene.sendPointerEvent(type, Offset(180f * D, y * D), type = PointerType.Touch)
                s.frames(2)
            }
            touch(PointerEventType.Press, 180f)
            for (y in 200..380 step 20) touch(PointerEventType.Move, y.toFloat())
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
            val at = s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset
            repo.view = streaming(repo.view, 44)
            runBlocking { session.load() }
            s.frames(65)
            assertEquals(at, s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset, "손을 대고 있는 동안 스트리밍이 이동하지 않는다")
            touch(PointerEventType.Release, 380f)
            s.frames(80)
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
            val read = s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset
            repo.view = streaming(repo.view, 48)
            runBlocking { session.load() }
            s.frames(70)
            assertEquals(read, s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset)
        }
    }

    @Test
    fun streamingDuringTouchFlingDoesNotCancelMomentumOrResumeFollowing() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session, fullFrame = true).use { s ->
            s.frames(40)
            s.send(repo, "관성 스크롤 중 답변 갱신")
            repo.view = after(repo.view, "관성 스크롤 중 답변 갱신")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = streaming(repo.view, 80)
            runBlocking { session.load() }
            s.frames(70)
            runBlocking { s.scroll.jump() }
            s.frames(20)
            s.touch(PointerEventType.Press, 180f)
            for (y in 200..320 step 20) s.touch(PointerEventType.Move, y.toFloat())
            s.touch(PointerEventType.Release, 340f)
            assertTrue(s.list.isScrollInProgress, "손을 뗀 뒤에도 관성 이동이 실제로 진행 중이다")
            val released = s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset
            repo.view = streaming(repo.view, 85)
            runBlocking { session.load() }
            repeat(8) {
                s.frames(1)
                assertEquals(GriffinScrollMode.Reading, s.scroll.mode, "관성 이동 중 새 글이 추종을 켜지 않는다")
                assertTrue(s.list.canScrollForward, "새 글 때문에 하단으로 이동하지 않는다")
            }
            assertTrue(released != (s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset),
                "답변이 갱신되어도 관성 이동을 끊지 않는다")
            s.frames(120)
            assertFalse(s.list.isScrollInProgress)
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
            val resting = s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset
            repo.view = streaming(repo.view, 90)
            runBlocking { session.load() }
            s.frames(70)
            assertEquals(resting, s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset)
        }
    }

    @Test
    fun shrinkingEarlierContentPreservesTheRowBeingReadInsideTheTurn() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "읽는 위치 유지")
            repo.view = after(repo.view, "읽는 위치 유지")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = repo.view.copy(live = null, items = repo.view.items + listOf(
                ChatItem("ev:92", "answer", doc = paragraphs(20)),
                ChatItem("ev:93", "answer", doc = listOf(DocBlock(runs = listOf(TextRun("고유찾기")))) + paragraphs(30)),
            ))
            runBlocking { session.load() }
            s.frames(40)
            val turn = s.scroll.turn!!
            val target = turn.rows.first { it.key == "ev:93" }
            runBlocking { s.scroll.navigate(s.list.layoutInfo.totalItemsCount - 1, target.offset + 80, animate = false) }
            s.frames(20)
            val y = s.topOf(setOf("ev:93"))
            for (lines in listOf(2, 25, 0, 12)) {
                repo.view = repo.view.copy(items = repo.view.items.map { if (it.key == "ev:92") it.copy(doc = paragraphs(lines)) else it })
                runBlocking { session.load() }
                val positions = (0 until 8).map {
                    s.frames(1)
                    val top = s.topOf(setOf("ev:93"))
                    "$it: top=$top state=${s.list.firstVisibleItemScrollOffset} group=${s.list.layoutInfo.visibleItemsInfo.last().offset} row=${turn.rows.first { it.key == "ev:93" }.offset}"
                }
                File(out, "reading-shrink-$lines.txt").writeText(positions.joinToString("\n"))
                assertTrue(positions.all { "top=$y " in it }, "위 내용 높이가 변해도 읽던 줄 유지: $lines: $positions")
            }
            session.find.open = true
            s.frames(10)
            session.find.query = "고유찾기"
            s.frames(60)
            assertEquals("ev:93", session.find.at)
            assertTrue(s.topOf(setOf("ev:93")) in 1..300, "묶음 내부 검색 결과로 이동한다")
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
        }
    }

    @Test
    fun serverAcknowledgementDoesNotRePinAfterTheUserScrollsAway() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "서버 응답 전 스크롤")
            s.frames(60)
            s.wheel(-15f)
            s.frames(40)
            val first = conversationRows(s.list, s.scroll.turn).first { !it.key.startsWith("#") && it.offset >= 0 }
            repo.view = after(repo.view, "서버 응답 전 스크롤")
            repo.gate.complete(Unit)
            repeat(40) {
                s.frames(1)
                assertEquals(first.offset, conversationRows(s.list, s.scroll.turn).first { it.key == first.key }.offset)
                assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
            }
        }
    }

    @Test
    fun shrinkingOntoTheBottomDoesNotEnableFollowingWithoutAnotherGesture() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "줄어들었다고 추종하지 않기")
            repo.view = after(repo.view, "줄어들었다고 추종하지 않기")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = streaming(repo.view, 40)
            runBlocking { session.load() }
            s.frames(70)
            s.wheel(3f)
            s.settleWheel() // 몸짓이 끝난 뒤의 축소만 본다 — 아직 도는 휠은 정말 사용자 입력이다
            s.frames(40)
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
            repo.view = streaming(repo.view, 1)
            runBlocking { session.load() }
            s.frames(40)
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode, "내용 축소를 사용자 하단 도착으로 오인하지 않는다")
            repo.view = streaming(repo.view, 40)
            runBlocking { session.load() }
            s.frames(70)
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
            assertEquals(12 * D, s.topOf(setOf("ev:91")))
            assertTrue(s.scroll.jumpShown)
        }
    }

    // Review regressions: #604, queued turns, offscreen search and shrinking during a drag.
    @Test
    fun reviewServerAdvancingToNextQuestionKeepsTheAnswerBeingRead() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "첫 번째 질문")
            repo.view = after(repo.view, "첫 번째 질문")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = finished(repo.view, 40)
            runBlocking { session.load() }
            s.frames(40)
            val answer = s.scroll.turn!!.rows.first { it.key == "ev:93" }
            runBlocking { s.scroll.navigate(s.list.layoutInfo.totalItemsCount - 1, answer.offset + 200, animate = false) }
            s.frames(20)
            val y = s.topOf(setOf("ev:93"))
            // The server starts a queued question, or another device sends it. This device did not send again.
            repo.view = repo.view.copy(seq = repo.view.seq + 2, pin = "ev:101", items = repo.view.items +
                listOf(ChatItem("ev:101", "user", text = "대기 중이던 다음 질문")),
                live = LiveTurn(status = LiveStatus("생각 중", working = true)))
            runBlocking { session.load() }
            s.frames(40)
            val actual = conversationRows(s.list, s.scroll.turn).firstOrNull { it.key == "ev:93" }?.let {
                it.offset - s.list.layoutInfo.viewportStartOffset
            }
            assertEquals(y, actual, "다음 질문이 서버에서 시작되어도 읽던 답변이 같은 위치에 남아야 한다")
        }
    }

    @Test
    fun reviewSearchFindsNewRowsInAnOffscreenCurrentTurn() {
        val repo = Repo(before(30))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "검색할 질문")
            repo.view = after(repo.view, "검색할 질문")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = finished(repo.view, 40)
            runBlocking { session.load() }
            s.frames(40)
            runBlocking { s.scroll.navigate(0, 0, animate = false) }
            s.frames(30)
            assertTrue(s.list.layoutInfo.visibleItemsInfo.none { it.key == s.scroll.turn!!.key })
            repo.view = repo.view.copy(seq = repo.view.seq + 1, items = repo.view.items +
                ChatItem("ev:95", "answer", doc = listOf(DocBlock(runs = listOf(TextRun("검색용고유문장"))))))
            runBlocking { session.load() }
            s.frames(20)
            session.find.open = true
            s.frames(10)
            session.find.query = "검색용고유문장"
            s.frames(80)
            assertEquals("ev:95", session.find.at)
            val y = s.topOf(setOf("ev:95"))
            val bottom = s.list.layoutInfo.viewportEndOffset - s.list.layoutInfo.afterContentPadding - s.list.layoutInfo.viewportStartOffset
            assertTrue(y in 0 until bottom, "찾은 문장이 화면 안에 보여야 한다: y=$y bottom=$bottom")
        }
    }

    // #613: 화면 밖에서 앞 줄 높이가 바뀌고 새 줄이 더해져도 답 참조 이동은 잰 위치로 가고, 뒤 스트리밍이 끌어내리지 않는다
    @Test
    fun answerJumpIntoAnOffscreenCurrentTurnUsesRemeasuredRows() {
        val repo = Repo(before(30))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "답 참조 질문")
            repo.view = after(repo.view, "답 참조 질문")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = finished(repo.view, 10)
            runBlocking { session.load() }
            s.frames(40)
            runBlocking { s.scroll.navigate(0, 0, animate = false) }
            s.frames(30)
            assertTrue(s.list.layoutInfo.visibleItemsInfo.none { it.key == s.scroll.turn!!.key })
            repo.view = repo.view.copy(seq = repo.view.seq + 3, items = repo.view.items.map { if (it.key == "ev:93") it.copy(doc = paragraphs(80)) else it } +
                listOf(ChatItem("ev:101", "user", text = "이어서 물은 질문"), ChatItem("ev:102", "answer", doc = paragraphs(10)), ChatItem("copy:103", "copy", text = "이어진 답")))
            runBlocking { session.load() }
            s.frames(20)
            session.goToAnswer(103)
            s.frames(80)
            val y = s.topOf(setOf("ev:102"))
            val bottom = s.list.layoutInfo.viewportEndOffset - s.list.layoutInfo.afterContentPadding - s.list.layoutInfo.viewportStartOffset
            assertTrue(y in 0 until bottom, "참조한 답이 화면 안에 보여야 한다: y=$y bottom=$bottom")
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
            repo.view = streaming(repo.view, 40)
            runBlocking { session.load() }
            s.frames(70)
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode, "이동 뒤 새 스트리밍이 하단 추종을 켜지 않는다")
            assertEquals(y, s.topOf(setOf("ev:102")), "이동 뒤 새 스트리밍이 하단으로 끌고 가지 않는다")
        }
    }

    @Test
    fun reviewShrinkingDuringHeldDragDoesNotReenableFollowing() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "읽다가 줄어드는 답")
            repo.view = after(repo.view, "읽다가 줄어드는 답")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = streaming(repo.view, 80)
            runBlocking { session.load() }
            s.frames(70)
            runBlocking { s.scroll.jump() }
            s.frames(20)
            s.touch(PointerEventType.Press, 180f)
            for (y in 200..320 step 20) s.touch(PointerEventType.Move, y.toFloat())
            s.frames(30)
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
            assertTrue(s.list.canScrollForward)
            repo.view = streaming(repo.view, 30)
            runBlocking { session.load() }
            s.frames(40)
            assertFalse(s.list.canScrollForward, "답이 줄어드는 바람에 목록 끝에 걸린 상태")
            s.touch(PointerEventType.Release, 320f)
            s.frames(60)
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode, "축소 때문에 끝에 닿았어도 사용자는 위로 읽는 중이다")
            val read = s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset
            repo.view = streaming(repo.view, 60)
            runBlocking { session.load() }
            s.frames(70)
            assertEquals(read, s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset, "읽기를 유지하니 새 글이 와도 끌려가지 않는다")
        }
    }

    @Test
    fun reviewGrowAndShrinkDuringUpwardFlingKeepsReading() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "관성 중 늘었다 줄어드는 답")
            repo.view = after(repo.view, "관성 중 늘었다 줄어드는 답")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = streaming(repo.view, 80)
            runBlocking { session.load() }
            s.frames(70)
            runBlocking { s.scroll.jump() }
            s.frames(20)
            // #612 재현과 같은 짧은 거리를 약하게 위로 튕기고, 관성 이동 중에 답을 늘렸다 줄인다.
            s.touch(PointerEventType.Press, 180f)
            for (y in 190..240 step 5) s.touch(PointerEventType.Move, y.toFloat())
            s.touch(PointerEventType.Release, 245f)
            assertTrue(s.list.isScrollInProgress, "위로 관성 이동 중")
            repo.view = streaming(repo.view, 85)
            runBlocking { session.load() }
            s.frames(2)
            repo.view = streaming(repo.view, 10)
            runBlocking { session.load() }
            s.frames(150)
            assertFalse(s.list.isScrollInProgress)
            // 관성 중의 축소는 읽던 줄 고정이 끝과의 거리를 그대로 두므로 끝에 걸리지 않는다 — 읽기 유지만 본다.
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode, "위로 읽던 관성 이동은 추종을 켜지 않는다")
            val read = s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset
            repo.view = streaming(repo.view, 40)
            runBlocking { session.load() }
            s.frames(70)
            assertEquals(read, s.list.firstVisibleItemIndex to s.list.firstVisibleItemScrollOffset, "읽기를 유지하니 새 글이 와도 끌려가지 않는다")
        }
    }

    @Test
    fun draggingToTheEndWhileTheAnswerGrowsAndShrinksResumesFollowing() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(40)
            s.send(repo, "직접 끝까지 내려오는 답")
            repo.view = after(repo.view, "직접 끝까지 내려오는 답")
            repo.gate.complete(Unit)
            s.frames(80)
            repo.view = streaming(repo.view, 40)
            runBlocking { session.load() }
            s.frames(70)
            assertEquals(GriffinScrollMode.Question, s.scroll.mode)
            s.wheel(-1f)
            s.frames(30)
            assertEquals(GriffinScrollMode.Reading, s.scroll.mode)
            assertTrue(s.list.canScrollForward)
            s.touch(PointerEventType.Press, 620f)
            for (y in 600 downTo 340 step 20) s.touch(PointerEventType.Move, y.toFloat())
            repo.view = streaming(repo.view, 50)
            runBlocking { session.load() }
            s.frames(20)
            for (y in 320 downTo 20 step 20) s.touch(PointerEventType.Move, y.toFloat())
            // 한 번에 닿지 않으면 끝에 닿을 때까지 손가락을 다시 대고 올린다(마지막 손가락은 떼지 않는다).
            repeat(10) {
                if (!s.list.canScrollForward) return@repeat
                s.touch(PointerEventType.Release, 20f)
                s.frames(60)
                s.touch(PointerEventType.Press, 620f)
                for (y in 600 downTo 20 step 20) s.touch(PointerEventType.Move, y.toFloat())
            }
            assertFalse(s.list.canScrollForward, "손가락으로 직접 끝까지 내려왔다: ${s.at()}")
            repo.view = streaming(repo.view, 45)
            runBlocking { session.load() }
            s.frames(20)
            s.touch(PointerEventType.Release, 0f)
            s.frames(60)
            assertEquals(GriffinScrollMode.Following, s.scroll.mode, "직접 끝에 도착했으면 답이 줄어도 추종한다")
            repo.view = streaming(repo.view, 70)
            runBlocking { session.load() }
            s.frames(60)
            assertFalse(s.list.canScrollForward, "새 글을 따라 하단에 머문다")
        }
    }

    private companion object {
        const val W = 360
        const val H = 640
        const val D = 2

        /** 시험의 "지금"(2026-11-12 오후, epoch 초). */
        const val NOW = 1_794_470_000.0
    }
}
