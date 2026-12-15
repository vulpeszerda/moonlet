package com.stellaforge.moonlet.ui.reader

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** issue #1070: Android는 100MB 넘는 비트맵을 그리면 죽는다 — 만화 한 장을 픽셀 상한 안으로 줄여 푼다. */
class PageDecodeTest {
    private fun bytesAfter(w: Int, h: Int, s: Int) = (w.toLong() / s) * (h.toLong() / s) * 4

    @Test
    fun smallPagesAreNotShrunk() {
        assertEquals(1, pageSampleSize(1200, 1800)) // 보통 만화 한 장
        assertEquals(1, pageSampleSize(4096, 4096)) // 딱 상한
        assertEquals(1, pageSampleSize(0, 0)) // 크기를 못 읽은 그림
    }

    @Test
    fun crashSizedPageFitsUnderAndroidLimit() {
        // Sentry 이벤트의 158,540,976바이트 = 39,635,244픽셀. 긴 웹툰 한 장(예 690×57442)과 넓은 펼침면 둘 다
        for ((w, h) in listOf(690 to 57442, 7716 to 5137, 12000 to 9000)) {
            val s = pageSampleSize(w, h)
            assertTrue(s > 1, "$w×$h 줄여야 함")
            assertTrue(bytesAfter(w, h, s) < 100L * 1024 * 1024, "$w×$h → 1/$s 가 100MB 아래")
            assertTrue(bytesAfter(w, h, s / 2) > MAX_PAGE_PIXELS * 4, "$w×$h 필요한 만큼만 줄임")
        }
    }
}
