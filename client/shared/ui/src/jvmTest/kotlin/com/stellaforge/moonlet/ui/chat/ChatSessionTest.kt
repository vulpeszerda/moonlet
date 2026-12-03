package com.stellaforge.moonlet.ui.chat

import androidx.compose.ui.text.input.TextFieldValue
import com.stellaforge.moonlet.core.chat.ChatItem
import com.stellaforge.moonlet.core.chat.DocBlock
import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.TextRun
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import kotlinx.coroutines.CompletableDeferred
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import com.stellaforge.moonlet.ui.sdui.ComposerFile
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertSame
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.yield
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** 네이티브 그리핀 대화 상태(LEADER-704): SDUI 화면과 같은 동작을 서버 동작(op)으로. */
class ChatSessionTest {
    private class Repo(var view: ChatView = ChatView(id = 3, topics = listOf("admin.cc:s:3"))) : ChatRepository {
        val ops = mutableListOf<Pair<String, JsonObject>>()
        var views = 0
        var result: (String) -> OpResult = { OpResult() }
        var fail: String? = null

        val sinces = mutableListOf<Int?>()

        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView {
            views++
            sinces += since
            return view.copy(pages = pages)
        }

        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += name to args
            fail?.let { throw ApiException(400, it) }
            return result(name)
        }
    }

    private fun session(repo: Repo) = ChatSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))

    @Test
    fun cancelWaitingPutsTheTextBackAfterTheDraft() {
        val repo = Repo().apply { result = { OpResult(text = "거둔 글") } }
        val s = session(repo)
        s.text = TextFieldValue("쓰던 글  ")
        s.cancelWaiting(2)
        assertEquals("cancel_waiting" to JsonObject(mapOf("id" to JsonPrimitive(2))), repo.ops.single())
        assertEquals("쓰던 글\n거둔 글", s.text.text) // 쓰던 글은 지우지 않고 그 뒤에 줄을 바꿔 붙인다(LEADER-700)
        assertEquals(s.text.text.length, s.text.selection.start)
        s.text = TextFieldValue("")
        s.cancelWaiting(1)
        assertEquals("거둔 글", s.text.text)
    }

    @Test
    fun sendCarriesStagedIdsAndClearsOnlyWhatWasSent() {
        val repo = Repo()
        val s = session(repo)
        s.text = TextFieldValue("안녕")
        s.files += ComposerFile("k1", "a.png", "image/png", fileId = "st_1")
        s.send()
        val (name, args) = repo.ops.single()
        assertEquals("send", name)
        assertEquals("안녕", args["text"]!!.jsonPrimitive.content)
        assertEquals("st_1", (args["files"] as JsonArray).single().jsonObject["file_id"]!!.jsonPrimitive.content)
        assertEquals("", s.text.text)
        assertTrue(s.files.isEmpty())
        assertTrue(repo.views >= 1) // 보낸 뒤 데이터를 다시 받는다
    }

    /** [✎ 수정](LEADER-1228·UX-374): 고를 내 말(답이 달린 앞 말) — 링크 칩으로 뺀 원문·OOC 지시·이미 올린 첨부. */
    private val sent = ChatItem("ev:4", "user", text = "이름은 토리야", src = "[답 · 고양이](moonlet://griffin/3?m=2) 이름은 토리야",
        ooc = "장면: 비 오는 밤", files = listOf(com.stellaforge.moonlet.core.chat.ChatFile("cat.png", "PNG", image = true, id = "0001-cat.png")))
    private val editable = ChatView(id = 3, edit = true, items = listOf(ChatItem("ev:1", "user", text = "첫"), sent, ChatItem("ev:9", "user", text = "셋째")))

    @Test
    fun editFillsTheComposerWithTheOriginalAndKeepsTheDraftAside() = runBlocking {
        val repo = Repo(editable)
        val s = session(repo)
        s.load()
        s.text = TextFieldValue("쓰던 글")
        s.files += ComposerFile("k1", "b.png", "image/png", fileId = "st_9")
        s.pick("ev:4")
        assertEquals("ev:4", s.picked) // 누르면 [✎ 수정]이 뜬다(한 번에 하나)
        s.pick("ev:9")
        assertEquals("ev:9", s.picked)
        s.pick("ev:9")
        assertEquals(null, s.picked) // 같은 말풍선을 다시 누르면 닫힌다
        s.startEdit(sent)
        assertEquals(null, s.picked)
        assertEquals(sent.src, s.text.text) // 원문 그대로(링크 칩 포함)
        assertEquals("장면: 비 오는 밤", s.ooc.text)
        assertTrue(s.oocOpen)
        assertEquals(listOf("0001-cat.png"), s.files.map { it.fileId })
        assertEquals(4, s.editing?.seq)
        s.cancelEdit() // ✕: 대화는 그대로, 쓰던 글이 돌아온다
        assertEquals(null, s.editing)
        assertEquals("쓰던 글", s.text.text)
        assertEquals("", s.ooc.text)
        assertEquals(listOf("st_9"), s.files.map { it.fileId })
        assertTrue(repo.ops.isEmpty())
    }

    @Test
    fun sendingAnEditCallsEditWithTheSeqAndRestoresTheDraft() = runBlocking {
        val repo = Repo(editable)
        val s = session(repo)
        s.load()
        s.text = TextFieldValue("쓰던 글")
        s.startEdit(sent)
        s.text = TextFieldValue("이름은 비밀이야")
        s.send()
        val (name, args) = repo.ops.single()
        assertEquals("edit", name) // 확인 창 없이 바로
        assertEquals(4, args["seq"]!!.jsonPrimitive.content.toInt())
        assertEquals("이름은 비밀이야", args["text"]!!.jsonPrimitive.content)
        assertEquals("장면: 비 오는 밤", args["ooc"]!!.jsonPrimitive.content)
        assertEquals("0001-cat.png", (args["files"] as JsonArray).single().jsonObject["file_id"]!!.jsonPrimitive.content)
        assertEquals(null, s.editing)
        assertEquals("쓰던 글", s.text.text) // 보낸 뒤 쓰던 글을 되돌린다
        assertTrue(s.pending.isEmpty()) // 보통 보내기 말풍선은 띄우지 않는다 — 서버가 대화를 다시 그린다
    }

    @Test
    fun failedEditStaysInEditMode() = runBlocking {
        val repo = Repo(editable).apply { fail = "답을 만드는 중이라 끝난 뒤에 수정할 수 있어요" }
        val s = session(repo)
        s.load()
        s.text = TextFieldValue("쓰던 글")
        s.startEdit(sent)
        s.text = TextFieldValue("고친 글")
        s.send()
        assertEquals(4, s.editing?.seq) // 고친 글을 잃지 않는다
        assertEquals("고친 글", s.text.text)
        s.cancelEdit()
        assertEquals("쓰던 글", s.text.text)
    }

    @Test
    fun editIsBlockedWhileAnswering() = runBlocking {
        val s = session(Repo(editable.copy(stoppable = true)))
        s.load()
        s.pick("ev:4")
        assertTrue(s.editBlocked) // [✎ 수정]은 흐리게 — 눌러도 아무 일 없다
        s.startEdit(sent)
        assertEquals(null, s.editing)
        val off = session(Repo(editable.copy(edit = false)))
        off.load()
        off.pick("ev:4")
        assertEquals(null, off.picked) // 그리핀 밖·bash·옛 서버: 말풍선을 눌러도 뜨지 않는다
    }

    @Test
    fun sentTextShowsAtOnceAndLeavesWhenTheServerHasIt() {
        val gate = CompletableDeferred<Unit>()
        val repo = object : ChatRepository {
            var views = 0
            override suspend fun view(sid: Int, pages: Int, since: Int?) = ChatView(id = 3).also { views++ }
            override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult = OpResult().also { gate.await() }
        }
        val s = ChatSession(repo, 3, CoroutineScope(Dispatchers.Unconfined))
        s.text = TextFieldValue("바로 보여야 하는 글")
        s.send()
        // 서버가 답하기 전: 입력창은 비고 말풍선이 떠 있다(LEADER-724 1)
        assertEquals("", s.text.text)
        assertEquals("바로 보여야 하는 글", s.pending.single().text)
        assertEquals(0, repo.views)
        gate.complete(Unit)
        // 받아들인 뒤 새로 받은 데이터가 서버의 내 말 줄을 가져오면 걷는다
        assertEquals(1, repo.views)
        assertTrue(s.pending.isEmpty())
    }

    @Test
    fun failedSendKeepsTheBubbleWithResend() {
        val repo = Repo().apply { fail = "세션 엔진이 꺼져 있어요" }
        val s = session(repo)
        s.text = TextFieldValue("지우면 안 되는 글")
        s.send()
        val failed = s.pending.single()
        assertTrue(failed.failed)
        assertEquals("지우면 안 되는 글", failed.text) // 글은 말풍선에 남는다
        repo.fail = null
        s.resend(failed.key)
        assertEquals(listOf("send", "send"), repo.ops.map { it.first })
        assertEquals("지우면 안 되는 글", repo.ops.last().second["text"]!!.jsonPrimitive.content)
        assertTrue(s.pending.isEmpty())
    }

    @Test
    fun overlappingLoadsBecomeOneMore() = runBlocking {
        val gates = ArrayDeque<CompletableDeferred<Unit>>()
        var calls = 0
        val repo = object : ChatRepository {
            override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView {
                calls++
                CompletableDeferred<Unit>().also { gates += it }.await()
                return ChatView(id = 3)
            }
            override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        }
        val s = ChatSession(repo, 3, this)
        val jobs = List(4) { launch(Dispatchers.Unconfined) { s.load() } }
        assertEquals(1, calls) // 하나가 받는 중 — 나머지 셋은 다음 한 번을 기다린다
        gates.removeFirst().complete(Unit)
        withTimeout(5_000) { while (calls < 2) yield() }
        gates.removeFirst().complete(Unit)
        jobs.forEach { it.join() }
        assertEquals(2, calls) // 네 번 불러 두 번 받았다(11-11 로그: 같은 순간 3건)
    }

    @Test
    fun asksOnlyForChangesAfterTheFirstAndAllOnReconnect() = runBlocking {
        val repo = Repo(ChatView(id = 3, seq = 41, topics = listOf("admin.cc:s:3")))
        val s = session(repo)
        val flow = MutableSharedFlow<Set<String>>(extraBufferCapacity = 8)
        val job = launch(Dispatchers.Default) { s.run(flow) }
        withTimeout(5_000) { while (s.view == null || flow.subscriptionCount.value < 1) yield() }
        flow.emit(setOf("admin.cc:s:3"))
        withTimeout(5_000) { while (repo.views < 2) yield() }
        flow.emit(setOf(ServerUiRepository.ALL_TOPICS)) // 다시 연결됨 — 놓친 알림이 있을 수 있어 전체로 맞춘다
        withTimeout(5_000) { while (repo.views < 3) yield() }
        job.cancel()
        assertEquals(listOf(null, 41, null), repo.sinces)
    }

    /** 서버(test_cc_view 가짜 장면, PR #504)가 실제로 준 응답: 앞서 받은 전체 + since 응답을 합치면 지금 전체와 같다. */
    @Test
    fun serverDeltasMergeToTheFullList() {
        val json = Json { ignoreUnknownKeys = true }
        val text = javaClass.getResource("/griffin/delta-cases.json")!!.readText()
        val cases = json.parseToJsonElement(text).jsonArray
        assertTrue(cases.size >= 3)
        var same = 0
        for (c in cases) {
            val o = c.jsonObject
            fun get(k: String) = json.decodeFromJsonElement(ChatView.serializer(), o[k]!!)
            val since = get("since")
            assertTrue(since.delta, o["name"].toString())
            assertEquals(get("full").items, since.mergedInto(get("old"))!!.items, o["name"].toString())
            if (since.items.any { it.same }) {
                same++
                assertEquals(null, since.mergedInto(ChatView(id = 3)), "앱에 없는 줄이 '같음'이면 맞출 수 없다")
            }
        }
        assertTrue(same >= 2, "'같음' 줄이 실린 응답이 적어도 둘")
    }

    /** 지문 방식(LEADER-880): 다시 물을 때 가진 줄의 h를 have로 보내고, same으로 온 줄은 앱이 가진 그 줄 객체를 그대로 둔다. */
    @Test
    fun sendsFingerprintsAndKeepsTheSameRowObjects() = runBlocking {
        val user = ChatItem("ev:1", "user", text = "시험 돌려 줘", h = "a1")
        val tools = ChatItem("tools:3", "tools", title = "명령 1개", h = "b2")
        val running = ChatItem("tools:6", "tools", title = "명령 1개 실행 중", h = "c3")
        val first = ChatView(id = 3, seq = 6, items = listOf(user, tools, running), topics = listOf("admin.cc:s:3"))
        val haves = mutableListOf<List<String>?>()
        val repo = object : ChatRepository {
            override suspend fun view(sid: Int, pages: Int, since: Int?) = first.copy(pages = pages).also { haves += null }
            override suspend fun view(sid: Int, pages: Int, since: Int?, have: List<String>) = ChatView(
                id = 3, seq = 7, pages = pages, delta = true, topics = first.topics,
                items = listOf(ChatItem("ev:1", same = true), ChatItem("tools:3", same = true), running.copy(title = "명령 1개 · 실패", h = "d4")),
            ).also { haves += have }
            override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        }
        val s = ChatSession(repo, 3, this)
        s.load()
        s.load()
        assertEquals(listOf(null, listOf("a1", "b2", "c3")), haves, "두 번째는 since와 함께 가진 줄의 지문")
        val items = s.view!!.items
        assertSame(user, items[0], "same으로 온 내 말 줄은 앱이 가진 객체 그대로")
        assertSame(tools, items[1], "끝난 명령 묶음도 그대로")
        assertEquals("명령 1개 · 실패", items[2].title)
    }

    @Test
    fun streamingCutsTheAnswerByCharacters() {
        val doc = listOf(
            DocBlock(runs = listOf(TextRun("안녕"), TextRun("하세요", bold = true))),
            DocBlock(t = "code", text = "val x = 1"),
            DocBlock(t = "p", runs = listOf(TextRun("끝"))),
        )
        assertEquals(15, doc.chars())
        assertEquals(listOf(DocBlock(runs = listOf(TextRun("안녕"), TextRun("하", bold = true)))), doc.firstChars(3))
        assertEquals(listOf(doc[0], DocBlock(t = "code", text = "val")), doc.firstChars(8))
        assertEquals(doc, doc.firstChars(15))
        assertEquals(emptyList(), doc.firstChars(0))
    }

    /** #602: 걸친 블록만 찾아 자르는 방식이 앞에서부터 세던 방식과 모든 글자 수에서 같고, 다 보인 블록은 같은 인스턴스다. */
    @Test
    fun streamingCutMatchesCountingFromTheStartAndKeepsShownBlocks() {
        val doc = listOf(
            DocBlock(t = "h", level = 2, runs = listOf(TextRun("제목"))),
            DocBlock(runs = listOf(TextRun("안녕"), TextRun("하세요", bold = true), TextRun(" 링크", url = "https://example.com"))),
            DocBlock(runs = emptyList()),
            DocBlock(t = "code", text = "val x = 1\nval y = 2", copy = "val x = 1\nval y = 2"),
            DocBlock(t = "table", head = listOf(listOf(TextRun("이름")), listOf(TextRun("값"))), rows = listOf(listOf(listOf(TextRun("가")), listOf(TextRun("1"))))),
            DocBlock(t = "rule"),
            DocBlock(t = "li", marker = "•", runs = listOf(TextRun("목록"))),
        )
        fun counted(n: Int): List<DocBlock> { // 고치기 전 방식(앞에서부터 센다)
            var left = n
            return buildList {
                for (b in doc) {
                    if (left <= 0) break
                    val size = listOf(b).chars()
                    var l = left
                    add(when {
                        size <= left || b.t == "table" || b.t == "rule" -> b
                        b.t == "code" -> b.copy(text = b.text.take(left))
                        else -> b.copy(runs = b.runs.mapNotNull { r -> if (l <= 0) null else r.copy(text = r.text.take(l)).also { l -= r.text.length } })
                    })
                    left -= size
                }
            }
        }
        val starts = doc.starts()
        assertEquals(doc.chars(), starts.last())
        for (n in -1..doc.chars() + 2) {
            val cut = doc.firstChars(n, starts)
            assertEquals(counted(n), cut, "글자 수 $n")
            cut.dropLast(1).forEachIndexed { i, b -> assertSame(doc[i], b, "글자 수 $n: 다 보인 블록 $i 는 그대로") }
        }
    }

    @Test
    fun opsWithConfirmAskFirst() {
        val repo = Repo()
        val s = session(repo)
        var asked: ChatDo? = null
        val archive = ChatDo(op = "archive", confirm = "보관할까요?")
        s.perform(archive) { asked = it }
        assertEquals(archive, asked)
        assertTrue(repo.ops.isEmpty())
        s.perform(archive, confirmed = true)
        assertEquals("archive", repo.ops.single().first)
    }

    @Test
    fun reloadsOnlyForItsTopics() = runBlocking {
        val repo = Repo()
        val s = session(repo)
        val flow = MutableSharedFlow<Set<String>>(extraBufferCapacity = 8)
        val job = launch(Dispatchers.Default) { s.run(flow) }
        // 받은 데이터(주제 목록)가 화면 상태에 들고 알림을 듣기 시작한 뒤에 보낸다 — 듣는 쪽이 없으면 SharedFlow는 알림을 버린다
        withTimeout(5_000) { while (s.view == null || flow.subscriptionCount.value < 1) yield() }
        flow.emit(setOf("admin.cc:s:99"))
        flow.emit(setOf("admin.cc:s:3"))
        withTimeout(5_000) { while (repo.views < 2) yield() }
        job.cancel()
        assertEquals(2, repo.views)
    }
}
