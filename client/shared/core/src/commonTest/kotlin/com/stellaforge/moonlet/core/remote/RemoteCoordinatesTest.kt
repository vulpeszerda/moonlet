package com.stellaforge.moonlet.core.remote

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class RemoteCoordinatesTest {
    @Test
    fun fitShrinksLongSideTo1568AndNeverEnlarges() {
        assertEquals(1568 to 882, RemoteCoordinates.fit(2560, 1440))
        assertEquals(1568 to 980, RemoteCoordinates.fit(3840, 2400))
        assertEquals(1000 to 1568, RemoteCoordinates.fit(2000, 3136)) // 세로 화면
        assertEquals(1280 to 720, RemoteCoordinates.fit(1280, 720))
    }

    /** 실제 2560×1440 모니터. 배율이 달라도 같은 조종 좌표는 화면의 같은 자리(논리 좌표의 같은 비율)를 가리킨다. */
    @Test
    fun sameControlPointHitsSameSpotAtEveryScale() {
        val (w, h) = RemoteCoordinates.fit(2560, 1440)
        for (scale in listOf(1.0, 1.25, 1.5, 2.0)) {
            val bw = (2560 / scale).toInt()
            val bh = (1440 / scale).toInt()
            assertEquals(0 to 0, RemoteCoordinates.toLogical(0, 0, w, h, 0, 0, bw, bh), "scale $scale")
            assertEquals(bw - 1 to bh - 1, RemoteCoordinates.toLogical(w - 1, h - 1, w, h, 0, 0, bw, bh), "scale $scale")
            val (cx, cy) = RemoteCoordinates.toLogical(w / 2, h / 2, w, h, 0, 0, bw, bh)
            assertEquals(bw / 2.0, cx.toDouble(), 1.0, "scale $scale")
            assertEquals(bh / 2.0, cy.toDouble(), 1.0, "scale $scale")
        }
        // 150%: 이미지 (784, 441) = 실제 픽셀 (1280, 720) = 논리 (853, 480)
        assertEquals(853 to 480, RemoteCoordinates.toLogical(784, 441, w, h, 0, 0, 1706, 960))
    }

    @Test
    fun monitorOriginIsNotZero() {
        // 주 모니터가 가상 화면의 (-1920, 0)에서 시작해도 그 모니터 안의 점이 나온다.
        assertEquals(-1920 to 0, RemoteCoordinates.toLogical(0, 0, 1568, 882, -1920, 0, 1920, 1080))
        assertEquals(-960 to 540, RemoteCoordinates.toLogical(784, 441, 1568, 882, -1920, 0, 1920, 1080))
        assertEquals(-1 to 1079, RemoteCoordinates.toLogical(1567, 881, 1568, 882, -1920, 0, 1920, 1080))
    }

    @Test
    fun fromLogicalIsTheInverseForCursorMarks() {
        val (lx, ly) = RemoteCoordinates.toLogical(400, 300, 1568, 882, 0, 0, 1706, 960)
        val (x, y) = RemoteCoordinates.fromLogical(lx, ly, 1568, 882, 0, 0, 1706, 960)
        assertEquals(400.0, x.toDouble(), 1.0)
        assertEquals(300.0, y.toDouble(), 1.0)
    }

    @Test
    fun keyCombos() {
        assertEquals(listOf("ctrl", "l"), RemoteKeys.parse("Ctrl+L"))
        assertEquals(listOf("win", "r"), RemoteKeys.parse("win+r"))
        assertEquals(listOf("alt", "f4"), RemoteKeys.parse("alt + f4"))
        assertEquals(listOf("enter"), RemoteKeys.parse("return"))
        assertFailsWith<RemoteError> { RemoteKeys.parse("ctrl+") }
        assertFailsWith<RemoteError> { RemoteKeys.parse("hyper+x") }
        assertFailsWith<RemoteError> { RemoteKeys.parse("ctrl+ctrl") }
    }
}
