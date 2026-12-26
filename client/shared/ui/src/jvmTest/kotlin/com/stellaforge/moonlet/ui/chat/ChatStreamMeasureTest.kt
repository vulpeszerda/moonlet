package com.stellaforge.moonlet.ui.chat

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.chat.DocBlock
import com.stellaforge.moonlet.core.chat.TextRun
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.io.File
import java.lang.management.ManagementFactory
import kotlin.test.Test

/**
 * 답 흘려 보이기(streamed + DocView)의 프레임 시간·할당을 짧은/긴 답으로 잰다(#602). 시간은 기기마다 달라 판정하지 않고
 * build/griffin-live/stream-measure.txt에 남긴다(PR 전후 비교용).
 *
 * 평소 묶음에서는 짧게(라운드 1·2장) 그려 긴 답을 흘려 그려도 안 깨지는지만 본다 — 제대로 재면 혼자 30초가 넘는다(LEADER-1479).
 * 잴 때: `MOONLET_MEASURE=1 ./gradlew :shared:ui:jvmTest --tests '*ChatStreamMeasureTest'`.
 */
class ChatStreamMeasureTest {
    private val out = File("build/griffin-live").apply { mkdirs() }
    private val full = System.getenv("MOONLET_MEASURE") != null
    private val warmup = if (full) 3 else 0
    private val rounds = if (full) 5 else 1
    private val framesPerRound = if (full) 57 else 2 // 57 = 900ms ÷ 16ms

    @Test
    fun measureShortAndLongAnswers() {
        val lines = listOf(measure("short", 1), measure("long", 40))
        File(out, "stream-measure.txt").writeText(lines.joinToString("\n") + "\n")
        println(lines.joinToString("\n"))
    }

    /** [sections]개 묶음(제목 · 문단 둘 · 목록 셋 · 코드 · 표) 답에 문단 하나씩 덧붙이며 흘려 보이는 프레임을 잰다. */
    private fun measure(name: String, sections: Int): String {
        val base = longDoc(sections)
        var live by mutableStateOf(base)
        val scene = ImageComposeScene(720, 1280, Density(2f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) { DocView(streamed(live), {}, { _, _ -> }) }
        }
        val threads = ManagementFactory.getThreadMXBean() as com.sun.management.ThreadMXBean
        val frames = mutableListOf<Long>()
        var bytes = 0L
        try {
            var t = 0L
            scene.render(t)
            repeat(warmup + rounds) { round ->
                live = live + DocBlock(gap = "md", runs = listOf(TextRun("이어 쓴 문단 $round. ".repeat(12))))
                repeat(framesPerRound) {
                    t += FRAME
                    val a = threads.currentThreadAllocatedBytes
                    val s = System.nanoTime()
                    scene.render(t)
                    if (round >= warmup) {
                        frames += System.nanoTime() - s
                        bytes += threads.currentThreadAllocatedBytes - a
                    }
                }
            }
        } finally {
            scene.close()
        }
        val sorted = frames.sorted()
        fun ms(ns: Long) = "%.2f".format(ns / 1e6)
        return "$name blocks=${live.size} chars=${live.chars()} frames=${frames.size} " +
            "p50=${ms(sorted[sorted.size / 2])}ms p90=${ms(sorted[sorted.size * 9 / 10])}ms alloc/frame=${bytes / frames.size / 1024}KB"
    }

    private fun longDoc(sections: Int): List<DocBlock> = (1..sections).flatMap { i ->
        val p = "그리핀이 답을 쓰는 동안 글자가 흘러나오는 문단 $i 이에요. **굵게**와 링크가 섞일 수 있어요. "
        listOf(
            DocBlock(t = "h", level = 2, gap = "xl", runs = listOf(TextRun("묶음 $i"))),
            DocBlock(gap = "md", runs = listOf(TextRun(p.repeat(3)), TextRun("굵은 말", bold = true), TextRun(" 링크", url = "https://example.com/$i"))),
            DocBlock(gap = "md", runs = listOf(TextRun(p.repeat(2)), TextRun("code()", code = true))),
            DocBlock(t = "li", marker = "•", level = 0, gap = "sm", runs = listOf(TextRun("목록 하나 $i"))),
            DocBlock(t = "li", marker = "•", level = 0, gap = "sm", runs = listOf(TextRun("목록 둘 $i"))),
            DocBlock(t = "li", marker = "•", level = 0, gap = "sm", runs = listOf(TextRun("목록 셋 $i"))),
            DocBlock(t = "code", gap = "md", text = (1..12).joinToString("\n") { "val x$it = listOf($i, $it).sum() // 줄 $it" }, copy = "code $i"),
            DocBlock(t = "table", gap = "md", head = listOf(listOf(TextRun("이름")), listOf(TextRun("값"))),
                rows = (1..4).map { r -> listOf(listOf(TextRun("행 $r")), listOf(TextRun("값 $i-$r"))) }),
        )
    }

    private companion object {
        const val FRAME = 16_000_000L
    }
}
