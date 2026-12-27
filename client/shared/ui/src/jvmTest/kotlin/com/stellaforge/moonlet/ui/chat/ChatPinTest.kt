package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import com.stellaforge.moonlet.ui.common.LocalKeyboardInsets
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.SnackbarSpot
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.sdui.FILLER_KEY
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.stellaforge.moonlet.core.chat.AskCard
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.core.chat.DocBlock
import com.stellaforge.moonlet.core.chat.FileChatStore
import com.stellaforge.moonlet.core.chat.ChatCache
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.LiveStatus
import com.stellaforge.moonlet.core.chat.LiveTurn
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.TextRun
import com.stellaforge.moonlet.core.chat.ToolLine
import com.stellaforge.moonlet.core.chat.Waiting
import com.stellaforge.moonlet.core.chat.WaitingItem
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import java.nio.file.Files
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat

/**
 * 보낸 직후 내 말풍선을 맨 위에 붙이기(LEADER-643·686, 네이티브 그리핀 — 집주인 지시 LEADER-729).
 * 보내자마자 띄운 말풍선(pending)을 붙이는 스크롤이 도는 동안 서버의 내 말 줄이 오면 붙임이 그 줄로 넘어간다 — 그때 스크롤이 끊겨
 * 한 줄쯤 덜 올라간 채 멈추면, 앞 턴 끝 줄("턴 끝 · …")이 맨 위에 비치고 아래는 빈 칸뿐인데 [↓]가 떴다.
 * 데이터는 서버가 가짜 엔진으로 낸 대화(resources/griffin/list-session.json)에 턴 끝 줄을 붙인 것. 그림은 build/griffin-pin/.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ChatPinTest {
    private val out = File("build/griffin-pin").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val served = json.decodeFromString(ChatView.serializer(), javaClass.getResource("/griffin/list-session.json")!!.readText())

    /** 턴이 끝난 대화: 서버 줄 끝에 턴 끝 줄(cc_view.py 꼴). [turns]만큼 앞 턴을 더해 화면보다 길게도. [lastAt]은 서버 last_at(앞 이벤트 시각). */
    private fun before(turns: Int, lastAt: Double? = NOW - 60): ChatView {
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

    /**
     * 서버가 받은 뒤: (앞 이벤트와 30분 넘게 벌어졌으면 시간 구분선 `time:91` +) 내 말 줄 + 생각 중, 새 pin = 그 줄.
     * [slide]: 서버는 최근 이벤트 몇 개만 주니 새 줄이 오면 맨 앞 옛 줄이 그만큼 빠진다(LEADER-880 — 운영·Android 녹화 꼴).
     */
    private fun after(v: ChatView, text: String, divider: String? = null, slide: Int = 0) = v.copy(
        seq = v.seq + 2,
        items = v.items.drop(slide) + listOfNotNull(divider?.let { ChatItem("time:91", "time", label = it) }) + ChatItem("ev:91", "user", text = text),
        live = LiveTurn(status = LiveStatus("생각 중 · 1초", working = true)),
        pin = "ev:91",
        lastAt = NOW,
    )

    /** 답이 스트리밍되는 중: 지금 턴 줄([LIVE])에 [lines]문단 답. */
    private fun streaming(v: ChatView, lines: Int) = v.copy(
        seq = v.seq + 1,
        live = LiveTurn(doc = paragraphs(lines), status = LiveStatus("답하는 중 · 3초", working = true)),
    )

    /** 답 끝: 지금 턴 줄이 끝난 답 줄(짧게 정리됨) + 턴 끝 줄로 바뀐다 — 내 말부터 목록 끝까지가 화면보다 짧아진다. */
    private fun finished(v: ChatView, lines: Int) = v.copy(
        seq = v.seq + 2,
        items = v.items + ChatItem("ev:93", "answer", doc = paragraphs(lines)) + ChatItem("ev:94", "line", text = "턴 끝 · 9초"),
        live = null,
    )

    private fun paragraphs(n: Int) = (1..n).map { DocBlock(runs = listOf(TextRun("$it. 답 문단이에요. 한 줄보다 조금 긴 글이라 두 줄로 넘어가요."))) }

    private class Repo(var view: ChatView) : ChatRepository {
        var gate = CompletableDeferred<Unit>()
        val sent = mutableListOf<String>()
        val ops = mutableListOf<String>()
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += name
            if (name == "send") {
                sent += name
                gate.await() // 서버 답을 시험이 정한 때 돌려준다
            }
            return OpResult()
        }
    }

    private inner class Phone(val session: ChatSession, val owner: LifecycleOwner? = null) : AutoCloseable {
        val list = LazyListState()
        private var t = 0L
        var accent = 0

        /** 화면 키보드 높이(dp) — 앱 뿌리(MoonletApp)처럼 본문은 키보드 위에서 끝난다. */
        var keyboard by mutableStateOf(0)
        val spot = SnackbarSpot()
        val scene = ImageComposeScene(W * D, H * D, Density(D.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                accent = MoonletTheme.colors.accent.toArgb()
                val topBar = remember { TopBarState() }
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp, LocalKeyboardInsets provides WindowInsets(bottom = keyboard.dp),
                    LocalSnackbar provides spot) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Column(Modifier.windowInsetsPadding(keyboardInsets)) {
                            MoonletTopBar(topBar)
                            CompositionLocalProvider(LocalTopBar provides topBar) {
                                if (owner == null) ChatSessionScreen(session, emptyFlow(), list, "", onBack = {}, onOpen = { _, _ -> },
                                    onOpenUrl = {}, onLeave = {}, live = false)
                                else CompositionLocalProvider(LocalLifecycleOwner provides owner) {
                                    ChatSessionScreen(session, emptyFlow(), list, "", onBack = {}, onOpen = { _, _ -> },
                                        onOpenUrl = {}, onLeave = {}, live = false)
                                }
                            }
                        }
                    }
                }
            }
        }

        /** 붙인 줄 위끝 — 보이는 줄 가운데 [keys]에 든 맨 위 줄의 목록 위끝에서 px. */
        fun topOf(keys: Set<String>): Int {
            val info = list.layoutInfo
            return info.visibleItemsInfo.first { it.key in keys }.offset - info.viewportStartOffset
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
            scene.sendPointerEvent(PointerEventType.Move, mid)
            repeat(3) { scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, dy)); frames(2) }
        }

        /**
         * 손가락으로 [dy]dp 끈다(음수 = 위로, 아래 내용을 보려는 방향). 첫 움직임부터 목록이 그만큼 받는다 — 데스크톱 트랙패드·바로 먹는 휠과 같은 길.
         * 끈 동안 프레임마다 [key] 줄 위끝 y를 [seen]에 적는다. 끝에 멈췄다 떼어 플링은 없다.
         */
        fun drag(dy: Float, seen: MutableList<Int>, key: String = "ev:91") {
            val start = Offset(W * D / 2f, H * D / 2f)
            val touch = androidx.compose.ui.input.pointer.PointerType.Touch
            scene.sendPointerEvent(PointerEventType.Press, start, type = touch, timeMillis = t / 1_000_000L)
            frames(1)
            for (i in 1..20) {
                scene.sendPointerEvent(PointerEventType.Move, start + Offset(0f, dy * D * i / 20), type = touch, timeMillis = t / 1_000_000L)
                frames(1)
                seen += list.layoutInfo.let { info -> info.visibleItemsInfo.firstOrNull { it.key == key }?.let { it.offset - info.viewportStartOffset } ?: Int.MIN_VALUE }
            }
            t += 500_000_000L
            scene.sendPointerEvent(PointerEventType.Move, start + Offset(0f, dy * D), type = touch, timeMillis = t / 1_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, start + Offset(0f, dy * D), type = touch, timeMillis = t / 1_000_000L)
        }

        fun save(name: String) = File(out, "$name.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)

        /**
         * 허락 답하기 입력창의 주 색 테두리 칸(dp: 왼·위·오른·아래, ChatAnswerTest와 같은 방법) — 입력창 칸(아래 [SnackbarSpot.composerHeight])에서만 본다.
         * 그 위 지금 턴 상태 줄(주 색 글)은 넣지 않는다.
         */
        fun accentBox(): FloatArray? {
            val b = Bitmap.makeFromImage(scene.render(t))
            var x0 = Int.MAX_VALUE; var y0 = Int.MAX_VALUE; var x1 = -1; var y1 = -1
            val from = b.height - (spot.composerHeight.value * D).toInt()
            for (y in from.coerceAtLeast(0) until b.height) for (x in 0 until b.width) if (b.getColor(x, y) == accent) {
                x0 = minOf(x0, x); y0 = minOf(y0, y); x1 = maxOf(x1, x); y1 = maxOf(y1, y)
            }
            if (x1 < 0) return null
            return floatArrayOf(x0 / D.toFloat(), y0 / D.toFloat(), x1 / D.toFloat(), y1 / D.toFloat())
        }

        /** 허락 답하기 입력창의 [한 번 허용]을 누른다 — 버튼 셋이 한 줄, 아래 안내 한 줄 위(ChatAnswerTest와 같은 자리). */
        fun allowOnce() {
            val (left, _, right, bottom) = assertNotNull(accentBox(), "허락 답하기 입력창이 보인다").toList()
            tap(left + (right - left) / 6f, bottom - 52f)
        }

        /** 지금 자리(첫 줄 번호 · 어긋남). */
        fun at() = list.firstVisibleItemIndex to list.firstVisibleItemScrollOffset

        /** 붙인 줄 [key] 위끝이 목록 위끝(위 여백 포함)에서 몇 px · 그 위 줄이 목록 위끝 아래에 조금이라도 보이나. */
        fun pinnedAt(key: String): Pair<Int, Boolean> {
            val info = list.layoutInfo
            val pin = info.visibleItemsInfo.first { it.key == key }
            val above = info.visibleItemsInfo.any { it.index < pin.index && it.offset + it.size > info.viewportStartOffset }
            return pin.offset - info.viewportStartOffset to above
        }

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

    /**
     * 보내고 바로 나갔다가(목록으로) 그사이 긴 답이 다 온 뒤 다시 들어온다(집주인 지시 LEADER-886): 맨 아래가 아니라 떠날 때 보던 자리 —
     * 맨 위에 붙어 있던 내 말부터 보이고, 아래로 [↓]. 기기에 둔 대화(내 말 + 생각 중)는 아래가 짧아 처음엔 맨 아래에 닿는데,
     * 예전에는 그때 따라가기가 켜져 받은 답 끝으로 내려갔다.
     */
    @Test
    fun reopenAfterSendShowsMyMessageNotTheEnd() {
        val cache = ChatCache(FileChatStore(Files.createTempDirectory("griffin-pin").toFile().path), CoroutineScope(Dispatchers.Unconfined),
            Dispatchers.Unconfined, gap = 0, reader = Dispatchers.Unconfined).apply { open("https://moonlet.test|1") }.handle()
        val repo = Repo(before(8))
        val first = ChatSession(repo, served.id, CoroutineScope(Dispatchers.Unconfined), cache = cache, now = { NOW }).also { runBlocking { it.load() } }
        Phone(first).use { s ->
            s.frames(40)
            s.send(repo, "질문")
            s.frames(60)
            repo.view = after(repo.view, "질문")
            repo.gate.complete(Unit)
            s.frames(80)
            assertEquals(12 * D to false, s.pinnedAt("ev:91"), "보낸 직후 내 말이 맨 위")
        } // 나감 — 그사이 긴 답이 끝까지 온다
        repo.view = finished(repo.view, 30)
        val again = ChatSession(repo, served.id, CoroutineScope(Dispatchers.Unconfined), cache = cache, now = { NOW })
        Phone(again).use { s ->
            s.frames(40) // 받기 전: 기기에 둔 대화
            runBlocking { again.load() }
            s.frames(80)
            s.save("reopen-after-send")
            val shown = s.list.layoutInfo.visibleItemsInfo.mapNotNull { it.key as? String }
            assertTrue("ev:91" in shown, "떠날 때 맨 위에 있던 내 말이 보인다: $shown")
            assertTrue("ev:94" !in shown, "답 끝(턴 끝 줄)으로 내려가지 않는다")
            assertTrue(s.moreToRead(), "아래에 새 답 — [↓]")
        }
    }

    /** 서버가 늘 [NOW]로 아는 세션 — 보낼 때 시간 구분선 판단이 시험마다 같게. */
    private fun session(repo: Repo) =
        ChatSession(repo, served.id, CoroutineScope(Dispatchers.Unconfined), now = { NOW }).also { runBlocking { it.load() } }

    /** 목록 끝 빈 칸 줄이 보이는 칸 안에서 시작한다 — 그 아래는 읽을 것이 없다([↓]를 띄우지 않는 조건, StickBottom.jumpShown). */
    private fun Phone.onlyBlankBelow(): Boolean {
        val info = list.layoutInfo
        val end = info.visibleItemsInfo.firstOrNull { it.key == FILLER_KEY } ?: return false
        return end.offset <= info.viewportEndOffset - info.afterContentPadding
    }

    /** 아래에 읽을 것이 남았다(입력창에 가려진 줄 포함) — [↓]가 뜨는 조건(StickBottom.more). */
    private fun Phone.moreToRead(): Boolean = list.canScrollForward && !onlyBlankBelow()

    /** 붙여 둔 채 긴 답의 끝: 마지막 줄 끝 + 줄 간격(= 빈 칸 줄 위끝)이 입력창 위(보이는 칸 끝)에 닿았다. */
    private fun Phone.atAnswerEnd(): Boolean {
        val info = list.layoutInfo
        val end = info.visibleItemsInfo.firstOrNull { it.key == FILLER_KEY } ?: return false
        return kotlin.math.abs(end.offset - (info.viewportEndOffset - info.afterContentPadding)) <= 1
    }

    /**
     * 보낸 내 말이 스크롤 없이 움직이지 않는다(집주인 지시 LEADER-780, UX-157): 보내기 → 말풍선 붙음 → 서버 줄 도착(30분 넘게 벌어졌으면
     * 시간 구분선과 함께) → 답이 화면보다 길게 스트리밍 → 끝난 답 줄로 바뀌며 짧아짐. 모든 프레임에서 붙인 줄(구분선 또는 내 말) 위끝이 같다.
     * 예전에는 서버 구분선이 말풍선 자리에 끼어 40dp 밀렸다가 다시 올라갔고("덜컥"), 답이 줄면 목록 끝이 모자라 내 말이 아래로 끌려왔다.
     * 서버 줄이 오며 맨 앞 옛 줄이 빠지면(slide) 목록이 붙잡던 말풍선 key가 사라져 옛 번호 자리로 한 프레임 튀었다 —
     * 내 말·명령어 줄이 위로 사라졌다 돌아오는 깜빡임(LEADER-880, Android 녹화).
     * 프레임마다 y는 build/griffin-pin/still-*.txt에 남긴다.
     */
    @Test
    fun sentMessageStaysPutThroughDividerAndShrinkingAnswer() {
        for (gap in listOf(3600.0, 60.0)) for (slide in listOf(0, 2)) { // 앞 이벤트와 1시간(구분선 있음) · 1분(구분선 없음) × 옛 줄 빠짐
            val divided = gap > 1800
            val name = (if (divided) "divider" else "no-divider") + if (slide > 0) "-slide" else ""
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
                repo.view = after(repo.view, "질문", divider = p.divider, slide = slide)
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
            assertTrue(s.atAnswerEnd(), "직접 하단에 도착했다")
            for (lines in listOf(41, 44, 50)) {
                repo.view = streaming(repo.view, lines)
                runBlocking { session.load() }
                s.frames(60)
                assertTrue(s.atAnswerEnd(), "같은 답변의 높이가 늘어도 하단을 따라간다: $lines")
                assertFalse(s.moreToRead(), "따라가는 동안은 [↓]가 없다: $lines")
            }
            repo.view = finished(repo.view, 50) // 지금 턴 줄이 끝난 답 줄로 바뀐다 — 첫 줄이 바뀌어도 사람이 움직인 것이 아니다
            runBlocking { session.load() }
            s.frames(60)
            assertTrue(s.atAnswerEnd(), "완료 메시지가 추가되어도 하단을 따라간다")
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

    /**
     * 답이 나오는 중 끝에서 휠을 더 내려도 끝을 계속 따라간다(#1177). 새 줄이 막 생겨 끝까지 조금 남은 프레임에 휠이 들어오면 꺼졌다 —
     * 그래서 굴리는 때를 한 프레임씩 바꿔 가며 본다. 보내고 끝까지 내린 대화(붙인 줄 있음)와 막 연 대화(없음) 둘 다, 조금씩·한꺼번에 오는 글 둘 다.
     * 위로 굴리면 지금처럼 꺼진다.
     */
    @Test
    fun wheelingFurtherDownAtTheEndKeepsFollowing() {
        val lost = mutableListOf<String>()
        for (pinned in listOf(true, false)) for (step in listOf(1, 20)) for (wait in 0..3) {
            val repo = Repo(if (pinned) before(8) else streaming(before(8), 20))
            val session = session(repo)
            Phone(session).use { s ->
                if (pinned) {
                    s.sent(repo, "더 내리기")
                    s.update(streaming(repo.view, 20), repo)
                    s.frames(200) // 글은 조금씩 드러난다 — 다 드러난 뒤 끝까지 내린다
                    s.wheel(10000f)
                }
                s.frames(200)
                fun ended() = if (pinned) s.atAnswerEnd() else !s.list.canScrollForward
                assertTrue(ended(), "끝에서 시작한다(붙임=$pinned 문단=$step 때=$wait): ${s.at()} " +
                    s.list.layoutInfo.let { i -> "끝=${i.viewportEndOffset - i.afterContentPadding} ${i.visibleItemsInfo.map { "${it.key}@${it.offset}+${it.size}" }}" })
                val mid = Offset(W * D / 2f, H * D / 3f)
                var lines = 20
                s.scene.sendPointerEvent(PointerEventType.Move, mid)
                s.update(streaming(repo.view, lines + step), repo, wait)
                lines += step
                repeat(3) { // 휠 세 칸 — 그 사이에도 글이 온다
                    s.scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, 1f))
                    s.frames(2)
                    lines += step
                    s.update(streaming(repo.view, lines), repo, 1)
                }
                s.frames(200)
                s.update(streaming(repo.view, lines + 1), repo, 200)
                if (!ended()) lost += "붙임=$pinned 문단=$step 때=$wait"
                s.wheel(-20f)
                s.frames(30)
                val read = s.at()
                s.update(streaming(repo.view, lines + 5), repo)
                assertEquals(read, s.at(), "위로 올려 읽으면 따라가지 않는다")
            }
        }
        assertTrue(lost.isEmpty(), "끝에서 더 내려도 따라간다 — 꺼진 때 ${lost.size}/16: $lost")
    }

    /** 보내고 서버 줄까지 받은 뒤(지키기). */
    private fun Phone.sent(repo: Repo, text: String) {
        frames(40)
        send(repo, text)
        repo.view = after(repo.view, text)
        repo.gate.complete(Unit)
        frames(80)
    }

    private fun Phone.update(view: ChatView, repo: Repo, n: Int = 60) {
        repo.view = view
        runBlocking { session.load() }
        frames(n)
    }

    /** [↓ 맨 아래로]를 누른다 — 입력창 위 8dp, 버튼 40dp의 가운데. */
    private fun Phone.pressJump() = tap(W / 2f, H - spot.composerHeight.value - 8 - 20)

    /**
     * 짧은 지금 턴으로 돌아오면 처음 보냈을 때처럼 내 말이 맨 위(#604): 앞 대화를 올려 보다가 직접 내려오기 · [↓] 둘 다.
     * 아래 빈 칸은 스크롤했다고 없어지지 않고, 빈 칸만 남았을 때는 [↓]가 없다.
     */
    @Test
    fun shortTurnComesBackWithTheQuestionOnTop() {
        for (byButton in listOf(false, true)) {
            val name = if (byButton) "button" else "wheel"
            val repo = Repo(before(8))
            val session = session(repo)
            Phone(session).use { s ->
                s.sent(repo, "짧은 턴")
                s.update(finished(repo.view, 2), repo)
                assertEquals(12 * D to false, s.pinnedAt("ev:91"), "보낸 직후 내 말이 맨 위($name)")
                s.wheel(-1f) // 조금만 올린다 — 아래는 빈 칸뿐
                s.frames(30)
                assertTrue(s.topOf(setOf("ev:91")) > 12 * D, "올렸다($name)")
                assertFalse(s.moreToRead(), "빈 칸만 남았을 때는 [↓]가 없다($name)")
                s.wheel(-200f) // 앞 대화를 읽으러 멀리 올린다
                s.frames(30)
                assertTrue(s.moreToRead(), "아래에 지금 턴이 남았다 — [↓]($name)")
                if (byButton) s.pressJump() else s.wheel(10000f)
                s.frames(60)
                s.save("short-back-$name")
                assertEquals(12 * D to false, s.pinnedAt("ev:91"), "돌아오면 처음 보냈을 때처럼 내 말이 맨 위($name)")
                assertTrue(s.onlyBlankBelow(), "빈 칸이 남아 있다($name)")
                assertFalse(s.moreToRead(), "[↓]가 없다($name)")
            }
        }
    }

    /**
     * 하단 추종 중 답이 줄어 한 화면보다 짧아지면 내 말이 맨 위에 머문다 — 아래로 내려앉지 않고, 줄어드는 프레임에 내려갔다 올라오지 않는다(#604).
     * 따라가기는 [↓]로 · 직접 끝까지 내려와서 둘 다. 프레임마다 y는 build/griffin-pin/shrink-*.txt.
     */
    @Test
    fun followingAShrinkingAnswerKeepsTheQuestionOnTop() {
        for (byButton in listOf(false, true)) {
            val name = if (byButton) "button" else "wheel"
            val repo = Repo(before(8))
            val session = session(repo)
            Phone(session).use { s ->
                s.sent(repo, "줄어드는 답")
                s.update(streaming(repo.view, 40), repo)
                assertTrue(s.moreToRead(), "답이 화면보다 길다 — 자동으로 내려가지 않고 [↓]($name)")
                assertEquals(12 * D to false, s.pinnedAt("ev:91"), "내 말 자리 그대로($name)")
                if (byButton) s.pressJump() else s.wheel(10000f)
                s.frames(60)
                assertTrue(s.atAnswerEnd(), "끝을 따라간다($name)")
                val ys = mutableListOf<Int?>()
                repo.view = streaming(repo.view, 1) // 답이 짧아진다(다시 정리됨)
                runBlocking { session.load() }
                repeat(40) { s.frames(1); ys += s.list.layoutInfo.visibleItemsInfo.firstOrNull { it.key == "ev:91" }?.let { it.offset - s.list.layoutInfo.viewportStartOffset } }
                File(out, "shrink-$name.txt").writeText(ys.joinToString("\n"))
                s.save("shrink-$name")
                assertEquals(12 * D to false, s.pinnedAt("ev:91"), "짧아져도 내 말이 맨 위($name)")
                val seen = ys.filterNotNull()
                assertTrue(seen.all { it <= 12 * D + 1 }, "줄어드는 동안 내 말이 맨 위보다 아래로 내려가지 않는다($name): $seen")
                s.update(streaming(repo.view, 2), repo) // 짧은 채로 다시 조금 는다(이 화면은 3문단쯤부터 한 화면보다 길다) — 따라가기 그대로, 내 말 그대로
                assertEquals(12 * D to false, s.pinnedAt("ev:91"), "짧은 답이 늘어도 내 말이 맨 위($name)")
                s.update(streaming(repo.view, 40), repo) // 다시 화면보다 길어진다 — 끝을 따라간다
                assertTrue(s.atAnswerEnd(), "다시 길어지면 끝을 따라간다($name)")
            }
        }
    }

    /** 지키는 동안 답이 줄면 빈 칸이 늘어 내 말 자리를 지킨다 — 짧아진 뒤 아래는 빈 칸뿐이라 [↓]가 없다(#604). */
    @Test
    fun holdingThroughAShrinkingAnswerKeepsTheQuestionPut() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.sent(repo, "지키기")
            s.update(streaming(repo.view, 40), repo)
            assertTrue(s.moreToRead())
            s.update(streaming(repo.view, 2), repo)
            assertEquals(12 * D to false, s.pinnedAt("ev:91"))
            assertFalse(s.moreToRead(), "빈 칸만 남았다")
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

    /*
     * 사람이 끝까지 직접 내리기 전에는 답을 따라 내려가지 않는다(집주인 지시 LEADER-1477) — 질문을 어떻게 보냈든 같다.
     * 경로 1: 입력창으로 보냈는데 답이 짧다(보낸 자리가 곧 끝) — 살짝 건드림 · 앱을 배경에 두었다 돌아옴.
     * 경로 2: 선택지 카드(답하기 입력창)로 답했다. 경로 3: 대기열에 넣은 글이 나중에 실제 턴이 됐다.
     */

    @Test
    fun touchingAShortAnswerDoesNotFollowItWhenItGrows() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.sent(repo, "짧은 답")
            s.update(streaming(repo.view, 1), repo)
            assertEquals(12 * D to false, s.pinnedAt("ev:91"), "보낸 직후 내 말이 맨 위")
            s.wheel(-1f) // 살짝 올렸다가
            s.frames(30)
            s.wheel(10000f) // 다시 내려온다 — 짧은 답이라 끝 = 보낸 자리
            s.frames(60)
            assertEquals(12 * D to false, s.pinnedAt("ev:91"), "보낸 자리로 돌아왔다")
            s.update(streaming(repo.view, 40), repo) // 답이 한 화면을 넘는다
            s.save("leader1477-1-short-touch")
            assertEquals(12 * D to false, s.pinnedAt("ev:91"), "끝까지 내린 적이 없으니 내 말 자리 그대로")
            assertTrue(s.moreToRead(), "아래 남은 답은 [↓]로")
            s.wheel(10000f) // 이제 사람이 답 끝까지 직접 내린다
            s.frames(60)
            assertTrue(s.atAnswerEnd(), "답 끝에 닿았다")
            s.update(streaming(repo.view, 44), repo)
            assertTrue(s.atAnswerEnd(), "직접 끝까지 내린 뒤에는 따라간다")
        }
    }

    @Test
    fun comingBackFromBackgroundWhileHoldingDoesNotFollow() {
        val owner = object : LifecycleOwner {
            val registry = LifecycleRegistry.createUnsafe(this).apply { currentState = Lifecycle.State.RESUMED }
            override val lifecycle: Lifecycle get() = registry
        }
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session, owner).use { s ->
            s.sent(repo, "배경")
            s.update(streaming(repo.view, 1), repo)
            assertEquals(12 * D to false, s.pinnedAt("ev:91"))
            owner.registry.currentState = Lifecycle.State.CREATED // 앱을 배경으로
            s.frames(10)
            owner.registry.currentState = Lifecycle.State.RESUMED // 돌아와
            s.frames(10)
            s.update(streaming(repo.view, 2), repo) // 새 답을 받는다(아직 짧다 — 보낸 자리가 곧 끝)
            s.update(streaming(repo.view, 40), repo) // 답이 한 화면을 넘는다
            s.save("leader1477-1-resume")
            assertEquals(12 * D to false, s.pinnedAt("ev:91"), "돌아왔다고 따라가지 않는다 — 내 말 자리 그대로")
            assertTrue(s.moreToRead(), "아래 남은 답은 [↓]로")
        }
    }

    private val permissionAsk = AskCard(5, "permission", tool = "Bash", summary = "ls build")

    @Test
    fun answeringAnAskCardAtTheBottomDoesNotFollow() {
        // 화면을 막 열어 붙인 줄이 없다 — 맨 아래에서 따라가는 중에 질문 카드가 왔다
        val repo = Repo(streaming(before(8), 40).copy(asks = listOf(permissionAsk)))
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(60)
            assertFalse(s.list.canScrollForward, "맨 아래")
            s.allowOnce()
            assertTrue("answer" in repo.ops, "[한 번 허용]으로 답했다")
            // 질문 카드가 빠지고 답하기 입력창이 보통 입력창으로 돌아온다 — 목록 아래 여백이 바뀌어 목록이 스스로 자리를 고칠 수 있다(따라가기 아님)
            s.update(streaming(repo.view, 44).copy(asks = emptyList()), repo)
            val read = s.at()
            s.update(streaming(repo.view, 48), repo)
            s.update(streaming(repo.view, 52), repo)
            s.save("leader1477-2-ask-unpinned")
            assertEquals(read, s.at(), "답한 자리 그대로 — 답을 따라 내려가지 않는다")
            assertTrue(s.list.canScrollForward, "아래 남은 답은 [↓]로")
            s.wheel(10000f) // 사람이 맨 아래까지 내린다
            s.frames(60)
            s.update(streaming(repo.view, 56), repo)
            assertFalse(s.list.canScrollForward, "직접 맨 아래로 내린 뒤에는 따라간다")
        }
    }

    @Test
    fun answeringAnAskCardWhileFollowingAPinnedTurnStopsFollowing() {
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.sent(repo, "질문 카드")
            s.update(streaming(repo.view, 40), repo)
            s.wheel(10000f) // 끝까지 내려 따라가는 중
            s.frames(60)
            s.update(streaming(repo.view, 41).copy(asks = listOf(permissionAsk)), repo)
            assertTrue(s.atAnswerEnd(), "따라가는 중")
            s.allowOnce()
            assertTrue("answer" in repo.ops, "[한 번 허용]으로 답했다")
            val read = s.at()
            s.update(streaming(repo.view, 45).copy(asks = emptyList()), repo)
            s.update(streaming(repo.view, 50), repo)
            s.save("leader1477-2-ask-pinned")
            assertEquals(read, s.at(), "답한 자리 그대로 — 답을 따라 내려가지 않는다")
            assertTrue(s.moreToRead(), "아래 남은 답은 [↓]로")
        }
    }

    @Test
    fun queuedMessagePinsWhenItBecomesTheTurn() {
        val answering = streaming(before(8), 40).copy(composer = served.composer.copy(queues = true, stop = true))
        val repo = Repo(answering)
        val session = session(repo)
        Phone(session).use { s ->
            s.frames(60)
            s.send(repo, "다음 질문")
            val p = session.pending.single()
            assertTrue(p.inQueue, "답하는 중이라 대기열로")
            repo.view = repo.view.copy(seq = repo.view.seq + 1, waiting = Waiting(listOf(WaitingItem(1, "다음 질문", cid = p.cid))))
            repo.gate.complete(Unit)
            s.frames(60)
            // 앞 턴이 끝나고 대기열 글이 실제 턴이 된다 — 새 내 말 줄 + 생각 중, 새 pin
            val done = finished(repo.view, 40)
            s.update(done.copy(seq = done.seq + 2, items = done.items + ChatItem("ev:95", "user", text = "다음 질문", cid = p.cid),
                live = LiveTurn(status = LiveStatus("생각 중 · 1초", working = true)), waiting = null, pin = "ev:95"), repo, 80)
            s.save("leader1477-3-queued")
            assertEquals(12 * D to false, s.pinnedAt("ev:95"), "대기열 글도 실제 턴이 되면 내 말을 맨 위에 붙인다")
            s.update(streaming(repo.view, 40), repo)
            assertEquals(12 * D to false, s.pinnedAt("ev:95"), "답이 한 화면을 넘어도 내 말 자리 그대로")
            assertTrue(s.moreToRead(), "아래 남은 답은 [↓]로")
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

    /**
     * 지금 턴이 도는 중: 명령어 [tools]개 묶음(서버 cc_view.py 꼴 `tools:<첫 seq>`) + "생각 중 · [secs]초".
     * 서버는 그 턴을 내 말부터 다시 보낸다(changed_only) — 앱이 받아 풀면 값은 같고 객체는 새것이라 모든 줄을 새 객체로 준다.
     */
    private fun working(v: ChatView, tools: Int, secs: Int) = v.copy(
        seq = 91 + tools,
        items = v.items.filterNot { it.key == "tools:92" }.map { it.copy() } + listOfNotNull(
            if (tools > 0) ChatItem("tools:92", "tools", title = "명령어 ${tools}개 실행됨", lines = (1..tools).map { ToolLine("ls 폴더-$it") }) else null,
        ),
        live = LiveTurn(status = LiveStatus("생각 중 · ${secs}초", working = true)),
    )

    /** 목록 위끝부터 [key] 줄 위끝까지 장면 픽셀의 지문 — 그 사이(내 말풍선 · 그 아래 줄)가 한 프레임이라도 다르게 그려지면 바뀐다. */
    private fun Phone.print(key: String): Int {
        val info = list.layoutInfo
        val bottom = (info.visibleItemsInfo.firstOrNull { it.key == key } ?: return -1).offset + info.beforeContentPadding
        val b = org.jetbrains.skia.Bitmap.makeFromImage(scene.render(0))
        var h = 1
        for (y in 0 until bottom.coerceAtMost(b.height)) for (x in 0 until b.width step 3) h = 31 * h + b.getColor(x, y)
        return h
    }

    /**
     * 답을 쓰는 동안 맨 위 "내 말풍선 + 명령어 N개" 묶음이 깜빡이지 않는다(집주인 지시 LEADER-880). 명령어가 하나씩 늘고 "생각 중 · N초"가
     * 매초 바뀌며 서버가 그 턴을 내 말부터 다시 보내는 동안, 프레임마다 내 말 위끝 y와 그 위·사이 픽셀 지문을 잰다 — 지키기 · 따라가기 둘 다.
     * 값은 build/griffin-pin/working-*.txt.
     */
    @Test
    fun pinnedTurnDoesNotFlickerWhileCommandsRun() {
        for (byButton in listOf(false, true)) {
            val name = if (byButton) "follow" else "hold"
            val repo = Repo(before(8))
            val session = session(repo)
            Phone(session).use { s ->
                s.sent(repo, "이거 로그있어?")
                // 따라가기: 앞서 긴 답이 와서 [↓]로 끝을 따라가던 중 — 다음 갱신부터 지금 턴은 명령어 묶음과 "생각 중"만 남아 한 화면보다 짧다
                if (byButton) { s.update(streaming(repo.view, 40), repo); s.pressJump(); s.frames(60) }
                val log = mutableListOf<String>()
                val ys = mutableListOf<Int>()
                var last: Int? = null
                var blinks = 0
                val prints = mutableListOf<Int>()
                for (tick in 1..8) {
                    val tools = (tick + 1) / 3
                    s.update(working(repo.view, tools, tick), repo, 0)
                    val stableFrom = prints.size
                    repeat(20) { f ->
                        s.frames(1)
                        val y = s.list.layoutInfo.let { info -> info.visibleItemsInfo.firstOrNull { it.key == "ev:91" }?.let { it.offset - info.viewportStartOffset } ?: Int.MIN_VALUE }
                        // 묶음 줄이 이번 갱신에서 새로 바뀐 첫 프레임 뒤로는 그대로여야 한다 — 내 말 위끝 · 묶음 아래 "생각 중" 줄 위끝까지
                        val p = s.print(LIVE_KEY)
                        if (tick > 1 || !byButton) ys += y // 따라가기는 긴 답이 짧아지는 첫 갱신에 내 말이 맨 위로 온다 — 그 뒤부터 잰다
                        prints += p
                        log += "$tick\t$f\t$tools\t$y\t$p"
                        if (last != null && last != p && f > 1) blinks++
                        last = p
                    }
                    assertTrue(prints.subList(stableFrom + 2, prints.size).distinct().size == 1, "갱신 사이에 다시 그려지지 않는다($name, tick $tick)")
                }
                File(out, "working-$name.txt").writeText(log.joinToString("\n"))
                val top = ys.first()
                assertTrue(ys.all { kotlin.math.abs(it - top) <= 1 }, "내 말 위끝은 그대로($name): ${ys.distinct()}")
                assertEquals(0, blinks, "갱신 사이 프레임에 내 말풍선·묶음이 다시 그려지지 않는다($name)")
            }
        }
    }

    /**
     * 내 말을 맨 위에 붙여 둔 채 아래에 읽을 것이 없으면, 아래로 끌거나 휠을 굴려도 화면이 움직이지 않는다(집주인 지시 LEADER-880 — 데스크톱에서
     * "스크롤할 게 없는데도 잠깐 올라갔다 내려온다"). 예전에는 첫 움직임이 넉넉한 빈 칸 속으로 들어간 뒤, 사람이 움직였다며 빈 칸을 딱 맞게
     * 줄여 목록이 끝으로 되돌아왔다. 그 뒤 빈 곳을 눌러 입력창이 접히면 내 말이 아래로 내려앉았다.
     * 보낸 직후 · 생각 중 · 답 끝 셋 다. 프레임마다 y는 build/griffin-pin/wheel-*.txt.
     */
    @Test
    fun scrollingDownIntoTheBlankDoesNotMoveThePinnedTurn() {
        for (state in listOf("sent", "thinking", "answered")) {
            val name = state
            val live = state != "answered"
            val repo = Repo(before(8))
            val session = session(repo)
            Phone(session).use { s ->
                s.sent(repo, "휠")
                when (state) {
                    "thinking" -> s.update(working(repo.view, 2, 9), repo)
                    "answered" -> s.update(finished(repo.view, 2), repo)
                }
                val top = s.topOf(setOf("ev:91"))
                assertEquals(12 * D, top)
                val ys = mutableListOf<Int>()
                s.drag(-80f, ys) // 손가락·트랙패드 — 첫 움직임부터 목록이 받는다
                repeat(40) { s.frames(1); ys += s.topOf(setOf("ev:91")) }
                val mid = Offset(W * D / 2f, H * D / 3f)
                s.scene.sendPointerEvent(PointerEventType.Move, mid)
                // 띄엄띄엄 한 칸씩 · 몰아서 빠르게(데스크톱 휠을 연달아 굴림)
                for ((dy, gap) in listOf(1f to 15, 3f to 15, 1f to 2, 1f to 2, 1f to 2, 2f to 1, 2f to 1, 1f to 15)) {
                    s.scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, dy))
                    repeat(gap) { s.frames(1); ys += s.topOf(setOf("ev:91")) }
                }
                repeat(40) { s.frames(1); ys += s.topOf(setOf("ev:91")) }
                s.tap(W / 2f, H / 3f) // 빈 곳을 눌러 입력창이 접힌다(Enter로 보낸 뒤라 펼쳐져 있다)
                repeat(30) { s.frames(1); ys += s.topOf(setOf("ev:91")) }
                File(out, "wheel-$name.txt").writeText(ys.joinToString("\n"))
                assertTrue(ys.all { it == top }, "아래로 끌거나 굴려도 내 말이 한 프레임도 움직이지 않는다($name): ${ys.distinct()}")
                assertFalse(s.moreToRead(), "[↓]가 없다($name)")
                if (live) {
                    s.update(working(repo.view, 3, 10), repo) // 굴린 뒤에도 지킨다 — 명령어가 늘어도 그대로
                    assertEquals(top, s.topOf(setOf("ev:91")), "굴린 뒤 갱신에도 그대로($name)")
                }
                s.wheel(-1f) // 위로는 앞 대화가 있으니 움직인다
                s.frames(30)
                assertTrue(s.topOf(setOf("ev:91")) > top, "위로 굴리면 앞 대화로 올라간다($name)")
            }
        }
        // 아래에 읽을 것이 있으면 끈 만큼 내려 읽는다 — 위 시험의 끌기가 목록에 닿는다는 것도 함께 본다
        val repo = Repo(before(8))
        val session = session(repo)
        Phone(session).use { s ->
            s.sent(repo, "긴 답")
            s.update(streaming(repo.view, 40), repo)
            val ys = mutableListOf<Int>()
            s.drag(-80f, ys)
            s.frames(30)
            assertTrue(ys.last() < 12 * D - 60 * D, "긴 답은 끈 만큼 내려 읽는다: ${ys.distinct().take(5)}")
        }
    }

    private companion object {
        const val LIVE_KEY = "#live"
        const val W = 360
        const val H = 640
        const val D = 2

        /** 시험의 "지금"(2026-11-12 오후, epoch 초). */
        const val NOW = 1_794_470_000.0
    }
}
