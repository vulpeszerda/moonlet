package com.stellaforge.moonlet.core.compute

import com.russhwolf.settings.PropertiesSettings
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertTrue

@OptIn(ExperimentalCoroutinesApi::class)
class ComputeWorkerTest {
    private class FakeHost : ComputeHost {
        override val hostName = "STELLA-PC"
        var tools = setOf("ffmpeg")
        var idle: Long? = 10 * 60_000L
        var gate = CompletableDeferred<JobOutcome>()
        val ran = mutableListOf<String>()
        val awake = mutableListOf<Boolean>()
        var cancelled = 0
        var using = false
        var tidied = 0
        override val wipes = true
        override suspend fun inUse(working: Boolean) = using
        override fun tidy() { tidied++ }
        override fun kinds() = tools
        override fun idleMs() = idle
        override fun keepAwake(on: Boolean) { awake += on }
        override suspend fun run(offer: JobOffer, baseUrl: String, onProgress: (Int) -> Unit): JobOutcome {
            ran += "${offer.id}@$baseUrl"
            onProgress(30)
            try {
                return gate.await()
            } catch (e: kotlinx.coroutines.CancellationException) {
                cancelled++
                throw e
            }
        }
    }

    private val sent = mutableListOf<JsonObject>()
    private val host = FakeHost()
    private val settings = PropertiesSettings(Properties())
    private var owner = true

    private fun TestScope.worker() = ComputeWorker(host, { sent += Json.parseToJsonElement(it).jsonObject; true }, backgroundScope,
        { "http://192.168.0.10:8790" }, settings, allowed = { owner }).also { it.start(); runCurrent() }

    private fun offer(id: String, kind: String = "ffmpeg") = Json.parseToJsonElement(
        """{"type":"job_offer","id":"$id","kind":"$kind","params":{"preset":"audio_wav16k"},
           "input":{"url":"/api/compute/jobs/$id/input","size":10,"sha256":"ab","name":"a.mp4"},
           "output":{"url":"/api/compute/jobs/$id/output"},"token":"t","lease_s":60}""").jsonObject

    private fun of(type: String) = sent.filter { it["type"]?.jsonPrimitive?.contentOrNull == type }
    private val JsonObject.id get() = this["id"]?.jsonPrimitive?.contentOrNull

    @Test
    fun offByDefaultRejectsOffers() = runTest {
        val w = worker()
        w.onConnected(); runCurrent()
        val hello = of("job_hello").last()
        assertFalse(hello["enabled"]!!.jsonPrimitive.boolean)
        assertEquals("STELLA-PC", hello["host"]!!.jsonPrimitive.content)
        assertEquals(ComputeStatus.Off, w.status.value)
        w.onFrame(offer("j1")); runCurrent()
        assertEquals("disabled", of("job_reject").single()["reason"]!!.jsonPrimitive.content)
        assertTrue(host.ran.isEmpty())
    }

    @Test
    fun runsJobWithHeartbeatAndResult() = runTest {
        val w = worker()
        w.setEnabled(true); runCurrent()
        advanceTimeBy(1_100); runCurrent()  // 한가함 확인 → paused=false 알림
        assertFalse(of("job_hello").last()["paused"]!!.jsonPrimitive.boolean)
        assertEquals(ComputeStatus.Waiting, w.status.value)
        w.onFrame(offer("j1")); runCurrent()
        assertEquals("j1", of("job_claim").single().id)
        assertEquals(listOf("j1@http://192.168.0.10:8790"), host.ran)
        assertEquals(ComputeStatus.Working("j1", "ffmpeg", 30), w.status.value)
        w.onFrame(offer("j2")); runCurrent()
        assertEquals("busy", of("job_reject").single()["reason"]!!.jsonPrimitive.content)  // 한 번에 하나
        advanceTimeBy(15_100); runCurrent()
        val beat = of("job_progress").single()
        assertEquals(30, beat["pct"]!!.jsonPrimitive.int)
        host.gate.complete(JobOutcome.Done(7, "cafe")); runCurrent()
        val result = of("job_result").single()
        assertTrue(result["ok"]!!.jsonPrimitive.boolean)
        assertEquals("cafe", result["output"]!!.jsonObject["sha256"]!!.jsonPrimitive.content)
        assertEquals(listOf(true, false), host.awake)  // 작업 중에만 절전 막기
        assertEquals(ComputeStatus.Waiting, w.status.value)
    }

    @Test
    fun personReturnsStopsAndHandsBack() = runTest {
        val w = worker()
        w.setEnabled(true); advanceTimeBy(1_100); runCurrent()
        w.onFrame(offer("j1")); runCurrent()
        host.idle = 500  // 마우스가 움직임
        advanceTimeBy(1_100); runCurrent()
        assertEquals(1, host.cancelled)
        val result = of("job_result").single()
        assertFalse(result["ok"]!!.jsonPrimitive.boolean)
        assertEquals("paused", result["error"]!!.jsonObject["code"]!!.jsonPrimitive.content)
        assertTrue(of("job_hello").last()["paused"]!!.jsonPrimitive.boolean)
        assertIs<ComputeStatus.Paused>(w.status.value)
        w.onFrame(offer("j1")); runCurrent()
        assertEquals("paused", of("job_reject").single()["reason"]!!.jsonPrimitive.content)
        // 4분 쉬어도 아직 — 5분은 쉬어야 다시 맡는다
        host.idle = 4 * 60_000L; advanceTimeBy(1_100); runCurrent()
        assertTrue(of("job_hello").last()["paused"]!!.jsonPrimitive.boolean)
        host.idle = 5 * 60_000L; advanceTimeBy(1_100); runCurrent()
        assertFalse(of("job_hello").last()["paused"]!!.jsonPrimitive.boolean)
    }

    /** 키보드·마우스는 10분 쉬었지만 전체 화면 게임·영상이 떠 있다 — 새로 맡지 않고, 도는 중이면 돌려준다(UP-450). */
    @Test
    fun fullScreenOrGameBlocksAndHandsBackWithoutKeyboardInput() = runTest {
        host.using = true
        val w = worker()
        w.setEnabled(true); advanceTimeBy(1_100); runCurrent()
        assertTrue(of("job_hello").last()["paused"]!!.jsonPrimitive.boolean)
        w.onFrame(offer("j1")); runCurrent()
        assertEquals("paused", of("job_reject").single()["reason"]!!.jsonPrimitive.content)
        assertTrue(host.ran.isEmpty())
        host.using = false; advanceTimeBy(1_100); runCurrent()
        assertFalse(of("job_hello").last()["paused"]!!.jsonPrimitive.boolean)
        w.onFrame(offer("j2")); runCurrent()
        assertEquals(1, host.ran.size)
        host.using = true; advanceTimeBy(1_100); runCurrent()  // 게임패드로 게임을 켬
        assertEquals(1, host.cancelled)
        assertEquals("paused", of("job_result").single()["error"]!!.jsonObject["code"]!!.jsonPrimitive.content)
        assertIs<ComputeStatus.Paused>(w.status.value)
    }

    /** 사람이 PC를 쓰는 중에 도구를 깔아도 서버에 바로, 한 번만 알린다(#1172). */
    @Test
    fun newToolIsAnnouncedWhilePaused() = runTest {
        host.tools = emptySet()
        host.idle = 0
        val w = worker()
        w.setEnabled(true); w.onConnected(); advanceTimeBy(1_100); runCurrent()
        assertEquals(0, of("job_hello").last()["kinds"]!!.jsonArray.size)
        val before = of("job_hello").size
        host.tools = setOf("ffmpeg"); advanceTimeBy(3_100); runCurrent()
        assertEquals(before + 1, of("job_hello").size)
        val hello = of("job_hello").last()
        assertEquals(listOf("ffmpeg"), hello["kinds"]!!.jsonArray.map { it.jsonPrimitive.content })
        assertTrue(hello["paused"]!!.jsonPrimitive.boolean)
        assertEquals(ComputeStatus.Paused("사람이 PC를 씀"), w.status.value)
    }

    /** 스위치가 꺼져 있어도 앱이 켜지면 남은 임시 폴더를 지우고, 그런 앱임을 서버에 알린다(UP-449 A). */
    @Test
    fun tidiesLeftoversEvenWhenOffAndTellsServer() = runTest {
        val w = worker()
        assertEquals(1, host.tidied)
        w.onConnected(); runCurrent()
        assertFalse(of("job_hello").last()["enabled"]!!.jsonPrimitive.boolean)
        assertTrue(of("job_hello").last()["wipes"]!!.jsonPrimitive.boolean)
    }

    @Test
    fun serverCancelSendsNoResultAndSwitchOffHandsBack() = runTest {
        val w = worker()
        w.setEnabled(true); advanceTimeBy(1_100); runCurrent()
        w.onFrame(offer("j1")); runCurrent()
        w.onFrame(Json.parseToJsonElement("""{"type":"job_cancel","id":"j1","reason":"lease"}""").jsonObject); runCurrent()
        assertEquals(1, host.cancelled)
        assertTrue(of("job_result").isEmpty())
        host.gate = CompletableDeferred()
        w.onFrame(offer("j2")); runCurrent()
        w.setEnabled(false); runCurrent()
        assertEquals("disabled", of("job_result").single()["error"]!!.jsonObject["code"]!!.jsonPrimitive.content)
        assertEquals(ComputeStatus.Off, w.status.value)
        assertFalse(settings.getBoolean(ComputeWorker.KEY, true))
    }

    @Test
    fun unknownKindNoToolsNotOwnerAndBadOffer() = runTest {
        val w = worker()
        w.setEnabled(true); advanceTimeBy(1_100); runCurrent()
        w.onFrame(offer("j1", kind = "whisper")); runCurrent()
        assertEquals("unknown_kind", of("job_reject").single()["reason"]!!.jsonPrimitive.content)
        // 서버가 파일 길 밖의 주소를 보내면 무시한다
        w.onFrame(Json.parseToJsonElement(offer("j9").toString().replace("/api/compute/jobs/j9/input", "https://evil.example/x")).jsonObject)
        runCurrent()
        assertTrue(host.ran.isEmpty())
        host.tools = emptySet(); advanceTimeBy(1_100); runCurrent()
        assertEquals(ComputeStatus.Paused("도구 없음"), w.status.value)
        host.tools = setOf("ffmpeg"); owner = false; advanceTimeBy(1_100); runCurrent()
        val before = of("job_hello").size
        w.onConnected(); runCurrent()
        assertEquals(before, of("job_hello").size)  // 집주인이 아니면 알리지 않는다
    }
}
