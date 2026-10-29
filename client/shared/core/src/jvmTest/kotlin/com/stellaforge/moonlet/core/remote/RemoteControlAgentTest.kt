package com.stellaforge.moonlet.core.remote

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
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration.Companion.days
import kotlin.time.Duration.Companion.hours

@OptIn(ExperimentalCoroutinesApi::class)
class RemoteControlAgentTest {
    private class FakeHost : RemoteControlHost {
        val calls = mutableListOf<String>()
        var gate: CompletableDeferred<Unit>? = null
        override val hostName = "STELLA-PC"
        override fun screen() = RemoteScreen(1568, 882, 1706, 960, 1.5, 1)
        override suspend fun shot(region: RemoteRegion?, cursor: Boolean): RemoteShot {
            calls += "shot"
            return RemoteShot("png", "AAAA", 1568, 882, region)
        }
        override suspend fun move(x: Int, y: Int) { calls += "move $x $y" }
        override suspend fun click(x: Int, y: Int, button: String, count: Int) {
            calls += "click $x $y $button $count"
            gate?.await()
        }
        override suspend fun scroll(x: Int, y: Int, dy: Int) { calls += "scroll $dy" }
        override suspend fun type(text: String): Int { calls += "type $text"; return text.length }
        override suspend fun key(keys: List<String>) { calls += "key ${keys.joinToString("+")}" }
    }

    private val sent = mutableListOf<JsonObject>()
    private val host = FakeHost()
    private val settings = PropertiesSettings(Properties())

    private fun TestScope.agent(): RemoteControlAgent =
        RemoteControlAgent(host, { sent += Json.parseToJsonElement(it).jsonObject; true }, backgroundScope, settings) { testScheduler.currentTime }
            .also { it.start() }

    private fun rc(id: String, op: String, args: String = "{}") =
        Json.parseToJsonElement("""{"type":"rc","id":"$id","op":"$op","args":$args}""").jsonObject

    private fun results() = sent.filter { it.type == "rc_result" }
    private fun states() = sent.filter { it.type == "rc_state" }
    private val JsonObject.type get() = this["type"]?.jsonPrimitive?.contentOrNull

    @Test
    fun offByDefaultAndCommandsFailDisabled() = runTest {
        val agent = agent()
        agent.onConnected()
        agent.onFrame(rc("1", "click", """{"x":1,"y":2}"""))
        runCurrent()
        assertFalse(states().single()["enabled"]!!.jsonPrimitive.boolean)
        val result = results().single()
        assertFalse(result["ok"]!!.jsonPrimitive.boolean)
        assertEquals("disabled", result["error"]!!.jsonObject["code"]!!.jsonPrimitive.contentOrNull)
        assertTrue(host.calls.isEmpty())
    }

    @Test
    fun enabledRunsCommandsAndReportsState() = runTest {
        val agent = agent()
        agent.enable()
        agent.onFrame(rc("1", "click", """{"x":10,"y":20,"button":"right","count":2}"""))
        agent.onFrame(rc("2", "type", """{"text":"안녕하세요 ABC"}"""))
        agent.onFrame(rc("3", "key", """{"combo":"ctrl+l"}"""))
        agent.onFrame(rc("4", "shot", "{}"))
        runCurrent()
        assertEquals(listOf("click 10 20 right 2", "type 안녕하세요 ABC", "key ctrl+l", "shot"), host.calls)
        assertEquals(listOf("1", "2", "3", "4"), results().map { it["id"]!!.jsonPrimitive.contentOrNull })
        assertTrue(results().all { it["ok"]!!.jsonPrimitive.boolean })
        assertEquals("9", results()[1]["data"]!!.jsonObject["chars"]!!.jsonPrimitive.contentOrNull)
        val state = states().last()
        assertEquals("STELLA-PC", state["host"]!!.jsonPrimitive.contentOrNull)
        assertEquals("1568", state["screen"]!!.jsonObject["w"]!!.jsonPrimitive.contentOrNull)
        assertTrue(state["enabled"]!!.jsonPrimitive.boolean)
        assertNull(state["until"]) // 기한을 보내지 않는다 — 서버는 없으면 "끌 때까지"로 본다
        assertEquals("shot", agent.status.value.lastOp) // '조종 중' 표시창에 나오는 마지막 명령
    }

    @Test
    fun badArgsAndUnknownKeyAreErrorsNotCrashes() = runTest {
        val agent = agent()
        agent.enable()
        agent.onFrame(rc("1", "key", """{"combo":"hyper+x"}"""))
        agent.onFrame(rc("2", "click", """{"x":"a"}"""))
        agent.onFrame(rc("3", "powershell", "{}"))
        agent.onFrame(rc("4", "move", """{"x":1,"y":1}"""))
        runCurrent()
        assertEquals(listOf("bad_args", "bad_args", "bad_op"), results().take(3).map { it["error"]!!.jsonObject["code"]!!.jsonPrimitive.contentOrNull })
        assertEquals(listOf("move 1 1"), host.calls)
    }

    @Test
    fun commandsRunOneAtATime() = runTest {
        val agent = agent()
        agent.enable()
        host.gate = CompletableDeferred()
        agent.onFrame(rc("1", "click", """{"x":1,"y":1}"""))
        agent.onFrame(rc("2", "move", """{"x":2,"y":2}"""))
        runCurrent()
        assertEquals(listOf("click 1 1 left 1"), host.calls) // 앞 명령이 끝나기 전에는 다음을 안 한다
        host.gate!!.complete(Unit)
        runCurrent()
        assertEquals(listOf("click 1 1 left 1", "move 2 2"), host.calls)
    }

    @Test
    fun staysOnUntilTurnedOff() = runTest {
        val agent = agent()
        agent.enable()
        runCurrent()
        advanceTimeBy(30.days) // 기한이 없다(사람 결정 UP-67)
        runCurrent()
        assertTrue(agent.status.value.enabled)
        assertTrue(states().all { it["enabled"]!!.jsonPrimitive.boolean })
        agent.onFrame(Json.parseToJsonElement("""{"type":"rc_off","reason":"owner"}""").jsonObject)
        agent.onFrame(rc("1", "shot"))
        runCurrent()
        assertFalse(agent.status.value.enabled)
        assertFalse(states().last()["enabled"]!!.jsonPrimitive.boolean)
        assertFalse(settings.getBoolean("moonlet.rc.enabled", true))
        assertEquals("disabled", results().single()["error"]!!.jsonObject["code"]!!.jsonPrimitive.contentOrNull)
    }

    @Test
    fun enabledStateSurvivesRestart() = runTest {
        agent().enable()
        advanceTimeBy(30.days)
        assertTrue(agent().status.value.enabled)
    }

    @Test
    fun legacyDeadlineFromOldVersion() = runTest {
        // 1.0.9가 기한을 두고 켠 뒤 앱이 꺼진 채 기한이 지났으면 꺼진 채 시작한다.
        advanceTimeBy(2.hours)
        settings.putBoolean("moonlet.rc.enabled", true)
        settings.putLong("moonlet.rc.until", 1.hours.inWholeMilliseconds)
        assertFalse(agent().status.value.enabled)
        assertFalse(settings.getBoolean("moonlet.rc.enabled", true))
        // 기한이 아직 남았으면 켜진 채로, 이제부터는 끌 때까지.
        settings.putBoolean("moonlet.rc.enabled", true)
        settings.putLong("moonlet.rc.until", 3.hours.inWholeMilliseconds)
        assertTrue(agent().status.value.enabled)
        assertFalse(settings.hasKey("moonlet.rc.until"))
    }
}
