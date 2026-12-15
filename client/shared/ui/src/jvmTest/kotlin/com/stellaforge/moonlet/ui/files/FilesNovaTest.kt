package com.stellaforge.moonlet.ui.files

import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.network.MoonletApi
import com.stellaforge.moonlet.core.ui.ServerUiRepository
import com.stellaforge.moonlet.ui.chat.chatNative
import com.stellaforge.moonlet.ui.components.NOVA_CONTEXT_PARAM
import com.stellaforge.moonlet.ui.components.NOVA_NEW_ROUTE
import com.stellaforge.moonlet.ui.components.novaParams
import com.stellaforge.moonlet.ui.reader.KIND_COMIC
import com.stellaforge.moonlet.ui.reader.KIND_TEXT
import com.stellaforge.moonlet.ui.reader.ReadRequest
import com.stellaforge.moonlet.ui.reader.ReadingRecord
import com.stellaforge.moonlet.ui.reader.readerNovaHead
import com.stellaforge.moonlet.ui.sdui.menuStack
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/**
 * 파일·서재 노바(집주인 지시 LEADER-1293, UX-397) — 네이티브 화면이 앱 코드로 다는 [노바]의 짝 시험(서버 `_nova_button` 짝인 NOVA_BUTTON_MENUS와 따로):
 * - 버튼 자리: 파일 첫 화면·서재 첫 화면은 [닫기] 바로 왼쪽, 폴더·파일 보기는 [⋮] 바로 왼쪽. 선택 막대(SelectionScaffold)에는 없다.
 * - 대상: 폴더 `files:dir:<기기>:<경로>`(서재에서 연 폴더는 `library:dir:…`) · 파일 `files:file:…` · 첫 화면 `files`·`library`. Windows 경로 그대로.
 * - 누르면 두 메뉴 스택이 노바 새 대화를 앱 화면으로 쌓는다(SDUI 그리핀 새 세션이 아니다 — LEADER-1051).
 * - '보던 화면' 글: 폴더 항목 200개 + "N개 더", 파일 글 6천 자, 이어 읽기, 뷰어 머리(책·기기·경로).
 */
class FilesNovaTest {
    private val pc = FileTarget("pc-1", "STELLA-PC", "desktop", "windows", online = true, ready = true)

    @Test
    fun targetsKeepWindowsPathsWhole() {
        assertEquals("files:dir:pc-1:C:\\Users\\stella\\다운로드", novaPlace(FILES_NOVA, "dir", pc.id, "C:\\Users\\stella\\다운로드"))
        val p = novaParams(novaPlace(LIBRARY_NOVA, "book", "server", "/a/b.txt"), "보던 것")
        assertEquals(mapOf("scope" to "nova", "target" to "library:book:server:/a/b.txt", NOVA_CONTEXT_PARAM to "보던 것"), p)
        assertEquals(mapOf("scope" to "nova", "target" to "files"), novaParams("files", " "), "빈 글은 싣지 않는다")
    }

    @Test
    fun folderContextListsFirst200AndCountsTheRest() {
        val entries = (1..230).map { FileEntry("파일$it.txt", "/d/파일$it.txt", "file", size = 2048, mtime = 1_795_200_000_000L) } +
            FileEntry("사진", "/d/사진", "dir")
        val out = dirNova("맥미니", "/d", entries, 231, reading = false)
        assertTrue(out.startsWith("화면: 파일 폴더\n기기: 맥미니\n경로: /d\n항목 231개"), out.take(80))
        assertEquals(200, out.lines().count { it.startsWith("- ") })
        assertTrue(out.contains("- 파일1.txt · 파일 · 2") && out.endsWith("…31개 더"), out.takeLast(40))
        // 5000개를 넘어 잘린 폴더는 전체 수를 함께
        assertTrue(dirNova("맥미니", "/d", entries.take(3), 9000, reading = false).contains("항목 3개(폴더 전체 9000개)"))
        // 서재 폴더는 읽을거리 이름만(폴더는 끝에 /)
        val lib = dirNova("STELLA-PC", "D:\\책", listOf(FileEntry("삼국지.txt", "D:\\책\\삼국지.txt", "file", 10), FileEntry("만화", "D:\\책\\만화", "dir")), 2, reading = true)
        assertEquals("화면: 서재 폴더(읽을 것만 보기)\n기기: STELLA-PC\n경로: D:\\책\n항목 2개\n- 삼국지.txt\n- 만화/", lib)
    }

    @Test
    fun fileAndHomeAndReaderContexts() {
        val e = FileEntry("메모.txt", "/d/메모.txt", "file", size = 9000, mtime = 1_795_200_000_000L)
        val f = fileNova("맥미니", e.path, e, "가".repeat(7000))
        assertTrue(f.contains("이름: 메모.txt") && f.contains("글 앞부분(6000자까지):") && f.count { it == '가' } == 6000)
        val cards = listOf(TargetCard(FileTarget("server", "맥미니", "server", "macos", true, true), null, listOf(Place("홈", "/Users/stella", false)), null),
            TargetCard(pc.copy(ready = false, reason = "offline"), null, emptyList(), null))
        assertEquals("화면: 파일 첫 화면(기기 목록)\n- 맥미니 · macOS · 열 수 있음 · 위치: 홈\n- STELLA-PC · Windows · ${reasonPill("offline")}", filesHomeNova(cards))
        val recs = listOf(ReadingRecord("server", "맥미니", "/a/삼국지 3권.txt", 100, "삼국지 3권.txt", KIND_TEXT, pos = 34, total = 100),
            ReadingRecord("pc-1", "STELLA-PC", "C:\\원피스.cbz", 100, "원피스.cbz", KIND_COMIC, "\\", pos = 3, total = 4))
        val lib = libraryHomeNova(recs)
        assertTrue(lib.startsWith("화면: 서재 첫 화면(이어 읽기)\n- 삼국지 3권.txt · 글 · ") && lib.contains("원피스.cbz · 만화 · 다 읽음 · STELLA-PC"), lib)
        val head = readerNovaHead(ReadRequest("pc-1", "STELLA-PC", "C:\\책\\삼국지 3권.txt", "삼국지 3권.txt", 100, "\\", KIND_TEXT))
        assertEquals("화면: 서재 글 읽기\n책: 삼국지 3권.txt\n기기: STELLA-PC\n경로: C:\\책\\삼국지 3권.txt", head)
    }

    /** 두 메뉴 스택이 노바 대화 화면(새 대화·대화·이전 대화)을 앱 화면으로 쌓는다 — 빠지면 SDUI 그리핀 새 세션이 뜬다(LEADER-1051). */
    @Test
    fun filesAndLibraryStacksOpenNovaChatAsAppScreens(): Unit = runBlocking {
        val repo = ServerUiRepository(MoonletApi("http://127.0.0.1:9", tokenProvider = { null }))
        for (menu in listOf(FILES_MENU, LIBRARY_MENU)) {
            val params = novaParams(novaPlace(if (menu == FILES_MENU) FILES_NOVA else LIBRARY_NOVA, "dir", "server", "/Users/stella"), "x")
            for (screens in listOf(FilesScreens, LibraryScreens)) {
                assertNotNull(screens.kind(NOVA_NEW_ROUTE, params), "$menu: chat/new는 앱 화면")
                assertNotNull(screens.kind("chat/session", mapOf("s" to "41")), "$menu: 노바 대화도 앱 화면")
            }
            val vm = withContext(Dispatchers.Main) { menuStack(repo, menu) }
            withContext(Dispatchers.Main) { vm.open(NOVA_NEW_ROUTE, params) }
            withTimeout(10_000) { while (withContext(Dispatchers.Main) { vm.current.route } != NOVA_NEW_ROUTE) delay(20) }
            withContext(Dispatchers.Main) {
                assertEquals(chatNative(NOVA_NEW_ROUTE, params), vm.current.kind, "$menu: 스택 맨 위가 노바 새 대화 앱 화면")
                vm.back()
                assertEquals(menu, vm.current.route, "$menu: 뒤로 가면 보던 화면")
            }
        }
    }

    /**
     * 버튼 자리(UX-397 표): 화면마다 [노바]가 [⋮](또는 [닫기]) 바로 왼쪽. 앱 바 actions 안의 순서를 원본에서 본다 —
     * 이 네 화면은 MoonletCore가 있어야 그려져 그림 시험 대신 짝을 고정한다(뷰어 막대는 ReaderNovaTest가 그려서 본다).
     */
    @Test
    fun novaSitsRightBeforeMenuOrCloseOnEveryScreen() {
        val files = File("src/commonMain/kotlin/com/stellaforge/moonlet/ui/files/FilesScreens.kt").readText()
        val library = File("src/commonMain/kotlin/com/stellaforge/moonlet/ui/files/LibraryScreens.kt").readText()
        fun next(src: String, button: String): String {
            val at = src.indexOf(button).also { assertTrue(it >= 0, "없음: $button") }
            val after = src.substring(at).lineSequence().drop(1).map { it.trim() }.first { it.isNotEmpty() && !it.startsWith("context =") && !it.startsWith("//") }
            return after
        }
        assertTrue(next(files, "NovaButton(FILES_NOVA, FilesNova.open(host::open)").startsWith("chrome.onClose?.let"), "파일 첫 화면: [노바] [닫기]")
        assertTrue(next(files, "NovaButton(novaPlace(if (readingOnly) LIBRARY_NOVA else FILES_NOVA, \"dir\"").contains("testTag(\"dir-menu\")"), "폴더: [노바] [⋮]")
        assertTrue(next(files, "NovaButton(novaPlace(FILES_NOVA, \"file\"").let { it == "Box {" }, "파일 보기: [노바] 다음 [⋮] 상자")
        assertTrue(next(library, "NovaButton(LIBRARY_NOVA, host::open").startsWith("chrome.onClose?.let"), "서재 첫 화면: [노바] [닫기]")
        // 선택 막대에는 노바가 없다
        val sel = files.substring(files.indexOf("SelectionScaffold(selected.size"), files.indexOf("}, content = body)"))
        assertTrue("NovaButton" !in sel, "여럿 고른 상태(선택 막대)에는 노바 없음")
    }
}
