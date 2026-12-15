package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Column
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.chat.ChatNew
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.ComposerSpec
import com.stellaforge.moonlet.core.chat.Greeting
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.core.chat.RepoGit
import com.stellaforge.moonlet.core.chat.StartRequest
import com.stellaforge.moonlet.core.files.TidyBrief
import com.stellaforge.moonlet.core.griffin.GriffinData
import com.stellaforge.moonlet.core.griffin.GriffinState
import com.stellaforge.moonlet.ui.chat.ChatNewState
import com.stellaforge.moonlet.ui.components.NOVA_NEW_ROUTE
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * 파일 노바 주간 정리안(LEADER-1362 3번, UX-435): 파일 첫 화면 맨 위 "이번 주 정리안 N건" 줄을 누르면(알림을 눌러도 같은 params)
 * 파일 노바 새 대화가 열리고, 앱이 "이번 주 정리안 보여 줘"를 한 번 대신 보낸다 — 그 보내기에만 auto 표시(엔진이 확인 말로 안 친다).
 */
@OptIn(ExperimentalComposeUiApi::class)
class FilesTidyTest {
    @Test
    fun paramsMatchTheServerNotificationLink() {
        // 서버 files_tidy.link_params와 같은 꼴(test_files_tidy가 서버 쪽을 본다)
        assertEquals(mapOf("scope" to "nova", "target" to "files", "ctx" to "정리안 id: 7", "auto" to "이번 주 정리안 보여 줘"), tidyNovaParams(7))
        assertEquals("이번 주 정리안 23건", tidyRowText(TidyBrief(7, 23, "23건 — 문서로 옮기기 18 · 휴지통 5")))
    }

    @Test
    fun pressingTheRowOpensFilesNovaWithTheTidyParams() {
        val opened = mutableListOf<Pair<String, Map<String, String>>>()
        val t = TidyBrief(7, 23)
        val scene = ImageComposeScene(360, 120, Density(1f)) {
            MoonletTheme { Column { TidyRow(t) { opened += NOVA_NEW_ROUTE to tidyNovaParams(t.id) } } }
        }
        try {
            scene.render(0)
            val at = Offset(150f, 28f)
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 1_000)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 1_010, buttons = PointerButtons(isPrimaryPressed = true), button = PointerButton.Primary)
            scene.render(16_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 1_060, buttons = PointerButtons(), button = PointerButton.Primary)
            scene.render(500_000_000L)
        } finally {
            scene.close()
        }
        assertEquals(listOf("chat/new" to tidyNovaParams(7)), opened)
    }

    private class Repo : ChatRepository {
        val starts = mutableListOf<StartRequest>()
        override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
        override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult()
        override suspend fun newSession(params: Map<String, String>): ChatNew = ChatNew(
            title = "노바", greeting = Greeting("노바에게 물어봐요", "", "chat"), composer = ComposerSpec(placeholder = "메시지를 적어요"),
            start = JsonObject(mapOf("scope" to JsonPrimitive("nova"), "target" to JsonPrimitive("files"))),
        )
        override suspend fun state() = GriffinState()
        override suspend fun repoGit(rid: String): RepoGit = error("안 부름")
        override suspend fun start(request: StartRequest): Int {
            starts += request
            return if (starts.size == 1) throw com.stellaforge.moonlet.core.network.ApiException(503, "세션 엔진이 꺼져 있어요", "off") else 9
        }
    }

    @Test
    fun newChatSendsTheTidyAskOnceMarkedAutoAndAPersonsRetryIsNot() = runBlocking {
        val repo = Repo()
        val s = ChatNewState(repo, tidyNovaParams(7), CoroutineScope(Dispatchers.Unconfined), action = { _, _, _ -> emptyList() },
            run = {}, store = GriffinData(repo))
        s.load()
        val first = repo.starts.single()
        assertEquals(StartRequest(text = "이번 주 정리안 보여 줘", cid = first.cid, scope = "nova", target = "files", context = "정리안 id: 7", auto = true), first)
        // 다시 받아도(화면에 돌아옴) 또 보내지 않는다
        s.load()
        assertEquals(1, repo.starts.size)
        // 못 열려 입력창에 돌아온 글을 사람이 다시 보내면 그것은 사람 말이다(auto 없음)
        assertEquals("이번 주 정리안 보여 줘", s.text.text)
        s.send()
        assertEquals(false, repo.starts.last().auto)
        // 정리안이 아닌 노바 새 대화는 아무것도 대신 보내지 않는다
        val plain = Repo()
        ChatNewState(plain, mapOf("scope" to "nova", "target" to "files"), CoroutineScope(Dispatchers.Unconfined), action = { _, _, _ -> emptyList() },
            run = {}, store = GriffinData(plain)).load()
        assertEquals(emptyList(), plain.starts)
        s.text = TextFieldValue("")
    }
}
