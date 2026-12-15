package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Column
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 기기 시트(LEADER-1361 1번): 기기 카드 머리를 누르면(데스크톱은 우클릭도) 시트를 연다 — 준비된 기기도.
 * 이 휴대폰/이 PC(onHead = null)는 열지 않는다. 기기 이름 창은 빈 칸으로 [확인]해도 부른다(원래 이름으로 돌리기).
 */
@OptIn(ExperimentalComposeUiApi::class)
class DeviceSheetTest {
    private val pc = FileTarget("pc-1", "STELLA-PC", "desktop", "windows", online = true, ready = true)
    private val off = FileTarget("pc-2", "거실 PC", "desktop", "windows", online = false, ready = false, reason = "offline")
    private val local = FileTarget(LOCAL_TARGET, "이 휴대폰", "local", "android", online = true, ready = true)

    /** 카드 머리(맨 위 20px 자리)를 한 번 누른다. [secondary]면 우클릭. 부른 횟수를 돌려준다. */
    private fun pressHead(t: FileTarget, secondary: Boolean = false, openable: Boolean = true): Int {
        var opened = 0
        val scene = ImageComposeScene(360, 200, Density(1f)) {
            MoonletTheme {
                Column { DeviceCard(TargetCard(t, null, emptyList(), null), null, {}, if (openable) ({ opened++ }) else null) }
            }
        }
        try {
            scene.render(0)
            val at = Offset(120f, 24f)
            val buttons = if (secondary) PointerButtons(isSecondaryPressed = true) else PointerButtons(isPrimaryPressed = true)
            val button = if (secondary) PointerButton.Secondary else PointerButton.Primary
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 1_000)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 1_010, buttons = buttons, button = button)
            scene.render(16_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = 1_060, buttons = PointerButtons(), button = button)
            scene.render(500_000_000L)
        } finally {
            scene.close()
        }
        return opened
    }

    @Test
    fun headOpensSheetForEveryDeviceButLocal() {
        assertTrue(pressHead(pc) >= 1, "준비된 기기 머리를 눌러도 시트가 안 열린다")
        assertTrue(pressHead(off) >= 1, "꺼진 기기 머리를 눌러도 시트가 안 열린다")
        assertTrue(pressHead(pc, secondary = true) >= 1, "우클릭으로 시트가 안 열린다")
        assertEquals(0, pressHead(local, openable = false))
    }

    /** 이름 창을 띄운 채 화면을 촘촘히 눌러 [확인]이 부른 값들을 모은다. */
    private fun okValues(initial: String, allowBlank: Boolean): List<String> {
        val got = mutableListOf<String>()
        val scene = ImageComposeScene(360, 400, Density(1f)) {
            MoonletTheme { NameDialog("기기 이름", initial, onDismiss = {}, allowBlank = allowBlank) { got += it } }
        }
        try {
            var t = 0L
            scene.render(0)
            scene.render(500_000_000L)
            for (y in 4..396 step 12) for (x in 4..356 step 16) {
                t += 1_000
                val at = Offset(x.toFloat(), y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000L)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 80) * 1_000_000L)
            }
        } finally {
            scene.close()
        }
        return got
    }

    @Test
    fun blankNameResetsOnlyForDeviceDialog() {
        val reset = okValues("", allowBlank = true)
        assertTrue(reset.isNotEmpty(), "\"확인\"을 못 눌렀다")
        assertTrue(reset.all { it == "" })
        assertEquals(emptyList(), okValues("", allowBlank = false))  // 파일 이름 창은 그대로 빈 칸을 받지 않는다
    }
}
