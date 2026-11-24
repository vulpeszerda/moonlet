package com.stellaforge.moonlet.ui.files

import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 이름 바꾸기 창(UX-312 5절): 입력칸 처음 값은 풀린 이름. "확인"만 rename을 부르고, "취소"는 부르지 않는다. */
@OptIn(ExperimentalComposeUiApi::class)
class RenameDialogTest {
    private val raw = "%EB%82%A8%ED%8E%B8%EC%9D%84+%EC%9C%84%ED%95%B4.txt"

    /** 창을 띄운 채 화면을 촘촘히 눌러, 누를 때마다 (닫힘 횟수, 부른 새 이름들)을 모은다. */
    private fun pressAll(name: String): List<Pair<Int, List<String>>> {
        var closed = 0
        val renamed = mutableListOf<String>()
        val presses = mutableListOf<Pair<Int, List<String>>>()
        val scene = ImageComposeScene(360, 400, Density(1f)) {
            MoonletTheme { RenameDialog(name, onClose = { closed++ }) { renamed += it } }
        }
        try {
            var t = 0L
            scene.render(0)
            scene.render(500_000_000L)
            for (y in 4..396 step 12) for (x in 4..356 step 16) {
                t += 1_000
                closed = 0
                renamed.clear()
                val at = Offset(x.toFloat(), y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000L)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 80) * 1_000_000L)
                presses += closed to renamed.toList()
            }
        } finally {
            scene.close()
        }
        return presses
    }

    @Test
    fun okSavesDecodedNameAndCancelDoesNothing() {
        val p = pressAll(raw)
        val ok = p.filter { it.second.isNotEmpty() }
        assertTrue(ok.isNotEmpty(), "\"확인\"을 못 눌렀다")
        // 고치지 않고 확인 = 입력칸 처음 값이 풀린 이름
        ok.forEach { assertEquals(listOf("남편을 위해.txt"), it.second) }
        // 닫히기만 하고 rename은 없는 누르기(취소)가 있다
        assertTrue(p.any { it.first == 1 && it.second.isEmpty() }, "\"취소\"를 못 눌렀다")
    }

    @Test
    fun plainNameUnchangedNeverRenames() {
        val p = pressAll("메모.txt")
        assertTrue(p.any { it.first == 1 }, "창을 못 눌렀다")
        assertTrue(p.all { it.second.isEmpty() })
    }
}
