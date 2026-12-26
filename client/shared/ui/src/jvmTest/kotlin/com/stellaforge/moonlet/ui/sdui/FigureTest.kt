package com.stellaforge.moonlet.ui.sdui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.PointerType
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.jetbrains.skia.EncodedImageFormat
import org.jetbrains.skia.Image
import java.io.File
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * 차트·그림 노드(렌더러 39, LEADER-1092·UX-317). 노드는 서버 검사가 실제로 낸 것(resources/griffin/figures-doc.json — server tests/test_figure.py가 씀):
 * 차트 일곱 종류 + 계열 여섯 선 + 빈 값 + 거실 그림. 그려서 build/figures/에 남기고(MOONLET_UI_SNAPSHOT_DIR가 있으면
 * 폭 240·304·360·560에 두 테마·글자 130%를 다 그려 png/native-figures*.png도), 실제로 눌러 값 줄·명령을 본다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class FigureTest {
    private val out = File("build/figures").apply { mkdirs() }
    private val fixture = Json.parseToJsonElement(javaClass.getResource("/griffin/figures-doc.json")!!.readText()).jsonObject
    private val charts = fixture.getValue("charts").jsonArray.map { it.jsonObject }
    private val room = fixture.getValue("room").jsonObject
    private val line = charts[0]
    private val DENSE_FROM = 9 // 여기부터 server tests/test_figure.py DENSE(LEADER-1161)

    private fun scope(ran: MutableList<String> = mutableListOf()) = RenderScope(
        baseUrl = "https://m.example", form = mutableStateMapOf(),
        onCommands = { cmds -> cmds.forEach { ran += it["type"]!!.jsonPrimitive.content + ":" + (it["text"] ?: it["title"])?.jsonPrimitive?.content.orEmpty() } },
        onEdit = { _, _ -> },
    )

    @Test
    fun drawEverywhere() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let { File(it, "png").apply { mkdirs() } }
        // tall: 모든 노드 · dense: 집주인 폰에서 문제가 보인 모양만(LEADER-1161 — 전/후 비교용)
        val sets = listOf(Triple("tall", charts + room, 5600), Triple("dense", charts.drop(DENSE_FROM), 3400))
        // 스냅샷(scripts/ui-snapshot.sh)일 때만 폭 6 × 테마 2를 다 그린다. 평소 묶음은 가장 좁은(글자 130%)·넓은 폭과 두 테마만(LEADER-1479).
        val looks = if (dir != null) {
            listOf(240 to 1f, 304 to 1f, 360 to 1f, 560 to 1f, 304 to 1.3f, 240 to 1.3f).flatMap { l -> listOf(ThemeMode.LIGHT, ThemeMode.DARK).map { l to it } }
        } else {
            listOf((240 to 1.3f) to ThemeMode.LIGHT, (560 to 1f) to ThemeMode.DARK)
        }
        for ((set, nodes, h) in sets) for ((look, mode) in looks) {
            val (w, scale) = look
            val s = scope()
            val scene = ImageComposeScene((w + 32) * 2, h * 2, Density(2f)) {
                MoonletTheme(mode, scale) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(20.dp)) { nodes.forEach { UiNode(it, s) } }
                    }
                }
            }
            val name = "native-figures.w$w" + (if (scale > 1) ".x130" else "") + (if (mode == ThemeMode.DARK) ".dark" else "") + ".$set.png"
            val png = try { scene.render(0); scene.render(16_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes } finally { scene.close() }
            File(out, name).writeBytes(png)
            dir?.let { File(it, name).writeBytes(png) }
        }
    }

    /** 시트 카드·폭 제약이 없는 자리·폭 0·한 줄 안 weight — 멈추지 않는다. */
    @Test
    fun oddPlacesDoNotCrash() {
        val s = scope()
        for (w in listOf(0, 1, 20, 60, 100)) frame(400, 900) { Column(Modifier.width(w.dp)) { (charts + room).forEach { UiNode(it, s) } } }
        frame(400, 400) { Row(Modifier.fillMaxWidth()) { UiNode(JsonObject(line + ("weight" to JsonPrimitive(1))), s); UiNode(room, s) } }
        frame(900, 400) { UiNode(node("""{"type":"row","children":[${line},${room}]}"""), s) }
        frame(400, 400) { Row(Modifier.fillMaxWidth()) { UiNode(node("""{"type":"row","children":[{"type":"box","height":"fill","width":3,"children":[${line}]},${room}]}"""), s) } }
    }

    /** 이상한 값: 틀린 노드는 대체 글, 극단 값은 그린다. 모두 예외 없이. */
    @Test
    fun strangeValuesDoNotCrash() {
        val values = listOf("[]", "[null]", "[0]", "[5]", "[7,7,7]", "[-3,0,4]", "[1e12,-1e12,1]", "[1e-9,2e-9]", "[999999999999,999999999998]", """["x",[],{}]""", "[0,0,0]")
        val s = scope()
        for (kind in listOf("line", "area", "bar", "hbar", "pie", "donut", "radar")) for (v in values) for (stacked in listOf("false", "true")) {
            val labels = v.removeSurrounding("[", "]").split(",").indices.joinToString(",") { "\"아주 긴 이름의 달 $it\"" }
            val n = node("""{"type":"chart","kind":"$kind","stacked":$stacked,"unit":"천만원","labels":[$labels],
                "series":[{"name":"첫째 아주 긴 이름 줄임표가 있어야 하는 것","values":$v},{"name":"둘째","values":$v}],"fallback":{"type":"text","text":"대체"}}""")
            frame(240, 700) { UiNode(n, s) }
        }
    }

    /** 35~38 앱은 chart·canvas를 모르는 노드로 보고 fallback(대체 글)을 그린다 — 모르는 이름으로 바꿔 같은 else 길을 그린다. */
    @Test
    fun unknownAppsDrawFallback() {
        val s = scope()
        for (n in listOf(line, room)) {
            val unknown = JsonObject(n + ("type" to JsonPrimitive("chart_of_the_future")))
            val fallback = n.getValue("fallback").jsonObject
            assertContentEquals(frame(360, 300) { UiNode(fallback, s) }, frame(360, 300) { UiNode(unknown, s) })
        }
    }

    /**
     * 가로 막대(계열 하나)·원·도넛에 제목이 있으면 단위는 제목 줄 오른쪽 끝에 있고 단위만 있는 줄이 없다(LEADER-1161·UX-344):
     * 단위를 빼도 높이가 같다. 제목이 없으면 단위 한 줄이 그대로 남는다(더 높다).
     */
    @Test
    fun unitSitsInTheTitleRow() {
        fun height(n: JsonObject): Int {
            var h = -1
            val s = scope()
            val scene = ImageComposeScene(304, 1200, Density(1f)) {
                MoonletTheme { Box(Modifier.onGloballyPositioned { h = it.size.height }) { UiNode(n, s) } }
            }
            try { scene.render(0); scene.render(16_000_000L) } finally { scene.close() }
            return h
        }
        for (n in listOf(charts[DENSE_FROM + 3], charts[DENSE_FROM + 4], charts[DENSE_FROM + 5], charts[4], charts[2])) {
            val kind = n.getValue("kind").jsonPrimitive.content
            assertTrue("unit" in n && "title" in n, kind)
            assertEquals(height(JsonObject(n - "unit")), height(n), "$kind: 단위가 제목 줄에 있어 높이가 같다")
            val bare = JsonObject(n - "title")
            assertTrue(height(bare) > height(JsonObject(bare - "unit")), "$kind: 제목이 없으면 단위 한 줄이 남는다")
        }
    }

    // ---- 차트 누르기 ----

    private val plotAt = Offset(60f, 120f) // 첫 x 자리(제목·값 줄 아래)

    @Test
    fun tapMovesThePickedValueLongPressAndScrollDoNot() {
        val before = act(line) { }
        assertFalse(before.contentEquals(act(line) { tap(it, plotAt) }), "누르면 값 줄·세로선이 바뀐다")
        assertContentEquals(before, act(line) { tap(it, plotAt, hold = 900) }, "길게 누르면 그대로")
        assertFalse(before.contentEquals(act(line) { it.sendPointerEvent(PointerEventType.Move, plotAt, type = PointerType.Mouse) }), "마우스는 올려도 바뀐다")
        val pie = charts[2]
        assertContentEquals(act(pie) { }, act(pie) { tap(it, plotAt) }, "원은 누르지 않는다")
        val hbar = charts[4]
        assertContentEquals(act(hbar) { }, act(hbar) { tap(it, plotAt) }, "가로 막대는 누르지 않는다")
    }

    @Test
    fun scrollingOverAChartScrolls() {
        val state = ScrollState(0)
        val s = scope()
        val scene = ImageComposeScene(360, 300, Density(1f)) {
            MoonletTheme { Column(Modifier.verticalScroll(state)) { UiNode(line, s); Spacer(Modifier.height(900.dp)) } }
        }
        try {
            scene.render(0)
            scene.sendPointerEvent(PointerEventType.Press, plotAt, type = PointerType.Touch, timeMillis = 0)
            for (i in 1..10) { scene.sendPointerEvent(PointerEventType.Move, plotAt - Offset(0f, i * 10f), type = PointerType.Touch, timeMillis = i * 10L); scene.render(i * 10_000_000L) }
            scene.sendPointerEvent(PointerEventType.Release, plotAt - Offset(0f, 100f), type = PointerType.Touch, timeMillis = 110)
            scene.render(200_000_000L)
        } finally { scene.close() }
        assertTrue(state.value > 40, "차트 위에서 끌면 화면이 밀린다: ${state.value}")
    }

    @Test
    fun longPressOfTheParentStillWorksOverAChart() {
        val ran = mutableListOf<String>()
        val parent = node("""{"type":"column","width":"fill","click":{"type":"copy","text":"short"},"long_click":{"type":"copy","text":"long"},"children":[$line]}""")
        act(parent, scope(ran)) { tap(it, plotAt, hold = 900) }
        assertEquals(listOf("copy:long"), ran)
        ran.clear()
        act(parent, scope(ran)) { tap(it, plotAt) }
        assertEquals(emptyList(), ran, "차트가 받은 짧은 누름은 뒤의 줄을 또 누르지 않는다")
    }

    // ---- 그림 누르기(360dp 폭 — 304 그림이 360/304배) ----

    private val k = 360f / 304f

    @Test
    fun deskIsPressedEvenUnderItsText() {
        val ran = mutableListOf<String>()
        act(room, scope(ran)) { tap(it, Offset(242f, 48f) * k) } // 글 "책상"이 덮은 자리
        assertEquals(listOf("sheet:책상"), ran)
    }

    @Test
    fun otherPlacesDoNothing() {
        val ran = mutableListOf<String>()
        act(room, scope(ran)) { tap(it, Offset(83f, 41f) * k) }
        assertEquals(emptyList(), ran)
    }

    /** 그림 아래 "누르기: 책상" 줄의 이름을 눌러도 같은 일을 한다. */
    @Test
    fun nameBelowDoesTheSame() {
        val ran = mutableListOf<String>()
        act(room, scope(ran)) { tap(it, Offset(58f, 195f * k + 4f + 16f)) }
        assertEquals(listOf("sheet:책상"), ran)
    }

    @Test
    fun smallNeighborsAndOverlapsPickTheRightOne() {
        fun dot(cx: Int, r: Int, name: String) = """{"op":"circle","cx":$cx,"cy":50,"r":$r,"fill":"chart_1","label":"$name","click":{"type":"copy","text":"$name"}}"""
        val n = node("""{"type":"canvas","size":[360,120],"desc":"d","face":"bg","draw":[${dot(40, 3, "a")},${dot(54, 3, "b")},${dot(200, 40, "big")},${dot(200, 12, "in")}]}""")
        fun at(x: Float, y: Float): List<String> { val ran = mutableListOf<String>(); act(n, scope(ran)) { tap(it, Offset(x, y)) }; return ran }
        assertEquals(listOf("copy:a"), at(40f, 50f)); assertEquals(listOf("copy:b"), at(54f, 50f))
        assertEquals(listOf("copy:a"), at(44f, 62f)); assertEquals(listOf("copy:b"), at(50f, 62f))
        assertEquals(listOf("copy:in"), at(200f, 50f)); assertEquals(listOf("copy:big"), at(200f, 80f))
    }

    // ---- 도우미 ----

    private fun node(json: String): JsonObject = Json.parseToJsonElement(json).jsonObject

    private fun frame(w: Int, h: Int, content: @Composable () -> Unit): ByteArray {
        val scene = ImageComposeScene(w, h, Density(1f)) { MoonletTheme { Box { content() } } }
        return try { scene.render(0); scene.render(16_000_000L).peek() } finally { scene.close() }
    }

    private fun Image.peek(): ByteArray = encodeToData(EncodedImageFormat.PNG)!!.bytes

    private fun act(n: JsonObject, s: RenderScope = scope(), act: (ImageComposeScene) -> Unit): ByteArray {
        val scene = ImageComposeScene(360, 640, Density(1f)) { MoonletTheme { UiNode(n, s) } }
        return try {
            scene.render(0)
            scene.render(16_000_000L)
            act(scene)
            scene.render(1_500_000_000L)
            scene.render(2_500_000_000L).peek()
        } finally { scene.close() }
    }

    private fun tap(scene: ImageComposeScene, at: Offset, hold: Long = 40) {
        scene.sendPointerEvent(PointerEventType.Press, at, type = PointerType.Touch, timeMillis = 100)
        var t = 0L
        while (t < hold) { t += 16; scene.render((100 + t) * 1_000_000L) }
        if (hold > 400) Thread.sleep(hold)
        scene.render((130 + t) * 1_000_000L)
        scene.sendPointerEvent(PointerEventType.Release, at, type = PointerType.Touch, timeMillis = 100 + hold)
    }

    @Test
    fun fixtureIsTheServerOne() {
        assertEquals(listOf("line", "bar", "pie", "bar", "hbar", "area", "donut", "line", "line", "line", "area", "bar", "hbar", "pie", "donut", "pie"), charts.map { it.getValue("kind").jsonPrimitive.content })
        assertEquals(14, (room.getValue("draw") as JsonArray).size)
        assertTrue(room.pressableFigure && !line.pressableFigure)
    }
}
