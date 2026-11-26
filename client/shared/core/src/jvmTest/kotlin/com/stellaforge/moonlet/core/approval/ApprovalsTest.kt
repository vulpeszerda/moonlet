package com.stellaforge.moonlet.core.approval

import com.stellaforge.moonlet.core.auth.AuthContext
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.security.MessageDigest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull

/** 명령 stock_key가 만드는 서명할 글과 서버에 보낼 값(AR-57). 글의 고정 예시는 서버 시험과 같은 파일을 쓴다. */
class ApprovalsTest {
    private val cases = Json.parseToJsonElement(javaClass.getResource("/stock-approval-v1.json")!!.readText())
        .jsonObject.getValue("cases").jsonArray.map { it.jsonObject }
    private fun command(name: String) = cases.first { it.getValue("name").jsonPrimitive.content == name }.getValue("command").jsonObject
    private fun sha256(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)

    private class Key(val answer: suspend () -> ApprovalResult) : ApprovalKey {
        val calls = mutableListOf<String>()
        override suspend fun enroll(request: ApprovalRequest) = answer().also { calls += "enroll" }
        override suspend fun sign(request: ApprovalRequest) = answer().also { calls += "sign" }
        override fun forget(userId: Int) { calls += "forget:$userId" }
    }

    private var context = AuthContext(1, 7)
    private fun approvals(key: ApprovalKey?) = Approvals(key) { context }
    private fun error(code: String) = JsonObject(mapOf("error" to JsonPrimitive(code)))

    @Test
    fun messageMatchesSharedExample() {
        assertEquals(setOf("order", "enroll"), cases.map { it.getValue("name").jsonPrimitive.content }.toSet())
        for (case in cases) {
            val request = assertNotNull(ApprovalRequest.of(case.getValue("command").jsonObject, case.getValue("user_id").jsonPrimitive.int))
            assertEquals(case.getValue("message").jsonPrimitive.content, request.message(::sha256).decodeToString())
        }
    }

    @Test
    fun everyBoundValueChangesTheMessage() {
        val order = command("order")
        fun message(c: JsonObject, user: Int = 7) = ApprovalRequest.of(c, user)!!.message(::sha256).decodeToString()
        val base = message(order)
        val changed = listOf(
            message(order, user = 8),
            message(JsonObject(order + ("purpose" to JsonPrimitive("cancel")))),
            message(JsonObject(order + ("key_id" to JsonPrimitive(4)))),
            message(JsonObject(order + ("ref" to JsonPrimitive("43")))),
            message(JsonObject(order + ("digest" to JsonPrimitive("f".repeat(64))))),
            message(JsonObject(order + ("expires_ms" to JsonPrimitive(1L)))),
            message(JsonObject(order + ("text" to JsonPrimitive("삼성전자 100주 매수\n지정가 70,000원")))),
        )
        assertEquals(changed.size, (changed - base).toSet().size)
    }

    @Test
    fun wrongShapesAreNotSigned() = runBlocking {
        val order = command("order")
        val wrong = listOf(
            JsonObject(order + ("purpose" to JsonPrimitive("enroll"))), // sign으로 등록 글에 서명하게 하지 못한다
            JsonObject(order + ("op" to JsonPrimitive("other"))),
            JsonObject(order + ("digest" to JsonPrimitive("-"))),
            JsonObject(order + ("ref" to JsonPrimitive("4\n2"))),
            JsonObject(order + ("ref" to JsonNull)),
            JsonObject(order + ("text" to JsonPrimitive(" "))),
            JsonObject(order - "title"),
            JsonObject(order - "key_id"),
            JsonObject(order - "expires_ms"),
            JsonObject(command("enroll") - "nonce"),
        )
        for (c in wrong) {
            val key = Key { ApprovalResult.Signed("s") }
            assertEquals(error("unavailable"), approvals(key).run(c), "$c")
            assertEquals(emptyList(), key.calls)
        }
        // 시험 서명은 digest 없이 "-"로
        val test = JsonObject(order - "digest" + ("purpose" to JsonPrimitive("test")))
        assertEquals("-", ApprovalRequest.of(test, 7)!!.digest)
    }

    @Test
    fun mandateIsSignedOnlyWithDigest() {
        // 노바 전략 위임장(렌더러 42, LEADER-1141): 주문처럼 digest가 있어야 서명한다. 글에는 purpose가 그대로 들어가 주문 서명과 섞이지 않는다
        val mandate = JsonObject(command("order") + ("purpose" to JsonPrimitive("mandate")))
        val request = assertNotNull(ApprovalRequest.of(mandate, 7))
        assertEquals("mandate", request.message(::sha256).decodeToString().lines()[1])
        assertEquals(null, ApprovalRequest.of(JsonObject(mandate + ("digest" to JsonPrimitive("-"))), 7))
    }

    @Test
    fun resultsBecomeServerAnswers() = runBlocking {
        val order = command("order")
        assertEquals(
            Json.parseToJsonElement("""{"ok":{"key_id":3,"sig":"s"}}""").jsonObject,
            approvals(Key { ApprovalResult.Signed("s") }).run(order),
        )
        assertEquals(
            Json.parseToJsonElement("""{"ok":{"google":"g","chain":["a","b"],"sig":"s","label":"Pixel"}}""").jsonObject,
            approvals(Key { ApprovalResult.Enrolled("g", listOf("a", "b"), "s", "Pixel") }).run(command("enroll")),
        )
        assertNull(approvals(Key { ApprovalResult.Cancelled }).run(order), "취소하면 보내지 않는다")
        assertEquals(error("locked"), approvals(Key { ApprovalResult.Failed("locked") }).run(order))
        assertEquals(error("unavailable"), approvals(Key { throw IllegalStateException("x") }).run(order))
        assertEquals(error("unavailable"), approvals(null).run(order), "지문 열쇠가 없는 플랫폼")
    }

    @Test
    fun onlyOnePromptAtATime() = runBlocking {
        val finger = CompletableDeferred<ApprovalResult>()
        val shown = CompletableDeferred<Unit>()
        val key = Key { shown.complete(Unit); finger.await() }
        val a = approvals(key)
        val first = async(Dispatchers.Default) { a.run(command("order")) }
        shown.await()
        assertNull(a.run(command("order")), "지문 창이 떠 있으면 무시")
        finger.complete(ApprovalResult.Signed("s"))
        assertNotNull(first.await())
        assertEquals(listOf("sign"), key.calls)
        assertNotNull(a.run(command("order")), "끝나면 다시 된다")
        Unit
    }

    @Test
    fun loginChangedWhileWaitingIsNotSent() = runBlocking {
        val key = Key { context = AuthContext(2, 8); ApprovalResult.Signed("s") }
        assertNull(approvals(key).run(command("order")))
        assertEquals(listOf("sign"), key.calls)
        context = AuthContext(3, 7)
        val enrolling = Key { context = AuthContext(4, null); ApprovalResult.Enrolled("g", listOf("a"), "s", "Pixel") }
        assertNull(approvals(enrolling).run(command("enroll")))
        assertEquals(listOf("enroll", "forget:7"), enrolling.calls)
        assertNull(approvals(enrolling).run(command("order")), "로그인하지 않았으면 열쇠를 부르지 않는다")
        assertEquals(2, enrolling.calls.size)
    }

    @Test
    fun signingOutForgetsBeforeTheServerCall() = runBlocking {
        val key = Key { ApprovalResult.Cancelled }
        approvals(key).signingOut { key.calls += "network" }
        assertEquals(listOf("forget:7", "network"), key.calls)
        // 열쇠 지우기가 실패해도 로그아웃은 간다
        var sent = false
        val broken = object : ApprovalKey {
            override suspend fun enroll(request: ApprovalRequest) = ApprovalResult.Cancelled
            override suspend fun sign(request: ApprovalRequest) = ApprovalResult.Cancelled
            override fun forget(userId: Int): Unit = throw IllegalStateException("keystore")
        }
        approvals(broken).signingOut { sent = true }
        assertEquals(true, sent)
    }
}
