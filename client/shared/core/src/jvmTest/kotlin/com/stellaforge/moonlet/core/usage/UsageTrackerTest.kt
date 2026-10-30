package com.stellaforge.moonlet.core.usage

import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.core.usage.UsageTracker.Companion.safe
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

@OptIn(ExperimentalCoroutinesApi::class)
class UsageTrackerTest {
    private val settings = PropertiesSettings(Properties())
    private val sent = mutableListOf<List<UsageEvent>>()
    private var failWith: Exception? = null
    private var signedIn = true

    private fun TestScope.tracker() = UsageTracker(
        send = { batch -> failWith?.let { throw it }; sent += batch },
        scope = this,
        canSend = { signedIn },
        settings = settings,
        now = { 1_793_300_000_000 },
    )

    @Test
    fun keepsOnlyNewest300() = runTest {
        val t = tracker()
        signedIn = false // 쌓이기만 하게
        repeat(310) { t.track("screen_time", target = "s$it", ms = 1) }
        runCurrent()
        assertEquals(300, t.pending)
        // 기기에 저장돼 다음 실행에서도 남는다(오래된 10개는 버려짐).
        assertEquals(300, tracker().pending)
        signedIn = true
        t.flush()
        assertEquals("s10", sent.single().first().target)
        assertEquals(100, sent.single().size)
    }

    @Test
    fun keepsBatchWhenSendFails() = runTest {
        val t = tracker()
        t.track("app_start", detail = "cold")
        runCurrent()
        failWith = ApiException(0, "서버에 연결할 수 없습니다")
        t.flush()
        assertEquals(1, t.pending)
        failWith = RuntimeException("뜻밖의 오류") // 어떤 예외도 밖으로 던지지 않는다
        t.flush()
        assertEquals(1, t.pending)
        failWith = null
        t.flush()
        assertEquals(0, t.pending)
        assertEquals("2026-10-29T18:53:20Z", sent.single().single().at)
    }

    @Test
    fun dropsBatchTheServerRejects() = runTest {
        val t = tracker()
        t.track("app_start")
        runCurrent()
        failWith = ApiException(400, "형식 오류")
        t.flush()
        assertEquals(0, t.pending)
        assertTrue(sent.isEmpty())
    }

    @Test
    fun doesNotSendWhenSignedOut() = runTest {
        val t = tracker()
        signedIn = false
        t.track("app_start")
        runCurrent()
        t.flush()
        assertEquals(1, t.pending)
        assertTrue(sent.isEmpty())
    }

    @Test
    fun crashIsSavedForNextRun() = runTest {
        tracker().recordCrash(IllegalStateException("kid@example.com 비밀"))
        val next = tracker()
        next.flush()
        assertEquals("crash:IllegalStateException", sent.single().single().detail)
    }

    @Test
    fun onlyNetworkAndServerErrorsAndSaneStays() = runTest {
        val t = tracker()
        t.apiError("tf/node", ApiException(0, "x"))
        t.apiError("tf/node", ApiException(400, "입력 오류"))
        t.apiError("tf/node", ApiException(503, "x"))
        t.screenTime("vpn", 4_200)
        t.screenTime("vpn", 3 * 60 * 60_000L) // 켜 둔 채 자리를 비움
        runCurrent()
        t.flush()
        assertEquals(
            listOf("network" to null, "http" to 503, null to null),
            sent.single().map { it.detail to it.status },
        )
    }

    @Test
    fun textIsLimitedToServerCharacters() {
        assertEquals("tf/node", "tf/node".safe())
        assertEquals("render:new_node", "render:새new_node".safe())
        assertNull("한글만".safe())
        assertEquals(64, "a".repeat(100).safe()!!.length)
    }
}
