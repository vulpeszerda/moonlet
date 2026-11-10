package com.stellaforge.moonlet.desktop

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull

class AppIconTest {
    // 창 아이콘이 없으면 Windows 작업 표시줄에 JetBrains Runtime 기본 'JB'가 뜬다(DV-687).
    @Test
    fun windowIconIsBuiltIntoResources() {
        val image = assertNotNull(MoonletAppIconImage, "moonlet-icon.png가 리소스에 없음(build.gradle.kts moonletIcons)")
        assertEquals(256, image.width)
        assertEquals(256, image.height)
        assertEquals(0, image.getRGB(0, 0) ushr 24, "둥근 모서리 바깥은 투명")
        assertEquals(0xFF24292F.toInt(), image.getRGB(128, 30), "위쪽 가운데는 먹색 바탕")
        assertEquals(0xFFF2C14E.toInt(), image.getRGB(80, 128), "왼쪽 가운데는 노란 달")
        assertNotNull(MoonletAppIcon)
    }
}
