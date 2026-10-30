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
import kotlinx.serialization.json.jsonArray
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
        override suspend fun click(x: Int, y: Int, button: String, count: Int, mods: List<String>) {
            calls += "click $x $y $button $count" + mods.joinToString("") { " $it" }
            gate?.await()
        }
        override suspend fun drag(x: Int, y: Int, x2: Int, y2: Int, button: String) { calls += "drag $x $y $x2 $y2 $button" }
        override suspend fun scroll(x: Int, y: Int, dy: Int, dx: Int) { calls += "scroll $dy $dx" }
        override suspend fun type(text: String): Int { calls += "type $text"; return text.length }
        override suspend fun key(keys: List<String>, holdMs: Int) { calls += "key ${keys.joinToString("+")} $holdMs" }
        var idle = 0L
        override suspend fun info() = RemoteInfo(10, 20, idle, window, false)
        val window = RemoteWindow(4_000_000_000, "제목 없음 - 메모장", "Notepad.exe", false, RemoteRegion(1, 2, 300, 200), true)
        override suspend fun windows() = listOf(window)
        override suspend fun focus(id: Long): Boolean { calls += "focus $id"; return true }
        var clipboard = ""
        override suspend fun copy(): String { calls += "copy"; return clipboard }
        var shell = RemoteShellResult(0, "", "", timedOut = false, truncated = false)
        override suspend fun powershell(command: String, timeoutMs: Long, maxChars: Int): RemoteShellResult {
            calls += "powershell $command $timeoutMs $maxChars"
            return shell
        }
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
        assertEquals(listOf("click 10 20 right 2", "type 안녕하세요 ABC", "key ctrl+l 0", "shot"), host.calls)
        assertEquals(listOf("1", "2", "3", "4"), results().map { it["id"]!!.jsonPrimitive.contentOrNull })
        assertTrue(results().all { it["ok"]!!.jsonPrimitive.boolean })
        assertEquals("9", results()[1]["data"]!!.jsonObject["chars"]!!.jsonPrimitive.contentOrNull)
        val state = states().last()
        assertEquals("STELLA-PC", state["host"]!!.jsonPrimitive.contentOrNull)
        assertEquals("1568", state["screen"]!!.jsonObject["w"]!!.jsonPrimitive.contentOrNull)
        assertTrue(state["enabled"]!!.jsonPrimitive.boolean)
        assertNull(state["until"]) // 기한을 보내지 않는다 — 서버는 없으면 "끌 때까지"로 본다
        // 서버는 ops에 없는 명령을 "앱 업데이트 필요"로 막는다 — 새 명령을 넣으면 여기에도 들어가야 한다.
        assertEquals("3", state["rc_version"]!!.jsonPrimitive.contentOrNull)
        assertTrue("powershell" in RemoteControlAgent.OPS)
        assertEquals(RemoteControlAgent.OPS, state["ops"]!!.jsonArray.map { it.jsonPrimitive.content })
        assertEquals("shot", agent.status.value.lastOp) // '조종 중' 표시창에 나오는 마지막 명령
    }

    @Test
    fun badArgsAndUnknownKeyAreErrorsNotCrashes() = runTest {
        val agent = agent()
        agent.enable()
        agent.onFrame(rc("1", "key", """{"combo":"hyper+x"}"""))
        agent.onFrame(rc("2", "click", """{"x":"a"}"""))
        agent.onFrame(rc("3", "format", "{}"))
        agent.onFrame(rc("4", "move", """{"x":1,"y":1}"""))
        runCurrent()
        assertEquals(listOf("bad_args", "bad_args", "bad_op"), results().take(3).map { it["error"]!!.jsonObject["code"]!!.jsonPrimitive.contentOrNull })
        assertEquals(listOf("move 1 1"), host.calls)
    }

    @Test
    fun secondRoundOps() = runTest {
        val agent = agent()
        agent.enable()
        agent.onFrame(rc("1", "drag", """{"x":1,"y":2,"x2":300,"y2":400}"""))
        agent.onFrame(rc("2", "click", """{"x":5,"y":6,"count":3,"mods":["ctrl","shift"]}"""))
        agent.onFrame(rc("3", "scroll", """{"x":5,"y":6,"dy":0,"dx":-3}"""))
        agent.onFrame(rc("4", "key", """{"combo":"shift+.","hold_ms":800}"""))
        agent.onFrame(rc("5", "focus", """{"id":4000000000}"""))
        agent.onFrame(rc("6", "windows"))
        runCurrent()
        assertEquals(
            listOf("drag 1 2 300 400 left", "click 5 6 left 3 ctrl shift", "scroll 0 -3", "key shift+period 800", "focus 4000000000"),
            host.calls,
        )
        assertTrue(results().all { it["ok"]!!.jsonPrimitive.boolean })
        val window = results().last()["data"]!!.jsonObject["windows"]!!.jsonArray.single().jsonObject
        assertEquals("제목 없음 - 메모장", window["title"]!!.jsonPrimitive.content)
        assertEquals("4000000000", window["id"]!!.jsonPrimitive.content) // 창 핸들은 Int를 넘을 수 있다
        assertEquals("300", window["rect"]!!.jsonObject["w"]!!.jsonPrimitive.content)
    }

    @Test
    fun infoTellsWhetherSomeoneTouchedSinceLastControlInput() = runTest {
        val agent = agent()
        agent.enable()
        agent.onFrame(rc("1", "click", """{"x":1,"y":1}"""))
        runCurrent()
        advanceTimeBy(60_000)
        host.idle = 5_000 // 조종은 60초 전인데 마지막 입력은 5초 전 → 그 사이 사람이 만졌다
        agent.onFrame(rc("2", "info"))
        runCurrent()
        val data = results().last()["data"]!!.jsonObject
        assertEquals("5000", data["idle_ms"]!!.jsonPrimitive.content)
        assertEquals(60_000L, data["since_rc_input_ms"]!!.jsonPrimitive.content.toLong())
        assertEquals("10", data["cursor"]!!.jsonObject["x"]!!.jsonPrimitive.content)
        assertEquals("Notepad.exe", data["foreground"]!!.jsonObject["exe"]!!.jsonPrimitive.content)
    }

    @Test
    fun copyIsCappedAndBadModsRejected() = runTest {
        val agent = agent()
        agent.enable()
        host.clipboard = "가".repeat(RemoteControlAgent.COPY_MAX + 5)
        agent.onFrame(rc("1", "copy"))
        agent.onFrame(rc("2", "click", """{"x":1,"y":1,"mods":["hyper"]}"""))
        agent.onFrame(rc("3", "key", """{"combo":"volumeup"}"""))
        runCurrent()
        val copy = results()[0]["data"]!!.jsonObject
        assertEquals(RemoteControlAgent.COPY_MAX, copy["text"]!!.jsonPrimitive.content.length)
        assertEquals("true", copy["truncated"]!!.jsonPrimitive.content)
        assertEquals("bad_args", results()[1]["error"]!!.jsonObject["code"]!!.jsonPrimitive.contentOrNull)
        assertEquals(listOf("copy", "key volumeup 0"), host.calls)
    }

    @Test
    fun powershellReturnsExitCodeAndOutput() = runTest {
        val agent = agent()
        agent.enable()
        host.shell = RemoteShellResult(1, "", "Get-Item : 경로 없음", timedOut = false, truncated = false)
        agent.onFrame(rc("1", "powershell", """{"command":"Get-Item nope","timeout_s":5}"""))
        runCurrent()
        host.shell = RemoteShellResult(null, "반쯤", "", timedOut = true, truncated = true)
        agent.onFrame(rc("2", "powershell", """{"command":"Start-Sleep 999"}"""))
        agent.onFrame(rc("3", "powershell", """{"command":"  "}"""))
        runCurrent()
        assertEquals(
            listOf("powershell Get-Item nope 5000 ${RemoteControlAgent.PS_OUTPUT_MAX}", "powershell Start-Sleep 999 60000 ${RemoteControlAgent.PS_OUTPUT_MAX}"),
            host.calls,
        )
        val failed = results()[0]["data"]!!.jsonObject
        assertEquals("1", failed["exit_code"]!!.jsonPrimitive.content)
        assertEquals("Get-Item : 경로 없음", failed["stderr"]!!.jsonPrimitive.content)
        assertEquals("false", failed["timed_out"]!!.jsonPrimitive.content)
        val timedOut = results()[1]["data"]!!.jsonObject
        assertNull(timedOut["exit_code"]!!.jsonPrimitive.contentOrNull)
        assertEquals("true", timedOut["timed_out"]!!.jsonPrimitive.content)
        assertEquals("true", timedOut["truncated"]!!.jsonPrimitive.content)
        assertEquals("bad_args", results()[2]["error"]!!.jsonObject["code"]!!.jsonPrimitive.contentOrNull)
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
