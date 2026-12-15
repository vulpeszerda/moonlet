package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.files.DupGroup
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileScan
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.FileUsage
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** 저장 공간 분석(파일 메뉴 개선 10번, 결정 UP-421 = A, 명세 UX-434): 시트 묶음 글·막대 · 분석 화면 줄 글 · 휴지통 뒤 빠짐 · 누르기. */
@OptIn(ExperimentalComposeUiApi::class)
class FilesStorageTest {
    private val GB = 1024L * 1024 * 1024
    private val now = 1_795_200_000_000L
    private val day = 86_400_000L

    @Test
    fun sheetTexts() {
        val u = FileUsage(500 * GB, 412 * GB, 88 * GB)
        assertEquals("412GB / 500GB 사용", usageLine(u))
        assertEquals(false, nearlyFull(u))
        val full = FileUsage(500 * GB, 452 * GB, 48 * GB)
        assertEquals(true, nearlyFull(full))
        assertEquals("남은 공간 48GB", freeLine(full))
        assertEquals("1.2GB", diskSize((1.2 * GB).toLong()))
        assertEquals(0f, usageRatio(FileUsage(0, 0, 0)))  // 경계: 크기를 모르면 빈 막대
        assertEquals(true, nearlyFull(FileUsage(100, 100, 0)))  // 경계: 꽉 참
    }

    @Test
    fun rowTexts() {
        assertEquals("홈 폴더 안", scopeLabel(null, "/"))
        assertEquals("Documents/가족 안", scopeLabel("/Users/s/Documents/가족", "/"))
        assertEquals("D:/사진 안", scopeLabel("D:\\사진", "\\"))
        val e = FileEntry("가족여행.mp4", "/Users/s/Movies/2024/가족여행.mp4", "file", 3 * GB, now - 400 * day, atime = now - 95 * day)
        assertEquals("동영상 · 2024 · 3달 전 엶", largeSupporting(e, "/", now))
        assertEquals("압축·설치 · Downloads · 2주 전 바꿈",
            largeSupporting(FileEntry("setup.dmg", "/Users/s/Downloads/setup.dmg", "file", GB, now - 15 * day), "/", now))
        assertEquals("오늘", agoLabel(now, now))
        assertEquals("2년 전", agoLabel(now - 800 * day, now))
        assertEquals("같은 파일 3개 · 2GB 아낄 수 있음", dupHeadline(DupGroup(GB, 2 * GB, List(3) { e })))
    }

    @Test
    fun trashedRowLeavesBothTabs() {
        val a = FileEntry("a.mp4", "/a.mp4", "file", GB)
        val b = FileEntry("b.mp4", "/x/a.mp4", "file", GB)
        val c = FileEntry("c.mp4", "/y/a.mp4", "file", GB)
        val s = StorageState("server", "맥미니", "/", null)
        s.results[KIND_LARGE] = FileScan("/", entries = listOf(a, b))
        s.results[KIND_DUP] = FileScan("/", groups = listOf(DupGroup(GB, 2 * GB, listOf(a, b, c)), DupGroup(GB, GB, listOf(b, c))))
        s.drop(b.path)
        assertEquals(listOf(a), s.results[KIND_LARGE]!!.entries)
        // 세 개 묶음은 둘이 남아 아낄 크기가 준다, 두 개 묶음은 하나만 남아 사라진다
        assertEquals(listOf(listOf(a, c)), s.results[KIND_DUP]!!.groups.map { it.files })
        assertEquals(GB, s.results[KIND_DUP]!!.groups[0].save)
    }

    /** 화면을 촘촘히 눌러 [hit]이 불린 횟수. */
    private fun sweep(w: Int, h: Int, content: @androidx.compose.runtime.Composable () -> Unit, hit: () -> Int): Int {
        val scene = ImageComposeScene(w, h, Density(1f)) { MoonletTheme { content() } }
        try {
            var t = 0L
            scene.render(0)
            for (y in 4 until h step 12) for (x in 20 until w step 80) {
                t += 1_000
                val at = Offset(x.toFloat(), y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000L)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 600) * 1_000_000L)
            }
        } finally {
            scene.close()
        }
        return hit()
    }

    @Test
    fun sheetAnalyzeButtonAndWhereItShows() {
        val mini = FileTarget("server", "맥미니", "server", "macos", online = true, ready = true)
        val usage = SheetUsage(usage = FileUsage(500 * GB, 412 * GB, 88 * GB))
        var analyzed = 0
        var renamed = 0
        sweep(360, 400, { Column { DeviceSheetBody(mini, onRename = { renamed++ }, storage = usage, onAnalyze = { analyzed++ }) } }) { analyzed }
        assertTrue(analyzed >= 1, "[큰 파일·중복 찾기]를 눌러도 분석을 안 연다")
        assertTrue(renamed >= 1, "맥미니 시트에 [이름 바꾸기]가 없다")
        // 이 PC: 이름 바꾸기 없음, 저장 공간은 있음
        val local = FileTarget(LOCAL_TARGET, "이 PC", "local", "macos", online = true, ready = true)
        analyzed = 0
        sweep(360, 400, { Column { DeviceSheetBody(local, onRename = null, storage = usage, onAnalyze = { analyzed++ }) } }) { analyzed }
        assertTrue(analyzed >= 1, "이 PC 시트에 [큰 파일·중복 찾기]가 없다")
        // 꺼진 기기는 묶음을 숨긴다
        val off = FileTarget("pc-2", "거실 PC", "desktop", "windows", online = false, ready = false, reason = "offline")
        analyzed = 0
        sweep(360, 400, { Column { DeviceSheetBody(off, onRename = {}, storage = usage, onAnalyze = { analyzed++ }) } }) { analyzed }
        assertEquals(0, analyzed)
    }

    @Test
    fun kindTabsAskForTheOtherKind() {
        val s = StorageState("server", "맥미니", "/", null)
        s.results[KIND_LARGE] = FileScan("/", entries = listOf(FileEntry("a.mp4", "/a.mp4", "file", GB)))
        val asked = mutableListOf<String>()
        sweep(360, 300, { StorageList(s, rememberLazyListState(), now, onKind = { asked += it; s.kind = it }) }) { asked.size }
        assertTrue(KIND_DUP in asked, "[중복 파일] 칸을 눌러도 그 종류를 안 묻는다")
    }
}
