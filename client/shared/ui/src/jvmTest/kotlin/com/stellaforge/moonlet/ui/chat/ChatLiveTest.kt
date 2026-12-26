package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.core.chat.DocBlock
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.LiveJob
import com.stellaforge.moonlet.core.chat.LiveStatus
import com.stellaforge.moonlet.core.chat.LiveTurn
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.TextRun
import com.stellaforge.moonlet.core.chat.ticked
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image

/**
 * 그리핀 알파 지금 턴 스트리밍과 보내자마자 띄우는 말풍선(LEADER-724 1). 그림은 build/griffin-live/에 남긴다(PR·결과 첨부용).
 */
class ChatLiveTest {
    private val out = File("build/griffin-live").apply { mkdirs() }

    private fun doc(text: String) = listOf(DocBlock(runs = listOf(TextRun(text))))

    /** DV-1706: 경과 꼴은 서버 `_elapsed`와 같고, 옛 서버(tpl 없음)면 받은 글 그대로. */
    @Test
    fun tickedFormatsLikeServer() {
        assertEquals("생각 중 · 12초", ticked("생각 중 · 10초", "생각 중 · {t}", 10, 2))
        assertEquals("도구 Bash · 1분 0초 · 하위 작업 1", ticked("", "도구 Bash · {t} · 하위 작업 1", 59, 1))
        assertEquals("⚙ find · 명령 · 12분 5초", ticked("", "⚙ find · 명령 · {t}", 725, 0))
        assertEquals("생각 중 · 3초", ticked("생각 중 · 3초", null, null, 9), "옛 서버")
        assertEquals("답 끝", ticked("답 끝", "답 끝", 3, 9), "자리 없는 글은 그대로")
    }

    /** DV-1706: 새 데이터가 안 와도 상태 줄·작업 줄의 경과가 1초마다 오른다(실제 시계로 2초 남짓 기다려 본다). */
    @Test
    fun elapsedRisesEverySecondWithoutNewData() {
        var live by mutableStateOf(LiveStatus("생각 중 · 5초", working = true, tpl = "생각 중 · {t}", elapsed = 5))
        val seen = mutableListOf<String>()
        val scene = ImageComposeScene(100, 100, Density(1f)) { seen += ticking(live.text, live.tpl, live.elapsed) }
        try {
            scene.render(0)
            assertEquals("생각 중 · 5초", seen.last())
            val start = System.nanoTime()
            val shown = mutableListOf<Pair<Long, String>>() // (실제 지난 ms, 보인 글)
            var i = 0L
            while (System.nanoTime() - start < 3_300_000_000L) {
                Thread.sleep(100); scene.render(++i * 100_000_000L)
                shown += (System.nanoTime() - start) / 1_000_000 to seen.last()
            }
            val texts = shown.map { it.second }.distinct()
            assertEquals((5..texts.size + 4).map { "생각 중 · ${it}초" }, texts, "한 초씩 빠짐없이 오른다: $shown")
            assertTrue(texts.size >= 4, "3.3초 동안 5→8초까지: $shown")
            shown.forEach { (ms, s) -> // 렌더 사이 지연(0.2초 남짓)을 빼면 실제 지난 초와 맞는다
                val sec = s.removePrefix("생각 중 · ").removeSuffix("초").toLong() - 5
                assertTrue(sec in (ms - 400) / 1000..(ms + 400) / 1000, "${ms}ms에 $s")
            }
            live = LiveStatus("도구 Bash · 20초", working = true, tpl = "도구 Bash · {t}", elapsed = 20) // 새 데이터 — 그 값에서 다시 센다
            scene.render(++i * 100_000_000L)
            assertEquals("도구 Bash · 20초", seen.last())
        } finally {
            scene.close()
        }
    }

    /**
     * DV-22136(집주인: "왜 생각중표시가 스크롤올렸다오면 리셋되냐"): 지금 턴 줄이 스크롤로 버려졌다(LazyColumn) 다시 만들어져도
     * 상태 줄·작업 줄 경과가 서버 elapsed로 되돌아가지 않고 받은 시각부터 이어 센다. 받은 시각을 줄 밖에 두지 않으면(옛 방식) 되돌아간다.
     * 턴이 끝나 지금 턴이 사라진 뒤 같은 값이 다시 오면(다음 턴) 처음부터 센다.
     */
    @Test
    fun elapsedKeepsCountingWhenTheRowIsRecreated() {
        val turn = LiveTurn(
            status = LiveStatus("생각 중 · 5초", working = true, tpl = "생각 중 · {t}", elapsed = 5),
            jobs = listOf(LiveJob("j1", "⚙ find · 7초", tpl = "⚙ find · {t}", elapsed = 7)),
        )
        var live: LiveTurn? = turn
        val repo = SteppingRepo { base.copy(live = live) }
        val session = ChatSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        runBlocking { session.load() }
        var shown by mutableStateOf(true)
        val seen = mutableListOf<String>()
        val scene = ImageComposeScene(100, 100, Density(1f)) {
            if (shown) session.view?.live?.let { lv ->
                val st = lv.status
                val j = lv.jobs.single()
                seen += ticking(st.text, st.tpl, st.elapsed) { t, e -> session.tickSince(TICK_STATUS, t, e) } + " | " +
                    ticking(j.label, j.tpl, j.elapsed) { t, e -> session.tickSince(tickKey(j), t, e) } + " | " +
                    ticking(st.text, st.tpl, st.elapsed) // 옛 방식(줄 안 remember만) — 되돌아감을 보여 준다
            }
        }
        var t = 0L
        fun wait(ms: Long) {
            val end = System.nanoTime() + ms * 1_000_000
            while (System.nanoTime() < end) { Thread.sleep(50); t += 50_000_000L; scene.render(t) }
        }
        try {
            scene.render(t)
            assertEquals("생각 중 · 5초 | ⚙ find · 7초 | 생각 중 · 5초", seen.last())
            wait(2300)
            assertEquals("생각 중 · 7초 | ⚙ find · 9초 | 생각 중 · 7초", seen.last(), "2초 남짓 지남")
            shown = false // 스크롤로 지금 턴 줄이 화면 밖 — 버려진다
            wait(1000)
            shown = true // 다시 스크롤해 옴 — 줄을 새로 만든다
            t += 50_000_000L
            scene.render(t)
            assertEquals("생각 중 · 8초 | ⚙ find · 10초 | 생각 중 · 5초", seen.last(), "새 방식은 이어 세고, 옛 방식은 5초로 되돌아간다")
            live = null // 턴 끝
            runBlocking { session.load() }
            wait(200)
            live = turn // 다음 턴이 우연히 같은 값으로 시작
            runBlocking { session.load() }
            wait(200)
            assertEquals("생각 중 · 5초 | ⚙ find · 7초 | 생각 중 · 5초", seen.last(), "다음 턴은 옛 시각을 물려받지 않는다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun newCharactersFlowInUntilTheNextUpdate() {
        var live by mutableStateOf(doc("처음 온 글."))
        val seen = mutableListOf<Int>()
        val scene = ImageComposeScene(100, 100, Density(1f)) { seen += streamed(live).chars() }
        try {
            scene.render(0)
            val first = live.chars()
            assertEquals(first, seen.last(), "화면을 열 때 이미 쓴 글은 바로 다 보인다")
            live = doc("처음 온 글. 그다음 1초 동안 Claude가 이어 쓴 글이에요.") // 서버가 1초 뒤 준 전체 글
            var t = 0L
            val at = mutableListOf<Int>()
            repeat(70) { t += FRAME; scene.render(t); at += seen.last() }
            val total = live.chars()
            assertTrue(at.first() < total && at.count { it in first + 1 until total } > 10, "한꺼번에가 아니라 조금씩: $at")
            assertEquals(at, at.sorted(), "글자가 줄지 않는다")
            val half = at[30] - first // 30프레임 = 0.48초
            assertTrue(half in 15..22, "덜 밀린 글은 기본 속도(초당 ${STREAM_CPS}자)로: 0.48초에 ${half}자")
            assertEquals(total, at[STREAM_FRAMES], "짧은 갱신은 다음 갱신(약 1초) 전에 다 보인다")
            live = doc("다시 쓴 짧은 글")
            scene.render(t + FRAME)
            assertEquals(live.chars(), seen.last(), "글이 줄면 바로 맞춘다")
        } finally {
            scene.close()
        }
    }

    /** #602: 흘리는 중에 새 글이 와도(앞 흐름 취소) 이어서 늘고, 화면을 다시 열면 바로 다 보인다. */
    @Test
    fun updateMidStreamContinuesAndReentryShowsAll() {
        val blocks = (1..30).map { DocBlock(gap = "md", runs = listOf(TextRun("문단 $it. ".repeat(8)))) }
        var live by mutableStateOf(blocks.take(10))
        var open by mutableStateOf(true)
        val seen = mutableListOf<List<DocBlock>>()
        val scene = ImageComposeScene(100, 100, Density(1f)) { if (open) seen += streamed(live) }
        try {
            scene.render(0)
            var t = 0L
            live = blocks.take(20)
            repeat(20) { t += FRAME; scene.render(t) } // 흐름의 중간쯤
            val mid = seen.last().chars()
            assertTrue(mid in blocks.take(10).chars() + 1 until blocks.take(20).chars(), "중간: $mid")
            live = blocks // 다 흐르기 전에 다음 갱신
            val counts = mutableListOf<Int>()
            repeat(600) { t += FRAME; scene.render(t); counts += seen.last().chars() } // 밀린 1000자 남짓 — 따라잡아 10초 안에
            assertTrue(counts.first() >= mid, "앞 흐름을 끊고도 줄지 않는다: ${counts.first()} < $mid")
            assertEquals(counts, counts.sorted(), "글자가 줄지 않는다")
            assertEquals(blocks, seen.last(), "끝에는 전체 글 그대로")
            open = false
            scene.render(t + FRAME)
            live = blocks + DocBlock(runs = listOf(TextRun("화면을 닫은 사이 온 글")))
            open = true
            scene.render(t + 2 * FRAME)
            assertEquals(live, seen.last(), "다시 열면 이미 쓴 글은 바로 다 보인다")
        } finally {
            scene.close()
        }
    }

    /**
     * DV-1101: Claude가 초당 [cps]자로 쓰고 서버가 [everyMs]마다 그때까지 쓴 글 전체를 준다고 흉내 내어, 프레임마다 보인 글자 수를 낸다.
     * (엔진 live 0.5초 + 서버 알림 1초라 실제 갱신은 1~1.5초마다 온다.)
     */
    private fun simulate(cps: Int, everyMs: Int, seconds: Int): List<Int> {
        val text = "그리핀이 답을 쓰는 동안 글자가 흘러나와요. ".repeat(cps * seconds / 20 + 1)
        var live by mutableStateOf(doc(""))
        val seen = mutableListOf<Int>()
        val scene = ImageComposeScene(100, 100, Density(1f)) { seen += streamed(live).chars() }
        try {
            scene.render(0)
            var next = everyMs.toLong()
            return (1..seconds * 1000 / FRAME_MS).map { f ->
                val ms = f * FRAME_MS.toLong()
                if (ms >= next) {
                    live = doc(text.take((cps * ms / 1000).toInt()))
                    next += everyMs
                }
                scene.render(f * FRAME)
                seen.last()
            }
        } finally {
            scene.close()
        }
    }

    /** 늦게 오는 갱신(1.5초마다)에도 다 드러내고 멈추지 않고, 갱신 간격이 달라도 보이는 속도가 쓰는 속도와 비슷하다. */
    @Test
    fun lateUpdatesKeepFlowingAtTheWritingSpeed() {
        for (every in listOf(1000, 1500)) {
            val at = simulate(cps = 60, everyMs = every, seconds = 10)
            val steady = at.subList(3000 / FRAME_MS, 9000 / FRAME_MS) // 처음 따라잡기가 지난 3~9초
            var still = 0
            var longest = 0
            steady.zipWithNext { a, b -> if (a == b) still++ else still = 0; longest = maxOf(longest, still) }
            println("갱신 ${every}ms: 가장 긴 멈춤 ${longest}프레임")
            assertTrue(longest <= 5, "갱신 ${every}ms: 다 드러내고 ${longest}프레임 멈췄다")
            val windows = steady.chunked(500 / FRAME_MS).filter { it.size == 500 / FRAME_MS }.map { (it.last() - it.first()) * 1000f / (it.size * FRAME_MS) }
            println("갱신 ${every}ms: 0.5초마다 보인 속도 $windows")
            assertTrue(windows.all { it in 60 * 0.4f..60 * 2.5f }, "갱신 ${every}ms: 0.5초마다 보인 속도(초당 글자) $windows")
            assertEquals(at, at.sorted(), "글자가 줄지 않는다")
        }
    }

    /** 큰 덩어리(600자)가 한 번에 와도 한꺼번에 붙지 않고 흐르되, 밀린 만큼 빨라져 몇 초 안에 다 보인다. */
    @Test
    fun bigChunkFlowsFasterButNotAtOnce() {
        val start = doc("처음 온 글.")
        val big = doc("처음 온 글." + " 한 번에 온 긴 답이에요.".repeat(43))
        var live by mutableStateOf(start)
        val seen = mutableListOf<Int>()
        val scene = ImageComposeScene(100, 100, Density(1f)) { seen += streamed(live).chars() }
        try {
            scene.render(0)
            live = big
            val from = start.chars()
            val total = big.chars()
            assertTrue(total - from >= 600, "덩어리 ${total - from}자")
            var t = 0L
            val at = (1..8000 / FRAME_MS).map { t += FRAME; scene.render(t); seen.last() }
            val steps = (listOf(from) + at).zipWithNext { a, b -> b - a }
            println("덩어리 ${total - from}자: 프레임당 최대 ${steps.max()}자 · 1초에 ${at[1000 / FRAME_MS] - from}자 · 다 보인 때 ${(at.indexOf(total) + 1) * FRAME_MS}ms")
            assertTrue(steps.max() <= 9, "한 프레임에 붙은 글자가 많지 않다: 최대 ${steps.max()}")
            assertTrue(at[1000 / FRAME_MS] - from > STREAM_CPS * 2, "밀렸으면 기본 속도보다 빠르다: 1초에 ${at[1000 / FRAME_MS] - from}자")
            assertEquals(total, at[6000 / FRAME_MS], "6초 안에 다 보인다")
        } finally {
            scene.close()
        }
    }

    /**
     * 턴(또는 답 한 묶음)이 끝나 지금 턴 글이 답 줄로 옮겨 가면, 서버가 지금 턴으로 못 준 마지막 글(엔진 live 0.5초 사이에 쓴 글)도
     * 툭 붙지 않고 보이던 데서 이어 흐른다. 다 흐르면 놓아 다시 스크롤해 와도 다시 흐르지 않는다.
     */
    @Test
    fun turnEndContinuesFlowInTheAnswerRow() {
        val answer = "턴 끝에 서버가 한꺼번에 실어 준 마지막 글까지 이어 흘러요. ".repeat(4)
        val repo = SteppingRepo { n ->
            if (n >= 0) base.copy(live = LiveTurn(doc = doc(answer.take(n)), status = LiveStatus("답을 쓰는 중", working = true)))
            else base.copy(items = base.items + ChatItem("ev:3", "answer", doc = doc(answer)))
        }
        val session = ChatSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        repo.chars = 10
        runBlocking { session.load() }
        val scene = ImageComposeScene(400, 800, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                session.view?.let { v ->
                    Column {
                        v.items.forEach { ChatRow(it, session, {}, { _, _ -> }) }
                        v.live?.let { LiveRows(it, session, {}, { _, _ -> }) }
                    }
                }
            }
        }
        try {
            var t = 0L
            scene.render(t)
            repo.chars = 40
            runBlocking { session.load() }
            repeat(20) { t += FRAME; scene.render(t) }
            val shown = session.liveShown
            assertTrue(shown in 11 until 40, "지금 턴 글이 흐르는 중: $shown")
            repo.chars = -1 // 턴 끝 — 지금 턴이 사라지고 나머지 글까지 실린 답 줄이 온다
            runBlocking { session.load() }
            assertEquals("ev:3" to shown, session.handoff, "보이던 글자 수를 답 줄로 넘긴다")
            t += FRAME
            scene.render(t)
            assertNotNull(session.handoff, "남은 ${answer.length - shown}자가 한 프레임에 다 붙지 않는다")
            repeat(400) { t += FRAME; scene.render(t) }
            assertNull(session.handoff, "다 흐르면 놓는다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun drawStreamingFrames() {
        val answer = "그리핀 알파가 이제 바뀐 것만 받아요. 처음 한 번만 대화 전체를 받고, 그 뒤로는 새로 쓴 줄과 바뀐 줄만 받아 붙여요. " +
            "Claude가 답을 쓰는 동안에는 글자가 써지는 대로 흘러나와요."
        val repo = SteppingRepo { n -> base.copy(live = LiveTurn(doc = doc(answer.take(n)), status = LiveStatus("답을 쓰는 중", working = true))) }
        val session = ChatSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        repo.chars = 20
        runBlocking { session.load() }
        render(session) { scene, frame ->
            var t = 0L
            fun step(n: Int) = repeat(n) { t += FRAME; scene.render(t) }
            step(30)
            frame("1-first", t)
            repo.chars = answer.length
            runBlocking { session.load() } // 서버가 1초 뒤 준 전체 글
            step(15)
            frame("2-flowing", t)
            step(15)
            frame("3-flowing", t)
            step(200)
            frame("4-done", t)
        }
    }

    @Test
    fun drawPendingAndFailedBubbles() {
        val repo = SteppingRepo { base }
        val session = ChatSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        runBlocking { session.load() }
        repo.fail = "세션 엔진에 닿지 못했어요"
        session.text = TextFieldValue("보내기를 누르자마자 이 말풍선이 떠요")
        session.send()
        assertTrue(session.pending.single().failed)
        render(session) { scene, frame ->
            repeat(40) { scene.render(it * FRAME) }
            frame("5-failed", 40 * FRAME)
        }
    }

    private val base = ChatView(
        id = 3, title = "그리핀 알파 1b", subtitle = "답하는 중 · moonlet", seq = 12,
        items = listOf(
            ChatItem("time:1", "time", label = "오늘 오후 1:30"),
            ChatItem("ev:1", "user", text = "바뀐 것만 받게 해 줘"),
            ChatItem("ev:2", "answer", doc = doc("네, 서버에 since 커서를 더했어요.")),
        ),
    )

    private class SteppingRepo(val make: (Int) -> ChatView) : ChatRepository {
        var chars = 0
        var fail: String? = null
        override suspend fun view(sid: Int, pages: Int, since: Int?) = make(chars)
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            fail?.let { throw ApiException(503, it) }
            return OpResult()
        }
    }

    private fun render(session: ChatSession, body: (ImageComposeScene, (String, Long) -> Unit) -> Unit) {
        val scene = ImageComposeScene(WIDTH * DENSITY, HEIGHT * DENSITY, Density(DENSITY.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) { Phone(session) }
        }
        try {
            body(scene) { name, t ->
                val image: Image = scene.render(t)
                File(out, "griffin-live-$name.png").writeBytes(image.encodeToData(EncodedImageFormat.PNG)!!.bytes)
            }
        } finally {
            scene.close()
        }
    }

    @Composable
    private fun Phone(session: ChatSession) {
        val topBar = remember { TopBarState() }
        CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
            Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                Column {
                    MoonletTopBar(topBar)
                    CompositionLocalProvider(LocalTopBar provides topBar) {
                        ChatSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> },
                            onOpenUrl = {}, onLeave = {}, live = false)
                    }
                }
            }
        }
    }

    private companion object {
        const val FRAME = 16_000_000L
        const val FRAME_MS = 16
        const val STREAM_FRAMES = 60 // 약 1초
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
    }
}
