package com.stellaforge.moonlet.ui.griffin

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
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.DocBlock
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.LiveStatus
import com.stellaforge.moonlet.core.griffin.LiveTurn
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.TextRun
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
class GriffinLiveTest {
    private val out = File("build/griffin-live").apply { mkdirs() }

    private fun doc(text: String) = listOf(DocBlock(runs = listOf(TextRun(text))))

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
            assertEquals(total, at[(STREAM_FRAMES)], "다음 갱신(약 1초) 전에 다 보인다")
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
            repeat(20) { t += FRAME; scene.render(t) } // 900ms 흐름의 중간쯤
            val mid = seen.last().chars()
            assertTrue(mid in blocks.take(10).chars() + 1 until blocks.take(20).chars(), "중간: $mid")
            live = blocks // 다 흐르기 전에 다음 갱신
            val counts = mutableListOf<Int>()
            repeat(70) { t += FRAME; scene.render(t); counts += seen.last().chars() }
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

    @Test
    fun drawStreamingFrames() {
        val answer = "그리핀 알파가 이제 바뀐 것만 받아요. 처음 한 번만 대화 전체를 받고, 그 뒤로는 새로 쓴 줄과 바뀐 줄만 받아 붙여요. " +
            "Claude가 답을 쓰는 동안에는 글자가 써지는 대로 흘러나와요."
        val repo = SteppingRepo { n -> base.copy(live = LiveTurn(doc = doc(answer.take(n)), status = LiveStatus("답을 쓰는 중", working = true))) }
        val session = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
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
            step(40)
            frame("4-done", t)
        }
    }

    @Test
    fun drawPendingAndFailedBubbles() {
        val repo = SteppingRepo { base }
        val session = GriffinSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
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

    private val base = GriffinView(
        id = 3, title = "그리핀 알파 1b", subtitle = "답하는 중 · moonlet", seq = 12,
        items = listOf(
            ChatItem("time:1", "time", label = "오늘 오후 1:30"),
            ChatItem("ev:1", "user", text = "바뀐 것만 받게 해 줘"),
            ChatItem("ev:2", "answer", doc = doc("네, 서버에 since 커서를 더했어요.")),
        ),
    )

    private class SteppingRepo(val make: (Int) -> GriffinView) : GriffinRepository {
        var chars = 0
        var fail: String? = null
        override suspend fun view(sid: Int, pages: Int, since: Int?) = make(chars)
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            fail?.let { throw ApiException(503, it) }
            return OpResult()
        }
    }

    private fun render(session: GriffinSession, body: (ImageComposeScene, (String, Long) -> Unit) -> Unit) {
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
    private fun Phone(session: GriffinSession) {
        val topBar = remember { TopBarState() }
        CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
            Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                Column {
                    MoonletTopBar(topBar)
                    CompositionLocalProvider(LocalTopBar provides topBar) {
                        GriffinSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = {}, onOpen = { _, _ -> },
                            onOpenUrl = {}, onLeave = {}, live = false)
                    }
                }
            }
        }
    }

    private companion object {
        const val FRAME = 16_000_000L
        const val STREAM_FRAMES = 60 // 900ms ÷ 16ms ≈ 57 프레임
        const val WIDTH = 360
        const val HEIGHT = 640
        const val DENSITY = 2
    }
}
