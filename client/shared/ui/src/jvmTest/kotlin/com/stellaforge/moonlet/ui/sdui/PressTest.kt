package com.stellaforge.moonlet.ui.sdui

import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.Job
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals

/**
 * 누른 자리 로딩·따닥 막기(LEADER-502): 처리 중이면 다시 눌러도 한 번만, 끝나면 다시 누를 수 있다.
 * 처리 중에는 누른 자리 모양이 바뀐다(버튼 = 아이콘 자리 로딩 원, 줄 = 흐리게 덮고 가운데 로딩 원).
 */
@OptIn(ExperimentalComposeUiApi::class)
class PressTest {
    // 서버 tf.py _choice_row(tf 티켓 답하기 칸 선택지 줄) — 화면 스냅샷 tf-ticket.json의 첫 줄 그대로
    private val choiceRow = node(
        """
        {"type": "column", "spacing": "xs", "bg": "surface", "radius": "md", "padding": "md", "width": "fill", "border": "accent",
         "click": {"type": "call", "name": "answer", "args": {"choice": "A: 작게 (추천)"}},
         "children": [
           {"type": "row", "spacing": "xs", "wrap": true, "children": [
             {"type": "text", "text": "A: 작게", "style": "title_small", "font_weight": "semibold"},
             {"type": "text", "text": "· 추천", "style": "title_small", "font_weight": "semibold", "color": "accent"}]},
           {"type": "text", "text": "바뀐 항목만 알림 · 이번 주 안", "style": "body_small", "color": "on_surface_variant"}]}
        """,
    )

    // 서버 cc.py 그리핀 질문 카드의 [보내기](call answer)
    private val sendButton = node(
        """{"type": "button", "label": "보내기", "action": {"type": "call", "name": "answer", "args": {"ask": "a1", "choice": "보내기"}}}""",
    )

    @Test
    fun buttonRunsOnceWhileBusyAndShowsLoadingInPlace() = assertPress(sendButton, Offset(40f, 20f), "button")

    @Test
    fun choiceRowRunsOnceWhileBusyAndShowsLoadingInPlace() = assertPress(choiceRow, Offset(40f, 20f), "choice")

    @Test
    fun doubleTapWithoutScreenModelRunsOnce() {
        // 시험·시트처럼 press가 없어도 따닥은 막는다
        val ran = mutableListOf<String>()
        val scope = RenderScope("https://m.example", mutableStateMapOf(), onCommands = { ran += "run" }, onEdit = { _, _ -> })
        scene(choiceRow, scope) { s ->
            tap(s, Offset(40f, 20f))
            tap(s, Offset(40f, 20f))
            assertEquals(listOf("run"), ran)
            Thread.sleep(PRESS_COOLDOWN.inWholeMilliseconds)
            tap(s, Offset(40f, 20f))
            assertEquals(listOf("run", "run"), ran, "조금 뒤에는 다시 누를 수 있다")
        }
    }

    private fun assertPress(node: JsonObject, at: Offset, name: String) {
        val jobs = mutableListOf<Job>()
        val scope = RenderScope(
            "https://m.example", mutableStateMapOf(),
            onCommands = { error("누른 자리는 press로 실행한다") }, onEdit = { _, _ -> },
            press = { Job().also { jobs += it } },
        )
        scene(node, scope) { s ->
            s.sendPointerEvent(PointerEventType.Move, at)  // 올려 둔 모양(hover)끼리 비교한다
            repeat(40) { clock += 16_000_000L; s.render(clock) }
            val idle = pixels(s)
            tap(s, at)
            val busy = pixels(s)
            snapshot(s, name)
            assertNotEquals(idle, busy, "처리 중이면 누른 자리에 로딩이 보인다")
            Thread.sleep(PRESS_COOLDOWN.inWholeMilliseconds)
            tap(s, at)
            tap(s, at)
            assertEquals(1, jobs.size, "처리 중에는 다시 눌러도 한 번만")
            jobs.single().cancel()  // 끝남(성공·실패 모두 일이 끝난다) → 다시 누를 수 있다
            frames(s)
            Thread.sleep(PRESS_COOLDOWN.inWholeMilliseconds)
            tap(s, at)
            assertEquals(2, jobs.size, "끝난 뒤에는 다시 누를 수 있다")
        }
    }

    private fun node(json: String): JsonObject = Json.parseToJsonElement(json).jsonObject

    private var clock = 0L

    private fun scene(node: JsonObject, scope: RenderScope, body: (ImageComposeScene) -> Unit) {
        val s = ImageComposeScene(360, 120, Density(1f)) { MoonletTheme { UiNode(node, scope) } }
        try {
            frames(s)
            body(s)
        } finally {
            s.close()
        }
    }

    private fun frames(s: ImageComposeScene) {
        repeat(3) { clock += 16_000_000L; s.render(clock) }
    }

    private fun tap(s: ImageComposeScene, at: Offset) {
        s.sendPointerEvent(PointerEventType.Move, at)
        s.sendPointerEvent(PointerEventType.Press, at)
        s.sendPointerEvent(PointerEventType.Release, at)
        frames(s)
        // 누름 물결(ripple)이 사라질 때까지
        repeat(40) { clock += 16_000_000L; s.render(clock) }
    }

    /** 로딩 원은 돌므로 같은 시각으로 맞춰 그린다(돌기 시작 각도는 같다). */
    private fun pixels(s: ImageComposeScene): List<Int> {
        val img = s.render(clock)
        val bmp = org.jetbrains.skia.Bitmap.makeFromImage(img)
        return (0 until bmp.height step 2).flatMap { y -> (0 until bmp.width step 2).map { x -> bmp.getColor(x, y) } }
    }

    /** MOONLET_PRESS_SNAPSHOT_DIR가 있으면 처리 중 모양을 PNG로 남긴다(사람·DV가 눈으로 보려고). */
    private fun snapshot(s: ImageComposeScene, name: String) {
        val dir = System.getenv("MOONLET_PRESS_SNAPSHOT_DIR") ?: return
        val png = s.render(clock).encodeToData(EncodedImageFormat.PNG) ?: return
        File(dir).mkdirs()
        File(dir, "press-$name.png").writeBytes(png.bytes)
    }
}
