package com.stellaforge.moonlet.desktop

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class DesktopUpdaterTest {
    @Test
    fun windowsScriptClosesItsWindowWhenDone() {
        // start로 연 .cmd는 cmd /K로 돌아, 마지막 줄이 exit가 아니면 업데이트마다 창이 남는다(DV-144).
        val lines = WINDOWS_INSTALL_SCRIPT.trimEnd().lines().map { it.trim() }
        assertEquals("exit", lines.last())
        assertTrue(lines.dropLast(1).last().startsWith("start \"\" \"%~3\""), "앱을 다시 연 뒤에 닫아야 한다")
    }

    @Test
    fun windowsScriptUsesCrLf() {
        assertTrue(WINDOWS_INSTALL_SCRIPT.replace("\r\n", "").none { it == '\n' })
    }
}
