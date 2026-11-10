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
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.channels.Channel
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
 * 서버 주소 고르기(설계 AR-36 5-2). 집 Wi-Fi에서는 맥미니에 바로 붙는 [lanUrls] 중 하나를, 그 밖에는 공개 주소 [publicUrl](Cloudflare)를 쓴다.
 * 기본은 공개 주소다 — 앱은 확인을 기다리지 않고 곧바로 일한다. LAN 후보들의 `/health`를 함께 확인해 [PROBE_TIMEOUT] 안에 먼저 ok인 쪽으로 옮기고,
 * LAN으로 보낸 요청·웹소켓이 연결 오류로 끝나면 [fallback]으로 곧바로 공개 주소로 내려온다. [lanUrls]가 비면 확인하지 않는다.
 * 후보가 여럿인 것은 맥미니가 집 공유기 두 곳에 함께 붙어 있어서다(LEADER-592) — 휴대폰이 어느 쪽에 붙든 하나는 닿는다.
 * [tailnetUrls]는 집 밖에서 Tailscale이 켜져 있을 때 맥미니에 바로 붙는 주소다(LEADER-613). 순서는 LAN → Tailscale → 공개 —
 * LAN 후보와 함께 확인하되 LAN 후보가 모두 실패했을 때만 쓴다. Tailscale은 쉬던 길을 다시 여느라 확인이 0.6~1.5초 걸려
 * [PROBE_TIMEOUT]에 자주 걸려서(DV-665) [TAILNET_PROBE_TIMEOUT]까지 기다린다. 앱을 켤 때 웹소켓은 그만큼 더 기다리지 않는다.
 * 직접 주소에서 내려오면 [PROBE_INTERVAL]을 기다리지 않고 [reprobeAfterFallback] 뒤 다시 확인한다 — 서버 재시작·웹소켓 끊김 한 번에
 * 5분 동안 공개 주소에 머물던 것을 막는다(DV-665).
 * 확인 요청에는 토큰을 싣지 않는다.
 */
class ServerRoute(
    val publicUrl: String,
    val lanUrls: List<String> = emptyList(),
    val tailnetUrls: List<String> = emptyList(),
    httpClient: () -> HttpClient = { HttpClient() },
    /** 확인할 때마다 직접 후보(LAN·Tailscale)별·공개 `/health` 시간(설계 9절 `net_route`). */
    private val onProbe: (ProbeResult) -> Unit = {},
    private val reprobeAfterFallback: Duration = REPROBE_AFTER_FALLBACK,
) {
    /** [lanMs]는 직접 후보(LAN·Tailscale) 주소별, [publicMs]는 공개 주소의 성공 왕복 시간(실패면 null). [chosen]은 옮겨 간 후보. */
    data class ProbeResult(val lanMs: Map<String, Long?>, val publicMs: Long?, val chosen: String? = null) {
        val lan: Boolean get() = chosen != null
    }

    private val _base = MutableStateFlow(publicUrl)
    /** 지금 쓸 주소. 바뀌면 웹소켓을 다시 붙이고 그림 주소를 새로 만든다. */
    val base: StateFlow<String> = _base.asStateFlow()
    val current: String get() = _base.value
    val onLan: Boolean get() = isLan(current)

    private val directUrls = lanUrls + tailnetUrls

    /** 맥미니에 바로 붙는 주소(LAN·Tailscale)인가. 이런 주소는 연결 제한을 짧게 두고, 연결 오류면 공개 주소로 내려온다. */
    fun isLan(url: String): Boolean = url in directUrls

    /** `net_route` target: 직접 후보는 호스트 첫 이름(`lan`·`lan-a`·`ts`), 그 밖은 `public`. */
    fun label(url: String): String =
        if (isLan(url)) url.substringAfter("://").substringBefore('.').substringBefore(':').substringBefore('/') else "public"

    private val client by lazy { httpClient().config { expectSuccess = false } }
    private val firstProbe = CompletableDeferred<Unit>()
    private val probing = Mutex()
    private val fellBack = Channel<Unit>(Channel.CONFLATED)

    /** 앱을 켤 때 웹소켓이 첫 확인 결과를 기다린다(공개 주소로 붙었다가 곧 다시 붙지 않게). 최대 [PROBE_TIMEOUT]쯤. */
    suspend fun awaitFirstProbe() {
        if (directUrls.isEmpty()) return
        withTimeoutOrNull(PROBE_TIMEOUT + 500.milliseconds) { firstProbe.await() }
    }

    /** 공개 주소일 때만 직접 후보들을 함께 확인한다. 먼저 성공한 LAN 후보로, LAN이 모두 실패하면 먼저 성공한 Tailscale 후보로 옮기고 true. */
    suspend fun probe(): Boolean {
        if (directUrls.isEmpty() || onLan) return onLan.also { firstProbe.complete(Unit) }
        if (!probing.tryLock()) return false
        try {
            return coroutineScope {
                // 같은 순간의 공개 주소 시간도 재 둔다(비교용). LAN 결과는 이것을 기다리지 않는다.
                val public = async { health(publicUrl, PUBLIC_TIMEOUT) }
                // 후보는 모두 동시에 확인한다 — 무리마다 먼저 ok인 쪽을 고르고, 나머지는 기록용으로 끝까지(최대 PROBE_TIMEOUT) 잰다.
                val lan = firstOk(lanUrls)
                val tailnet = firstOk(tailnetUrls, TAILNET_PROBE_TIMEOUT)
                val chosen = lan.winner.await() ?: tailnet.winner.await()
                if (chosen != null) _base.value = chosen
                firstProbe.complete(Unit)
                val times = lan.times.awaitAll() + tailnet.times.awaitAll()
                onProbe(ProbeResult(directUrls.zip(times).toMap(), public.await(), chosen))
                chosen != null
            }
        } finally {
            probing.unlock()
        }
    }

    private class Probing(val winner: CompletableDeferred<String?>, val times: List<Deferred<Long?>>)

    /** [urls]를 함께 확인한다. winner는 먼저 ok인 주소, 모두 실패하면(또는 비면) null. */
    private fun CoroutineScope.firstOk(urls: List<String>, timeout: Duration = PROBE_TIMEOUT): Probing {
        val winner = CompletableDeferred<String?>()
        val times = urls.map { url -> async { health(url, timeout).also { if (it != null) winner.complete(url) } } }
        launch { times.awaitAll(); winner.complete(null) }
        return Probing(winner, times)
    }

    /** [failed] 주소로 보낸 요청·연결이 연결 오류로 끝났다. 그것이 직접 주소(LAN·Tailscale)면 공개 주소로 내려온다. */
    fun fallback(failed: String) {
        if (isLan(failed) && _base.compareAndSet(failed, publicUrl)) fellBack.trySend(Unit)
    }

    /** 켜져 있는 동안 [PROBE_INTERVAL]마다(직접 주소에서 내려왔으면 [reprobeAfterFallback] 뒤에) 확인한다(늘 켜 두는 데스크톱이 집에 돌아온 것을 알게). */
    fun start(scope: CoroutineScope) {
        if (directUrls.isEmpty()) return
        scope.launch {
            while (isActive) {
                probe()
                if (withTimeoutOrNull(PROBE_INTERVAL) { fellBack.receive() } != null) delay(reprobeAfterFallback)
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
        /** Tailscale 확인 제한. 휴대폰 실측(11-10, LTE) 성공 263~1481ms — 1.5초 경계에서 자주 실패로 잡혔다(DV-665). */
        val TAILNET_PROBE_TIMEOUT = 3.seconds
        /** 직접 주소에서 내려온 뒤 다시 확인할 때까지. 서버 재시작(몇 초)이 끝날 만큼, 끊김이 되풀이돼도 잦지 않을 만큼. */
        val REPROBE_AFTER_FALLBACK = 15.seconds
        val PUBLIC_TIMEOUT = 10.seconds
        val PROBE_INTERVAL = 5.minutes
        /** LAN 요청의 연결 제한. Wi-Fi가 소리 없이 끊겼을 때 오래 매달리지 않게. */
        const val LAN_CONNECT_TIMEOUT_MS = 2_000L
    }
}
