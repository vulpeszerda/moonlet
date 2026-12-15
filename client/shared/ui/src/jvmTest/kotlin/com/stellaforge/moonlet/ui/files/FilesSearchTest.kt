package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileRoot
import com.stellaforge.moonlet.core.files.FileRoots
import com.stellaforge.moonlet.core.files.FileSearch
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.yield
import kotlin.test.Test
import kotlin.test.assertEquals

/** 파일 첫 화면 "모든 기기에서 찾기"(UX-434 4번): 기기별 결과 순서·못 찾은 기기 줄·누르기. */
class FilesSearchTest {
    private val now = 1_795_200_000_000L
    private val phone = FileTarget(LOCAL_TARGET, "이 휴대폰", "local", "android", online = true, ready = true)
    private val mini = FileTarget("server", "맥미니", "server", "macos", online = true, ready = true)
    private val pc = FileTarget("pc-1", "STELLA-PC", "desktop", "windows", online = true, ready = true)
    private val work = FileTarget("pc-2", "작업 PC", "desktop", "windows", online = false, ready = false, reason = "offline", detail = "기기가 꺼져 있어요")
    private val old = FileTarget("pc-3", "거실 PC", "desktop", "windows", online = true, ready = true)

    private val miniRoots = FileRoots("/Users/stella", listOf(FileRoot("Macintosh HD", "/")), "/", "macos")
    private val pcRoots = FileRoots("C:\\Users\\stella", listOf(FileRoot("C:\\", "C:\\")), "\\", "windows")
    private val cards = listOf(
        TargetCard(mini, miniRoots, emptyList(), null),
        TargetCard(pc, pcRoots, emptyList(), null),
        TargetCard(work, null, emptyList(), null),
        TargetCard(old, pcRoots, emptyList(), null),
    )

    private val miniHits = FileSearch(listOf(
        FileEntry("2026 가족여행 보고서.pdf", "/Users/stella/Documents/2026 가족여행 보고서.pdf", "file", size = 1_258_291, mtime = now, mime = "application/pdf", match = "name"),
        FileEntry("보고서", "/Users/stella/Desktop/보고서", "dir", mtime = now - 86_400_000, match = "name"),
        FileEntry("회의 메모.txt", "/Users/stella/Documents/회의 메모.txt", "file", size = 2_048, mtime = now - 3_600_000, mime = "text/plain", match = "content"),
    ))
    private val pcHits = FileSearch(listOf(
        FileEntry("보고서_최종.hwp", "C:\\Users\\stella\\Documents\\보고서_최종.hwp", "file", size = 52_000, mtime = now - 7_200_000, match = "name"),
    ), truncated = true)

    @Test
    fun devicesShowInFinishOrderAndBlockedOnesAsLines() = runBlocking {
        val gates = mapOf("server" to CompletableDeferred<FileSearch>(), "pc-1" to CompletableDeferred(), "pc-3" to CompletableDeferred())
        val s = AllSearch()
        val job = launch { runAllSearch(s, "보고서", cards, localBlocked = false) { t, _ -> gates.getValue(t).await() } }
        yield()
        assertEquals("보고서", s.query)
        // 꺼진 기기는 묻지 않고 이유 한 줄, 나머지는 찾는 중
        assertEquals(listOf("pc-2" to "꺼져 있어 못 찾았어요"), s.devices.filter { it.problem != null }.map { it.target.id to it.problem })
        assertEquals(listOf("server", "pc-1", "pc-3"), s.devices.filter { it.searching }.map { it.target.id })
        // PC가 먼저 끝나면 PC 카드가 맥미니(찾는 중)보다 앞
        gates.getValue("pc-1").complete(pcHits)
        yield(); yield()
        assertEquals(listOf("pc-1", "server", "pc-3"), s.devices.filter { it.problem == null }.map { it.target.id })
        assertEquals(listOf(true, false), s.devices.filter { it.target.id in setOf("pc-1", "server") }.map { it.truncated })
        // 옛 앱(fs_search 모름) → 업데이트 줄
        gates.getValue("pc-3").completeExceptionally(ApiException(409, "이 기기는 Moonlet 앱 업데이트가 필요해요", "needs_update"))
        gates.getValue("server").complete(miniHits)
        job.join()
        assertEquals(listOf("pc-1", "server"), s.devices.filter { it.problem == null }.map { it.target.id })
        assertEquals("업데이트해야 찾을 수 있어요", s.devices.single { it.target.id == "pc-3" }.problem)
        s.clear()
        assertEquals(false, s.active)
    }

    /** issue #1094: 찾아봤는데 0개인 기기도 맨 아래 회색 줄로(0개 줄 먼저, 못 찾은 기기 줄 뒤). */
    @Test
    fun zeroDevicesShowAsFootLinesBeforeProblems() = runBlocking {
        val gates = mapOf("server" to CompletableDeferred<FileSearch>(), "pc-1" to CompletableDeferred(), "pc-3" to CompletableDeferred())
        val s = AllSearch()
        val job = launch { runAllSearch(s, "보고서", cards, localBlocked = false) { t, _ -> gates.getValue(t).await() } }
        yield()
        // 찾는 중인 기기는 카드(진행 표시)로 — 아직 0개 줄이 아니다
        assertEquals(listOf("search-problem-pc-2"), searchFootLines(s).map { it.first })
        assertEquals(listOf("server", "pc-1", "pc-3"), searchCards(s).map { it.target.id })
        // 맥미니 3개, STELLA-PC 0개, 거실 PC는 업데이트 필요
        gates.getValue("server").complete(miniHits)
        gates.getValue("pc-1").complete(FileSearch())
        gates.getValue("pc-3").completeExceptionally(ApiException(409, "이 기기는 Moonlet 앱 업데이트가 필요해요", "needs_update"))
        job.join()
        assertEquals(listOf("server"), searchCards(s).map { it.target.id })
        assertEquals(false, searchEmpty(s))
        assertEquals(
            listOf(
                "search-zero-pc-1" to "STELLA-PC — 찾은 파일이 없어요",
                "search-problem-pc-2" to "작업 PC — 꺼져 있어 못 찾았어요",
                "search-problem-pc-3" to "거실 PC — 업데이트해야 찾을 수 있어요",
            ),
            searchFootLines(s),
        )
    }

    /** issue #1094: 모든 기기가 0개면 가운데 빈 상태와 아래 줄이 함께 보인다. */
    @Test
    fun allZeroShowsEmptyStateAndFootLines() = runBlocking {
        val s = AllSearch()
        runAllSearch(s, "없는파일", cards.take(2), localBlocked = false) { _, _ -> FileSearch() }
        assertEquals(true, searchEmpty(s))
        assertEquals(setOf("search-zero-server", "search-zero-pc-1"), searchFootLines(s).map { it.first }.toSet())
        assertEquals(2, searchFootLines(s).size)
    }

    @Test
    fun phoneWithoutAccessIsNotAsked() = runBlocking {
        val s = AllSearch()
        val asked = mutableListOf<String>()
        runAllSearch(s, "보고서", listOf(TargetCard(phone, FileRoots("/storage/emulated/0"), emptyList(), null)), localBlocked = true) { t, _ ->
            asked += t; FileSearch()
        }
        assertEquals(emptyList(), asked)
        assertEquals("파일 접근을 허용해야 찾을 수 있어요", s.devices.single().problem)
    }

    @Test
    fun supportingLineAndParent() {
        assertEquals("/Users/stella/Documents", parentOf("/Users/stella/Documents/a.pdf", "/"))
        assertEquals("/", parentOf("/a.pdf", "/"))
        assertEquals("C:\\", parentOf("C:\\a.txt", "\\"))
        assertEquals("C:\\Users\\stella", parentOf("C:\\Users\\stella\\a.txt", "\\"))
        assertEquals("내용 일치 · /Users/stella/Documents · ${sizeText(2_048)} · ${stampText(now - 3_600_000)}", hitSupporting(miniHits.entries[2], "/"))
        assertEquals("/Users/stella/Desktop · ${stampText(now - 86_400_000)}", hitSupporting(miniHits.entries[1], "/"))  // 폴더는 크기 없음
    }

    /** 결과 줄 누르기 = 열기, 길게 누르기 = 들어 있는 폴더 열기. 실제 사람이 누르는 줄 가운데를 누른다. */
    @Test
    fun tapOpensAndLongPressOpensFolder() {
        val s = AllSearch().apply {
            query = "보고서"
            devices = listOf(DeviceHits(mini, "/", "/", searching = false, entries = miniHits.entries))
        }
        val opened = mutableListOf<String>()
        val folder = mutableListOf<String>()
        val scene = ImageComposeScene(360, 600, Density(1f)) {
            MoonletTheme {
                LazyColumn(Modifier.fillMaxSize()) {
                    searchResults(s, thumb = { _, _ -> null }, onOpen = { _, e -> opened += e.path }, onOpenFolder = { _, e -> folder += e.path })
                }
            }
        }
        try {
            var t = 0L
            scene.render(0)
            // 위에서 아래로 차례로 눌러 처음 열린 줄 = 첫 결과(머리 줄은 눌러도 아무것도 안 연다)
            var hitY = -1f
            for (y in 10..400 step 10) {
                val at = Offset(180f, y.toFloat())
                scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
                scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
                scene.render((t + 16) * 1_000_000L)
                scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 60)
                scene.render((t + 80) * 1_000_000L)
                t += 1_000
                if (opened.isNotEmpty()) { hitY = y.toFloat(); break }
            }
            assertEquals(listOf(miniHits.entries[0].path), opened)
            assertEquals(true, hitY > 30f)  // 머리 아래
            // 길게 누르기 → 들어 있는 폴더(열기는 더 안 불린다)
            val at = Offset(180f, hitY)
            scene.sendPointerEvent(PointerEventType.Move, at, timeMillis = t)
            scene.sendPointerEvent(PointerEventType.Press, at, timeMillis = t + 10)
            scene.render((t + 16) * 1_000_000L)
            Thread.sleep(800)  // 길게 누름 시간은 프레임이 아니라 실제 시각으로 잰다(ChatEditTest와 같이)
            scene.render((t + 900) * 1_000_000L)
            scene.sendPointerEvent(PointerEventType.Release, at, timeMillis = t + 1_000)
            scene.render((t + 1_100) * 1_000_000L)
            assertEquals(listOf(miniHits.entries[0].path), folder)
            assertEquals(1, opened.size)
        } finally {
            scene.close()
        }
    }

    // 스냅샷(결과 있음·없음·찾는 중·0개 기기)은 FilesSnapshotTest에 있다 — ui-snapshot.sh·묶음 검증이 찍는 곳(LEADER-1380).
}
