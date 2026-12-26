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
 * 주소는 붙을 때마다 [baseUrl]에서 읽는다. 주소가 바뀌면 [switchServer]로 지금 연결을 닫고 바로 새 주소로 붙는다(AR-36).
 */
class RealtimeClient(
    private val baseUrl: () -> String,
    private val credentials: () -> RealtimeCredentials?,
    private val onMessage: suspend (InboxMessage) -> Unit,
    private val onAuthRejected: () -> Unit = {},
    private val onUiInvalidate: (Set<String>) -> Unit = {},
    /** 그리핀 목록 이벤트({"type":"cc"}, DV-928) — ack 없이. 받기 루프를 막지 않게 바로 돌아와야 한다. */
    private val onGriffin: (JsonObject) -> Unit = {},
    /** 원격 조종 rc·rc_off 프레임(core/remote). 받기 루프를 막지 않게 바로 돌아와야 한다. */
    private val onRemoteCommand: (JsonObject) -> Unit = {},
    /** 그리핀 화면 보기 찍기 요청 screen_req(core/screen, LEADER-1029). 받기 루프를 막지 않게 바로 돌아와야 한다. */
    private val onScreenRequest: (JsonObject) -> Unit = {},
    /** 파일 노바의 이 기기 파일 읽기 요청 files_req(core/files/LocalFilesBridge, LEADER-1360). 받기 루프를 막지 않게 바로 돌아와야 한다. */
    private val onFilesRequest: (JsonObject) -> Unit = {},
    /** 범용 작업 job_offer·job_cancel(core/compute, LEADER-1480). 받기 루프를 막지 않게 바로 돌아와야 한다. */
    private val onJob: (JsonObject) -> Unit = {},
    /** ready를 받을 때마다(연결마다). */
    private val onReady: () -> Unit = {},
    /** 처음 붙기 전에 한 번 기다릴 것(주소 고르기의 첫 확인). */
    private val beforeFirstConnect: suspend () -> Unit = {},
    /** [baseUrl]로 연결하다 오류가 났다(LAN이면 공개 주소로 내려오게). */
    private val onConnectFailed: (String) -> Unit = {},
    httpClient: HttpClient = HttpClient(),
) {
    private val client = httpClient.config { install(WebSockets) }
    private val json = Json { ignoreUnknownKeys = true }

    private val _state = MutableStateFlow(ConnectionState.Disconnected)
    val state: StateFlow<ConnectionState> = _state.asStateFlow()

    private var job: Job? = null
    private val wake = Channel<Unit>(Channel.CONFLATED)
    private val switch = Channel<Unit>(Channel.CONFLATED)
    @Volatile
    private var switched = false
    @Volatile
    private var current: DefaultClientWebSocketSession? = null

    /** 마지막 연결을 서버가 "같은 기기의 새 연결로 바뀜"(4000)으로 끊었다. */
    private var replaced = false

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

    /** 서버 주소가 바뀌었다. 붙어 있으면 닫고, 기다리는 중이면 바로 새 주소로 붙는다. */
    fun switchServer() {
        switched = true
        switch.trySend(Unit)
        wake.trySend(Unit)
    }

    private suspend fun CoroutineScope.runForever() {
        beforeFirstConnect()
        var attempt = 0
        while (isActive) {
            val creds = credentials()
            if (creds != null) {
                _state.value = ConnectionState.Connecting
                replaced = false
                // 붙기 전에 온 주소 바뀜은 이미 반영됐다(이번 주소를 지금 읽는다).
                switch.tryReceive()
                switched = false
                val base = baseUrl()
                val connected = try {
                    session(creds, base)
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    onConnectFailed(base)
                    false
                }
                _state.value = ConnectionState.Disconnected
                attempt = if (connected) 0 else attempt + 1
            }
            // 주소가 바뀌어 닫은 것이면 기다리지 않고 새 주소로 붙는다.
            if (switched) {
                switched = false
                continue
            }
            // 대기 중에도 reconnectNow()로 깨울 수 있다.
            wake.tryReceive()
            // 같은 기기 ID로 붙은 다른 앱에 밀려났으면 바로 되붙지 않는다 — 둘이 1초마다 서로 밀어내며
            // 붙을 때마다 열린 화면을 모두 다시 받았다(데스크톱 앱 두 개, DV-480).
            withTimeoutOrNull(if (replaced) REPLACED_BACKOFF else backoff(attempt)) { wake.receive() }
        }
    }

    /** 연결 한 번의 수명. ready까지 갔으면 true. */
    private suspend fun session(creds: RealtimeCredentials, base: String): Boolean {
        var ready = false
        client.webSocket(base.trimEnd('/').replaceFirst(Regex("^http"), "ws") + "/ws") {
            // 주소가 이 연결과 달라지면 닫는다(같은 주소로 늦게 온 알림은 넘긴다).
            val switcher = launch {
                while (true) {
                    switch.receive()
                    if (baseUrl() != base) break
                }
                close(CloseReason(CloseReason.Codes.NORMAL, "route"))
            }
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
                        // 끊긴 이유는 닫기 프레임 없이 끊기면 안 올 수 있어 잠깐만 기다린다
                        val code = runCatching { withTimeoutOrNull(1.seconds) { closeReason.await() } }.getOrNull()?.code
                        if (!ready && code == AUTH_REJECTED) onAuthRejected()
                        if (code == REPLACED) replaced = true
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
                        "cc" -> onGriffin(obj)
                        "rc", "rc_off" -> onRemoteCommand(obj)
                        "screen_req" -> onScreenRequest(obj)
                        "files_req" -> onFilesRequest(obj)
                        "job_offer", "job_cancel" -> onJob(obj)
                    }
                }
            } finally {
                if (current === this) current = null
                pinger.cancel()
                switcher.cancel()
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
        val REPLACED_BACKOFF = 60.seconds
        private const val AUTH_REJECTED: Short = 4401
        private const val REPLACED: Short = 4000 // 서버 realtime.py register: 같은 기기 ID로 새 연결이 붙음
        private val CLOSED = Frame.Text("")
    }
}
