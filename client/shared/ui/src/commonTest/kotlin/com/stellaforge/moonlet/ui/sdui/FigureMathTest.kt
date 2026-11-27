package com.stellaforge.moonlet.ui.sdui

import androidx.compose.material3.Typography
import androidx.compose.ui.geometry.Offset
import com.stellaforge.moonlet.ui.components.ChartKind
import com.stellaforge.moonlet.ui.components.DrawItem
import com.stellaforge.moonlet.ui.components.DrawShape
import com.stellaforge.moonlet.ui.components.barSizes
import com.stellaforge.moonlet.ui.components.chartNumber
import com.stellaforge.moonlet.ui.components.chartPercents
import com.stellaforge.moonlet.ui.components.chartShort
import com.stellaforge.moonlet.ui.components.chartTickLabels
import com.stellaforge.moonlet.ui.components.chartTicks
import com.stellaforge.moonlet.ui.components.hitOf
import com.stellaforge.moonlet.ui.components.linePieces
import com.stellaforge.moonlet.ui.components.plotTicks
import com.stellaforge.moonlet.ui.components.runsOf
import com.stellaforge.moonlet.ui.components.xLabelPlan
import com.stellaforge.moonlet.ui.components.xLabelRoom
import com.stellaforge.moonlet.ui.theme.LightMoonletColors
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject

/** 차트·그림 노드의 계산과 읽기(LEADER-1092·UX-317) — 무엇이 와도 멈추지 않는다. */
class FigureMathTest {
    private val c = LightMoonletColors
    private val type = Typography()

    private fun node(json: String): JsonObject = Json { isLenient = true; allowSpecialFloatingPointValues = true }.parseToJsonElement(json).jsonObject

    @Test
    fun numbers() {
        assertEquals(listOf("0", "1,234,567", "-0.5", "312", "0.004", "9,004.5"), listOf(0.0, 1234567.0, -0.5, 312.0, 0.004, 9004.5).map { chartNumber(it) })
        assertEquals(listOf("9,999", "1만", "1.25만", "-3만", "1억", "12.5억"), listOf(9999.0, 10000.0, 12500.0, -30000.0, 1e8, 1.25e9).map { chartShort(it) })
        assertEquals("0", chartNumber(-0.0000001))
        assertEquals(listOf("42%", "0%", "58%"), chartPercents(listOf(63.0, 0.0, 87.0)))
        assertEquals(listOf("100%"), chartPercents(listOf(5.0)))
        assertEquals(listOf("0%", "0%"), chartPercents(listOf(0.0, 0.0)))
    }

    /** 원·도넛 % 합은 늘 100(LEADER-1161 — 집주인 폰에서 101%·99%), 따로 반올림한 값과 1 넘게 다르지 않다. */
    @Test
    fun percentsAddUpTo100() {
        fun ints(p: List<String>) = p.map { if (it == "1% 미만") 0 else it.removeSuffix("%").toInt() }
        assertEquals(listOf("58%", "30%", "3%", "3%", "2%", "4%"), chartPercents(listOf(553.0, 289.0, 29.0, 25.0, 16.0, 35.0)))
        assertEquals(listOf("55%", "23%", "7%", "5%", "3%", "7%"), chartPercents(listOf(2008.0, 830.0, 253.0, 162.0, 120.0, 258.0)))
        assertEquals(listOf("99%", "1%", "1% 미만"), chartPercents(listOf(990.0, 7.0, 3.0)))
        assertEquals(listOf("34%", "33%", "33%"), chartPercents(listOf(1.0, 1.0, 1.0))) // 나머지가 같으면 앞 조각 먼저
        val rnd = kotlin.random.Random(1161)
        repeat(3000) {
            val v = List(rnd.nextInt(1, 7)) { if (rnd.nextInt(5) == 0) 0.0 else rnd.nextDouble(0.01, 5000.0) }
            val p = chartPercents(v)
            if (v.sum() > 0) assertEquals(100, ints(p).sum(), "$v → $p")
            v.forEachIndexed { i, x ->
                val alone = (x / v.sum() * 100).let { if (it.isFinite()) kotlin.math.round(it).toInt() else 0 }
                assertTrue(kotlin.math.abs(ints(p)[i] - alone) <= 1, "$v → $p")
                if (x == 0.0) assertEquals("0%", p[i])
            }
        }
    }

    /**
     * 집주인 폰에서 문제가 된 두 모양(LEADER-1161): 점 59개 "24일 23시"(약 52dp)·점 24개 "0시"~"23시"(굵은 "23시" 약 22dp).
     * 처음·마지막이 보이고, 4dp 넘게 떨어지고, 간격이 고르고(이웃 번호 차이가 많아야 1 다름), 그림 폭/3보다 짧은 이름은 안 준다.
     */
    @Test
    fun denseXLabelsAreEvenAndWhole() {
        val left = 34f
        val shapes = listOf(List(59) { 52f }, List(24) { h -> if (h == 23) 22f else if (h < 10) 16f else 20f })
        for (width in listOf(304f, 360f)) for (widths in shapes) {
            val n = widths.size
            val plot = width - left
            assertTrue(widths.all { it <= xLabelRoom(plot, 4f) }, "이름이 줄지 않는다: $width")
            val plan = xLabelPlan(left, width, plot / n, widths, n - 1, 4f)
            val shown = plan.keys.sorted()
            assertTrue(0 in plan && n - 1 in plan, "$width $shown")
            assertTrue(shown.size >= 4, "이름 4개 이상: $width $shown")
            val spans = shown.map { plan.getValue(it) to plan.getValue(it) + widths[it] }
            assertTrue(spans.zipWithNext().all { (a, b) -> a.second + 4f <= b.first + 0.01f }, "4dp 틈: $width $spans")
            val steps = shown.zipWithNext { a, b -> b - a }
            assertTrue(steps.max() - steps.min() <= 1, "고른 간격: $width $shown")
        }
        // 24개·304dp: 명세 계산 0·3·7·10·13·16·20·23 — "21시" 자리에 큰 틈이 없다
        assertEquals(listOf(0, 3, 7, 10, 13, 16, 20, 23), xLabelPlan(left, 304f, 270f / 24, shapes[1], 23, 4f).keys.sorted())
        // 고른 것이 가운데면 그와 겹치는 가운데 이름만 숨기고 처음·마지막은 남는다
        val mid = xLabelPlan(left, 304f, 270f / 59, shapes[0], 20, 4f)
        assertTrue(0 in mid && 58 in mid && 20 in mid, "${mid.keys}")
    }

    @Test
    fun ticksAreRoundAndThreeToFive() {
        assertEquals(listOf(0.0, 10.0, 20.0, 30.0, 40.0), chartTicks(17.0, 34.0, zero = true))
        assertEquals(listOf(0.0, 100.0, 200.0, 300.0, 400.0), chartTicks(48.0, 330.0, zero = false))
        assertEquals(listOf(-20.0, -10.0, 0.0, 10.0, 20.0), chartTicks(-12.0, 20.0, zero = true))
        val cases = listOf(0.0 to 0.0, 7.0 to 7.0, -3.0 to -3.0, 1e12 to 1e12, -1e12 to 1e12, 0.0 to 1e-12, 1e-5 to 2e-5, 1e12 - 1 to 1e12, 4.9e-324 to 1e-300,
            0.1 to 0.3, 99.0 to 101.0, 1.0 to 1e12)
        for ((a, b) in cases) for (zero in listOf(true, false)) {
            val t = chartTicks(a, b, zero)
            assertTrue(t.size in 3..5, "$a..$b zero=$zero → $t")
            assertTrue(t.all { it.isFinite() } && t.zipWithNext().all { (x, y) -> y > x }, "$t")
            assertTrue(t.first() <= a + 1e-6 * kotlin.math.abs(a) && t.last() >= b - 1e-6 * kotlin.math.abs(b) || b < 1e-9, "$a..$b → $t")
            assertEquals(t.size, chartTickLabels(t).size)
        }
        assertEquals(listOf("0", "0.005", "0.01"), chartTickLabels(listOf(0.0, 0.005, 0.01)))
        for (i in 1..2000) { // 여러 크기 — 늘 3~5개
            val hi = i * 1.37
            assertTrue(chartTicks(0.0, hi, true).size in 3..5 && chartTicks(hi, hi * 1.9, false).size in 3..5, "$hi")
        }
    }

    @Test
    fun xLabelsNeverOverlapAndKeepFirstLastPicked() {
        for (n in listOf(1, 2, 3, 6, 12, 30, 60)) for (width in listOf(240f, 304f, 360f, 560f)) for (w in listOf(8f, 30f, 60f)) for (picked in 0 until n) {
            val left = 34f
            val slot = (width - left) / n
            val widths = List(n) { if (n == 1) w else minOf(w, (width - left) / 3 - 4f) }
            val plan = xLabelPlan(left, width, slot, widths, picked, 4f)
            assertTrue(0 in plan && n - 1 in plan && picked in plan, "n=$n w=$width picked=$picked")
            val spans = plan.map { (i, x) -> x to x + widths[i] }.sortedBy { it.first }
            if (n > 2 || w < slot) assertTrue(spans.zipWithNext().all { (a, b) -> a.second <= b.first + 0.01f }, "겹침 n=$n w=$width $spans")
            assertTrue(spans.first().first >= left && spans.last().second <= width + 0.01f)
        }
        assertTrue(xLabelPlan(0f, 0f, 0f, listOf(1f), 0, 4f).isEmpty())
    }

    @Test
    fun barsFitTheirSlotDownTo240() {
        for (slot in listOf(60f, 34f, 17f, 15f)) for (n in 1..6) {
            val (w, g) = barSizes(slot, n)
            assertTrue(w in 2f..24f && g in 0f..2f)
            assertTrue(w * n + g * (n - 1) <= slot + 0.01f, "칸 $slot 계열 $n → $w $g")
        }
    }

    @Test
    fun gridLeavesRoomForText() {
        assertEquals(listOf(0f to 10f, 20f to 50f), linePieces(0f, 50f, listOf(10f..20f)))
        assertEquals(listOf(15f to 50f), linePieces(0f, 50f, listOf(0f..15f, 5f..8f)))
        assertEquals(listOf(0f to 50f), linePieces(0f, 50f, emptyList()))
        assertEquals(listOf(listOf(0, 1), listOf(3)), runsOf(listOf(1.0, 2.0, null, 4.0)))
    }

    // ---- 앱은 서버를 믿지 않는다 ----

    @Test
    fun chartReadingNeverThrows() {
        for (bad in listOf("{}", """{"kind":"radar"}""", """{"kind":7}""", """{"kind":"line"}""", """{"kind":"line","labels":"a","series":[]}""",
            """{"kind":"line","labels":[],"series":{}}""")) assertNull(chartData(node(bad), c), bad)
        for (empty in listOf("""{"kind":"line","labels":[],"series":[]}""", """{"kind":"pie","labels":[],"series":[]}""", """{"kind":"pie","labels":["a"],"series":[{"values":[0]}]}""",
            """{"kind":"bar","labels":["a"],"series":[{"values":[null]}]}""", """{"kind":"line","labels":["a"],"series":[{}]}""",
            """{"kind":"donut","labels":["a"],"series":[{"values":[-5]}]}""")) {
            val d = assertNotNull(chartData(node(empty), c), empty)
            assertTrue(d.isEmpty, empty)
        }
        val d = assertNotNull(chartData(node("""{"kind":"line","labels":["a","b","c","d","e","f"],"series":[{"values":[1,"2",NaN,1e999,-1e13,[]]},7]}"""), c))
        assertEquals(listOf(1.0, null, null, null, null, null), d.series.single().values)
        val long = (1..80).joinToString(",")
        assertEquals(60, assertNotNull(chartData(node("""{"kind":"line","labels":[$long],"series":[{"values":[$long]}]}"""), c)).labels.size)
        val bars = assertNotNull(chartData(node("""{"kind":"bar","labels":[$long],"series":[{"values":[$long]}]}"""), c))
        assertEquals(12, bars.labels.size); assertEquals(80.0, bars.series[0].values.last())
        val pie = assertNotNull(chartData(node("""{"kind":"pie","labels":[$long],"series":[{"values":[$long]}]}"""), c))
        assertEquals(6, pie.labels.size); assertEquals("기타", pie.labels.last()); assertEquals((1..80).sum().toDouble(), pie.series[0].values.sumOf { it!! })
        val many = (1..9).joinToString(",") { """{"name":"$it","values":[1]}""" }
        assertEquals(6, assertNotNull(chartData(node("""{"kind":"bar","labels":["a"],"series":[$many]}"""), c)).series.size)
        assertEquals(listOf(0.0, 20.0, 40.0, 60.0), plotTicks(assertNotNull(chartData(node("""{"kind":"bar","stacked":true,"labels":["a"],"series":[{"name":"x","values":[30]},{"name":"y","values":[30]}]}"""), c))))
        // 색: 정해진 이름만. accent·hex는 순서 색으로
        val colored = assertNotNull(chartData(node("""{"kind":"line","labels":["a"],"series":[{"name":"x","values":[1],"color":"accent"},{"name":"y","values":[1],"color":"danger"}]}"""), c))
        assertEquals(listOf(c.chart[0], c.danger), colored.series.map { it.color })
        // 렌더러 41: info(주식 내림 선 파랑, UP-346)
        val down = assertNotNull(chartData(node("""{"kind":"line","labels":["a"],"series":[{"values":[1],"color":"info"}]}"""), c))
        assertEquals(listOf(c.info), down.series.map { it.color })
        assertEquals(ChartKind.entries.size, ChartKind.entries.mapNotNull { ChartKind.of(it.name.lowercase()) }.size)
    }

    @Test
    fun drawingReadingNeverThrows() {
        for (bad in listOf("{}", """{"size":[0,1]}""", """{"size":["1",2]}""", """{"size":[1000,10]}""", """{"size":[1,2,3]}""", """{"size":7}"""))
            assertNull(drawingData(node("""{"draw":[]}""").let { JsonObject(it + node(bad)) }, c, type), bad)
        val ops = listOf("""{"op":"spline"}""", """{"op":5}""", """{"op":"rect","x":1}""", """{"op":"rect","x":"1","y":1,"w":1,"h":1}""", """{"op":"circle","cx":1,"cy":1,"r":0}""",
            """{"op":"circle","cx":1001,"cy":1,"r":1}""", """{"op":"circle","cx":NaN,"cy":1,"r":1}""", """{"op":"circle","cx":1e400,"cy":1,"r":1}""", """{"op":"poly","points":[[1,2]]}""",
            """{"op":"poly","points":[[1,2],[3]]}""", """{"op":"poly","points":"x"}""", """{"op":"path","d":"M0 0 L1 1"}""", """{"op":"path","cmds":[["L",1,1],["L",2,2]]}""",
            """{"op":"path","cmds":[["M",1],["L",2,2]]}""", """{"op":"path","cmds":[["M",1,1],["A",2,2]]}""", """{"op":"path","cmds":[[],[]]}""", """{"op":"text","x":1,"y":1}""",
            """{"op":"arc","cx":1,"cy":1,"r":1,"from":5,"to":5}""", "7", "null", "[]")
        for (op in ops) assertEquals(0, assertNotNull(drawingData(node("""{"size":[100,100],"desc":"d","draw":[$op]}"""), c, type), op).items.size, op)
        fun count(op: String, n: Int) = assertNotNull(drawingData(node("""{"size":[100,100],"desc":"d","draw":[${List(n) { op }.joinToString(",")}]}"""), c, type))
        assertEquals(150, count("""{"op":"circle","cx":1,"cy":1,"r":1}""", 200).items.size)
        assertEquals(40, count("""{"op":"text","x":1,"y":1,"text":"a"}""", 60).items.size)
        assertEquals(12, count("""{"op":"circle","cx":1,"cy":1,"r":1,"label":"a","click":{"type":"copy","text":"x"}}""", 20).commands.size)
        val path = (1..400).joinToString(",") { """["L",$it,1]""" }
        assertEquals(1, count("""{"op":"path","cmds":[["M",0,0],$path]}""", 2).items.size)
        assertEquals(0, count("""{"op":"circle","cx":1,"cy":1,"r":1,"click":{"type":"copy","text":"x"}}""", 1).commands.size) // 이름이 없으면 누르지 않는다
        assertEquals(0, count("""{"op":"line","x1":1,"y1":1,"x2":5,"y2":5,"label":"a","click":{"type":"copy","text":"x"}}""", 1).commands.size)
        // paper = 놓인 면, 모르는 색은 글자 색 선
        val d = assertNotNull(drawingData(node("""{"size":[10,10],"desc":"d","face":"bg","draw":[{"op":"rect","x":1,"y":1,"w":2,"h":2,"fill":"paper"},{"op":"rect","x":1,"y":1,"w":2,"h":2,"fill":"#f00","stroke":"accent"}]}"""), c, type))
        assertEquals(c.bg, d.items[0].fill); assertEquals(c.text, d.items[1].stroke); assertNull(d.items[1].fill)
        // 호: 350 → 10은 시계 방향 20도, 0 → 360은 한 바퀴
        val arcs = assertNotNull(drawingData(node("""{"size":[10,10],"desc":"d","draw":[{"op":"arc","cx":5,"cy":5,"r":2,"from":350,"to":10},{"op":"arc","cx":5,"cy":5,"r":2,"from":0,"to":360}]}"""), c, type))
        assertEquals(listOf(20f, 360f), arcs.items.map { (it.shape as DrawShape.Arc).sweep })
    }

    // ---- 누르기 ----

    private fun item(s: DrawShape, n: Int) = DrawItem(s, label = "$n", press = n)
    private fun hit(targets: List<DrawItem>, x: Float, y: Float, k: Float = 1f) = hitOf(targets, Offset(x, y), k, 1f)?.press

    @Test
    fun overlappingShapesPickTheLaterOne() {
        val t = listOf(item(DrawShape.Box(0f, 0f, 100f, 100f, 0f), 0), item(DrawShape.Circle(50f, 50f, 20f), 1))
        assertEquals(1, hit(t, 50f, 50f))
        assertEquals(0, hit(t, 5f, 5f))
        assertEquals(1, hit(t, 100f, 100f, k = 2f)) // 화면에 맞춰 늘린 그림
    }

    @Test
    fun smallNeighborsPickTheNearestCenter() {
        val t = listOf(item(DrawShape.Circle(50f, 50f, 4f), 0), item(DrawShape.Circle(62f, 50f, 4f), 1))
        assertEquals(0, hit(t, 50f, 50f)); assertEquals(1, hit(t, 62f, 50f))
        assertEquals(0, hit(t, 55f, 60f)); assertEquals(1, hit(t, 57f, 60f))
        assertEquals(1, hit(t, 56f, 60f)) // 같으면 나중 것
        assertNull(hit(t, 62f, 90f)) // 48dp 밖
        assertNull(hit(emptyList(), 1f, 1f)); assertNull(hitOf(t, Offset(50f, 50f), 0f, 1f))
    }

    @Test
    fun curvesAndSectorsContainTheirInside() {
        val tri = DrawShape.Poly(listOf(Offset(0f, 0f), Offset(200f, 0f), Offset(0f, 200f)), close = true)
        val far = DrawShape.Box(400f, 400f, 100f, 100f, 0f)
        assertEquals(0, hit(listOf(item(tri, 0), item(far, 1)), 40f, 40f))
        // 부채꼴: 0(12시) → 90(3시)
        val pie = DrawShape.Arc(100f, 100f, 100f, 0f, 90f, pie = true)
        assertTrue(com.stellaforge.moonlet.ui.components.contains(pie, Offset(140f, 60f)))
        assertTrue(!com.stellaforge.moonlet.ui.components.contains(pie, Offset(60f, 60f)))
        val d = assertNotNull(drawingData(node("""{"size":[100,100],"desc":"d","draw":[{"op":"path","cmds":[["M",0,0],["L",90,0],["Q",90,90,0,90],["Z"]],"label":"a","click":{"type":"copy","text":"x"}}]}"""), c, type))
        assertEquals(0, hit(d.items, 30f, 60f))
    }
}
