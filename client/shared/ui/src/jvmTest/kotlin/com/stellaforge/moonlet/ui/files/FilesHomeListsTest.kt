package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerButton
import androidx.compose.ui.input.pointer.PointerButtons
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.files.FileFavorite
import com.stellaforge.moonlet.core.files.FileRecent
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * '파일' 첫 화면 즐겨찾기·최근 연 파일(집주인 지시 LEADER-1361 5번, UP-411 = A): 줄 글(기기 이름·경로 끝 두 칸·시각·꺼짐),
 * 최근 5줄 + "더 보기", 길게 누르기·우클릭 → 줄 시트, 폴더 ⋮ 시트의 "즐겨찾기에 넣기/빼기".
 */
@OptIn(ExperimentalComposeUiApi::class)
class FilesHomeListsTest {
    private val mini = FileTarget("server", "맥미니", "server", "macos", online = true, ready = true)
    private val pc = FileTarget("pc-1", "거실 PC", "desktop", "windows", online = false, ready = false, reason = "offline")
    private val targets = listOf(mini, pc)
    private val now = 1_795_200_000_000L  // 2026-11-20T18:40:00Z

    @Test
    fun rowTexts() {
        val favs = favoriteRows(listOf(
            FileFavorite("server", "/Users/stella/Documents/세금"),
            FileFavorite("pc-1", "C:\\Users\\stella\\Pictures"),
            FileFavorite("gone-1234567890", "/"),
        ), targets)
        assertEquals(listOf("세금", "Pictures", "/"), favs.map { it.title })
        assertEquals("맥미니 · Documents/세금", favs[0].sub)
        assertEquals("거실 PC · stella\\Pictures · 꺼져 있음", favs[1].sub)
        assertEquals("기기 gone-123 · / · 꺼져 있음", favs[2].sub)  // 목록에 없는 기기도 꺼진 줄로
        assertEquals(listOf(false, true, true), favs.map { it.offline })

        val recent = recentRows(listOf(
            FileRecent("server", "/Users/stella/Downloads/견적서.pdf", "견적서.pdf", "2026-11-20T15:40:00Z"),
            FileRecent("pc-1", "C:\\사진\\IMG_1.jpg", "IMG_1.jpg", "2026-11-20T18:39:40Z"),
        ), targets, now)
        assertEquals("맥미니 · 3시간 전", recent[0].sub)
        assertEquals("거실 PC · 방금 · 꺼져 있음", recent[1].sub)
        assertEquals(true, recent[1].file?.isImage)
        assertEquals("\\", sepOf("C:\\사진\\IMG_1.jpg"))
        assertEquals("/", sepOf("/Users/a"))
    }

    private fun recent(n: Int) = (1..n).map { FileRecent("server", "/a/$it.txt", "$it.txt", "2026-11-20T18:00:00Z") }

    /** 카드 둘을 그리고 [at]을 [secondary](우클릭)·[long](길게)로 누른 뒤 상태를 돌려준다. */
    private fun press(at: Offset, secondary: Boolean = false, long: Boolean = false, block: (MutableList<String>) -> Unit = {}): List<String> {
        val got = mutableListOf<String>()
        var expanded by mutableStateOf(false)
        val scene = ImageComposeScene(360, 1200, Density(1f)) {
            MoonletTheme {
                Column {
                    FavoritesCard(favoriteRows(listOf(FileFavorite("server", "/Users/stella/Documents")), targets),
                        onOpen = { got += "open-fav:${it.title}" }, onMenu = { got += "menu-fav:${it.title}" })
                    RecentCard(recentRows(recent(7), targets, now), expanded, { expanded = true; got += "more" },
                        onOpen = { got += "open:${it.title}" }, onMenu = { got += "menu:${it.title}" })
                    got += "rows:${if (expanded) 7 else 5}"
                }
            }
        }
        try {
            scene.render(0)
            val buttons = if (secondary) PointerButtons(isSecondaryPressed = true) else PointerButtons(isPrimaryPressed = true)
            val button = if (secondary) PointerButton.Secondary else PointerButton.Primary
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 1_000)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = 1_010, buttons = buttons, button = button)
            scene.render(16_000_000L)
            if (long) {
                Thread.sleep(1200)  // 길게 누르기 시간은 실제 시계로 잰다(ChatBubbleTest와 같음)
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = 2_300, buttons = buttons)
                scene.render(900_000_000L)
            }
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = if (long) 2_400 else 1_060, buttons = PointerButtons(), button = button)
            scene.render(1_000_000_000L)
            scene.render(1_100_000_000L)
            block(got)
        } finally {
            scene.close()
        }
        return got
    }

    /** 세로로 촘촘히 한 번씩 눌러 처음 걸린 행동을 찾는다(줄 높이를 몰라도 되게). */
    private fun firstHit(prefix: String, secondary: Boolean = false, long: Boolean = false): Pair<Float, List<String>>? {
        for (y in 10..1000 step 12) {
            val got = press(Offset(150f, y.toFloat()), secondary, long)
            if (got.any { it.startsWith(prefix) }) return y.toFloat() to got
        }
        return null
    }

    @Test
    fun tapOpensLongPressAndRightClickOpenMenu() {
        val (y, _) = firstHit("open-fav:Documents") ?: error("즐겨찾기 줄을 눌러도 열리지 않는다")
        val long = press(Offset(150f, y), long = true)
        assertTrue("menu-fav:Documents" in long, "즐겨찾기 줄을 길게 눌러도 시트가 안 열린다: $long")
        assertTrue(long.none { it.startsWith("open-fav") }, "길게 누르면 열지 않는다: $long")
        assertTrue(firstHit("menu:1.txt", secondary = true) != null, "최근 줄을 우클릭해도 시트가 안 열린다")
    }

    @Test
    fun recentShowsFiveThenMoreExpandsToAll() {
        val hit = firstHit("more")
        assertTrue(hit != null, "\"더 보기\"를 못 눌렀다")
        assertEquals("rows:7", hit.second.last { it.startsWith("rows:") })
        // 누르기 전에는 5줄 — 6번째 줄이 없다
        val before = (10..1000 step 12).flatMap { press(Offset(150f, it.toFloat())) }.filter { it.startsWith("open:") }.toSet()
        assertEquals(setOf("open:1.txt", "open:2.txt", "open:3.txt", "open:4.txt", "open:5.txt"), before)
    }

    @Test
    fun viewSheetFavoriteRow() {
        val calls = mutableListOf<Boolean>()
        for (on in listOf(false, true)) {
            val start = calls.size
            val scene = ImageComposeScene(360, 600, Density(1f)) {
                MoonletTheme { ViewSheetBody(FileViewPrefs(PropertiesSettings(Properties())), on) { calls += it } }
            }
            try {
                scene.render(0)
                for (y in 200..590 step 10) {
                    val at = Offset(150f, y.toFloat())
                    scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = y * 100L)
                    scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = y * 100L + 10)
                    scene.render(y * 100_000_000L)
                    scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = y * 100L + 60)
                    scene.render(y * 100_000_000L + 50_000_000L)
                    if (calls.size > start) break
                }
            } finally {
                scene.close()
            }
        }
        // 안 들었을 때 누르면 넣기(true), 들었을 때 누르면 빼기(false)
        assertEquals(true, calls.firstOrNull(), "\"즐겨찾기에 넣기\" 줄을 못 눌렀다: $calls")
        assertTrue(false in calls, "\"즐겨찾기에서 빼기\" 줄을 못 눌렀다: $calls")
    }
}
