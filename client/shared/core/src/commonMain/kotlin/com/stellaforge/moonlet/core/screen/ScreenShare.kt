package com.stellaforge.moonlet.core.screen

import kotlin.concurrent.Volatile
import kotlin.io.encoding.Base64
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive

/** 찍은 화면 한 장(PNG). [w]·[h]는 사진 크기(픽셀). */
class ScreenCapture(val png: ByteArray, val w: Int, val h: Int)

/**
 * 그리핀 화면 보기의 앱 쪽(LEADER-1029). 집주인 기기만 보이는 화면을 서버에 알리고 찍어 보낸다 — 형식은 서버 `screen.py` 머리말.
 *  - [attach]: 화면 틀이 찍는 법을 건넨다. 그때와 연결마다([onConnected]) screen_hello → 지금 화면 screen_state.
 *  - [report]: 보이는 화면이 바뀌었다(screen_state, 같은 것이면 다시 안 보냄).
 *  - [snap]: 다른 화면에서 그리핀으로 넘어가기 직전 화면(screen_snap, 사진 + 그때 화면 정보).
 *  - [onRequest]: 서버가 지금 화면을 달라고 했다(screen_req → screen_result).
 * [enabled]가 false(집주인 아님·로그아웃)면 아무것도 보내지 않고, 요청에도 not_owner로만 답한다.
 */
class ScreenShare(
    private val sendText: suspend (String) -> Boolean,
    private val scope: CoroutineScope,
    private val enabled: () -> Boolean,
    /** 화면 정보에 늘 붙는 것(platform·app_version·ui_version). */
    private val base: Map<String, JsonElement> = emptyMap(),
) {
    @Volatile
    private var capturer: (suspend () -> ScreenCapture?)? = null

    @Volatile
    private var screen: JsonObject? = null

    @Volatile
    private var sent: JsonObject? = null

    /** 화면 틀이 그려지는 동안 찍는 법([capture])을 건넨다. 틀이 사라지면 [detach]. */
    fun attach(capture: suspend () -> ScreenCapture?) {
        capturer = capture
        scope.launch { hello() }
    }

    fun detach() {
        capturer = null
        scope.launch { hello() }
    }

    /** 웹소켓이 (다시) 붙었다 — 서버는 연결마다 hello를 새로 받는다. */
    fun onConnected() {
        sent = null
        scope.launch { hello() }
    }

    /** 앱이 앞으로 왔다 — 서버가 '가장 최근에 쓴 기기'를 알게 지금 화면을 다시 알린다. */
    fun onForeground() {
        sent = null
        screen?.let(::report)
    }

    fun report(info: JsonObject) {
        screen = info
        if (!enabled() || info == sent) return
        sent = info
        scope.launch { if (!send(frame("type" to str("screen_state"), "screen" to full(info))) && sent == info) sent = null }
    }

    /** (A) 그리핀으로 넘어가기 직전 화면. [info]는 그때의 화면 정보(이미 그리핀으로 바뀐 [screen]이 아니라). */
    fun snap(capture: ScreenCapture, info: JsonObject) {
        if (!enabled()) return
        scope.launch {
            send(frame("type" to str("screen_snap"), "reason" to str("griffin"), "screen" to full(info)) + image(capture))
        }
    }

    fun onRequest(frame: JsonObject) {
        val id = frame["id"]?.jsonPrimitive?.contentOrNull ?: return
        val timeout = (frame["timeout_ms"]?.jsonPrimitive?.intOrNull ?: 15_000).coerceIn(1_000, 60_000)
        scope.launch {
            val reply = when {
                !enabled() -> failed(id, "not_owner", "집주인 기기가 아닙니다")
                else -> {
                    val capture = capturer
                    val shot = try {
                        // 서버가 기다리는 시간보다 조금 일찍 끝내 늦은 답이 버려지지 않게 한다
                        capture?.let { withTimeoutOrNull(timeout - 1_000L) { it() } }
                    } catch (e: CancellationException) {
                        throw e
                    } catch (_: Exception) {
                        null
                    }
                    when {
                        capture == null -> failed(id, "no_screen", "앱 화면이 아직 없습니다(로그인 화면이거나 배경)")
                        shot == null -> failed(id, "capture_failed", "화면을 찍지 못했습니다")
                        else -> frame(
                            "type" to str("screen_result"), "id" to str(id), "ok" to JsonPrimitive(true),
                            "data" to JsonObject(image(shot) + ("screen" to full(screen ?: JsonObject(emptyMap())))),
                        )
                    }
                }
            }
            send(reply)
        }
    }

    private suspend fun hello() {
        if (!enabled()) return
        send(frame("type" to str("screen_hello"), "version" to JsonPrimitive(1), "live" to JsonPrimitive(capturer != null)))
        sent = null
        screen?.let(::report)
    }

    private fun full(info: JsonObject) = JsonObject(base + info)

    private fun image(c: ScreenCapture): Map<String, JsonElement> = mapOf(
        "mime" to str("image/png"), "w" to JsonPrimitive(c.w), "h" to JsonPrimitive(c.h),
        "image_b64" to str(Base64.encode(c.png)),
    )

    private fun failed(id: String, code: String, message: String) = frame(
        "type" to str("screen_result"), "id" to str(id), "ok" to JsonPrimitive(false),
        "error" to JsonObject(mapOf("code" to str(code), "message" to str(message))),
    )

    private fun frame(vararg pairs: Pair<String, JsonElement>): Map<String, JsonElement> = mapOf(*pairs)

    private fun str(s: String) = JsonPrimitive(s)

    private suspend fun send(frame: Map<String, JsonElement>): Boolean = sendText(JsonObject(frame).toString())
}
