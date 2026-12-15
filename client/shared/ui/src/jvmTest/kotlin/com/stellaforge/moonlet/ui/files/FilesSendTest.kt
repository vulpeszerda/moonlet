package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.Composable
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileFavorite
import com.stellaforge.moonlet.core.files.FileRoot
import com.stellaforge.moonlet.core.files.FileRoots
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 기기끼리 보내기 받는 곳 시트·폴더 고르기(LEADER-1361 7번, UX-434): 켜진 기기의 위치 줄을 누르면 그 위치로,
 * 꺼진 기기는 줄이 있어도 눌리지 않는다. 고르기 화면은 폴더만 들어가고 파일은 눌리지 않으며, [여기로 보내기]가 지금 폴더를 고른다.
 */
@OptIn(ExperimentalComposeUiApi::class)
class FilesSendTest {
    private val miniRoots = FileRoots("/Users/stella", listOf(FileRoot("Macintosh HD", "/")), "/", "macos")
    private val mini = TargetCard(FileTarget("server", "맥미니", "server", "macos", online = true, ready = true), miniRoots,
        listOf(Place("홈", "/Users/stella", false), Place("문서", "/Users/stella/Documents", false)), null)
    // 꺼진 기기 — 줄이 남아 있어도(마지막 본 목록) 누를 수 없다
    private val off = TargetCard(FileTarget("pc-2", "거실 PC", "desktop", "windows", online = false, ready = false, reason = "offline"),
        FileRoots("C:\\Users\\me", emptyList(), "\\", "windows"), listOf(Place("다운로드", "C:\\Users\\me\\Downloads", false)), null)

    /** 화면을 촘촘히 한 번씩 누른다. */
    private fun sweep(h: Int, content: @Composable () -> Unit) {
        val scene = ImageComposeScene(360, h, Density(1f)) { MoonletTheme { content() } }
        try {
            var t = 0L
            scene.render(0)
            for (y in 4 until h step 10) for (x in listOf(60, 180, 300)) {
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
    }

    @Test
    fun placesOfReadyDevicesOnly() {
        val picked = mutableSetOf<Pair<String, String>>()
        var other = 0
        sweep(600) { Column { SendPlacesBody(listOf(mini, off), onPlace = { c, p -> picked += c.target.id to p.path }, onOther = { other++ }) } }
        assertEquals(setOf("server" to "/Users/stella", "server" to "/Users/stella/Documents"), picked)  // 꺼진 기기 줄은 없음
        assertTrue(other > 0, "\"다른 폴더…\"가 눌리지 않는다")
    }

    /** 시트 맨 위 즐겨찾기 줄(DV-14314): 켜진 기기 폴더 줄을 누르면 그 폴더로, 꺼진 기기 줄은 눌리지 않는다. */
    @Test
    fun favoriteRowsPickFolderOfReadyDevice() {
        val favs = favoriteRows(listOf(FileFavorite("server", "/Users/stella/Documents/세금"), FileFavorite("pc-2", "C:\\Users\\me\\Pictures")),
            listOf(mini.target, off.target))
        assertEquals(listOf("맥미니 · Documents/세금", "거실 PC · me\\Pictures · 꺼져 있음"), favs.map { it.sub })
        val picked = mutableSetOf<Pair<String, String>>()
        sweep(780) {
            Column { SendPlacesBody(listOf(mini, off), onPlace = { _, _ -> }, onOther = {}, favorites = favs, onFavorite = { picked += it.target to it.path }) }
        }
        assertEquals(setOf("server" to "/Users/stella/Documents/세금"), picked)
    }

    @Test
    fun pickerEntersFoldersOnlyAndSendsHere() {
        val opened = mutableSetOf<String>()
        var sent = 0
        val entries = listOf(
            FileEntry("사진", "/Users/stella/사진", "dir"),
            FileEntry("보고서.pdf", "/Users/stella/보고서.pdf", "file", size = 10),
        )
        sweep(500) {
            FolderPickBody("맥미니", "/Users/stella", "/", "/", entries, null, onOpen = { opened += it }, onPick = { sent++ }, onBack = {})
        }
        assertTrue("/Users/stella/사진" in opened, "폴더로 들어가지 않는다: $opened")
        assertTrue("/Users/stella/보고서.pdf" !in opened, "파일이 눌린다")
        assertTrue(sent > 0, "[여기로 보내기]가 눌리지 않는다")
    }
}
