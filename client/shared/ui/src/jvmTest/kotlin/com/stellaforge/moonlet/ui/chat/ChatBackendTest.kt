package com.stellaforge.moonlet.ui.chat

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
import com.stellaforge.moonlet.core.chat.ChatBackend
import com.stellaforge.moonlet.core.chat.ChatFileRef
import com.stellaforge.moonlet.core.chat.ChatMessage
import com.stellaforge.moonlet.core.chat.ChatSpace
import com.stellaforge.moonlet.core.griffin.ChatItem
import com.stellaforge.moonlet.core.griffin.FileGriffinStore
import com.stellaforge.moonlet.core.griffin.GriffinCache
import com.stellaforge.moonlet.core.griffin.GriffinList
import com.stellaforge.moonlet.core.griffin.GriffinRepository
import com.stellaforge.moonlet.core.griffin.GriffinView
import com.stellaforge.moonlet.core.griffin.OpResult
import com.stellaforge.moonlet.core.griffin.StagedFile
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.griffin.GriffinListScreen
import com.stellaforge.moonlet.ui.griffin.GriffinListState
import com.stellaforge.moonlet.ui.griffin.GriffinSession
import com.stellaforge.moonlet.ui.griffin.GriffinSessionScreen
import com.stellaforge.moonlet.ui.sdui.PickedImage
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import java.nio.file.Files
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.EncodedImageFormat

/**
 * 공통 채팅 계약(#584): 그리핀이 아닌 기능도 제 adapter([ChatBackend]) 하나로 그리핀과 같은 대화 상태·화면(타임라인·입력창·첨부)을 쓴다.
 * 대화 데이터는 서버가 가짜 엔진으로 실제로 낸 것(resources/griffin/list-session.json)을 다른 기능이 준 것처럼 쓴다.
 * 그림은 build/chat-backend/에 남긴다(PR 첨부용).
 */
@OptIn(ExperimentalComposeUiApi::class, InternalComposeUiApi::class)
class ChatBackendTest {
    private val out = File("build/chat-backend").apply { mkdirs() }
    private val view = Json { ignoreUnknownKeys = true }
        .decodeFromString(GriffinView.serializer(), javaClass.getResource("/griffin/list-session.json")!!.readText())

    /** 그리핀이 아닌 기능의 최소 adapter(tf 모듈 대화를 흉내) — [GriffinRepository]가 아니다. 보내기·맡기기는 제 길로. */
    private class TfChat(var conversation: GriffinView, val sessions: GriffinList = GriffinList(off = true)) : ChatBackend {
        override val space = TF
        val sent = mutableListOf<ChatMessage>()
        val uploads = mutableListOf<String>()
        val ops = mutableListOf<String>()
        val lists = mutableListOf<Pair<Map<String, String>, String>>()
        /** 다음 보내기 하나를 실패시킨다(응답을 잃은 것처럼). */
        var failNext = false
        override suspend fun view(sid: Int, pages: Int, since: Int?) = conversation
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult = OpResult().also { ops += name }
        override suspend fun list(params: Map<String, String>, q: String): GriffinList {
            lists += params to q
            return if (q.isBlank()) sessions else sessions.copy(hits = mapOf(sessions.sessions.first().id.toString() to "찾은 대목"))
        }
        override suspend fun send(sid: Int, message: ChatMessage) {
            if (failNext) {
                failNext = false
                throw ApiException(503, "잠깐 끊겼어요")
            }
            sent += message
            conversation = conversation.copy(items = conversation.items + ChatItem("tf:${sent.size}", "user", text = message.text, cid = message.cid))
        }
        override suspend fun upload(sid: Int, file: JsonObject): StagedFile =
            StagedFile("tf-file-${uploads.size + 1}", file["name"]!!.jsonPrimitive.content).also { uploads += it.name }
    }

    /** 그리핀 adapter — 서버 채팅 액션(op) 그대로. */
    private class Griffin(val conversation: GriffinView) : GriffinRepository {
        val ops = mutableListOf<Pair<String, JsonObject>>()
        override suspend fun view(sid: Int, pages: Int, since: Int?) = conversation
        override suspend fun op(sid: Int, name: String, args: JsonObject): OpResult {
            ops += name to args
            return if (name == "upload") OpResult(file = StagedFile("cc-file", args["file"]!!.jsonObject["name"]!!.jsonPrimitive.content)) else OpResult()
        }
    }

    private fun session(backend: ChatBackend, cache: GriffinCache.Handle? = null) =
        GriffinSession(backend, view.id, CoroutineScope(Dispatchers.Unconfined), cache = cache)

    private suspend fun GriffinSession.waitUploaded() = withTimeout(5_000) { while (files.any { it.uploading }) delay(10) }

    @Test
    fun otherFeatureAdapterDrivesTheSameConversationScreen() {
        val tf = TfChat(view)
        val talk = session(tf).also { runBlocking { it.load() } }
        var t = 0L
        val scene = ImageComposeScene(W, H, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        GriffinSessionScreen(talk, emptyFlow(), remember { LazyListState() }, "", onBack = null, onOpen = { _, _ -> },
                            onOpenUrl = {}, onLeave = {}, live = false)
                    }
                }
            }
        }
        fun frames(n: Int) = repeat(n) { scene.render(t); t += 16_000_000L }
        try {
            frames(30)
            File(out, "1-tf-adapter.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)
            assertEquals(view.items.map { it.key }, talk.view?.items?.map { it.key }, "다른 기능이 준 타임라인을 그대로 받는다")
            // 입력창(맨 아래 카드)을 눌러 고르고 Enter로 보낸다 — 그리핀과 같은 입력창
            val at = Offset(W / 3f, H - 60f)
            scene.sendPointerEvent(PointerEventType.Press, at)
            frames(3)
            scene.sendPointerEvent(PointerEventType.Release, at)
            frames(20)
            talk.text = TextFieldValue("tf 대화에서 보냄")
            frames(5)
            for (type in listOf(KeyEventType.KeyDown, KeyEventType.KeyUp)) {
                scene.sendKeyEvent(KeyEvent(Key.Enter, type))
                frames(2)
            }
            frames(10)
            assertEquals(listOf("tf 대화에서 보냄"), tf.sent.map { it.text }, "보내기는 그 기능 adapter의 send로")
            assertEquals(emptyList(), tf.ops, "공통 상태가 그리핀 op 이름(send)을 부르지 않는다")
            assertTrue(talk.pending.isEmpty(), "adapter가 돌려준 내 말 줄(cid)이 오면 보낸 말풍선이 걷힌다: ${talk.pending}")
            assertEquals("tf 대화에서 보냄", talk.view?.items?.last()?.text)
        } finally {
            scene.close()
        }
    }

    @Test
    fun attachmentsAndResendGoThroughTheAdapter() = runBlocking {
        val tf = TfChat(view)
        val talk = session(tf).also { it.load() }
        talk.attach(listOf(PickedImage("메모.txt", "text/plain", "안녕".encodeToByteArray())), max = 20, chunk = null)
        talk.waitUploaded()
        assertEquals(listOf("메모.txt"), tf.uploads, "맡기기는 adapter의 upload로")
        talk.text = TextFieldValue("파일 같이")
        talk.send()
        assertEquals(listOf(ChatFileRef("tf-file-1", "메모.txt", "text/plain")), tf.sent.single().files)
        assertEquals(emptyList(), tf.ops)
    }

    @Test
    fun griffinAdapterKeepsTheServerChatActions() = runBlocking {
        val cc = Griffin(view)
        val talk = session(cc).also { it.load() }
        talk.attach(listOf(PickedImage("a.png", "image/png", byteArrayOf(1, 2, 3))), max = 20, chunk = null)
        talk.waitUploaded()
        talk.text = TextFieldValue("그리핀에 보냄")
        talk.send()
        assertEquals(listOf("upload", "send"), cc.ops.map { it.first }, "그리핀은 #584 전과 같은 서버 액션")
        assertEquals("a.png", cc.ops[0].second["file"]!!.jsonObject["name"]!!.jsonPrimitive.content)
        val args = cc.ops[1].second
        assertEquals("그리핀에 보냄", args["text"]!!.jsonPrimitive.content)
        assertTrue(args["cid"]!!.jsonPrimitive.content.isNotEmpty())
        assertEquals(
            JsonArray(listOf(buildJsonObject { put("file_id", JsonPrimitive("cc-file")); put("name", JsonPrimitive("a.png")); put("mime", JsonPrimitive("image/png")) })),
            args["files"]!!.jsonArray,
        )
    }

    @Test
    fun retryStopAndQuoteGoThroughTheAdapter() = runBlocking {
        val tf = TfChat(view)
        val talk = session(tf).also { it.load() }
        // 보내기가 실패하면 그 말풍선에 [다시 보내기] — 다시 보내도 같은 cid로 그 adapter의 send에
        tf.failNext = true
        talk.text = TextFieldValue("끊겨도 다시")
        talk.send()
        val failed = talk.pending.single()
        assertTrue(failed.failed, "실패한 말풍선이 남는다")
        talk.resend(failed.key)
        assertEquals(listOf("끊겨도 다시"), tf.sent.map { it.text })
        assertEquals(failed.cid, tf.sent.single().cid, "다시 보내기도 같은 cid")
        // 답 [인용]은 입력창 안의 일 — 참조 [라벨](주소)가 그 adapter로 보내는 글 맨 앞에 실린다
        talk.quote("moonlet://chat/tf/7#a1", "앞 답")
        talk.text = TextFieldValue(talk.text.text + "이거 이어서")
        talk.send()
        assertEquals("[앞 답](moonlet://chat/tf/7#a1) 이거 이어서", tf.sent.last().text)
        // [중지]는 서버가 대화 데이터에 실어 준 동작 — 공통 상태는 이름만 그 adapter의 op로 넘긴다
        talk.op("stop")
        assertEquals(listOf("stop"), tf.ops)
    }

    @Test
    fun otherFeatureAdapterDrivesTheSameSessionList() {
        // 서버가 가짜 엔진으로 실제로 낸 세션 목록(레포 1)을 tf 모듈 대화 목록인 것처럼 — 그리핀 창구·저장소 없이 그린다
        val sessions = Json { ignoreUnknownKeys = true }
            .decodeFromString(GriffinList.serializer(), javaClass.getResource("/griffin/list-repo1.json")!!.readText())
        val tf = TfChat(view, sessions)
        val params = mapOf("scope" to "tf_module", "target" to "moonlet:/DV")
        val list = GriffinListState(tf, params, CoroutineScope(Dispatchers.Unconfined)).also { runBlocking { it.load() } }
        assertEquals(listOf(params to ""), tf.lists, "목록은 그 adapter의 list로(거르기 그대로)")
        var t = 0L
        val scene = ImageComposeScene(W, H, Density(1f)) {
            MoonletTheme(ThemeMode.LIGHT) {
                CompositionLocalProvider(LocalBottomBarInset provides 0.dp) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        GriffinListScreen(list, emptyFlow(), remember { LazyListState() }, null, onBack = null, onOpen = { _, _ -> }, live = false)
                    }
                }
            }
        }
        fun frames(n: Int) = repeat(n) { scene.render(t); t += 16_000_000L }
        try {
            frames(30)
            File(out, "2-tf-list.png").writeBytes(scene.render(t).encodeToData(EncodedImageFormat.PNG)!!.bytes)
            val d = list.data!!
            assertEquals(sessions.sessions.map { it.id }, list.rows(d).map { it.id }, "그 adapter가 준 세션 줄을 그대로 그린다")
            // 대화 내용 찾기도 그 adapter의 list(q)로
            assertEquals(mapOf(sessions.sessions.first().id.toString() to "찾은 대목"), runBlocking { list.find("정렬") })
            assertEquals(params to "정렬", tf.lists.last())
            // 줄 동작(보관하기)은 그 adapter의 op로 — 그리핀 창구를 부르지 않는다
            list.op(sessions.sessions.first().id, "archive", JsonObject(emptyMap()))
            frames(5)
            assertEquals(listOf("archive"), tf.ops)
        } finally {
            scene.close()
        }
    }

    @Test
    fun sameSidInTwoFeaturesKeepsSeparateDrafts() = runBlocking {
        val dir = Files.createTempDirectory("chat-backend").toFile()
        fun cache() = GriffinCache(FileGriffinStore(dir.path), CoroutineScope(Dispatchers.Unconfined), Dispatchers.Unconfined, gap = 0, reader = Dispatchers.Unconfined)
            .apply { open("https://moonlet.test|1") }
        val cc = Griffin(view)
        val tf = TfChat(view)
        val first = cache()
        session(cc, first.handle(cc.space)).apply { restore(); text = TextFieldValue("그리핀 초안") }
        session(tf, first.handle(tf.space)).apply { restore(); text = TextFieldValue("tf 초안") }
        // 앱을 껐다 켬 — 같은 sid라도 기능마다 제 초안
        val again = cache()
        assertEquals("그리핀 초안", session(cc, again.handle(cc.space)).also { it.restore() }.text.text)
        assertEquals("tf 초안", session(tf, again.handle(tf.space)).also { it.restore() }.text.text)
    }

    private companion object {
        val TF = ChatSpace("tf", "leader")
        const val W = 900
        const val H = 700
    }
}
