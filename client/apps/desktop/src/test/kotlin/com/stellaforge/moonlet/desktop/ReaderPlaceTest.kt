package com.stellaforge.moonlet.desktop

import java.awt.Rectangle
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** 읽기 창을 띄울 자리(LEADER-1518, UX-499 2절). */
class ReaderPlaceTest {
    private val home = Rectangle(0, 25, 1920, 1015)
    private val right = Rectangle(1920, 0, 1280, 700)
    private val both = listOf(home, right)

    @Test
    fun firstTimeIsCenteredOnTheMainWindowsScreen() {
        assertEquals(Rectangle(560, 82, 800, 900), readerBox(null, home, both))
        assertEquals(Rectangle(2160, 0, 800, 700), readerBox(null, right, both), "낮은 모니터면 높이에 맞춘다")
    }

    @Test
    fun rememberedPlaceIsKeptOnAnyScreen() {
        for (r in listOf(Rectangle(100, 100, 700, 800), Rectangle(2000, 10, 600, 600))) assertEquals(r, readerBox(r, home, both))
        val half = Rectangle(1500, 500, 800, 900)
        assertEquals(half, readerBox(half, home, both), "아래가 걸쳐도 제목 줄이 보이면 그대로")
    }

    @Test
    fun unreachableTitleBarComesBackToTheMainScreen() {
        val gone = Rectangle(2000, 10, 600, 600)
        assertEquals(Rectangle(660, 232, 600, 600), readerBox(gone, home, listOf(home)), "모니터를 뺐다")
        for (r in listOf(Rectangle(100, -200, 700, 800), Rectangle(100, 1035, 700, 800), Rectangle(-32000, -32000, 700, 800)))
            assertTrue(home.contains(readerBox(r, home, listOf(home))), "$r")
        // 창 버튼만 보이고 잡을 곳이 없다
        assertTrue(home.contains(readerBox(Rectangle(-600, 100, 700, 800), home, listOf(home))))
    }

    @Test
    fun biggerThanTheScreenShrinksIntoIt() {
        assertEquals(right, readerBox(Rectangle(1950, 0, 1800, 1400), home, both))
        assertEquals(home, readerBox(Rectangle(5000, 5000, 3000, 2000), home, both))
    }

    @Test
    fun placeSurvivesTheStoreAndBrokenTextIsForgotten() {
        for (p in listOf(ReaderPlace(Rectangle(-1200, 30, 800, 900), false), ReaderPlace(Rectangle(10, 30, 400, 480), true))) assertEquals(p, ReaderPlace.decode(p.encode()))
        for (t in listOf(null, "", "1,2,3", "1,2,0,4,0", "a,b,c,d,e")) assertNull(ReaderPlace.decode(t))
    }
}
