package com.stellaforge.moonlet.ui.sdui

import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.sun.net.httpserver.HttpServer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import java.net.InetSocketAddress
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 갱신 알림을 놓치지 않는다(DV-480): 그리핀 턴 끝 알림을 화면을 받는 동안 놓쳐 '생각 중'이 25초 남았다.
 * - 화면을 받는 동안 알림이 한꺼번에 몰려도(옛 버퍼 16개를 넘게) 지금 화면 주제가 한 번이라도 왔으면 다시 받는다.
 * - 화면이 refresh(초)를 주면 알림이 없어도 다시 받는다.
 */
class InvalidationRefreshTest {
    /** [childRefresh]는 첫 화면이 아닌 화면(route `child`)의 refresh. */
    private class FakeServer(private val slowMs: Long, private val refresh: Int?, private val childRefresh: Int? = refresh) {
        val fetches = AtomicInteger(0)
        val server: HttpServer = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
            executor = java.util.concurrent.Executors.newCachedThreadPool()
            createContext("/api/ui/screen") { ex ->
                val child = "\"child\"" in ex.requestBody.readBytes().decodeToString()
                val n = fetches.incrementAndGet()
                if (n == 2) Thread.sleep(slowMs) // 알림으로 다시 받는 첫 번째가 느리다(느린 휴대폰 회선)
                val more = (if (child) childRefresh else refresh)?.let { ""","refresh":$it""" }.orEmpty()
                val body = """{"route":"admin.cc/session","title":"t","topics":["admin.cc:28"],"body":[{"type":"text","text":"$n"}]$more}"""
                val bytes = body.encodeToByteArray()
                ex.responseHeaders.add("Content-Type", "application/json")
                ex.sendResponseHeaders(200, bytes.size.toLong())
                ex.responseBody.use { it.write(bytes) }
            }
            start()
        }
        val api = MoonletApi("http://127.0.0.1:${server.address.port}", tokenProvider = { null })
    }

    private suspend fun until(check: () -> Boolean) = withTimeout(10_000) {
        while (!withContext(Dispatchers.Main) { check() }) delay(20)
    }

    @Test
    fun topicArrivingDuringSlowFetchIsNotLost() = runBlocking {
        val fake = FakeServer(slowMs = 800, refresh = null)
        try {
            val repo = ServerUiRepository(fake.api)
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(repo, "admin.cc/session") }
            until { vm.current.screen != null }

            repo.invalidate(setOf("admin.cc:28")) // 두 번째 받기(느림)가 시작된다
            until { fake.fetches.get() == 2 }
            // 느리게 받는 동안: 이 화면의 턴 끝 알림 하나 뒤에 다른 화면 알림이 버퍼(16)를 넘게 온다
            repo.invalidate(setOf("admin.cc", "admin.cc:28"))
            repeat(20) { repo.invalidate(setOf("tf:moonlet:/")) }

            until { fake.fetches.get() == 3 && vm.current.screen?.body?.toString()?.contains("3") == true }
            delay(300)
            assertEquals(3, fake.fetches.get(), "다른 주제 알림으로는 다시 받지 않는다")
        } finally {
            fake.server.stop(0)
        }
    }

    @Test
    fun refreshRefetchesWithoutInvalidation() = runBlocking {
        val fake = FakeServer(slowMs = 0, refresh = 1)
        try {
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(ServerUiRepository(fake.api), "admin.cc/session") }
            until { vm.current.screen != null }
            until { fake.fetches.get() >= 3 } // 알림 없이 1초마다
        } finally {
            fake.server.stop(0)
        }
    }

    /** 응답이 바로 와서 받은 뒤에 쌓은 화면도 그 화면의 refresh로 다시 받는다 — 앞 화면에 refresh가 없어도(#894). */
    @Test
    fun refreshCountsOnScreenOpenedWithFastResponse() = runBlocking {
        val fake = FakeServer(slowMs = 0, refresh = null, childRefresh = 1)
        try {
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(ServerUiRepository(fake.api), "admin.cc/session") }
            until { vm.current.screen != null }
            withContext(Dispatchers.Main) { vm.open("child", emptyMap()) }
            until { vm.stack.size == 2 && vm.current.screen != null }
            until { fake.fetches.get() >= 4 } // 첫 화면 1 + 연 화면 1 + 알림 없이 1초마다
        } finally {
            fake.server.stop(0)
        }
    }

    /** 숨은 메뉴(다른 탭·앱 배경)는 주기 조회도 알림 조회도 하지 않고, 돌아오면 한 번만 새로 받은 뒤 주기를 잇는다(#597). */
    @Test
    fun hiddenMenuStopsRefreshAndCatchesUpOnceWhenShown() = runBlocking {
        val fake = FakeServer(slowMs = 0, refresh = 1)
        try {
            val repo = ServerUiRepository(fake.api)
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(repo, "admin.cc/session") }
            withContext(Dispatchers.Main) { vm.shown() } // 화면 틀이 처음 그릴 때처럼
            until { fake.fetches.get() >= 2 } // 보이는 동안은 1초마다

            withContext(Dispatchers.Main) { vm.hidden() }
            delay(200) // 이미 보낸 요청이 끝나기를
            val atHide = fake.fetches.get()
            repeat(5) { repo.invalidate(setOf("admin.cc:28")) }
            delay(2500)
            assertEquals(atHide, fake.fetches.get(), "숨은 동안은 주기·알림 모두 다시 받지 않는다")

            withContext(Dispatchers.Main) { vm.shown() }
            until { fake.fetches.get() == atHide + 1 }
            delay(500)
            assertEquals(atHide + 1, fake.fetches.get(), "돌아오면 한 번만 받는다(숨은 동안 온 알림으로 또 받지 않음)")
            until { vm.current.screen?.body?.toString()?.contains("${atHide + 1}") == true }
            until { fake.fetches.get() >= atHide + 2 } // 주기를 다시 잇는다(루프가 하나라 두 배로 늘지 않는다)
            delay(1500)
            val n = fake.fetches.get()
            assert(n <= atHide + 4) { "루프가 겹치면 1초에 두 번 이상 받는다: $n" }
        } finally {
            fake.server.stop(0)
        }
    }

    @Test
    fun noRefreshMeansNoPolling() = runBlocking {
        val fake = FakeServer(slowMs = 0, refresh = null)
        try {
            val vm = withContext(Dispatchers.Main) { ServerScreenViewModel(ServerUiRepository(fake.api), "admin.cc/session") }
            until { vm.current.screen != null }
            delay(1500)
            assertEquals(1, fake.fetches.get())
        } finally {
            fake.server.stop(0)
        }
    }
}
