package com.stellaforge.moonlet.ui.griffin

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEvent
import androidx.compose.ui.input.key.KeyEventType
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

    /** 턴이 끝난 대화: 서버 줄 끝에 턴 끝 줄(cc_view.py 꼴). [turns]만큼 앞 턴을 더해 화면보다 길게도. */
    private fun before(turns: Int): GriffinView {
        val older = (1..turns).flatMap { n ->
            listOf(
                ChatItem("old:u$n", "user", text = "$n 번째 질문이에요"),
                ChatItem("old:a$n", "answer", doc = listOf(DocBlock(runs = listOf(TextRun("$n 번째 답이에요. 한 줄보다 조금 긴 답이라 두 줄로 넘어가요."))))),
            )
        }
        return served.copy(
            items = older + served.items + ChatItem("ev:90", "line", text = "턴 끝 · 2초 · 컨텍스트 95% 남음"),
            live = null, asks = emptyList(), waiting = null, band = null, pin = served.items.last { it.type == "user" }.key,
        )
    }

    /** 서버가 받은 뒤: 내 말 줄 + 생각 중, 새 pin = 그 줄. */
    private fun after(v: GriffinView, text: String) = v.copy(
        seq = v.seq + 2,
        items = v.items + ChatItem("ev:91", "user", text = text),
        live = LiveTurn(status = LiveStatus("생각 중 · 1초", working = true)),
        pin = "ev:91",
    )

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

        fun tap(x: Float, y: Float) {
            val at = Offset(x * D, y * D)
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(10)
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

        fun save(name: String) = File(out, "$name.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)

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
            val session = GriffinSession(repo, served.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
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
                assertFalse(s.list.canScrollForward, "아래는 빈 칸뿐이라 더 내려가지 않는다 — [↓]가 뜨지 않는다($name)")
            }
        }
    }

    @Test
    fun scrollingUpWhilePinnedStaysWhereThePersonPutIt() {
        val repo = Repo(before(8))
        val session = GriffinSession(repo, served.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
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

    private companion object {
        const val W = 360
        const val H = 640
        const val D = 2
    }
}
