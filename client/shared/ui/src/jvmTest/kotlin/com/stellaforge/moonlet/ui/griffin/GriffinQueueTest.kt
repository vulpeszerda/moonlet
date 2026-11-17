package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.LiveStatus
import com.stellaforge.moonlet.core.griffin.LiveTurn
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.Waiting
import com.stellaforge.moonlet.core.griffin.WaitingItem
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.sdui.FILLER_KEY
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
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.EncodedImageFormat

/**
 * 답하는 중에 보낸 대기 글(집주인 지시 LEADER-730): SDUI 그리핀처럼 대화 흐름에 끼지 않고 입력창 위 대기열에만 뜬다.
 * 알파는 보내자마자 말풍선을 띄우는데(LEADER-724 1) 그것을 대화 맨 끝에 보통 내 말로 놓고 맨 위로 붙였다가,
 * 서버가 대기열에 넣은 뒤에야 입력창 위로 옮겼다 — 그 사이 대화 줄 하나처럼 보였다.
 * 데이터는 서버가 가짜 엔진으로 낸 대화(resources/griffin/list-session.json)에 답하는 중·대기열을 얹은 것. 그림은 build/griffin-queue/.
 */
class GriffinQueueTest {
    private val out = File("build/griffin-queue").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private val served = json.decodeFromString(GriffinView.serializer(), javaClass.getResource("/griffin/list-session.json")!!.readText())

    /** 답하는 중: 생각 중 줄 · 중지 버튼 · 보내면 대기열로(cc_view.py composer.queues). */
    private fun answering(waiting: List<String>) = served.copy(
        live = LiveTurn(status = LiveStatus("생각 중 · 33초", working = true)),
        asks = emptyList(), band = null,
        waiting = if (waiting.isEmpty()) null else Waiting(waiting.mapIndexed { i, t -> WaitingItem(i + 1, t) }, now = true),
        composer = served.composer.copy(placeholder = "메시지를 대기열에 추가…", stop = true, queues = true),
    )

    private class Repo(var view: GriffinView) : GriffinRepository {
        val gate = CompletableDeferred<Unit>()
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            if (name == "send") gate.await() // 서버 답을 시험이 정한 때 돌려준다
            return OpResult()
        }
    }

    private inner class Phone(val session: GriffinSession) : AutoCloseable {
        val list = LazyListState()
        private var t = 0L
        val scene = ImageComposeScene(W * D, H * D, Density(D.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                val topBar = remember { TopBarState() }
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Column {
                            MoonletTopBar(topBar)
                            CompositionLocalProvider(LocalTopBar provides topBar) {
                                GriffinSessionScreen(session, emptyFlow(), list, "", onBack = {}, onOpen = { _, _ -> },
                                    onOpenUrl = {}, onLeave = {}, live = false)
                            }
                        }
                    }
                }
            }
        }

        fun frames(n: Int = 30) = repeat(n) { scene.render(t); t += 16_000_000L }
        fun save(name: String) = File(out, "$name.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)
        fun bitmap() = org.jetbrains.skia.Bitmap.makeFromImage(scene.render(t))
        val keys get() = list.layoutInfo.visibleItemsInfo.map { it.key }
        override fun close() = scene.close()
    }

    private fun session(repo: Repo) = GriffinSession(repo, served.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

    @Test
    fun queuedTextStaysAboveTheComposerAndNeverJoinsTheConversation() {
        for (before in listOf(emptyList(), listOf("그리고 썸네일은 정사각형으로 잘라 줘", "그래서 Leader에게 일반 티켓을 하나 보내 달라는 거야."))) {
            val n = before.size + 1
            val repo = Repo(answering(before))
            val s = session(repo)
            Phone(s).use { p ->
                p.frames(40)
                s.text = TextFieldValue("그리고 중간에 보냈을 때")
                s.send()
                p.frames(40)
                // 서버가 답하기 전: 말풍선은 대기열 맨 끝에 뜨고 대화 목록에는 없다. 대화는 맨 위로 붙지 않고 그대로다
                val mine = s.pending.single()
                assertTrue(mine.inQueue, "답하는 중에 보낸 글은 대기열 말풍선")
                assertFalse(mine.key in p.keys, "대화 목록에 내 말로 끼지 않는다(대기 $n)")
                // 대기열이 길어진 만큼만 대화가 올라갈 뿐 맨 아래를 따라간다 — 답하는 중 줄이 대기열 바로 위에 보인다
                assertFalse(FILLER_KEY in p.keys, "맨 위 붙이기를 걸지 않는다(대기 $n)")
                assertTrue("#live" in p.keys && !p.list.canScrollForward, "대화는 맨 아래 그대로(대기 $n): ${p.keys}")
                p.save("queue$n-sending")
                // 서버가 받아 대기열에 넣었다 — 띄운 말풍선은 걷히고 같은 자리에 서버 대기 글이 선다
                repo.view = answering(before + "그리고 중간에 보냈을 때")
                repo.gate.complete(Unit)
                p.frames(40)
                assertTrue(s.pending.isEmpty())
                p.save("queue$n")
            }
        }
    }

    @Test
    fun queuedRowsJoinTheServerQueueWithoutCancel() {
        val server = Waiting(listOf(WaitingItem(4, "서버에 있는 글")), now = true)
        val mine = listOf(PendingSend("#sending:a", "방금 보낸 글", emptyList(), queued = true))
        val w = server.orEmpty(mine)!!
        assertEquals(listOf(4, -1), w.items.map { it.id }) // 음수 = 아직 서버에 없음 → [취소] 없음
        assertEquals(listOf("방금 보낸 글"), null.orEmpty(mine)!!.items.map { it.text })
        assertEquals(null, null.orEmpty(emptyList()))
        // 보내지 못한 글은 대기열이 아니라 대화 쪽 실패 말풍선([다시 보내기])
        assertFalse(mine.single().copy(failed = true).inQueue)
    }

    /**
     * issue #603: 보내자마자 띄운 말풍선(id 음수)이 서버 말풍선(서버 id, 같은 cid)으로 바뀌어도 줄 key가 같다 — "빠짐 + 생김"으로 깜빡이지 않는다.
     * 같은 cid가 서버에 이미 실렸으면 띄운 것을 다시 붙이지 않는다(같은 key 둘 없음). cid 없는 옛 서버 줄은 id로.
     */
    @Test
    fun handedOverBubbleKeepsItsRowKey() {
        val mine = listOf(PendingSend("#sending:a", "방금 보낸 글", emptyList(), queued = true))
        val before = Waiting(listOf(WaitingItem(4, "서버에 있는 글", cid = "z"))).orEmpty(mine)!!
        val after = Waiting(listOf(WaitingItem(4, "서버에 있는 글", cid = "z"), WaitingItem(5, "방금 보낸 글", cid = mine.single().cid))).orEmpty(mine)!!
        assertEquals(listOf(4, -1), before.items.map { it.id })
        assertEquals(listOf(4, 5), after.items.map { it.id }, "서버에 실린 글은 다시 붙이지 않는다")
        assertEquals(before.items.map { it.rowKey }, after.items.map { it.rowKey }, "넘겨받아도 key가 같다")
        assertEquals("w:7", WaitingItem(7, "옛 서버").rowKey)
    }

    /**
     * #595·UX-190: [지금 보내기]는 모든 엔진에 같은 버튼(now). 바로 넣을 길이 없는 엔진은 지금 답을 멈추고 보내므로
     * 버튼 바로 왼쪽, 같은 줄에 nowNote 글. 멈추는 중이면 버튼 없이 그 글만. 그림 build/griffin-queue/engine-*.png.
     */
    @Test
    fun sendNowForEveryEngineWithStopNoteBesideIt() {
        val items = listOf(WaitingItem(1, "이것도 같이 봐 줘"))
        fun shot(name: String, w: Waiting): org.jetbrains.skia.Bitmap {
            val s = session(Repo(answering(emptyList()).copy(waiting = w)))
            return Phone(s).use { p ->
                p.frames(40)
                p.save(name)
                p.bitmap()
            }
        }
        // 입력창 위 대기열 자리(아래 1/3)에서 두 그림이 다른 줄(y)들 — xs: 볼 가로 범위(px)
        fun diffRows(a: org.jetbrains.skia.Bitmap, b: org.jetbrains.skia.Bitmap, xs: IntProgression = 0 until W * D step 2) =
            (H * D * 2 / 3 until H * D).filter { y -> xs.any { a.getColor(it, y) != b.getColor(it, y) } }
        val button = (W - BUTTON) * D until W * D step 2 // 오른쪽 끝 [지금 보내기] 자리
        val claude = shot("engine-now", Waiting(items, now = true))
        val later = shot("engine-later", Waiting(items, now = false))
        val stop = shot("engine-stop", Waiting(items, now = true, nowNote = "현재 응답을 멈추고 보내요"))
        val stopping = shot("engine-stopping", Waiting(items, now = false, nowNote = "응답을 멈추는 중이에요. 끝나면 바로 보내요"))
        assertTrue(diffRows(claude, later).isNotEmpty(), "[지금 보내기]가 보인다")
        // 다른 엔진: 버튼은 Claude와 같은 자리 그대로, 글은 그 왼쪽 같은 줄 — 대기열 높이가 늘지 않는다(다른 줄이 한 줄 높이 안)
        val noted = diffRows(stop, claude)
        assertTrue(noted.isNotEmpty(), "버튼 옆 글이 보인다")
        assertTrue(diffRows(stop, claude, button).isEmpty(), "[지금 보내기]는 Claude와 같은 자리")
        assertTrue(noted.last() - noted.first() < ROW * D, "글이 버튼과 같은 줄(다른 줄 ${noted.first()}..${noted.last()})")
        // 멈추는 중: 버튼은 없고 그 줄에 글만(대기열 높이 그대로) — 그림 engine-stopping.png
        val stoppingRows = diffRows(stopping, later)
        assertTrue(stoppingRows.isNotEmpty(), "멈추는 중 글이 보인다")
        assertTrue(stoppingRows.last() - stoppingRows.first() < ROW * D, "멈추는 중 글도 [취소] 줄 안")
        assertEquals("", Waiting(items, now = true).nowNote, "서버가 안 보내면(Claude) 옆 글 없음")
        val decoded = json.decodeFromString(Waiting.serializer(), """{"items":[],"now":true,"now_note":"현재 응답을 멈추고 보내요"}""")
        assertEquals("현재 응답을 멈추고 보내요", decoded.nowNote)
    }

    @Test
    fun idleSendStillGoesIntoTheConversation() {
        val repo = Repo(served.copy(live = null, waiting = null, composer = served.composer.copy(queues = false)))
        val s = session(repo)
        s.text = TextFieldValue("답이 끝난 뒤 보낸 글")
        s.send()
        assertFalse(s.pending.single().inQueue, "답하는 중이 아니면 늘 그렇듯 대화에 바로 뜬다(LEADER-724 1)")
        repo.gate.complete(Unit)
    }

    private companion object {
        const val W = 360
        const val H = 760
        const val D = 2
        const val BUTTON = 40 // [지금 보내기] 글자 안쪽(dp, 오른쪽 끝부터) — 옆 글은 이 왼쪽에만
        const val ROW = 48 // 버튼 줄 높이(dp) 안
    }
}
