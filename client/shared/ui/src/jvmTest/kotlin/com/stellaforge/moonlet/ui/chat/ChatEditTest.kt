package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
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
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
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
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat

/**
 * 그리핀 내 말 [✎ 수정](LEADER-1228·UX-374 안 C)을 실제 대화 화면에서 눌러 본다. 데이터는 서버가 낸 것 둘:
 * 롤플레이 세션(resources/griffin/rp-session.json — test_rp_nova가 씀, `edit: true`) · 노바 대화(nova-session.json — 그리핀 밖이라 edit 없음).
 * - 평소: 버튼 없음. 말풍선을 짧게 한 번 누르면 뜨고, 다른 곳·같은 말풍선을 누르면 닫힌다. 길게 누름(글 고르기)은 띄우지 않는다.
 * - [✎ 수정] → 입력창에 원문, 고치는 말 테두리·띠. Esc(데스크톱)로 그만두면 쓰던 글이 돌아온다.
 * 말풍선 자리는 그림에서 말풍선 면 색(surfaceContainerHigh)으로 찾는다. 그림은 build/griffin-edit/.
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ChatEditTest {
    private val out = File("build/griffin-edit").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true }
    private fun res(name: String) = json.decodeFromString(ChatView.serializer(), javaClass.getResource("/griffin/$name.json")!!.readText())

    private class Repo(val view: ChatView, val result: (String) -> OpResult = { OpResult() }) : ChatRepository {
        val ops = mutableListOf<Pair<String, JsonObject>>()
        override suspend fun view(sid: Int, pages: Int, since: Int?) = view
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult = result(name).also { ops += name to args }
    }

    private inner class Scene(val session: ChatSession) : AutoCloseable {
        var bubble = 0
        private var t = 0L
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        val scene = ImageComposeScene(W * D, H * D, Density(D.toFloat())) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                bubble = MaterialTheme.colorScheme.surfaceContainerHigh.toArgb()
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        ChatSessionScreen(session, emptyFlow(), remember { LazyListState() }, "", onBack = null, onOpen = { r, p -> opened += r to p },
                            onOpenUrl = {}, onLeave = {}, live = false)
                    }
                }
            }
        }

        fun frames(n: Int = 20) = repeat(n) { scene.render(t); t += 16_000_000L }

        fun press(at: Offset, holdMs: Long = 0) {
            Thread.sleep(450) // 앞 누름과 두 번 누름(마우스 더블클릭 = 낱말 고르기)으로 묶이지 않게
            scene.sendPointerEvent(PointerEventType.Move, at)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(2)
            if (holdMs > 0) {
                Thread.sleep(holdMs) // 길게 누름 시간은 프레임이 아니라 실제 시각으로 잰다
                frames(2)
            }
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames()
        }

        fun key(key: Key) {
            for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) scene.sendKeyEvent(KeyEvent(key, type))
            frames()
        }

        /** 맨 위 내 말풍선의 (오른쪽 끝 x, 위 y, 아래 y) px — 대화 칸(입력창 위)만 본다. */
        fun firstBubble(): Triple<Int, Int, Int> {
            val b = Bitmap.makeFromImage(scene.render(t))
            val ys = (0 until b.height * 2 / 3).filter { y -> (b.width / 2 until b.width).any { x -> b.getColor(x, y) == bubble } }
            assertTrue(ys.isNotEmpty(), "내 말풍선이 그려져야 해요")
            var bottom = ys.first()
            for (y in ys) if (y - bottom <= 2) bottom = y else break
            val mid = (ys.first() + bottom) / 2
            val right = (b.width / 2 until b.width).last { x -> b.getColor(x, mid) == bubble }
            return Triple(right, ys.first(), bottom)
        }

        fun save(name: String) = File(out, "$name.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)

        override fun close() = scene.close()
    }

    private fun session(view: ChatView) = ChatSession(Repo(view), view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }

    @Test
    fun tapBubbleShowsEditAndEditFillsComposer() {
        for ((name, view) in listOf("rp" to res("rp-session"))) {
            val s = session(view)
            val user = view.items.first { it.type == "user" }
            Scene(s).use { sc ->
                sc.frames(40)
                sc.save("$name-0-plain")
                assertNull(s.picked, "평소엔 [✎ 수정]이 없다($name)")
                val (right, top, bottom) = sc.firstBubble()
                val onBubble = Offset(right - 20f * D, (top + bottom) / 2f)
                // 길게 눌러 끌기(글 고르기)는 [✎ 수정]을 띄우지 않는다
                sc.press(onBubble, holdMs = 900)
                assertNull(s.picked, "길게 누름은 고르기 몫($name)")
                sc.press(onBubble)
                assertEquals(user.key, s.picked, "짧게 한 번 누르면 뜬다($name)")
                sc.save("$name-1-picked")
                sc.press(Offset(40f * D, (top + bottom) / 2f)) // 말풍선 밖(같은 줄 왼쪽 빈 곳 — 맨 왼쪽 끝은 뒤로 밀기 자리라 피한다)
                assertNull(s.picked, "다른 곳을 누르면 닫힌다($name)")
                sc.press(onBubble)
                sc.press(onBubble)
                assertNull(s.picked, "같은 말풍선을 다시 누르면 닫힌다($name)")
                // [✎ 수정]: 말풍선 아래 오른쪽 끝(위 간격 XS + 40dp 칸의 가운데)
                s.text = TextFieldValue("쓰던 글")
                sc.frames(30) // 쓰던 글로 입력창이 커지면 대화가 밀릴 수 있다 — 자리를 다시 잰다
                val (right2, top2, bottom2) = sc.firstBubble()
                sc.press(Offset(right2 - 20f * D, (top2 + bottom2) / 2f))
                assertEquals(user.key, s.picked, "다시 누르면 뜬다($name)")
                sc.press(Offset(right2 - 20f * D, bottom2 + (4f + 20f) * D))
                assertNotNull(s.editing, "[✎ 수정]을 누르면 수정 중($name)")
                assertEquals(user.src ?: user.text, s.text.text, "입력창에 원문 그대로($name)")
                sc.frames(30)
                sc.save("$name-2-editing")
                sc.key(Key.Escape) // 데스크톱 Esc = 그만두기
                assertNull(s.editing, "Esc로 그만둔다($name)")
                assertEquals("쓰던 글", s.text.text, "쓰던 글이 돌아온다($name)")
            }
        }
    }

    /** 노바 대화(nova-session.json — test_nova가 씀)는 그리핀 세션이 아니라 서버가 edit을 싣지 않는다 — 말풍선을 눌러도 아무 일 없다. */
    @Test
    fun novaSessionHasNoEdit() {
        val view = res("nova-session")
        assertTrue(!view.edit)
        val s = session(view)
        Scene(s).use { sc ->
            sc.frames(40)
            val (right, top, bottom) = sc.firstBubble()
            sc.press(Offset(right - 20f * D, (top + bottom) / 2f))
            assertNull(s.picked, "노바: [✎ 수정] 없음")
        }
    }

    @Test
    fun editIsFaintAndDeadWhileAnswering() {
        val s = session(res("rp-session").copy(stoppable = true))
        val user = s.view!!.items.first { it.type == "user" }
        Scene(s).use { sc ->
            sc.frames(40)
            val (right, top, bottom) = sc.firstBubble()
            sc.press(Offset(right - 20f * D, (top + bottom) / 2f))
            assertEquals(user.key, s.picked, "답을 만드는 중에도 뜨기는 한다(흐리게)")
            sc.save("rp-3-busy")
            sc.press(Offset(right - 20f * D, bottom + (4f + 20f) * D))
            assertNull(s.editing, "흐린 [✎ 수정]은 안 눌린다")
        }
    }

    /**
     * 롤플레이 [⑂ 여기서 갈라 내기](AR-67 단계 ④, UX 명세 DV-14883 4절): 서버가 branch를 실은 롤플레이 대화에서 말풍선을 누르면
     * [✎ 수정] 왼쪽 같은 줄에 뜬다(360dp) → 누르면 확인 창 없이 op branch(그 말 seq) → 서버가 준 새 대화를 열고 입력창 채울 말(대사·지시)을 넘긴다.
     * 답을 만드는 중이면 흐리고 안 눌린다. branch가 없는 세션(옛 서버·그리핀)에는 없다 — 같은 자리를 눌러도 아무 일 없다.
     */
    @Test
    fun roleplayBranchSitsLeftOfEditAndOpensNewPlayWithThatMessage() {
        val view = res("rp-session").copy(branch = true)
        val user = view.items.first { it.type == "user" }
        val repo = Repo(view) { if (it == "branch") OpResult(open = ChatDo(route = "admin.cc/session", params = mapOf("s" to "360"))) else OpResult() }
        val s = ChatSession(repo, view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        Scene(s).use { sc ->
            sc.frames(40)
            val (right, top, bottom) = sc.firstBubble()
            sc.press(Offset(right - 20f * D, (top + bottom) / 2f))
            assertEquals(user.key, s.picked)
            sc.save("rp-5-branch-picked")
            // 같은 줄(말풍선 아래 40dp 칸의 가운데), [✎ 수정](오른쪽 끝 ~56dp)보다 왼쪽
            sc.press(Offset(right - 120f * D, bottom + (4f + 20f) * D))
            sc.frames(10)
            assertNull(s.editing, "갈라 내기는 수정이 아니다")
            val (name, args) = repo.ops.single()
            assertEquals("branch", name)
            assertEquals(user.key.removePrefix("ev:"), args["seq"].toString())
            assertEquals(listOf("admin.cc/session" to mapOf("s" to "360")), sc.opened, "새 롤플레이 대화를 연다")
            assertEquals((user.src ?: user.text.orEmpty()) to user.ooc.orEmpty(), ChatPrefill.take(360), "입력창에 그 말을 채운다(보내지 않음)")
            // 새 대화 화면은 그 말을 입력창에 둔 채 열린다
            ChatPrefill.put(360, "그 말", "그 지시")
            val next = ChatSession(Repo(view), 360, CoroutineScope(Dispatchers.Unconfined))
            assertEquals("그 말" to "그 지시", next.text.text to next.ooc.text)
            assertTrue(next.oocOpen)
            assertNull(ChatPrefill.take(360), "한 번만 채운다")
        }
        // 답을 만드는 중: 흐리고 안 눌린다
        val busyRepo = Repo(view.copy(stoppable = true))
        val busy = ChatSession(busyRepo, view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        Scene(busy).use { sc ->
            sc.frames(40)
            val (right, top, bottom) = sc.firstBubble()
            sc.press(Offset(right - 20f * D, (top + bottom) / 2f))
            sc.save("rp-6-branch-busy")
            sc.press(Offset(right - 120f * D, bottom + (4f + 20f) * D))
            assertTrue(busyRepo.ops.isEmpty(), "답을 만드는 중엔 갈라 내지 않는다")
        }
        // branch가 없으면(그리핀·옛 서버) 그 자리에 버튼이 없다
        val plainRepo = Repo(view.copy(branch = false))
        val plain = ChatSession(plainRepo, view.id, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        Scene(plain).use { sc ->
            sc.frames(40)
            val (right, top, bottom) = sc.firstBubble()
            sc.press(Offset(right - 20f * D, (top + bottom) / 2f))
            sc.press(Offset(right - 120f * D, bottom + (4f + 20f) * D))
            assertTrue(plainRepo.ops.isEmpty())
        }
    }

    private companion object {
        const val W = 360
        const val H = 640
        const val D = 2
    }
}
