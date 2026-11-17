package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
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
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.DocBlock
import com.stellaforge.moonlet.core.griffin.FileGriffinStore
import com.stellaforge.moonlet.core.griffin.ComposerSpec
import com.stellaforge.moonlet.core.griffin.GriffinCache
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinStore
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.LiveTurn
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.TextRun
import com.stellaforge.moonlet.core.griffin.ToolLine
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
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat

/**
 * 그리핀 알파 앱 쪽 상태(LEADER-724 3): 쓰던 글·스크롤 자리·펼친 도구 묶음·마지막 대화를 기기(파일)에 두고, 앱을 껐다 켠 것처럼
 * 새 세션 상태를 만들면 서버 답 전에 그것부터 보인 뒤 바뀐 것만 받아 붙인다. 대화 안 찾기는 상단 바 돋보기를 실제로 눌러 연다.
 * 그림은 build/griffin-memory/에 남긴다(PR·결과 첨부용).
 */
@OptIn(ExperimentalComposeUiApi::class)
class GriffinMemoryTest {
    private val out = File("build/griffin-memory").apply { mkdirs() }

    /** 서버 대화 하나: 내 말 · 답 · 도구 묶음이 [n]턴. 3턴마다 "pytest"가 든 답. */
    private fun conversation(n: Int, seq: Int = n * 3) = GriffinView(
        id = 3, title = "테스트 고치기", subtitle = "대기 · moonlet", seq = seq,
        items = (1..n).flatMap { i ->
            listOf(
                ChatItem("ev:${i}u", "user", text = "$i 번째 부탁이에요. 다음 단계를 해 주세요."),
                ChatItem("ev:${i}a", "answer", doc = listOf(DocBlock(runs = listOf(TextRun(
                    if (i % 3 == 0) "$i 단계: uv run pytest 로 서버 시험을 돌렸어요. 모두 통과했어요." else "$i 단계를 마쳤어요. 바꾼 파일을 정리했어요.",
                ))))),
                ChatItem("tools:$i", "tools", title = "명령 2개 실행", lines = listOf(ToolLine("$ git status"), ToolLine(if (i == 2) "$ uv run pytest -n 0" else "$ ls"))),
            )
        },
    )

    private class Repo(var next: GriffinView) : GriffinRepository {
        val since = mutableListOf<Int?>()
        var gate: CompletableDeferred<Unit>? = null
        override suspend fun view(sid: Int, pages: Int, since: Int?): GriffinView {
            this.since += since
            gate?.await()
            return next
        }
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
    }

    private fun dir() = Files.createTempDirectory("griffin-memory").toFile()

    /** 쓰기를 기다리지 않는 기기 기억(시험은 바로 써야 다음 "앱 실행"이 읽는다). */
    private fun cache(dir: File, store: GriffinStore = FileGriffinStore(dir.path)) =
        GriffinCache(store, CoroutineScope(Dispatchers.Unconfined), Dispatchers.Unconfined, gap = 0, reader = Dispatchers.Unconfined)
            .apply { open("https://moonlet.test|1") }.handle()

    /** 디스크를 몇 번 읽었나 센다. */
    private class Counting(dir: File) : GriffinStore {
        private val file = FileGriffinStore(dir.path)
        var reads = 0
        override fun read(name: String) = file.read(name).also { reads++ }
        override fun write(name: String, value: String?) = file.write(name, value)
        override fun clear() = file.clear()
    }

    @Test
    fun creatingSessionOnScreenDoesNotReadDiskAndLateRestoreKeepsWhatWasTouched() = runBlocking {
        val d = dir()
        GriffinSession(Repo(conversation(4)), 3, CoroutineScope(Dispatchers.Unconfined), cache = cache(d)).apply {
            load()
            text = androidx.compose.ui.text.input.TextFieldValue("쓰다 만 글")
        }
        // 앱을 껐다 켬: 화면(컴포지션)에서 세션 상태를 만들 때는 디스크를 보지 않는다(#585)
        val store = Counting(d)
        val signedIn = cache(d, store) // 로그인 때 기기 주인 확인(#580)으로 한 번 읽는다
        val reads = store.reads
        val opened = GriffinSession(Repo(conversation(4)), 3, CoroutineScope(Dispatchers.Unconfined), cache = signedIn)
        assertEquals(reads, store.reads, "만들 때 디스크를 읽지 않는다")
        assertNull(opened.view)
        opened.restore()
        assertTrue(store.reads > reads)
        assertEquals(conversation(4).items.map { it.key }, opened.view?.items?.map { it.key }, "화면 밖에서 읽어 채운다")
        assertTrue(opened.stale)
        assertEquals("쓰다 만 글", opened.text.text)
        // 같은 실행에서 다시 열면 메모리에서 바로
        val c = cache(d, store)
        GriffinSession(Repo(conversation(4)), 3, CoroutineScope(Dispatchers.Unconfined), cache = c).restore()
        val before = store.reads
        val again = GriffinSession(Repo(conversation(4)), 3, CoroutineScope(Dispatchers.Unconfined), cache = c)
        assertNotNull(again.view, "이 실행이 읽은 것은 만들자마자 보인다")
        assertEquals("쓰다 만 글", again.text.text)
        assertEquals(before, store.reads)
        // 읽기가 늦게 끝나도 그새 사람이 쓴 글·보인 대화를 덮지 않는다
        val late = GriffinSession(Repo(conversation(4)), 3, CoroutineScope(Dispatchers.Unconfined), cache = cache(d))
        late.seed(GriffinHandoff(PendingSend(key = "c1", text = "보낸 글", files = emptyList()), "새 제목", null, ComposerSpec(), focused = false))
        late.text = androidx.compose.ui.text.input.TextFieldValue("새로 쓴 글")
        late.restore()
        assertEquals("새로 쓴 글", late.text.text)
        assertEquals("새 제목", late.view?.title, "넘겨받은 대화를 기기 기억으로 바꾸지 않는다")
    }

    @Test
    fun reopenShowsSavedConversationAndDraftThenFetchesOnlyChanges() = runBlocking {
        val d = dir()
        val first = conversation(4).copy(live = LiveTurn(doc = listOf(DocBlock(runs = listOf(TextRun("쓰는 중"))))))
        GriffinSession(Repo(first), 3, CoroutineScope(Dispatchers.Unconfined), cache = cache(d)).apply {
            load()
            text = androidx.compose.ui.text.input.TextFieldValue("쓰다 만 글")
            toggleFold("tools:2")
        }
        // 앱을 껐다 켬: 새 기기 기억 + 새 세션 상태. 서버는 아직 답하지 않는다
        val more = conversation(5)
        val repo = Repo(more.copy(delta = true, items = more.items.map { if (it.key.startsWith("ev:5") || it.key == "tools:5") it else ChatItem(it.key, same = true) }))
        repo.gate = CompletableDeferred()
        val again = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined), cache = cache(d))
        again.restore() // 화면에서는 run()이 첫 받기 전에 부른다
        val shown = assertNotNull(again.view, "서버 답 전에 마지막 대화가 보인다")
        assertEquals(first.items.map { it.key }, shown.items.map { it.key })
        assertNull(shown.live, "지금 도는 턴은 두지 않는다(지난 상태)")
        assertTrue(again.stale)
        assertEquals("쓰다 만 글", again.text.text)
        assertEquals(true, again.unfolded["tools:2"], "펼친 도구 묶음도 남는다")
        val job = launch(Dispatchers.Unconfined) { again.load() }
        repo.gate!!.complete(Unit)
        job.join()
        assertEquals(listOf<Int?>(12), repo.since, "기기에 둔 대화의 seq로 바뀐 것만 묻는다")
        assertEquals(more.items.map { it.key }, again.view!!.items.map { it.key }, "바뀐 줄을 이어 붙인다")
        assertTrue(!again.stale)
        // 보내면 입력창이 비고 기기에서도 지워진다
        again.send()
        assertEquals("", GriffinSession(Repo(more), 3, CoroutineScope(Dispatchers.Unconfined), cache = cache(d)).also { it.restore() }.text.text)
    }

    @Test
    fun reopenReturnsToScrollSpotOrBottom() {
        val d = dir()
        val view = conversation(12)
        // 1) 위로 올려 읽다가 앱을 끔
        val read = Screen(GriffinSession(Repo(view), 3, CoroutineScope(Dispatchers.Unconfined), cache = cache(d)).also { runBlocking { it.load() } })
        val spot = read.use { s ->
            s.frames(30)
            assertEquals("tools:12", s.lastShown(), "처음엔 맨 아래")
            s.wheel(-6f, 20)
            s.save("1-scrolled-up")
            s.firstRow()
        }
        assertTrue(spot.startsWith("ev:") || spot.startsWith("tools:"))
        // 2) 다시 켜면 그 자리 — 서버 답을 기다리는 동안에도
        val repo = Repo(view).apply { gate = CompletableDeferred() }
        Screen(GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined), cache = cache(d))).use { s ->
            s.frames(30)
            s.save("2-reopened-same-spot")
            assertEquals(spot, s.firstRow(), "마지막에 보던 줄로 연다")
            repo.gate!!.complete(Unit)
            s.frames(30)
            assertEquals(spot, s.firstRow(), "받은 뒤에도 그 자리")
            // 맨 아래까지 내리고 끔
            s.wheel(10f, 40)
            assertEquals("tools:12", s.lastShown())
        }
        // 3) 맨 아래에서 껐으면 다음에도 맨 아래
        Screen(GriffinSession(Repo(view), 3, CoroutineScope(Dispatchers.Unconfined), cache = cache(d))).use { s ->
            s.frames(30)
            assertEquals("tools:12", s.lastShown())
        }
    }

    /**
     * 맨 아래에서 떠났는데 그 뒤 답이 더 왔다(LEADER-886) — 다시 열면 맨 아래가 아니라 떠날 때 보던 자리, 아래로 [↓].
     * (a) 목록으로 나갔다 다시 들어옴(같은 실행 — 메모리 기억)과 (c) 앱을 껐다 켬(디스크 기억) 둘 다. 기기에 둔 옛 대화는 아래가 짧아
     * 처음엔 맨 아래에 닿는데, 그때 따라가기가 켜져 새 답이 오자 맨 아래로 내려갔다.
     */
    @Test
    fun reopenAfterNewAnswersShowsWhereLeft() {
        for (sameRun in listOf(true, false)) {
            val d = dir()
            val c = cache(d)
            val left = Screen(GriffinSession(Repo(conversation(12)), 3, CoroutineScope(Dispatchers.Unconfined), cache = c).also { runBlocking { it.load() } })
            val seen = left.use { s ->
                s.frames(30)
                assertEquals("tools:12", s.lastShown(), "맨 아래에서 떠난다")
                s.shownKeys().filterNot { it.startsWith("#") }
            }
            val repo = Repo(conversation(16)).apply { gate = CompletableDeferred() }
            Screen(GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined), cache = if (sameRun) c else cache(d))).use { s ->
                s.frames(30)
                assertEquals("tools:12", s.lastShown(), "받기 전엔 기기에 둔 대화의 끝")
                repo.gate!!.complete(Unit)
                s.frames(60)
                s.save("6-reopen-new-answers-${if (sameRun) "same-run" else "restart"}")
                // 보던 줄 그대로 — 그 아래(입력창 뒤)에 새 답 첫 줄이 비칠 뿐이다
                assertEquals(seen, s.shownKeys().filterNot { it.startsWith("#") }.take(seen.size), "새 답이 와도 떠날 때 보던 줄 그대로($sameRun)")
                assertTrue("tools:16" !in s.shownKeys())
                assertTrue(s.jumpShown(), "아래에 새 답 — [↓]")
                // 아래로 내리면 새 답이 이어진다
                s.wheel(10f, 60)
                assertEquals("tools:16", s.lastShown())
            }
            // 그대로 다시 열면(새 답 없음) 지금처럼 맨 아래
            Screen(GriffinSession(Repo(conversation(16)), 3, CoroutineScope(Dispatchers.Unconfined), cache = if (sameRun) c else cache(d))).use { s ->
                s.frames(60)
                assertEquals("tools:16", s.lastShown(), "새 답이 없으면 맨 아래($sameRun)")
                assertTrue(!s.jumpShown())
            }
        }
    }

    /** (b) 화면을 연 채 앱을 배경으로 보냈다 돌아옴(LEADER-886): 배경 동안 온 답을 따라 내려가지 않는다. 새 답이 없으면 맨 아래 그대로 따라간다. */
    @Test
    fun backgroundReturnKeepsSpotWhenAnswersArrived() {
        val owner = object : LifecycleOwner {
            val registry = LifecycleRegistry.createUnsafe(this).apply { currentState = Lifecycle.State.RESUMED }
            override val lifecycle: Lifecycle get() = registry
        }
        val repo = Repo(conversation(12))
        val session = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        Screen(session, owner).use { s ->
            s.settle { session.view != null }
            s.frames(30)
            assertEquals("tools:12", s.lastShown())
            val seen = s.shownKeys().filterNot { it.startsWith("#") }
            // 배경에서 돌아옴, 새 답 없음 — 맨 아래 그대로, 따라가기도 그대로
            owner.registry.currentState = Lifecycle.State.CREATED
            s.settle()
            owner.registry.currentState = Lifecycle.State.RESUMED
            val n = session.fresh
            s.settle { session.fresh > n }
            s.frames(30)
            assertEquals("tools:12", s.lastShown())
            assertTrue(!s.jumpShown(), "새 답이 없으면 맨 아래 그대로")
            // 배경 동안 답이 더 옴 — 돌아와 받아도 보던 자리 그대로
            owner.registry.currentState = Lifecycle.State.CREATED
            s.settle()
            repo.next = conversation(16)
            owner.registry.currentState = Lifecycle.State.RESUMED
            val m = session.fresh
            s.settle { session.fresh > m }
            s.frames(60)
            s.save("7-background-new-answers")
            assertEquals(seen, s.shownKeys().filterNot { it.startsWith("#") }.take(seen.size), "돌아와도 떠날 때 보던 줄")
            assertTrue(s.jumpShown())
        }
    }

    @Test
    fun findOpensFromTopBarAndMovesBetweenHits() {
        val view = conversation(12)
        val session = GriffinSession(Repo(view), 3, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        Screen(session).use { s ->
            s.frames(30)
            // 상단 바 오른쪽: [⋮] 48dp 왼쪽의 돋보기
            s.tap(Offset((WIDTH - 48 - 24) * DENSITY.toFloat(), (BAR / 2) * DENSITY.toFloat()))
            assertTrue(session.find.open, "돋보기를 누르면 찾기 칸이 열린다")
            session.find.query = "pytest"
            s.frames(40)
            val hits = listOf("tools:2", "ev:3a", "ev:6a", "ev:9a", "ev:12a")
            assertEquals(hits.last(), session.find.at, "가장 최근 맞은 줄부터")
            s.save("3-find-latest")
            assertTrue(s.marked() > 0, "맞은 글자를 칠한다")
            // 찾기 칸 오른쪽 [↑ 앞] — 칸 오른쪽 끝에서 [X] · [↓] · [↑] 순서(48dp씩)
            val y = s.findBarCenter()
            repeat(3) { s.tap(Offset((WIDTH - 16 - 48 * 2 - 24) * DENSITY.toFloat(), y)) }
            assertEquals("ev:3a", session.find.at, "↑ 세 번 → 앞으로 세 줄")
            s.save("4-find-prev")
            assertTrue("ev:3a" in s.shownKeys(), "고른 줄이 화면에 보인다")
            s.tap(Offset((WIDTH - 16 - 48 * 2 - 24) * DENSITY.toFloat(), y))
            assertEquals("tools:2", session.find.at)
            assertEquals(true, session.unfolded["tools:2"], "접힌 도구 묶음 안에서 맞으면 펼친다")
            s.save("5-find-in-tools")
            // [X]
            s.tap(Offset((WIDTH - 16 - 24) * DENSITY.toFloat(), y))
            assertTrue(!session.find.open && session.find.query.isEmpty())
            assertEquals(0, s.marked(), "닫으면 칠한 것도 지운다")
        }
    }

    @Test
    fun markWordSkipsWordJoiner() {
        val shown = androidx.compose.ui.text.AnnotatedString("서⁠버 시험")
        val marked = markWord(shown, findWord("서버"), androidx.compose.ui.text.SpanStyle(background = androidx.compose.ui.graphics.Color.Yellow))
        assertEquals(listOf(0 to 3), marked.spanStyles.map { it.start to it.end })
        assertEquals(listOf("ev:2"), findHits(listOf(ChatItem("ev:1", "user", text = "없음"), ChatItem("ev:2", "user", text = "PyTest 통과")), findWord(" pytest ")))
    }

    /** 폰 배치(상단 바 + 대화 화면)로 그린다. */
    private inner class Screen(val session: GriffinSession, val owner: LifecycleOwner? = null) : AutoCloseable {
        val list = LazyListState()
        private val topBar = TopBarState()
        private var soft = 0
        private var current = 0
        private var t = 0L
        private val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                soft = MoonletTheme.colors.accentSoft.toArgb()
                current = MoonletTheme.colors.warningBg.toArgb()
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Column {
                            MoonletTopBar(topBar)
                            CompositionLocalProvider(LocalTopBar provides topBar) {
                                if (owner == null) GriffinSessionScreen(session, emptyFlow(), list, "", onBack = {}, onOpen = { _, _ -> }, onOpenUrl = {}, onLeave = {})
                                else CompositionLocalProvider(LocalLifecycleOwner provides owner) {
                                    GriffinSessionScreen(session, emptyFlow(), list, "", onBack = {}, onOpen = { _, _ -> }, onOpenUrl = {}, onLeave = {})
                                }
                            }
                        }
                    }
                }
            }
        }

        fun frames(n: Int) = repeat(n) { scene.render(t); t += 16_000_000L }

        fun tap(at: Offset) {
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(40)
        }

        fun wheel(dy: Float, times: Int) {
            val mid = Offset(WIDTH * DENSITY / 2f, HEIGHT * DENSITY / 2f)
            scene.sendPointerEvent(PointerEventType.Move, mid)
            repeat(times) {
                scene.sendPointerEvent(PointerEventType.Scroll, mid, scrollDelta = Offset(0f, dy))
                frames(2)
            }
            frames(30)
        }

        /** 생명주기 일(repeatOnLifecycle)은 Main에서 돌아 바로 반영되지 않는다 — 그리며 잠깐 기다린다(RunWhileStartedTest와 같다). */
        fun settle(until: () -> Boolean = { false }) {
            val end = System.currentTimeMillis() + 2_000
            while (System.currentTimeMillis() < end) {
                frames(1)
                if (until()) return
                Thread.sleep(20)
            }
        }

        /** 아래에 읽을 것이 남았나(붙인 내 말이 없으니 빈 칸 없음 — 남았으면 [↓]가 뜬다). */
        fun jumpShown() = list.canScrollForward

        fun shownKeys() = list.layoutInfo.visibleItemsInfo.filter { it.index >= list.firstVisibleItemIndex }.mapNotNull { it.key as? String }
        fun firstRow() = shownKeys().first { !it.startsWith("#") }
        fun lastShown() = shownKeys().last { !it.startsWith("#") }

        private fun bitmap() = Bitmap.makeFromImage(scene.render(t))

        /** 찾기 칸 가운데 y: 상단 바 아래 8dp(Space.SM) 띄운 48dp 칸의 가운데. */
        fun findBarCenter(): Float = ((BAR + 8 + 24) * DENSITY).toFloat()

        /** 대화에서 칠한 글자 바탕(accent_soft·warning_bg) 픽셀 수. 상단 바('알파' 알약도 accent_soft)는 뺀다. */
        fun marked(): Int {
            val b = bitmap()
            return (BAR * DENSITY until HEIGHT * DENSITY step 2).sumOf { y -> (0 until WIDTH * DENSITY step 2).count { x -> b.getColor(x, y).let { it == soft || it == current } } }
        }

        fun save(name: String) {
            File(out, "griffin-memory-$name.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)
        }

        override fun close() = scene.close()
    }

    private companion object {
        const val WIDTH = 360
        const val HEIGHT = 640
        const val BAR = 64
        const val DENSITY = 2
    }
}
