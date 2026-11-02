package com.stellaforge.moonlet.ui.sdui

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull

class CopyNoticeTest {
    @Test
    fun `시스템이 복사를 알리는 기기에서는 Moonlet 안내를 뺀다`() {
        assertNull(copyNotice("LEADER-317 복사했어요", systemShows = true))
    }

    @Test
    fun `시스템 표시가 없는 기기에서는 Moonlet 안내를 그대로 띄운다`() {
        assertEquals("LEADER-317 복사했어요", copyNotice("LEADER-317 복사했어요", systemShows = false))
        assertNull(copyNotice(null, systemShows = false))
    }

    @Test
    fun `데스크톱은 시스템 복사 표시가 없어 Moonlet이 알린다`() {
        assertFalse(systemShowsCopyNotice)
        assertEquals("DV-235 복사했어요", copyNotice("DV-235 복사했어요"))
    }
}
