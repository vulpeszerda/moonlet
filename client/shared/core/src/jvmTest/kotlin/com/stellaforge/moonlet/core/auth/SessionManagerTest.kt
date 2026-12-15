package com.stellaforge.moonlet.core.auth

import com.stellaforge.moonlet.core.network.MoonletApi
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import java.net.InetSocketAddress
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 이전 로그인 요청의 늦은 결과가 새 인증 상태를 덮지 않는지(#579). 실제 HTTP 서버로 요청을 붙잡았다 놓는다. */
class SessionManagerTest {
    private val server = FakeServer()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val store = MemoryStore()
    private val api = MoonletApi("http://127.0.0.1:${server.port}", tokenProvider = store::readToken)
    private val session = SessionManager(api, store, googleSignIn = null, scope = scope)
    private val ended = AtomicInteger()

    init {
        session.onSessionEnded = { ended.incrementAndGet() }
    }

    @AfterTest
    fun tearDown() {
        server.stop()
        scope.cancel()
    }

    @Test
    fun lateUnauthorizedFromOldTokenKeepsNewLogin() = runBlocking {
        server.login("t1", userId = 1)
        session.signInDev("a@x")
        assertEquals("t1", store.readToken())
        // t1로 보낸 요청을 붙잡아 두고, 그 사이 로그아웃 → 새 로그인(t2)
        val hold = server.hold("/api/me", status = 401)
        val old = scope.async { runCatching { api.me() } }
        server.awaitArrived(hold)
        session.signOut()
        server.login("t2", userId = 2)
        session.signInDev("b@x")
        hold.release.countDown()
        assertTrue(withTimeout(5_000) { old.await() }.isFailure)

        assertEquals("t2", store.readToken())
        assertEquals(2, (session.state.value as SessionState.SignedIn).me.user.id)
        assertEquals(1, ended.get(), "정리는 명시적 로그아웃 한 번뿐")
    }

    @Test
    fun unauthorizedForCurrentTokenEndsSessionAndCleansUp() = runBlocking {
        server.login("t1", userId = 1)
        session.signInDev("a@x")
        server.reply("/api/me", 401)
        session.refresh()
        assertNull(store.readToken())
        awaitSignedOut()
        assertEquals("세션이 만료되었습니다. 다시 로그인해 주세요.", (session.state.value as SessionState.SignedOut).error)
        assertEquals(1, ended.get())
    }

    @Test
    fun refreshPicksUpMenuAddedOnServerWhileAppRuns() = runBlocking {
        // LEADER-1355: 앱이 떠 있는 동안 서버에 '요리' 메뉴가 생겼다 — 다시 받으면 같은 로그인 그대로 메뉴 목록만 새로 든다.
        server.login("t1", userId = 1)
        session.signInDev("a@x")
        assertTrue((session.state.value as SessionState.SignedIn).me.menus.isEmpty())
        val cooking = """{"key":"cooking","title":"요리","group":"life","order":30}"""
        server.reply("/api/me", 200, me(1).replace(""""menus":[]""", """"menus":[$cooking]"""))
        session.refresh()
        val me = (session.state.value as SessionState.SignedIn).me
        assertEquals(listOf("cooking"), me.menus.map { it.key })
        assertEquals("t1", store.readToken())
        assertEquals(0, ended.get())
    }

    @Test
    fun lateMeAfterSignOutDoesNotSignBackIn() = runBlocking {
        server.login("t1", userId = 1)
        session.signInDev("a@x")
        val hold = server.hold("/api/me", status = 200, body = me(1))
        val refresh = scope.async { session.refresh() }
        server.awaitArrived(hold)
        session.signOut()
        hold.release.countDown()
        withTimeout(5_000) { refresh.await() }
        awaitSignedOut()
        assertNull(session.context.value.userId)
    }

    @Test
    fun lateLoginResponseAfterSignOutDoesNotSignIn() = runBlocking {
        val hold = server.hold("/api/auth/dev", status = 200, body = """{"access_token":"t1","me":${me(1)}}""")
        val login = scope.async { session.signInDev("a@x") }
        server.awaitArrived(hold)
        session.signOut()
        hold.release.countDown()
        withTimeout(5_000) { login.await() }
        assertNull(store.readToken())
        awaitSignedOut()
    }

    @Test
    fun signOutCleansUpEvenIfNetworkCleanupFails() = runBlocking {
        server.login("t1", userId = 1)
        session.signInDev("a@x")
        session.beforeSignOut = { error("기기 등록 해제 실패") }
        session.signOut()
        assertNull(store.readToken())
        assertEquals(1, ended.get())
        awaitSignedOut()
    }

    @Test
    fun signOutGoesToLoginScreenWithoutWaitingForConfig() = runBlocking {
        server.login("t1", userId = 1)
        session.signInDev("a@x")
        server.awaitConfigFetched() // 로그인 때 미리 받아 둔 설정
        kotlinx.coroutines.delay(500) // 받은 답을 앱이 담을 때까지
        val hold = server.hold("/api/config", status = 200, body = CONFIG)
        withTimeout(2_000) { session.signOut() }
        // 설정 조회가 붙잡혀 있어도 바로 로그인 화면(받아 둔 설정으로 — '다시 연결'이 비치지 않게)
        val state = assertIs<SessionState.SignedOut>(session.state.value)
        assertEquals(true, state.serverConfig?.devAuth)
        assertNull(state.error)
        server.awaitArrived(hold) // 설정은 뒤에서 새로 받는다
        hold.release.countDown()
    }

    @Test
    fun oldUserResultIsNotAppliedAfterAccountChange() = runBlocking {
        server.login("t1", userId = 1)
        session.signInDev("a@x")
        val hold = server.hold("/api/messages", status = 200, body = "[]")
        var applied = false
        val work = scope.async { session.forCurrentUser({ api.messages() }) { applied = true } }
        server.awaitArrived(hold)
        session.signOut()
        server.login("t2", userId = 2)
        session.signInDev("b@x")
        hold.release.countDown()
        assertFalse(withTimeout(5_000) { work.await() })
        assertFalse(applied)
    }

    @Test
    fun signOutEverywhereUnregistersFirstAndEndsWithoutExpiredMessage() = runBlocking {
        // 내 모든 기기 로그아웃(#822): 기기 등록 해제는 토큰이 살아 있을 때 먼저, 끊긴 뒤 401('세션 만료')이 먼저 와도 안내 없이 로그인 화면
        server.login("t1", userId = 1)
        session.signInDev("a@x")
        val order = mutableListOf<String>()
        session.beforeSignOut = { order += "unregister" }
        server.reply("/api/admin/members/1/logout-all", 200, "")
        server.reply("/api/me", 401)
        session.signOutEverywhere {
            api.logoutAll(1)
            order += "revoke"
            runCatching { api.me() } // 끊긴 토큰 — 웹소켓 4401처럼 '세션 만료'로 먼저 끝낸다
        }
        awaitSignedOut()
        assertEquals(listOf("unregister", "revoke"), order)
        assertNull(store.readToken())
        assertNull((session.state.value as SessionState.SignedOut).error)
    }

    @Test
    fun signOutEverywhereKeepsSessionWhenRevokeFails() = runBlocking {
        server.login("t1", userId = 1)
        session.signInDev("a@x")
        server.reply("/api/admin/members/1/logout-all", 403, """{"detail":"권한 없음"}""")
        assertTrue(runCatching { session.signOutEverywhere { api.logoutAll(1) } }.isFailure)
        assertEquals("t1", store.readToken())
        assertIs<SessionState.SignedIn>(session.state.value)
        assertEquals(0, ended.get())
    }

    private suspend fun awaitSignedOut() = withTimeout(5_000) {
        while (session.state.value !is SessionState.SignedOut) kotlinx.coroutines.delay(10)
    }

    private class MemoryStore : SessionStore {
        @Volatile private var token: String? = null
        override fun readToken(): String? = token
        override fun writeToken(token: String?) { this.token = token }
    }

    private class Hold(val status: Int, val body: String) {
        val arrived = CountDownLatch(1)
        val release = CountDownLatch(1)
    }

    /** 경로마다 답을 정해 두는 서버. [hold]한 경로는 다음 요청 하나를 놓을 때까지 붙잡는다. */
    private class FakeServer {
        private val replies = ConcurrentHashMap<String, Pair<Int, String>>()
        private val holds = ConcurrentHashMap<String, Hold>()
        private val configFetched = CountDownLatch(1)
        private val http = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            executor = Executors.newCachedThreadPool()
            createContext("/") { ex ->
                val path = ex.requestURI.path
                if (path == "/api/config") configFetched.countDown()
                val hold = holds.remove(path)
                val (status, body) = if (hold != null) {
                    hold.arrived.countDown()
                    hold.release.await(10, TimeUnit.SECONDS)
                    hold.status to hold.body
                } else {
                    replies[path] ?: (if (path == "/api/config") 200 to CONFIG else 404 to """{"detail":"없음"}""")
                }
                val bytes = body.encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(status, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }
        val port: Int get() = http.address.port

        fun reply(path: String, status: Int, body: String = """{"detail":"만료"}""") {
            replies[path] = status to body
        }

        fun login(token: String, userId: Int) = reply("/api/auth/dev", 200, """{"access_token":"$token","me":${me(userId)}}""")

        fun hold(path: String, status: Int, body: String = """{"detail":"만료"}""") = Hold(status, body).also { holds[path] = it }

        fun awaitArrived(hold: Hold) = check(hold.arrived.await(5, TimeUnit.SECONDS)) { "요청이 오지 않음" }

        fun awaitConfigFetched() = check(configFetched.await(5, TimeUnit.SECONDS)) { "설정을 받지 않음" }

        fun stop() = http.stop(0)
    }

    private companion object {
        const val CONFIG = """{"dev_auth":true,"google_auth":false}"""

        fun me(id: Int) = """{"user":{"id":$id,"email":"u$id@x","role":{"key":"member","name":"가족"},"status":"active",""" +
            """"is_owner":false,"created_at":"2026-01-01"},"permissions":[],"menus":[]}"""
    }
}
