package com.stellaforge.moonlet.core.realtime

import com.stellaforge.moonlet.core.messaging.InboxMessage
import io.ktor.client.HttpClient
import io.ktor.client.plugins.websocket.DefaultClientWebSocketSession
import io.ktor.client.plugins.websocket.WebSockets
import io.ktor.client.plugins.websocket.webSocket
import io.ktor.websocket.CloseReason
import io.ktor.websocket.Frame
import io.ktor.websocket.close
import io.ktor.websocket.readText
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlin.concurrent.Volatile
import kotlin.math.min
import kotlin.random.Random
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

enum class ConnectionState { Disconnected, Connecting, Connected }

class RealtimeCredentials(val sessionToken: String, val deviceId: String, val platform: String)

/**
 * 서버 실시간 채널(/ws) 클라이언트. [start] 이후로는 끊겨도 지수 백오프로 계속 다시 붙는다.
 * 받은 메시지는 [onMessage] 처리(중복 제거·디스크 기록)가 끝난 다음에 ack한다.
 * 서버 정의 화면 갱신 알림({"type":"ui"})은 ack 없이 [onUiInvalidate]로 넘긴다.
 * 원격 조종 프레임(rc·rc_off)은 [onRemoteCommand]로 넘기고, 결과·상태는 [send]로 보낸다(데스크톱만 쓴다).
 */
class RealtimeClient(
    baseUrl: String,
    private val credentials: () -> RealtimeCredentials?,
    private val onMessage: suspend (InboxMessage) -> Unit,
    private val onAuthRejected: () -> Unit = {},
    private val onUiInvalidate: (Set<String>) -> Unit = {},
    /** 원격 조종 rc·rc_off 프레임(core/remote). 받기 루프를 막지 않게 바로 돌아와야 한다. */
    private val onRemoteCommand: (JsonObject) -> Unit = {},
    /** ready를 받을 때마다(연결마다). */
    private val onReady: () -> Unit = {},
    httpClient: HttpClient = HttpClient(),
) {
    private val url = baseUrl.trimEnd('/').replaceFirst(Regex("^http"), "ws") + "/ws"
    private val client = httpClient.config { install(WebSockets) }
    private val json = Json { ignoreUnknownKeys = true }

    private val _state = MutableStateFlow(ConnectionState.Disconnected)
    val state: StateFlow<ConnectionState> = _state.asStateFlow()

    private var job: Job? = null
    private val wake = Channel<Unit>(Channel.CONFLATED)
    @Volatile
    private var current: DefaultClientWebSocketSession? = null

    /** 지금 연결(ready 뒤)로 텍스트 프레임 하나를 보낸다. 연결이 없으면 false — 줄 세우지 않는다. */
    suspend fun send(text: String): Boolean {
        val session = current ?: return false
        return runCatching { session.send(Frame.Text(text)) }.isSuccess
    }

    fun start(scope: CoroutineScope) {
        if (job?.isActive == true) return
        job = scope.launch { runForever() }
    }

    fun stop() {
        job?.cancel()
        job = null
        _state.value = ConnectionState.Disconnected
    }

    /** 백오프 대기 중이면 바로 다시 시도한다(앱이 포그라운드로 왔을 때, 네트워크 복구 시 등). */
    fun reconnectNow() {
        wake.trySend(Unit)
    }

    private suspend fun CoroutineScope.runForever() {
        var attempt = 0
        while (isActive) {
            val creds = credentials()
            if (creds != null) {
                _state.value = ConnectionState.Connecting
                val connected = try {
                    session(creds)
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    false
                }
                _state.value = ConnectionState.Disconnected
                attempt = if (connected) 0 else attempt + 1
            }
            // 대기 중에도 reconnectNow()로 깨울 수 있다.
            wake.tryReceive()
            withTimeoutOrNull(backoff(attempt)) { wake.receive() }
        }
    }

    /** 연결 한 번의 수명. ready까지 갔으면 true. */
    private suspend fun session(creds: RealtimeCredentials): Boolean {
        var ready = false
        client.webSocket(url) {
            send(
                Frame.Text(
                    buildJsonObject {
                        put("type", "auth")
                        put("token", creds.sessionToken)
                        put("device_id", creds.deviceId)
                        put("platform", creds.platform)
                    }.toString(),
                ),
            )
            val pinger = launch {
                while (isActive) {
                    delay(PING_INTERVAL)
                    send(Frame.Text("""{"type":"ping"}"""))
                }
            }
            try {
                while (true) {
                    // 핑 응답(pong)이 주기적으로 와야 하므로, 한동안 아무 프레임도 없으면 죽은 연결로 본다.
                    val frame = withTimeoutOrNull(if (ready) IDLE_TIMEOUT else READY_TIMEOUT) {
                        incoming.receiveCatching().getOrNull() ?: CLOSED
                    } ?: break
                    if (frame === CLOSED) {
                        if (!ready && closeReason.await()?.code == AUTH_REJECTED) onAuthRejected()
                        break
                    }
                    if (frame !is Frame.Text) continue
                    val obj = runCatching { json.parseToJsonElement(frame.readText()).jsonObject }.getOrNull() ?: continue
                    when (obj.type) {
                        "ready" -> {
                            ready = true
                            current = this
                            _state.value = ConnectionState.Connected
                            onReady()
                        }
                        "msg" -> handleMessage(obj)
                        "ui" -> obj["topics"]?.let { topics ->
                            runCatching { topics.jsonArray.mapNotNull { it.jsonPrimitive.contentOrNull }.toSet() }
                                .getOrNull()
                                ?.let(onUiInvalidate)
                        }
                        "rc", "rc_off" -> onRemoteCommand(obj)
                    }
                }
            } finally {
                if (current === this) current = null
                pinger.cancel()
            }
            close(CloseReason(CloseReason.Codes.NORMAL, "idle"))
        }
        return ready
    }

    private suspend fun DefaultClientWebSocketSession.handleMessage(obj: JsonObject) {
        val message = runCatching { json.decodeFromJsonElement<InboxMessage>(obj) }.getOrNull() ?: return
        onMessage(message)
        send(Frame.Text(buildJsonObject { put("type", "ack"); put("id", message.id) }.toString()))
    }

    private val JsonObject.type: String? get() = this["type"]?.jsonPrimitive?.contentOrNull

    private fun backoff(attempt: Int): Duration {
        if (attempt == 0) return 1.seconds
        val base = min(MAX_BACKOFF.inWholeMilliseconds, 1000L shl min(attempt, 5))
        return (base + Random.nextLong(base / 4 + 1)).milliseconds // 여러 기기가 동시에 몰리지 않게 지터
    }

    companion object {
        val PING_INTERVAL = 20.seconds
        val IDLE_TIMEOUT = 45.seconds
        val READY_TIMEOUT = 10.seconds
        val MAX_BACKOFF = 30.seconds
        private const val AUTH_REJECTED: Short = 4401
        private val CLOSED = Frame.Text("")
    }
}
