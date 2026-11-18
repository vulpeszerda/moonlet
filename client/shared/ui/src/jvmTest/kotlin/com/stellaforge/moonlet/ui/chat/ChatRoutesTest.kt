package com.stellaforge.moonlet.ui.chat

import com.stellaforge.moonlet.core.chat.ChatDo
import com.stellaforge.moonlet.core.chat.ChatList
import com.stellaforge.moonlet.core.chat.ChatRepository
import com.stellaforge.moonlet.core.chat.ChatView
import com.stellaforge.moonlet.core.chat.OpResult
import com.stellaforge.moonlet.ui.sdui.UiEntry
import com.stellaforge.moonlet.ui.sdui.swapsInPlace
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.filterIsInstance
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 그리핀 메뉴 스택이 어느 그리핀 route를 네이티브로 그리는지(DV-804) — 모르는 route는 SDUI로 떨어진다. */
class ChatRoutesTest {
    @Test
    fun listRoutesAreNativeAndUnknownRoutesFallBackToSdui() {
        assertEquals(emptyMap(), chatListParams("admin.cc", emptyMap()))
        assertEquals(mapOf("r" to "1"), chatListParams("admin.cc/repo", mapOf("r" to "1", "pages" to "2")))
        assertNull(chatListParams("admin.cc/repo", emptyMap()), "레포도 backend도 없는 옛 링크는 SDUI")
        assertEquals(mapOf("archive" to "1"), chatListParams("admin.cc/archive", emptyMap()))
        assertEquals(mapOf("b" to "openrouter", "archive" to "1"), chatListParams("admin.cc/archive", mapOf("b" to "openrouter")))
        assertNull(chatListParams("admin.cc/some-new-screen", emptyMap()))
        assertNull(chatListParams("tf/ticket", mapOf("t" to "DV-1")))
        // 그리핀 메뉴 밖에서 연 목록은 소속을 그대로 실어 묻는다(#571)
        val scope = mapOf("scope" to "tf_module", "target" to "moonlet:/DV")
        assertEquals(scope, chatListParams("admin.cc", scope + ("pages" to "2")))
        assertEquals(scope + ("r" to "1"), chatListParams("admin.cc/repo", scope + ("r" to "1")))
        assertEquals(scope + ("archive" to "1"), chatListParams("admin.cc/archive", scope))
    }

    /** 서버가 내는 그리핀 route 모두(server cc_view·ui/screens/cc.py) — 그리핀 메뉴 스택에서는 다 네이티브(LEADER-743), 다른 메뉴 스택은 다 SDUI. */
    @Test
    fun everyGriffinRouteIsNativeInTheGriffinStack() {
        val params = mapOf("s" to "3", "r" to "1")
        val routes = listOf(
            "admin.cc", "admin.cc/repo", "admin.cc/archive", "admin.cc/session", "admin.cc/new",
            "admin.cc/rename", "admin.cc/close", "admin.cc/repos", "admin.cc/menu", "admin.cc/options", "admin.cc/models",
            "admin.cc/schedules", "admin.cc/schedule", "admin.cc/schedule/edit", "admin.cc/session/tickets",
        )
        for (route in routes) {
            assertNotNull(UiEntry(route, params, screens = ChatScreens).kind, "그리핀 메뉴 스택은 네이티브: $route")
            assertNull(UiEntry(route, params).kind, "다른 메뉴 스택은 SDUI: $route")
        }
        assertEquals(ChatNative.Session(3), chatNative("admin.cc/session", params))
        assertNull(chatNative("admin.cc/session", emptyMap()), "세션 번호 없는 옛 링크는 SDUI")
        assertNull(chatNative("admin.cc/some-new-screen", params), "앱이 모르는 route는 SDUI")
        assertNull(chatNative("tf/ticket", mapOf("t" to "DV-1")), "그리핀 밖 화면은 SDUI")
    }

    /**
     * 공통 대화 경로 새 이름(LEADER-936 1단계): `chat/…`는 옛 `admin.cc/…`와 같은 화면이다 — 2단계 서버가 노바·tf 모듈 대화에 새 이름을 보낸다.
     * 옛 이름은 그대로 받는다(이미 깔린 앱·이미 온 알림). 그리핀만 쓰는 화면(레포·예약)은 새 이름이 없다.
     */
    @Test
    fun newChatRoutesOpenTheSameScreensAsTheOldNames() {
        val params = mapOf("s" to "3", "r" to "1")
        assertEquals(10, CHAT_ROUTE_ALIASES.size)
        for ((new, old) in CHAT_ROUTE_ALIASES) {
            assertEquals(chatNative(old, params), chatNative(new, params), "$new = $old")
            assertNotNull(UiEntry(new, params, screens = ChatScreens).kind, "새 이름도 네이티브: $new")
            assertNull(UiEntry(new, params).kind, "다른 메뉴 스택은 SDUI: $new")
        }
        assertEquals(ChatNative.Session(3), chatNative("chat/session", params))
        assertEquals(ChatNative.New, chatNative("chat/new", emptyMap()))
        assertEquals(ChatNative.Page, chatNative("chat/models", params))
        val scope = mapOf("scope" to "nova", "target" to "admin.cc")
        assertEquals(scope, chatListParams("chat", scope + ("pages" to "2")), "목록도 소속을 실어 묻는다")
        assertEquals(scope + ("archive" to "1"), chatListParams("chat/archive", scope))
        assertNull(chatNative("chat/repo", params), "그리핀 레포 목록은 새 이름이 없다")
        assertNull(chatNative("chat/schedules", params), "그리핀 예약은 새 이름이 없다")
        assertEquals("admin.cc/session", chatRoute("chat/session"))
        assertEquals("admin.cc/session", chatRoute("admin.cc/session"), "옛 이름은 그대로")
        // 새 세션 → 대화 바꿔 들기(LEADER-741)도 새 이름으로 같다
        val toSession = JsonObject(mapOf("type" to JsonPrimitive("navigate"), "route" to JsonPrimitive("chat/session")))
        assertTrue(swapsInPlace("chat/new", toSession))
        assertTrue(swapsInPlace("admin.cc/new", toSession))
    }

    @Test
    fun archiveReopenOpensTheConversation() = runBlocking {
        val open = ChatDo(route = "admin.cc/session", params = mapOf("s" to "1"))
        val repo = object : ChatRepository {
            val asked = mutableListOf<Map<String, String>>()
            override suspend fun view(sid: Int, pages: Int, since: Int?): ChatView = error("안 부름")
            override suspend fun op(sid: Int, name: String, args: JsonObject) = OpResult(toast = "다시 열었어요", open = open)
            override suspend fun list(params: Map<String, String>, q: String) = ChatList(title = "보관함").also { asked += params }
        }
        val state = ChatListState(repo, mapOf("archive" to "1"), CoroutineScope(Dispatchers.Unconfined))
        state.load()
        assertEquals(listOf(mapOf("archive" to "1")), repo.asked)
        state.op(1, "reopen", JsonObject(mapOf("from" to JsonPrimitive("archive"))))
        val event = withTimeout(2_000) { state.events.filterIsInstance<ChatListEvent.Open>().first() }
        assertEquals(open, event.action)
    }
}
