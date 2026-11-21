package com.stellaforge.moonlet.ui.chat

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.chat.Greeting
import com.stellaforge.moonlet.ui.common.LocalKeyboardInsets
import com.stellaforge.moonlet.ui.common.keyboardInsets
import com.stellaforge.moonlet.ui.theme.DarkMoonletColors
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import org.jetbrains.skia.Bitmap
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.chat.Choice
import com.stellaforge.moonlet.core.chat.ComposerSpec
import com.stellaforge.moonlet.core.chat.ComposerTool
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.RepoChoice
import com.stellaforge.moonlet.core.chat.RepoLine
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 알파 새 세션 화면(DV-804): 동작은 SDUI 새 세션 액션 그대로 — 글·파일·고른 칩을 form으로 싣고, 돌아온 명령은 스택에. */
@OptIn(ExperimentalComposeUiApi::class)
class ChatNewTest {
    private val data = ChatNew(
        title = "새 세션", subtitle = "moonlet",
        agents = listOf(Choice("claude", "Claude Code"), Choice("codex", "Codex")), agent = "claude", draft = true,
        composer = ComposerSpec(placeholder = "무엇을 할까요?", value = "https://moonlet.example/tf/LEADER-1 "),
        start = JsonObject(mapOf("r" to JsonPrimitive(1), "tf" to JsonPrimitive("LEADER-1"))),
    )

    private class Repo(var data: ChatNew) : ChatRepository {
        var loads = 0
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun newSession(params: Map<String, String>) = data.also { loads++ }
    }

    private class Calls {
        val actions = mutableListOf<Triple<String, JsonObject, Map<String, JsonElement>>>()
        val ran = mutableListOf<List<JsonObject>>()
        var reply: List<JsonObject> = emptyList()
    }

    private fun state(repo: ChatRepository, calls: Calls) = ChatNewState(repo, mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined),
        action = { name, args, form -> calls.actions += Triple(name, args, form); calls.reply }, run = { calls.ran += it })

    private fun cmd(type: String, vararg kv: Pair<String, String>) =
        JsonObject(mapOf("type" to JsonPrimitive(type)) + kv.associate { (k, v) -> k to JsonPrimitive(v) })

    @Test
    fun prefillsOnceAndSendsStartWithTheFormAndHandsCommandsToTheStack() = runBlocking {
        val repo = Repo(data)
        val calls = Calls()
        val s = state(repo, calls)
        s.load()
        assertEquals("https://moonlet.example/tf/LEADER-1 ", s.text.text, "서버가 채울 글(링크 + 빈칸)")
        s.text = TextFieldValue("고쳐 줘")
        s.load()
        assertEquals("고쳐 줘", s.text.text, "다시 받아도 쓰던 글 그대로")
        calls.reply = listOf(cmd("back"), cmd("navigate", "route" to "admin.cc/session"))
        s.send()
        val (name, args, form) = calls.actions.single()
        assertEquals("start" to data.start, name to args)
        assertEquals(JsonPrimitive("고쳐 줘"), form["text"])
        assertEquals(JsonPrimitive("claude"), form["backend"])
        assertEquals(JsonArray(emptyList()), form["files"])
        assertEquals(listOf(calls.reply), calls.ran, "세션 열기는 SDUI 화면처럼 스택이 한다")
    }

    /**
     * 보내기(LEADER-741): 누르자마자 입력창이 비고 보낸 글·파일이 말풍선이 된다. 세션이 열리면 대화가 그 말풍선·상단 바·입력창을 이어 받아
     * 첫 프레임부터 그린다(뼈대 없음). 첫 받기가 끝나면 말풍선은 서버의 첫 메시지 줄로 바뀐다.
     */
    @Test
    fun sendShowsBubbleAndSessionPicksItUp() = runBlocking {
        val calls = Calls().apply { reply = listOf(cmd("back"), cmd("navigate", "route" to "admin.cc/session")) }
        val s = state(Repo(data), calls).also { it.load() }
        s.text = TextFieldValue("고쳐 줘")
        s.files += ComposerFile("k", "shot.png", "image/png", fileId = "f1")
        s.focused = true
        s.send()
        assertEquals("", s.text.text, "입력창이 빈다")
        assertTrue(s.files.isEmpty())
        val sent = assertNotNull(s.sent)
        assertEquals("고쳐 줘" to listOf("shot.png"), sent.text to sent.files.map { it.name })
        val h = assertNotNull(s.handoff())
        var asked = 0
        val repo = object : ChatRepository by Repo(data) {
            override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView {
                asked++
                assertNull(since, "넘겨받은 첫 화면은 서버 것이 아니다 — 전체를 받는다")
                return ChatView(id = sid, title = "버그 고치기", subtitle = "moonlet")
            }
        }
        val session = ChatSession(repo, 5, CoroutineScope(Dispatchers.Unconfined)).apply { seed(h) }
        val v = assertNotNull(session.view, "첫 프레임부터 그린다(뼈대 없음)")
        assertEquals("새 세션" to "moonlet", v.title to v.subtitle, "서버가 주기 전 상단 바는 새 세션 화면 글 그대로")
        assertEquals(listOf(sent.key), session.pending.map { it.key }, "같은 말풍선")
        assertEquals(1, session.focusAsks, "키보드가 열려 있었으면 대화 입력창도 바로 포커스")
        assertTrue(session.composerOpen, "펼친 입력창으로 보냈으면 대화 입력창도 펼친 채 시작(접혔다 펼쳐지며 튀지 않게)")
        session.load()
        assertEquals(1, asked)
        assertEquals("버그 고치기", session.view?.title, "제목이 세션 제목으로")
        assertTrue(session.pending.isEmpty(), "서버의 첫 메시지 줄이 대신한다")
    }

    /** 시작 실패(LEADER-741): 말풍선을 거두고 글·파일을 입력창에 되돌린 뒤 알림. 새 세션 화면 그대로. */
    @Test
    fun failedStartPutsTextAndFilesBack() = runBlocking {
        val s = ChatNewState(Repo(data), mapOf("r" to "1"), CoroutineScope(Dispatchers.Unconfined),
            action = { _, _, _ -> throw ApiException(400, "레포를 골라 주세요") }, run = { error("안 부름") })
        s.load()
        s.text = TextFieldValue("고쳐 줘")
        s.files += ComposerFile("k", "shot.png", "image/png", fileId = "f1")
        val toasts = mutableListOf<String>()
        val job = launch(Dispatchers.Unconfined) { s.toasts.collect { toasts += it } }
        s.send()
        assertNull(s.sent)
        assertNull(s.handoff())
        assertEquals("고쳐 줘", s.text.text)
        assertEquals(listOf("shot.png"), s.files.map { it.name })
        assertEquals(listOf("레포를 골라 주세요"), toasts)
        job.cancel()
    }

    /** 레포 줄이 있는 화면(LEADER-791): moonlet(1) · tf(2) · notes(3). */
    private fun lined(id: String) = data.copy(subtitle = null,
        repoLine = RepoLine(id, mapOf("1" to "moonlet", "2" to "tf", "3" to "notes").getValue(id), "~/w/$id", listOf(
            RepoChoice("1", "moonlet", "~/w/1"), RepoChoice("2", "tf", "~/w/2"), RepoChoice("3", "notes", "~/w/3"))),
        composer = ComposerSpec(tools = listOf(ComposerTool("model", "Opus · 높음"), ComposerTool("branch", "main"))),
        start = JsonObject(mapOf("r" to JsonPrimitive(id.toInt()))))

    /** 응답을 테스트가 풀어 줄 때까지 멈추는 저장소 — 레포를 고른 뒤 응답 전 상태를 본다(LEADER-798). 첫 받기는 바로 준다. */
    private class SlowRepo(first: ChatNew) : ChatRepository {
        val asked = mutableListOf<Pair<Map<String, String>, CompletableDeferred<ChatNew>>>()
        private var first: ChatNew? = first
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun newSession(params: Map<String, String>): ChatNew {
            first?.let { this.first = null; return it }
            return CompletableDeferred<ChatNew>().also { asked += params to it }.await()
        }
    }

    /** 레포를 고르자마자 카드·체크가 그 레포고, 받는 동안 칩만 막힌다. 그 사이 보내면 고른 레포로 바로 시작한다(LEADER-798, UX-172). */
    @Test
    fun beforeTheReplyPickedRepoShowsAndStartsTheSession() = runBlocking {
        val repo = SlowRepo(lined("1"))
        val calls = Calls().apply { reply = listOf(cmd("back"), cmd("navigate", "route" to "admin.cc/session")) }
        val s = state(repo, calls).also { it.load() }
        s.pickRepo("2")
        assertEquals(mapOf("r" to "2"), repo.asked.single().first, "고른 레포로 다시 받는 중")
        assertEquals(Triple("2", "tf", "~/w/2"), s.shownLine?.let { Triple(it.id, it.name, it.path) }, "카드·체크는 바로 고른 레포")
        assertTrue(s.waiting, "앱 바 로딩 원 · 칩 흐림")
        s.text = TextFieldValue("고쳐 줘")
        s.send()
        val (name, args, form) = calls.actions.single()
        assertEquals("start", name)
        assertEquals(JsonPrimitive("2"), args["r"], "응답 전에 보내도 고른 레포로 시작(고치기 전에는 예전 레포 1)")
        assertEquals(JsonPrimitive("2"), form["repo"])
        assertEquals(mapOf("r" to "2"), s.startedRow(7)?.first, "목록에 미리 얹는 줄도 고른 레포")
        assertEquals("tf · 방금", s.homeRow(7)?.detail)
        repo.asked.single().second.completeExceptionally(ApiException(500, "엔진이 바빠요"))
        assertEquals("2", s.shownLine?.id, "보낸 뒤 실패는 되돌리지 않는다")
    }

    @Test
    fun replyReplacesThePickWithTheServerLine() = runBlocking {
        val repo = SlowRepo(lined("1"))
        val s = state(repo, Calls()).also { it.load() }
        s.pickRepo("2")
        repo.asked.single().second.complete(lined("2"))
        assertFalse(s.waiting)
        assertEquals(lined("2").repoLine, s.shownLine, "카드는 서버 레포 줄")
        assertEquals(JsonPrimitive(2), s.data?.start?.get("r"))
    }

    @Test
    fun failedPickBeforeSendingGoesBackWithAToast() = runBlocking {
        val repo = SlowRepo(lined("1"))
        val s = state(repo, Calls()).also { it.load() }
        val toasts = mutableListOf<String>()
        val job = launch(Dispatchers.Unconfined) { s.toasts.collect { toasts += it } }
        s.pickRepo("2")
        repo.asked.single().second.completeExceptionally(ApiException(404, "레포가 없어요"))
        assertFalse(s.waiting)
        assertEquals("moonlet", s.shownLine?.name, "원래 레포로")
        assertEquals("1", s.params["r"])
        assertEquals(listOf("레포를 바꾸지 못했어요: 레포가 없어요"), toasts)
        job.cancel()
    }

    @Test
    fun onlyTheLastPickSticksWhenRepliesComeLate() = runBlocking {
        val repo = SlowRepo(lined("1"))
        val s = state(repo, Calls()).also { it.load() }
        s.pickRepo("2")
        s.pickRepo("3")
        val (two, three) = repo.asked.map { it.second }
        three.complete(lined("3"))
        two.complete(lined("2"))
        assertEquals("notes", s.shownLine?.name, "앞 응답이 늦게 와도 덮지 않는다")
        assertEquals("notes", s.data?.repoLine?.name)
        s.pickRepo("2")
        repo.asked.last().second.completeExceptionally(ApiException(500, "x"))
        assertEquals("notes", s.shownLine?.name)
    }

    /** 고르기 전에 시작된 받기(엔진 알림, 예전 r)가 고른 레포 응답보다 늦게 끝나도 예전 레포로 되돌아가지 않는다(DV-922에서 본 것). */
    @Test
    fun aStaleReloadDoesNotUndoThePick() = runBlocking {
        val repo = SlowRepo(lined("1"))
        val s = state(repo, Calls()).also { it.load() }
        val old = launch(Dispatchers.Unconfined) { s.load() }
        s.pickRepo("2")
        val (stale, picked) = repo.asked.map { it.second }
        assertEquals(listOf(mapOf("r" to "1"), mapOf("r" to "2")), repo.asked.map { it.first })
        picked.complete(lined("2"))
        stale.complete(lined("1"))
        old.join()
        assertEquals("tf", s.shownLine?.name)
        assertEquals("tf", s.data?.repoLine?.name, "예전 r로 받은 응답은 버린다")
        assertFalse(s.waiting)
    }

    /** 받는 동안 에이전트 칩은 흐리고 눌러도 아무 일이 없다(예전 레포 값이라). 카드는 고른 레포 이름. */
    @Test
    fun chipsAreLockedWhileWaiting() {
        val repo = SlowRepo(lined("1"))
        val calls = Calls()
        val s = state(repo, calls).also { runBlocking { it.load() } }
        s.pickRepo("2")
        val scene = ImageComposeScene(360, 780, Density(1f)) {
            MoonletTheme { ChatNewScreen(s, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false) }
        }
        try {
            scene.render(0)
            // 칩 줄(레포 카드 아래)의 둘째 칩(Codex) 자리 — 카드를 누르면 시트가 열리니 카드 밑부터
            var t = 0L
            fun tapChipRow() {
                for (y in 196..260 step 4) {
                    val at = Offset(195f, y.toFloat())
                    scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t)
                    scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                    scene.render((t + 80) * 1_000_000)
                    t += 400
                }
            }
            tapChipRow()
            assertTrue(calls.actions.none { it.first == "draft" }, "막힌 칩은 draft를 부르지 않는다")
            assertEquals("tf", s.shownLine?.name)
            repo.asked.single().second.complete(lined("2"))
            scene.render(t * 1_000_000)
            tapChipRow()
            assertTrue(calls.actions.any { it.first == "draft" }, "받은 뒤엔 같은 자리를 누르면 칩이 눌린다(누른 자리가 맞다)")
        } finally {
            scene.close()
        }
    }

    /**
     * UX-268 2: 키보드가 떠 있는 동안 빈 화면 안내(아이콘·"무엇을 할까요?"·설명)를 흐려 지운다 — 줄어든 높이에선 입력창 밑에 반쯤 가렸다.
     * 키보드가 내려가면 다시 보인다. 위 줄(에이전트 칩)은 움직이지 않는다. 안내 아이콘의 accent 픽셀 수로 본다(가운데 띠에 다른 accent는 없다).
     */
    @Test
    fun greetingHidesWhileTheKeyboardIsUp() {
        // 입력창 글이 비어 보내기 버튼이 accent가 아니다
        val s = state(Repo(data.copy(greeting = Greeting("무엇을 할까요?", "첫 메시지를 보내면 세션이 열려요."),
            composer = ComposerSpec(placeholder = "무엇을 할까요?"))), Calls()).also { runBlocking { it.load() } }
        var keyboard by mutableStateOf(0)
        val scene = ImageComposeScene(360, 780, Density(1f)) {
            MoonletTheme {
                CompositionLocalProvider(LocalKeyboardInsets provides WindowInsets(bottom = keyboard.dp)) {
                    Box(Modifier.windowInsetsPadding(keyboardInsets)) {
                        ChatNewScreen(s, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false)
                    }
                }
            }
        }
        val accent = DarkMoonletColors.accent.toArgb().let { listOf(it, LightMoonletColors.accent.toArgb()) }
        fun icon(image: org.jetbrains.skia.Image): Int {
            val b = Bitmap.makeFromImage(image)
            // 가운데 띠만 센다 — 바로 키보드로 포커스를 받은 입력 칸의 커서(accent, 왼쪽)는 빼고
            return (120 until 240).sumOf { x -> (0 until 780).count { y -> b.getColor(x, y) in accent } }
        }
        try {
            var t = 0L
            fun frames(n: Int): org.jetbrains.skia.Image { repeat(n - 1) { scene.render(t); t += 16_000_000L }; return scene.render(t).also { t += 16_000_000L } }
            val shown = icon(frames(30))
            assertTrue(shown > 100, "키보드 없음 — 안내 아이콘이 보인다: $shown")
            keyboard = 300
            val hidden = icon(frames(30))
            assertEquals(0, hidden, "키보드가 떠 있으면 안내를 그리지 않는다")
            keyboard = 0
            assertEquals(shown, icon(frames(30)), "키보드를 내리면 다시 보인다")
        } finally {
            scene.close()
        }
    }

    @Test
    fun reloadIsHandledHereAndOtherCommandsGoToTheStack() = runBlocking {
        val repo = Repo(data)
        val calls = Calls()
        val s = state(repo, calls)
        s.load()
        calls.reply = listOf(cmd("toast", "message" to "바꿨어요"), cmd("reload"))
        s.call("switch_repo", JsonObject(mapOf("branch" to JsonPrimitive("dev"))))
        assertEquals(2, repo.loads, "reload = 이 화면 데이터를 다시 받는다")
        assertEquals(listOf(listOf(cmd("toast", "message" to "바꿨어요"))), calls.ran)
    }

    @Test
    fun tappingAnAgentChipTellsTheServerDraft() {
        val repo = Repo(data)
        val calls = Calls().apply { reply = listOf(cmd("reload")) }
        val s = state(repo, calls).also { runBlocking { it.load() } }
        repo.data = data.copy(agent = "codex")
        val scene = ImageComposeScene(360, 780, Density(1f)) {
            MoonletTheme { ChatNewScreen(s, emptyFlow(), remember { LazyListState() }, onBack = {}, onOpenLink = {}, live = false) }
        }
        try {
            scene.render(0)
            // 둘째 칩(Codex)의 자리를 찾아 누른다: 칩 줄은 위에서 첫 줄, 왼쪽 칩(Claude Code) 오른쪽
            var t = 0L
            for (y in 40..300 step 6) {
                if (calls.actions.isNotEmpty()) break
                val at = Offset(175f, y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 80) * 1_000_000)
                t += 400
            }
        } finally {
            scene.close()
        }
        val (name, _, form) = calls.actions.firstOrNull() ?: error("칩을 누르지 못했어요")
        assertEquals("draft", name)
        assertEquals(JsonPrimitive("codex"), form["backend"])
        assertTrue(repo.loads >= 2, "draft 뒤 데이터를 다시 받아 아랫줄 칩을 바꾼다")
        assertEquals("codex", s.shownAgent, "다시 받은 뒤엔 서버가 기억한 에이전트")
    }
}
