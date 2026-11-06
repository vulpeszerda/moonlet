package com.stellaforge.moonlet.core.network

import io.ktor.client.HttpClient
import io.ktor.client.request.get
import io.ktor.client.statement.bodyAsText
import kotlin.coroutines.cancellation.CancellationException
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.minutes
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject

/**
 * 서버 주소 고르기(설계 AR-36 5-2). 집 Wi-Fi에서는 맥미니에 바로 붙는 [lanUrl]을, 그 밖에는 공개 주소 [publicUrl](Cloudflare)를 쓴다.
 * 기본은 공개 주소다 — 앱은 확인을 기다리지 않고 곧바로 일한다. LAN `/health`가 [PROBE_TIMEOUT] 안에 ok면 LAN으로 옮기고,
 * LAN으로 보낸 요청·웹소켓이 연결 오류로 끝나면 [fallback]으로 곧바로 공개 주소로 내려온다. [lanUrl]이 null이면 확인하지 않는다.
 * 확인 요청에는 토큰을 싣지 않는다.
 */
class ServerRoute(
    val publicUrl: String,
    val lanUrl: String? = null,
    httpClient: () -> HttpClient = { HttpClient() },
    /** 확인할 때마다 LAN·공개 `/health` 시간(설계 9절 `net_route`). */
    private val onProbe: (ProbeResult) -> Unit = {},
) {
    /** [lanMs]·[publicMs]는 성공한 쪽의 왕복 시간, 실패면 null. */
    data class ProbeResult(val lanMs: Long?, val publicMs: Long?) {
        val lan: Boolean get() = lanMs != null
    }

    private val _base = MutableStateFlow(publicUrl)
    /** 지금 쓸 주소. 바뀌면 웹소켓을 다시 붙이고 그림 주소를 새로 만든다. */
    val base: StateFlow<String> = _base.asStateFlow()
    val current: String get() = _base.value
    val onLan: Boolean get() = isLan(current)

    fun isLan(url: String): Boolean = lanUrl != null && url == lanUrl

    private val client by lazy { httpClient().config { expectSuccess = false } }
    private val firstProbe = CompletableDeferred<Unit>()
    private val probing = Mutex()

    /** 앱을 켤 때 웹소켓이 첫 확인 결과를 기다린다(공개 주소로 붙었다가 곧 다시 붙지 않게). 최대 [PROBE_TIMEOUT]쯤. */
    suspend fun awaitFirstProbe() {
        if (lanUrl == null) return
        withTimeoutOrNull(PROBE_TIMEOUT + 500.milliseconds) { firstProbe.await() }
    }

    /** 공개 주소일 때만 LAN을 확인한다. 성공하면 LAN으로 옮기고 true. */
    suspend fun probe(): Boolean {
        val lan = lanUrl
        if (lan == null || onLan) return onLan.also { firstProbe.complete(Unit) }
        if (!probing.tryLock()) return false
        try {
            return coroutineScope {
                // 같은 순간의 공개 주소 시간도 재 둔다(비교용). LAN 결과는 이것을 기다리지 않는다.
                val public = async { health(publicUrl, PUBLIC_TIMEOUT) }
                val lanMs = health(lan, PROBE_TIMEOUT)
                if (lanMs != null) _base.value = lan
                firstProbe.complete(Unit)
                onProbe(ProbeResult(lanMs, public.await()))
                lanMs != null
            }
        } finally {
            probing.unlock()
        }
    }

    /** [failed] 주소로 보낸 요청·연결이 연결 오류로 끝났다. 그것이 LAN이면 공개 주소로 내려온다. */
    fun fallback(failed: String) {
        if (isLan(failed)) _base.compareAndSet(failed, publicUrl)
    }

    /** 켜져 있는 동안 [PROBE_INTERVAL]마다 확인한다(늘 켜 두는 데스크톱이 집에 돌아온 것을 알게). */
    fun start(scope: CoroutineScope) {
        if (lanUrl == null) return
        scope.launch {
            while (isActive) {
                probe()
                delay(PROBE_INTERVAL)
            }
        }
    }

    /** `GET <url>/health`가 [timeout] 안에 200 `{"status":"ok"}`면 걸린 ms, 아니면 null. */
    private suspend fun health(url: String, timeout: Duration): Long? {
        val mark = TimeSource.Monotonic.markNow()
        val ok = withTimeoutOrNull(timeout) {
            try {
                val response = client.get(url.trimEnd('/') + "/health")
                response.status.value == 200 && isOk(response.bodyAsText())
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                false
            }
        } ?: false
        return if (ok) mark.elapsedNow().inWholeMilliseconds else null
    }

    private fun isOk(body: String): Boolean = runCatching {
        (MoonletJson.parseToJsonElement(body).jsonObject["status"] as? JsonPrimitive)?.content == "ok"
    }.getOrDefault(false)

    companion object {
        val PROBE_TIMEOUT = 1500.milliseconds
        val PUBLIC_TIMEOUT = 10.seconds
        val PROBE_INTERVAL = 5.minutes
        /** LAN 요청의 연결 제한. Wi-Fi가 소리 없이 끊겼을 때 오래 매달리지 않게. */
        const val LAN_CONNECT_TIMEOUT_MS = 2_000L
    }
}
