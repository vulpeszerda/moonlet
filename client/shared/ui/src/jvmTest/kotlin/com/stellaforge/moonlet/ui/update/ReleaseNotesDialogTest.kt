package com.stellaforge.moonlet.ui.update

import androidx.compose.material3.Surface
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.core.update.ReleaseNote
import com.stellaforge.moonlet.core.update.ReleaseNotes
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull

/** 업데이트 뒤 팝업(LEADER-1159, 안 A): 부제 · 폭(360dp 폰 312dp, 넓은 창 최대 400dp) · 두 버튼이 각자 할 일을 부르는지. */
class ReleaseNotesDialogTest {
    private fun note(code: Int) = ReleaseNote(code, "0.1.$code", "11월 27일", "변경 $code")

    @Test
    fun subtitleShowsRangeOnlyWhenSkipped() {
        assertEquals("0.1.118 → 0.1.122 · 바뀐 점 4개", releaseNotesSubtitle(ReleaseNotes("0.1.118", (122 downTo 119).map(::note))))
        assertEquals("0.1.122 · 바뀐 점 1개", releaseNotesSubtitle(ReleaseNotes("0.1.121", listOf(note(122)))))
        assertEquals("0.1.122 · 바뀐 점 2개", releaseNotesSubtitle(ReleaseNotes(null, listOf(note(122), note(121)))))
    }

    @Test
    fun widthFollowsSpecOnPhoneAndDesktop() {
        assertEquals(312f, place(360).bounds.getValue(NotesCardTag).width / 2f)
        assertEquals(400f, place(1200).bounds.getValue(NotesCardTag).width / 2f)
    }

    @Test
    fun buttonsCallTheirActions() {
        for ((tag, expected) in listOf(NotesOkTag to "dismiss", NotesHistoryTag to "history")) {
            val calls = mutableListOf<String>()
            place(360, calls) { scene, bounds ->
                val at = assertNotNull(bounds[tag], tag).center
                scene.sendPointerEvent(PointerEventType.Press, at)
                scene.sendPointerEvent(PointerEventType.Release, at)
                scene.render(100_000_000L)
            }
            assertEquals(listOf(expected), calls, tag)
        }
    }

    private class Placed(val bounds: Map<String, Rect>)

    @OptIn(ExperimentalComposeUiApi::class)
    private fun place(widthDp: Int, calls: MutableList<String> = mutableListOf(), act: ((ImageComposeScene, Map<String, Rect>) -> Unit)? = null): Placed {
        val bounds = mutableMapOf<String, Rect>()
        val scene = ImageComposeScene(widthDp * 2, 780 * 2, Density(2f)) {
            MoonletTheme(ThemeMode.LIGHT, 1f) {
                Surface {
                    ReleaseNotesCard(ReleaseNotes("0.1.118", (122 downTo 119).map(::note)),
                        onDismiss = { calls += "dismiss" }, onOpenHistory = { calls += "history" },
                        onPlaced = { tag, c -> bounds[tag] = c.boundsInRoot() })
                }
            }
        }
        try {
            scene.render(0)
            act?.invoke(scene, bounds)
        } finally {
            scene.close()
        }
        return Placed(bounds)
    }
}
