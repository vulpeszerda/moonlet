package com.stellaforge.moonlet.core.approval

import com.stellaforge.moonlet.core.auth.AuthContext
import kotlinx.coroutines.sync.Mutex
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.longOrNull
import kotlin.coroutines.cancellation.CancellationException

/**
 * 지문 뒤에만 열리는 기기 열쇠(주식 주문 본인 확인, 설계 AR-57 — 집주인 결정 UP-311 C). Android만 구현한다.
 * 비밀 열쇠는 기기 칩 밖으로 나오지 않는다. 서명·Google 토큰·인증서는 돌려주기만 하고 로그·저장소에 남기지 않는다.
 */
interface ApprovalKey {
    /** Google 다시 로그인 → 새 열쇠(있던 것은 덮음) → 지문으로 [request]에 시험 서명. */
    suspend fun enroll(request: ApprovalRequest): ApprovalResult

    /** 지문을 대면 [request]에 서명한다. */
    suspend fun sign(request: ApprovalRequest): ApprovalResult

    /** [userId]의 열쇠를 지운다(로그아웃). 30일 만료에는 부르지 않는다 — 매달 다시 등록하게 된다. */
    fun forget(userId: Int)
}

/** 서명할 것 하나. 비밀이 섞일 수 있는 값을 실수로 찍지 않게 data class로 두지 않는다. */
class ApprovalRequest(
    val purpose: String,
    val userId: Int,
    /** 열쇠 번호. 등록은 아직 번호가 없어 null(글에는 "-"). */
    val keyId: Long?,
    /** 초안 번호. 등록·시험은 서버의 1회용 값. */
    val ref: String,
    val digest: String,
    val expiresMs: Long,
    /** 지문 창에 보이는 제목과 글. 글은 해시로 서명에 들어간다. */
    val title: String,
    val text: String,
) {
    /** 서명할 글(설계 2절). 서버 검사기가 같은 글을 만든다 — 고정 예시 `stock-approval-v1.json`을 양쪽 시험이 함께 쓴다. */
    fun message(sha256: (ByteArray) -> ByteArray): ByteArray = listOf(
        "moonlet-stock/v1", purpose, "$userId", keyId?.toString() ?: NONE, ref, digest, "$expiresMs",
        sha256(text.encodeToByteArray()).joinToString("") { (it.toInt() and 0xff).toString(16).padStart(2, '0') },
    ).joinToString("\n").encodeToByteArray()

    companion object {
        const val ENROLL = "enroll"
        const val TEST = "test"
        private const val NONE = "-"
        /** digest가 있는 서명. mandate = 노바 전략 위임장(렌더러 42, LEADER-1141) — 서버가 위임장 글 전체 해시를 digest로 준다. */
        private val ORDERS = setOf("order", "cancel", "mandate")
        private val DIGEST = Regex("[0-9a-f]{64}")

        /** 서버 명령 `stock_key` → 서명할 것. 모양이 틀리면 null(서명하지 않는다). */
        fun of(command: JsonObject, userId: Int): ApprovalRequest? {
            val enroll = command.text("op") == ENROLL
            if (!enroll && command.text("op") != "sign") return null
            // sign으로 등록 글에 서명하게 하지 못한다
            val purpose = if (enroll) ENROLL else command.text("purpose")?.takeIf { it in ORDERS || it == TEST } ?: return null
            return ApprovalRequest(
                purpose = purpose,
                userId = userId,
                keyId = if (enroll) null else command.long("key_id") ?: return null,
                ref = command.text(if (enroll) "nonce" else "ref")?.takeIf { it.isNotBlank() && '\n' !in it } ?: return null,
                digest = if (purpose in ORDERS) command.text("digest")?.takeIf(DIGEST::matches) ?: return null else NONE,
                expiresMs = command.long("expires_ms") ?: return null,
                title = command.text("title")?.takeIf { it.isNotBlank() } ?: return null,
                text = command.text("text")?.takeIf { it.isNotBlank() } ?: return null,
            )
        }

        private fun JsonObject.text(key: String) = (this[key] as? JsonPrimitive)?.contentOrNull
        private fun JsonObject.long(key: String) = (this[key] as? JsonPrimitive)?.longOrNull
    }
}

sealed interface ApprovalResult {
    /** [signature]는 DER ECDSA(P-256, SHA-256)를 base64로 적은 것. */
    class Signed(val signature: String) : ApprovalResult

    /** [chain]은 칩이 만든 인증서 사슬(DER base64, 첫 칸이 이 열쇠). [label]은 휴대폰 모델 이름. */
    class Enrolled(val google: String, val chain: List<String>, val signature: String, val label: String) : ApprovalResult

    /** 사람이 취소했다 — 서버에 아무것도 보내지 않는다. */
    data object Cancelled : ApprovalResult

    /** [code]: none_enrolled·no_hardware·os_old·locked·changed·missing·google·unavailable. */
    class Failed(val code: String) : ApprovalResult
}

/** 서버 명령 `stock_key`(렌더러 38)를 실행한다. 앱에 하나 — 지문 창은 한 번에 하나만 뜬다. */
class Approvals(private val key: ApprovalKey?, private val context: () -> AuthContext) {
    private val open = Mutex()

    /** 서버에 보낼 값 `{"ok": …}`·`{"error": …}`. null이면 보내지 않는다(취소·이미 지문 창이 떠 있음·그 사이 로그인이 바뀜). */
    suspend fun run(command: JsonObject): JsonObject? {
        if (!open.tryLock()) return null
        try {
            val started = context()
            val userId = started.userId ?: return null
            val request = ApprovalRequest.of(command, userId)
            if (key == null || request == null) return failed(UNAVAILABLE)
            val enroll = request.purpose == ApprovalRequest.ENROLL
            val result = try {
                if (enroll) key.enroll(request) else key.sign(request)
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                // 예외 글에 열쇠·토큰 값이 섞일 수 있어 남기지 않는다
                ApprovalResult.Failed(UNAVAILABLE)
            }
            if (context() != started) {
                if (enroll) forget(userId) // 로그아웃 뒤에 만들어진, 등록되지 않을 열쇠
                return null
            }
            return when (result) {
                is ApprovalResult.Signed -> ok("key_id" to JsonPrimitive(request.keyId), "sig" to JsonPrimitive(result.signature))
                is ApprovalResult.Enrolled -> ok(
                    "google" to JsonPrimitive(result.google),
                    "chain" to JsonArray(result.chain.map(::JsonPrimitive)),
                    "sig" to JsonPrimitive(result.signature),
                    "label" to JsonPrimitive(result.label),
                )
                ApprovalResult.Cancelled -> null
                is ApprovalResult.Failed -> failed(result.code)
            }
        } finally {
            open.unlock()
        }
    }

    /** 로그아웃: 서버 요청([network], 5초에 끊긴다)보다 먼저 내 열쇠를 지운다. */
    suspend fun signingOut(network: suspend () -> Unit) {
        context().userId?.let(::forget)
        network()
    }

    private fun forget(userId: Int) {
        runCatching { key?.forget(userId) }
    }

    private fun ok(vararg values: Pair<String, kotlinx.serialization.json.JsonElement>) = JsonObject(mapOf("ok" to JsonObject(mapOf(*values))))
    private fun failed(code: String) = JsonObject(mapOf("error" to JsonPrimitive(code)))

    private companion object {
        const val UNAVAILABLE = "unavailable"
    }
}
