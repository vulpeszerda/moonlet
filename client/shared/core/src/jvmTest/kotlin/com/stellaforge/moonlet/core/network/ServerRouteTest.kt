package com.stellaforge.moonlet.core.network

import com.stellaforge.moonlet.core.realtime.ConnectionState
import com.stellaforge.moonlet.core.realtime.RealtimeClient
import com.stellaforge.moonlet.core.realtime.RealtimeCredentials
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import java.io.InputStream
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.security.MessageDigest
import java.util.Base64
import java.util.Collections
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration.Companion.milliseconds

/**
 * 집 Wi-Fi 직접 연결의 주소 고르기(설계 AR-36 7절 시험 표). 두 주소를 진짜 로컬 서버 두 개로 흉내 낸다.
 * LAN 주소가 망가져도 앱은 공개 주소로 돌아갈 뿐이어야 한다 — 나빠지는 경우가 없어야 한다.
 */
class ServerRouteTest {
    /** `/health`·`/api/ui/badges`(GET)·`/api/usage/events`(POST)를 받는 서버. 경로별로 몇 번 왔는지 센다. */
    private class Fake(private val health: String = """{"status":"ok"}""", private val slowMs: Long = 0) : AutoCloseable {
        private val hits = Collections.synchronizedList(mutableListOf<String>())
        private val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            executor = Executors.newCachedThreadPool()
            createContext("/") { ex ->
                ex.requestBody.readBytes()
                val path = ex.requestURI.path
                hits += path
                if (path == "/health" && slowMs > 0) Thread.sleep(slowMs)
                val body = when (path) {
                    "/health" -> health
                    "/api/ui/badges" -> """{"badges":{"inbox":3}}"""
                    else -> null
                }?.encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                if (body == null) {
                    ex.sendResponseHeaders(204, -1)
                } else {
                    ex.sendResponseHeaders(200, body.size.toLong())
                    ex.responseBody.use { it.write(body) }
                }
                ex.close()
            }
            start()
        }
        val url = "http://127.0.0.1:${server.address.port}"
        fun count(path: String) = hits.count { it == path }
        override fun close() = server.stop(0)
    }

    /** 닫힌 포트 — 연결이 바로 실패한다(집 밖에서 LAN 주소로 붙는 것과 같음). */
    private fun deadUrl() = "http://127.0.0.1:${ServerSocket(0).use { it.localPort }}"

    @Test
    fun probeSuccessMovesToLanAndNextRequestGoesThere() = runBlocking {
        Fake().use { public -> Fake().use { lan ->
            val probes = mutableListOf<ServerRoute.ProbeResult>()
            val route = ServerRoute(public.url, listOf(lan.url), onProbe = { probes += it })
            assertTrue(route.probe())
            assertEquals(lan.url, route.current)
            MoonletApi(route, tokenProvider = { "t" }).menuBadges()
            assertEquals(1, lan.count("/api/ui/badges"))
            assertEquals(0, public.count("/api/ui/badges"))
            // 같은 순간 공개 주소 시간도 재서 남긴다(net_route)
            assertTrue(probes.single().lan && probes.single().publicMs != null)
            // LAN에 있으면 더 확인하지 않는다
            assertTrue(route.probe())
            assertEquals(1, lan.count("/health"))
        } }
    }

    @Test
    fun failedSlowOrNotOkProbeStaysPublic() = runBlocking {
        Fake().use { public -> Fake(slowMs = 2_500).use { slow -> Fake(health = """{"status":"starting"}""").use { notOk ->
            for (lan in listOf(deadUrl(), slow.url, notOk.url)) {
                val probes = mutableListOf<ServerRoute.ProbeResult>()
                val route = ServerRoute(public.url, listOf(lan), onProbe = { probes += it })
                assertFalse(route.probe(), lan)
                assertEquals(public.url, route.current)
                assertNull(probes.single().lanMs.getValue(lan))
            }
        } } }
    }

    /** 맥미니가 공유기 두 곳에 붙어 있다(LEADER-592): 휴대폰이 어느 쪽에 붙든, 닿는 후보로 옮긴다. */
    @Test
    fun eitherLanCandidateWinsWhenTheOtherIsUnreachable() = runBlocking {
        Fake().use { public -> Fake().use { lan ->
            val dead = deadUrl()
            for (candidates in listOf(listOf(lan.url, dead), listOf(dead, lan.url))) {
                val probes = mutableListOf<ServerRoute.ProbeResult>()
                val route = ServerRoute(public.url, candidates, onProbe = { probes += it })
                assertTrue(route.probe(), candidates.toString())
                assertEquals(lan.url, route.current)
                assertTrue(route.onLan)
                // 어느 후보가 성공했는지 net_route에 따로 남는다
                val result = probes.single()
                assertEquals(lan.url, result.chosen)
                assertTrue(result.lanMs.getValue(lan.url) != null)
                assertNull(result.lanMs.getValue(dead))
            }
        } }
    }

    /** 후보는 동시에 확인한다 — 느린 후보가 앞에 있어도 기다리지 않고 빠른 쪽으로 옮기고, 전체 시간은 하나일 때보다 늘지 않는다. */
    @Test
    fun candidatesAreProbedConcurrentlyAndFirstOkWins() = runBlocking {
        Fake().use { public -> Fake(slowMs = 1_000).use { slow -> Fake().use { fast ->
            val route = ServerRoute(public.url, listOf(slow.url, fast.url))
            val started = System.nanoTime()
            launch { route.probe() }
            withTimeout(800) { route.base.first { it == fast.url } }
            assertTrue((System.nanoTime() - started) / 1_000_000 < 800)
        } } }
    }

    /** 둘 다 안 닿으면 지금처럼 공개 주소에 남는다. 두 후보를 함께 확인하므로 하나일 때와 같은 PROBE_TIMEOUT 안에 끝난다. */
    @Test
    fun allLanCandidatesFailStaysPublicWithinOneTimeout() = runBlocking {
        Fake().use { public -> Fake(slowMs = 2_500).use { slowA -> Fake(slowMs = 2_500).use { slowB ->
            val probes = mutableListOf<ServerRoute.ProbeResult>()
            val route = ServerRoute(public.url, listOf(slowA.url, slowB.url), onProbe = { probes += it })
            val started = System.nanoTime()
            assertFalse(route.probe())
            val ms = (System.nanoTime() - started) / 1_000_000
            assertTrue(ms < ServerRoute.PROBE_TIMEOUT.inWholeMilliseconds + 700, "probe took $ms ms")
            assertEquals(public.url, route.current)
            assertNull(probes.single().chosen)
            assertEquals(listOf<Long?>(null, null), probes.single().lanMs.values.toList())
        } } }
    }

    /** 순서는 LAN → Tailscale → 공개(LEADER-613): 둘 다 닿으면 Tailscale이 먼저 답해도 LAN을 쓴다. */
    @Test
    fun lanBeatsTailnetEvenWhenTailnetAnswersFirst() = runBlocking {
        Fake().use { public -> Fake(slowMs = 400).use { lan -> Fake().use { ts ->
            val probes = mutableListOf<ServerRoute.ProbeResult>()
            val route = ServerRoute(public.url, listOf(lan.url), listOf(ts.url), onProbe = { probes += it })
            assertTrue(route.probe())
            assertEquals(lan.url, route.current)
            assertEquals(lan.url, probes.single().chosen)
            assertTrue(probes.single().lanMs.getValue(ts.url) != null) // Tailscale 시간도 기록에 남는다
        } } }
    }

    /** 집 밖(LAN 안 닿음) + Tailscale 켜짐: Tailscale 주소로 옮기고, 그쪽 요청이 끊기면 공개 주소로 내려온다. */
    @Test
    fun tailnetIsUsedWhenNoLanCandidateAnswersAndFallsBackOnError() = runBlocking {
        Fake().use { public -> Fake().use { ts ->
            val probes = mutableListOf<ServerRoute.ProbeResult>()
            val dead = deadUrl()
            val route = ServerRoute(public.url, listOf(dead), listOf(ts.url), onProbe = { probes += it })
            assertTrue(route.probe())
            assertEquals(ts.url, route.current)
            assertTrue(route.onLan)
            assertEquals(ts.url, probes.single().chosen)
            assertNull(probes.single().lanMs.getValue(dead))
            MoonletApi(route, tokenProvider = { "t" }).menuBadges()
            assertEquals(1, ts.count("/api/ui/badges"))
            ts.close() // Tailscale을 끔
            MoonletApi(route, tokenProvider = { "t" }).menuBadges()
            assertEquals(public.url, route.current)
            assertEquals(1, public.count("/api/ui/badges"))
        } }
    }

    /**
     * 집 밖 + Tailscale 꺼짐(또는 DNS 기록 없음): 공개 주소에 남는다. Tailscale 후보는 LAN 후보와 함께 확인하므로
     * 확인(그리고 앱을 켤 때 웹소켓이 기다리는 시간)은 LAN 후보만 있을 때와 같은 PROBE_TIMEOUT 안에 끝난다 — 지연이 더 붙지 않는다.
     */
    @Test
    fun tailnetOffStaysPublicWithinOneTimeout() = runBlocking {
        Fake().use { public -> Fake(slowMs = 2_500).use { lan -> Fake(slowMs = 4_000).use { ts ->
            for (tailnet in listOf(ts.url, deadUrl(), "https://ts.invalid:8443")) {
                val probes = mutableListOf<ServerRoute.ProbeResult>()
                val route = ServerRoute(public.url, listOf(lan.url), listOf(tailnet), onProbe = { probes += it })
                val started = System.nanoTime()
                launch { route.probe() }
                route.awaitFirstProbe()
                val ms = (System.nanoTime() - started) / 1_000_000
                assertTrue(ms < ServerRoute.PROBE_TIMEOUT.inWholeMilliseconds + 700, "$tailnet: probe took $ms ms")
                withTimeout(15_000) { while (probes.isEmpty()) delay(20) }
                assertEquals(public.url, route.current, tailnet)
                assertNull(probes.single().chosen)
                assertNull(probes.single().lanMs.getValue(tailnet))
            }
        } } }
    }

    /**
     * 휴대폰 Tailscale은 쉬던 길을 다시 여느라 첫 확인이 1.5초를 넘기곤 한다(11-10 실측 263~1481ms, 경계에서 실패 — DV-665).
     * LAN 제한(1.5초)보다 느려도 TAILNET_PROBE_TIMEOUT 안이면 Tailscale로 옮긴다.
     */
    @Test
    fun slowTailnetPastLanTimeoutIsStillChosen() = runBlocking {
        Fake().use { public -> Fake(slowMs = 2_000).use { ts ->
            val probes = mutableListOf<ServerRoute.ProbeResult>()
            val route = ServerRoute(public.url, listOf(deadUrl()), listOf(ts.url), onProbe = { probes += it })
            assertTrue(route.probe())
            assertEquals(ts.url, route.current)
            assertTrue(probes.single().lanMs.getValue(ts.url)!! >= 2_000)
        } }
    }

    /**
     * 직접 주소에서 내려오면(서버 재시작으로 웹소켓이 끊김 등) 5분을 기다리지 않고 곧 다시 확인해 돌아간다.
     * 11-10 운영 기록: Tailscale로 옮긴 뒤 서버 재시작 한 번에 공개 주소로 내려와 다음 5분 확인까지 머물렀다(DV-665).
     */
    @Test
    fun fallbackReprobesSoonInsteadOfWaitingInterval() = runBlocking {
        Fake().use { public -> Fake().use { ts ->
            val route = ServerRoute(public.url, listOf(deadUrl()), listOf(ts.url), reprobeAfterFallback = 200.milliseconds)
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            try {
                route.start(scope)
                withTimeout(5_000) { route.base.first { it == ts.url } }
                route.fallback(ts.url)
                assertEquals(public.url, route.current)
                withTimeout(5_000) { route.base.first { it == ts.url } }
                assertEquals(2, ts.count("/health"))
                // 공개 주소 실패는 내려옴이 아니다 — 다시 확인을 앞당기지 않는다
                route.fallback(public.url)
                delay(600)
                assertEquals(2, ts.count("/health"))
            } finally {
                scope.cancel()
            }
        } }
    }

    @Test
    fun labelNamesEachLanCandidateByHost() {
        val route = ServerRoute(
            "https://moonlet.stella-forge.com",
            listOf("https://lan.moonlet.stella-forge.com:8443", "https://lan-a.moonlet.stella-forge.com:8443"),
            listOf("https://ts.moonlet.stella-forge.com:8443"),
        )
        assertEquals("lan", route.label("https://lan.moonlet.stella-forge.com:8443"))
        assertEquals("lan-a", route.label("https://lan-a.moonlet.stella-forge.com:8443"))
        assertEquals("ts", route.label("https://ts.moonlet.stella-forge.com:8443"))
        assertEquals("public", route.label("https://moonlet.stella-forge.com"))
    }

    @Test
    fun noLanUrlSendsNoProbe() = runBlocking {
        Fake().use { public ->
            val route = ServerRoute(public.url)
            assertFalse(route.probe())
            route.awaitFirstProbe() // 기다리지 않고 바로 돌아온다
            assertEquals(0, public.count("/health"))
            assertEquals(public.url, route.current)
        }
    }

    @Test
    fun lanGetConnectionErrorFallsBackAndRetriesOnPublicOnce() = runBlocking {
        Fake().use { public -> Fake().use { lan ->
            val route = ServerRoute(public.url, listOf(lan.url))
            assertTrue(route.probe())
            lan.close() // 집을 나섬
            val badges = MoonletApi(route, tokenProvider = { "t" }).menuBadges()
            assertEquals(3, badges.badges["inbox"])
            assertEquals(public.url, route.current)
            assertEquals(1, public.count("/api/ui/badges"))
        } }
    }

    @Test
    fun lanPostConnectionErrorFallsBackWithoutResending() = runBlocking {
        Fake().use { public -> Fake().use { lan ->
            val route = ServerRoute(public.url, listOf(lan.url))
            assertTrue(route.probe())
            lan.close()
            val e = assertFailsWith<ApiException> { MoonletApi(route, tokenProvider = { "t" }).usageEvents(emptyList()) }
            assertEquals(0, e.status)
            assertEquals(public.url, route.current)
            assertEquals(0, public.count("/api/usage/events")) // 두 번 실행되지 않게 다시 보내지 않는다
        } }
    }

    /**
     * 최소 서버: `/health`는 HTTP로 ok, `/ws`는 웹소켓 손잡기 → auth를 받으면 ready.
     * 붙은 웹소켓 수와 끊긴 수를 센다.
     */
    private class FakeWs : AutoCloseable {
        val opened = AtomicInteger(0)
        val closed = AtomicInteger(0)
        private val socket = ServerSocket(0)
        val url = "http://127.0.0.1:${socket.localPort}"

        init {
            thread(isDaemon = true) {
                while (!socket.isClosed) {
                    val s = runCatching { socket.accept() }.getOrNull() ?: break
                    thread(isDaemon = true) { runCatching { serve(s) } }
                }
            }
        }

        private fun serve(s: Socket) = s.use {
            val input = s.getInputStream()
            val out = s.getOutputStream()
            val headers = generateSequence { input.line() }.takeWhile { it.isNotEmpty() }.toList()
            val key = headers.firstOrNull { it.startsWith("Sec-WebSocket-Key:", ignoreCase = true) }?.substringAfter(':')?.trim()
            if (key == null) {
                val ok = """{"status":"ok"}"""
                out.write("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ${ok.length}\r\nConnection: close\r\n\r\n$ok".toByteArray())
                out.flush()
                return@use
            }
            val accept = Base64.getEncoder().encodeToString(
                MessageDigest.getInstance("SHA-1").digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").toByteArray()),
            )
            out.write("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: $accept\r\n\r\n".toByteArray())
            out.flush()
            opened.incrementAndGet()
            try {
                while (true) {
                    val op = input.frame() ?: break
                    if (op == 0x8) break // 닫기
                    if (op == 0x1) { // 텍스트(auth·ping) — 내용은 보지 않고 ready로 답한다
                        val ready = """{"type":"ready"}""".toByteArray()
                        out.write(byteArrayOf(0x81.toByte(), ready.size.toByte()) + ready)
                        out.flush()
                    }
                }
            } finally {
                closed.incrementAndGet()
            }
        }

        private fun InputStream.line(): String? {
            val sb = StringBuilder()
            while (true) {
                val c = read()
                if (c < 0) return null
                if (c == '\n'.code) return sb.toString().trimEnd('\r')
                sb.append(c.toChar())
            }
        }

        /** 클라이언트 프레임 하나를 건너뛰고 opcode를 돌려준다. */
        private fun InputStream.frame(): Int? {
            val b0 = read().takeIf { it >= 0 } ?: return null
            val b1 = read().takeIf { it >= 0 } ?: return null
            var len = (b1 and 0x7f).toLong()
            if (len == 126L) len = ((read() shl 8) or read()).toLong()
            else if (len == 127L) len = (0 until 8).fold(0L) { acc, _ -> (acc shl 8) or read().toLong() }
            val skip = len + if (b1 and 0x80 != 0) 4 else 0
            repeat(skip.toInt()) { if (read() < 0) return null }
            return b0 and 0x0f
        }

        override fun close() = socket.close()
    }

    /** MoonletCore와 같은 연결: 주소가 바뀌면 웹소켓을 다시 붙인다. */
    private fun realtime(route: ServerRoute, scope: CoroutineScope) = RealtimeClient(
        baseUrl = { route.current },
        credentials = { RealtimeCredentials("t", "d", "desktop") },
        onMessage = {},
        beforeFirstConnect = route::awaitFirstProbe,
        onConnectFailed = route::fallback,
    ).also { client -> scope.launch { route.base.drop(1).collect { client.switchServer() } } }

    @Test
    fun routeChangeClosesSocketAndReconnectsToNewAddress() = runBlocking {
        FakeWs().use { public -> FakeWs().use { lan ->
            val route = ServerRoute(public.url, listOf(lan.url))
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val realtime = realtime(route, scope)
            try {
                // 아직 확인 전: 공개 주소로 붙는다
                route.fallback(public.url) // 공개 주소 실패는 주소를 바꾸지 않는다
                realtime.start(scope)
                withTimeout(10_000) { while (public.opened.get() < 1) delay(20) }
                // 집 Wi-Fi 확인 성공 → 지금 연결을 닫고 LAN으로 다시 붙는다
                assertTrue(route.probe())
                withTimeout(10_000) { while (lan.opened.get() < 1 || public.closed.get() < 1) delay(20) }
                withTimeout(10_000) { realtime.state.first { it == ConnectionState.Connected } }
                assertEquals(1, public.opened.get())
            } finally {
                realtime.stop()
                scope.cancel()
            }
        } }
    }

    @Test
    fun lanSocketFailureFallsBackToPublic() = runBlocking {
        FakeWs().use { public -> FakeWs().use { lan ->
            val route = ServerRoute(public.url, listOf(lan.url))
            assertTrue(route.probe())
            lan.close() // LAN이 사라짐 — 웹소켓이 붙지 못한다
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val realtime = realtime(route, scope)
            try {
                realtime.start(scope)
                withTimeout(10_000) { while (public.opened.get() < 1) delay(20) }
                assertEquals(public.url, route.current)
            } finally {
                realtime.stop()
                scope.cancel()
            }
        } }
    }

    /** 앱을 켤 때 웹소켓은 첫 확인을 기다렸다 붙는다 — 공개 주소로 붙었다가 곧 다시 붙지 않게. */
    @Test
    fun firstSocketWaitsForFirstProbe() = runBlocking {
        FakeWs().use { public -> FakeWs().use { lan ->
            val route = ServerRoute(public.url, listOf(lan.url))
            val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
            val realtime = realtime(route, scope)
            try {
                realtime.start(scope)
                route.start(scope)
                withTimeout(10_000) { realtime.state.first { it == ConnectionState.Connected } }
                assertEquals(1, lan.opened.get())
                assertEquals(0, public.opened.get())
            } finally {
                realtime.stop()
                scope.cancel()
            }
        } }
    }
}
