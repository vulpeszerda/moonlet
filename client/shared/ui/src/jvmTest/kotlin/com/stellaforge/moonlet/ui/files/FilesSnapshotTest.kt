package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Dp
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import com.stellaforge.moonlet.core.files.BackupProgress
import com.stellaforge.moonlet.core.files.BackupResult
import com.stellaforge.moonlet.core.files.DupGroup
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileFavorite
import com.stellaforge.moonlet.core.files.FileLink
import com.stellaforge.moonlet.core.files.FileRecent
import com.stellaforge.moonlet.core.files.FileScan
import com.stellaforge.moonlet.core.files.FileUsage
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.files.FileRoot
import com.stellaforge.moonlet.core.files.FileRoots
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.TidyBrief
import com.stellaforge.moonlet.core.files.TransferItem
import com.stellaforge.moonlet.core.files.TrashEntry
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.components.NovaButton
import com.stellaforge.moonlet.ui.components.SelectionScaffold
import com.stellaforge.moonlet.ui.reader.KIND_COMIC
import com.stellaforge.moonlet.ui.reader.KIND_TEXT
import com.stellaforge.moonlet.ui.reader.ReadingRecord
import com.stellaforge.moonlet.ui.components.TransferDock
import com.stellaforge.moonlet.ui.sdui.ScreenSearch
import com.stellaforge.moonlet.ui.sdui.ScreenSearchState
import com.stellaforge.moonlet.ui.sdui.searchBottom
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.core.settings.ThemeMode
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals

/**
 * 파일 탐색기 화면(UX-262 안 B) 스냅샷 — MOONLET_UI_SNAPSHOT_DIR이 있을 때만 PNG를 쓴다(`dvops build snap`).
 * 폰 360dp 첫 화면(맥미니 홈·다운로드가 스크롤 없이 보임) · 준비 안 된 기기 알약 · 폴더 목록·격자 · 선택 모드 · 넓은 창 열 머리 · 전송 띠·시트.
 */
class FilesSnapshotTest {
    private val mini = FileTarget("server", "맥미니", "server", "macos", online = true, ready = true)
    private val pc = FileTarget("pc-1", "STELLA-PC", "desktop", "windows", online = true, ready = true)
    private val laptop = FileTarget("lap-1", "STELLA-LAPTOP", "desktop", "windows", online = false, ready = false, reason = "offline", detail = "기기가 꺼져 있어요")
    private val mac = FileTarget("mac-1", "STELLA-MAC", "desktop", "macos", online = true, ready = false, reason = "needs_update",
        detail = "이 기기는 Moonlet 앱 업데이트가 필요해요")

    private val miniRoots = FileRoots("/Users/stella", listOf(FileRoot("Macintosh HD", "/"), FileRoot("T7", "/Volumes/T7")), "/", "macos")
    private val pcRoots = FileRoots("C:\\Users\\stella", listOf(FileRoot("C:\\", "C:\\"), FileRoot("D:\\", "D:\\")), "\\", "windows")

    private fun places(roots: FileRoots, extra: List<String>) = buildList {
        add(Place("홈", roots.home, false))
        extra.forEach { add(Place(it, roots.home + roots.sep + it, false)) }
        roots.roots.forEach { add(Place(it.name, it.path, true)) }
    }

    private val cards = listOf(
        TargetCard(mini, miniRoots, places(miniRoots, listOf("다운로드", "데스크톱", "문서")), null),
        TargetCard(pc, pcRoots, places(pcRoots, listOf("다운로드", "데스크톱", "문서")), null),
        TargetCard(laptop, null, emptyList(), null),
        TargetCard(mac, null, emptyList(), null),
    )

    private val now = 1_795_200_000_000L  // 2026-11-20T18:40:00Z = 11월 21일 03:40 KST

    // 기기 이름·마지막 연결(LEADER-1361 1번): 꺼진 기기(3시간 전) · 하루 넘게 꺼진 기기 · 별칭 있는 맥미니
    private val offPc = FileTarget("280458f4-aaaa", "거실 PC", "desktop", "windows", online = false, ready = false, reason = "offline",
        detail = "기기가 꺼져 있어요", alias = "거실 PC", host = "STELLA-PC", lastSeen = "2026-11-20T15:40:00+00:00")
    private val oldLaptop = laptop.copy(lastSeen = "2026-11-14T14:10:00+00:00")
    private val namedMini = mini.copy(name = "집 맥미니", alias = "집 맥미니", host = "맥미니")
    private val nameCards = listOf(
        TargetCard(namedMini, miniRoots, places(miniRoots, listOf("다운로드")), null),
        TargetCard(offPc, null, emptyList(), null),
        TargetCard(oldLaptop, null, emptyList(), null),
    )

    @Test
    fun deviceNamesAndLastSeen() {
        assertEquals("Windows · 마지막 연결 3시간 전", deviceSubline(offPc, now))
        assertEquals("Windows · 마지막 연결 11월 14일 23:10", deviceSubline(oldLaptop, now))
        assertEquals("macOS", deviceSubline(namedMini, now))  // 켜진 기기는 OS만
        assertEquals("Android", deviceSubline(FileTarget("local", "이 휴대폰", "local", "android", online = true, ready = true), now))
        assertEquals(null, deviceSubline(FileTarget("x", "기기 x", "desktop", null, online = true, ready = true), now))  // 모르면 줄 생략
        assertEquals("방금", lastSeenLabel("2026-11-20T18:39:30Z", now))
        assertEquals("5분 전", lastSeenLabel("2026-11-20T18:35:00Z", now))
        assertEquals(listOf("OS: Windows", "상태: 꺼져 있음", "마지막 연결: 3시간 전", "원래 이름: STELLA-PC"), deviceInfoLines(offPc, now))
        assertEquals(listOf("OS: macOS", "상태: 연결됨", "원래 이름: 맥미니"), deviceInfoLines(namedMini, now))
        assertEquals(listOf("OS: Windows", "상태: 연결됨"), deviceInfoLines(pc, now))
        assertEquals("원래 이름으로 돌렸어요", renamedToast(""))
        assertEquals("이름을 바꿨어요", renamedToast("집 맥미니"))
        val nova = filesHomeNova(nameCards, now)
        assertEquals(true, "- 거실 PC · Windows · 꺼져 있음 · 마지막 연결 3시간 전" in nova, nova)
    }

    // 꺼진 기기(LEADER-1361 2번): 깨울 수 있는 PC(켜기 + 기억한 위치 줄) · 깨울 수 없는 PC(알약 + 기억한 위치 줄)
    private val staleRoots = pcRoots.copy(stale = true, seenAt = "2026-12-14T14:10:00+00:00")
    private val wakePc = offPc.copy(wakeable = true)
    private val staleCards = listOf(
        TargetCard(namedMini, miniRoots, places(miniRoots, listOf("다운로드")), null),
        TargetCard(wakePc, staleRoots, desktopPlaces(staleRoots, setOf("Documents", "Downloads"), few = true), null),
        TargetCard(oldLaptop, staleRoots, desktopPlaces(staleRoots, setOf("Downloads"), few = true), null),
    )

    private fun staleDir() = DirState("280458f4-aaaa", "거실 PC", "C:\\Users\\stella\\Documents", "\\", "C:\\").also { s ->
        s.entries = listOf(
            FileEntry("가계부", "C:\\Users\\stella\\Documents\\가계부", "dir", mtime = now - 86_400_000),
            FileEntry("보고서.hwp", "C:\\Users\\stella\\Documents\\보고서.hwp", "file", size = 52_000, mtime = now),
            FileEntry("사진.zip", "C:\\Users\\stella\\Documents\\사진.zip", "file", size = 3_400_000, mtime = now - 7_200_000),
        )
        s.total = 3
        s.stale = true
        s.seenAt = "2026-12-14T14:10:00+00:00"
    }

    @Test
    fun offlineDeviceStaleListAndWake() {
        assertEquals("꺼져 있어요 · 12월 14일 23:10에 본 목록", staleNotice("2026-12-14T14:10:00+00:00"))
        assertEquals("꺼져 있어요 · 전에 본 목록", staleNotice(null))
        assertEquals(listOf("홈", "다운로드", "문서", "C:\\", "D:\\"), staleCards[1].places.map { it.name })
        assertEquals(true, canWake(wakePc))
        assertEquals(false, canWake(offPc))
        assertEquals(false, canWake(pc.copy(wakeable = true)))
    }

    private val entries = listOf(
        FileEntry("사진", "/Users/stella/Downloads/사진", "dir", mtime = now - 86_400_000),
        FileEntry("프로젝트", "/Users/stella/Downloads/프로젝트", "dir", mtime = now - 3_600_000),
        FileEntry("report-2026-가족여행-일정표-최종본-진짜최종.pdf", "/Users/stella/Downloads/report.pdf", "file", size = 1_258_291, mtime = now, mime = "application/pdf"),
        FileEntry("메모.txt", "/Users/stella/Downloads/메모.txt", "file", size = 2_048, mtime = now - 600_000, mime = "text/plain"),
        FileEntry("IMG_2041.jpg", "/Users/stella/Downloads/IMG_2041.jpg", "file", size = 3_400_000, mtime = now - 7_200_000, mime = "image/jpeg"),
        FileEntry("moonlet-0.1.90.dmg", "/Users/stella/Downloads/moonlet.dmg", "file", size = 148_000_000, mtime = now - 172_800_000),
        FileEntry("바로가기", "/Users/stella/Downloads/바로가기", "link", link = FileLink("/Volumes/T7", "dir"), mtime = now),
        FileEntry(".DS_Store", "/Users/stella/Downloads/.DS_Store", "file", size = 6_148, hidden = true, mtime = now),
    )

    private fun prefs(grid: Boolean = false) = FileViewPrefs(PropertiesSettings(Properties())).also { it.grid(grid) }

    private fun dir(selected: List<String> = emptyList(), truncated: Boolean = false) =
        DirState("server", "맥미니", "/Users/stella/Downloads", "/", "/").also { s ->
            s.entries = entries
            s.total = if (truncated) 6210 else entries.size
            s.truncated = truncated
            s.selected.addAll(selected)
        }

    @Test
    fun arrangesFoldersFirstAndHidesDotFiles() {
        val p = prefs()
        // 폴더(폴더 링크 포함) 먼저, 이름순. 숨김 파일은 빠진다
        assertEquals(listOf("바로가기", "사진", "프로젝트", "IMG_2041.jpg", "moonlet-0.1.90.dmg", "report-2026-가족여행-일정표-최종본-진짜최종.pdf", "메모.txt"),
            p.arrange(entries, "").map { it.name })
        p.sortBy("size")  // 크기 → 큰 것부터
        assertEquals("moonlet-0.1.90.dmg", p.arrange(entries, "").first { !it.isDir }.name)
        p.sortBy("size")  // 다시 누르면 뒤집기
        assertEquals("메모.txt", p.arrange(entries, "").first { !it.isDir }.name)
        assertEquals(listOf("메모.txt"), p.arrange(entries, "메모").map { it.name })
        p.hidden(true)
        assertEquals(true, p.arrange(entries, "").any { it.name == ".DS_Store" })
        assertEquals("1.2MB", sizeText(1_258_291))
        assertEquals("11/15 07:13", stampText(1_700_000_000_000L))  // 2023-11-14T22:13:20Z → 한국 시각
        assertEquals(listOf("STELLA-PC C:" to "C:\\", "Users" to "C:\\Users", "stella" to "C:\\Users\\stella"),
            pathParts("STELLA-PC", "C:\\Users\\stella", "\\", "C:\\"))
        assertEquals(listOf("맥미니" to "/", "Users" to "/Users"), pathParts("맥미니", "/Users", "/", "/"))
    }

    @Test
    fun drawFilesScreens() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val out = File(dir, "png").apply { mkdirs() }
        val phone: Map<String, @Composable () -> Unit> = mapOf(
            "files-home" to { Home() },
            // 준비 안 된 기기(꺼짐·업데이트 필요): 머리 줄만 흐리게 + 알약
            "files-home-off" to { Home(listOf(cards[2], cards[3], cards[1])) },
            "files-dir" to { Folder(dir(), prefs()) },
            "files-dir-grid" to { Folder(dir(), prefs(grid = true)) },
            "files-dir-select" to { Folder(dir(listOf("/Users/stella/Downloads/report.pdf", "/Users/stella/Downloads/메모.txt")), prefs(), selecting = true) },
            "files-transfers" to { Transfers() },
            // 퍼센트 인코딩 이름(LEADER-1077): 앱 바 제목·줄·경로 표시줄이 풀린 한글로, 이름 정렬도 보이는 이름 순서
            "files-dir-encoded" to { Folder(encodedDir(), prefs()) },
            // 노바 켠 위 막대(집주인 지시 LEADER-1293, UX-397) — 앱 화면 actions 순서 그대로: 첫 화면 = [노바]만(폰엔 [닫기] 없음),
            // 폴더·파일 보기 = [노바][⋮]. 실제 화면은 MoonletCore가 있어야 그려져 같은 ScreenScaffold로 흉내 낸다(순서는 FilesNovaTest가 원본에서 고정)
            "files-home-nova" to { Home(nova = true) },
            "files-dir-nova" to { Folder(dir(), prefs(), nova = true) },
            "files-view-nova" to { FileView() },
            // 코드 미리보기 하이라이트(UX-434 6번): 키워드 accent · 글자열 success · 주석 text_muted · 숫자 warning
            "files-view-code-py" to { CodeView("정리.py", SAMPLE_PY) },
            "files-view-code-kt" to { CodeView("Main.kt", SAMPLE_KT) },
            "library-home-nova" to { Library() },
            // 기기 이름·마지막 연결(LEADER-1361 1번): 별칭 맥미니 · 꺼진 기기(3시간 전) · 하루 넘게 꺼진 기기
            "files-home-names" to { Home(nameCards) },
            // 기기 시트: 꺼진 기기(이유 두 줄 → 정보 줄 → [이름 바꾸기]) · 켜진 맥미니(정보 줄 → [이름 바꾸기])
            "files-device-sheet" to { DeviceSheet(offPc) },
            "files-device-sheet-on" to { DeviceSheet(namedMini) },
            // 꺼진 기기(LEADER-1361 2번): 켜기 있는 카드·없는 카드(둘 다 기억한 위치 줄) · 켜는 중 · 시트의 [켜기] · 마지막으로 본 목록(안내 줄)
            "files-home-offline" to { Home(staleCards) },
            "files-home-waking" to { Home(staleCards, waking = setOf(wakePc.id)) },
            "files-device-sheet-wake" to { DeviceSheet(wakePc) },
            "files-dir-stale" to { Folder(staleDir(), prefs(), stale = true) },
            // 주간 정리안 줄(LEADER-1362 3번, UX-435): 앱 바 아래 본문 맨 위 한 줄 — 노바 문양 · "이번 주 정리안 23건" · ›, 그 아래 기기 카드
            "files-home-tidy" to { Home(nova = true, tidy = TidyBrief(7, 23, "23건 — 문서로 옮기기 18 · 휴지통 5")) },
            // 기기끼리 보내기(LEADER-1361 7번): 받는 곳 시트(꺼진 노트북·업데이트 필요 맥은 머리 흐림 + 알약) · "다른 폴더…" 기기 고르기 ·
            // 폴더 고르기 화면(파일 흐림, 맨 아래 [여기로 보내기]) · 전송 띠 한 줄
            "files-send-sheet" to { SendSheet("어디로 보낼까요") { SendPlacesBody(cards, { _, _ -> }, {}) } },
            // 즐겨찾기 있음(DV-14314): 맨 위 즐겨찾기 카드(첫 화면 줄 꼴 그대로, 꺼진 노트북 줄은 흐림 + "· 꺼져 있음") → 기기 묶음
            "files-send-sheet-favs" to {
                SendSheet("어디로 보낼까요") {
                    SendPlacesBody(listOf(cards[0], cards[2]), { _, _ -> }, {}, favorites = favoriteRows(
                        listOf(FileFavorite("server", "/Users/stella/Documents/세금"), FileFavorite("lap-1", "C:\\Users\\stella\\Pictures\\2026 가족여행")),
                        listOf(cards[0].target, cards[2].target)))
                }
            },
            "files-send-devices" to { SendSheet("어느 기기로 보낼까요") { SendDevicesBody(cards) {} } },
            "files-send-picker" to { FolderPickBody("맥미니", "/Users/stella/Downloads", "/", "/", entries, null, {}, {}, {}) },
            "files-send-dock" to { SendDock() },
            // 파일 메뉴 뷰어 열기 실패(LEADER-1360, UX-433 ①'): 오류 글 → [다시] → [노바에게 묻기](TONAL, 간격 Space.MD)
            "files-reader-error-ask" to {
                com.stellaforge.moonlet.ui.reader.Loading("가족여행 사진.zip", null, "묶음을 열 수 없어요 — zip 끝부분이 없어요", {}, {}, onAsk = {})
            },
            // 즐겨찾기·최근 연 파일(LEADER-1361 5번, UP-411 = A): 즐겨찾기 3 → 최근 5 + "더 보기" → 기기 카드. 둘 다 비면 지금 그대로(files-home)
            "files-home-lists" to { Home(lists = true) },
            // 꺼진 기기 줄: 흐리게 + "· 꺼져 있음"
            "files-home-lists-off" to { Home(listOf(cards[2], cards[0]), lists = true, offline = true) },
            // 저장 공간 분석(파일 메뉴 개선 10번, UP-421 = A): 기기 시트 묶음(보통 · 90% 넘음 · 불러오는 중) · 이 PC 시트(이름 바꾸기 없음) ·
            // 분석 화면(큰 파일 · 중복 · 훑는 중 · partial · 빈 결과 · 폴더로 좁힘)
            "files-device-sheet-storage" to { DeviceSheet(namedMini, SheetUsage(usage = FileUsage(500 * gb, 412 * gb, 88 * gb))) },
            "files-device-sheet-storage-full" to { DeviceSheet(namedMini, SheetUsage(usage = FileUsage(500 * gb, 452 * gb, 48 * gb))) },
            "files-device-sheet-storage-loading" to { DeviceSheet(namedMini, SheetUsage(loading = true)) },
            "files-device-sheet-local" to {
                DeviceSheet(FileTarget(LOCAL_TARGET, "이 PC", "local", "macos", online = true, ready = true),
                    SheetUsage(usage = FileUsage(994 * gb, 921 * gb, 73 * gb)), rename = false)
            },
            "files-storage-large" to { Storage(storage()) },
            "files-storage-dup" to { Storage(storage(KIND_DUP)) },
            "files-storage-scanning" to { Storage(storage(scanning = true)) },
            "files-storage-partial" to { Storage(storage(KIND_DUP, partial = true)) },
            "files-storage-empty" to { Storage(storage(KIND_DUP, empty = true)) },
            "files-storage-folder" to { Storage(storage(path = "/Users/stella/Documents/가족")) },
            // 자동 백업(LEADER-1361 8번, UX-434 #8): 이 휴대폰 기기 시트 — 꺼짐(처음, 마지막 줄 없음) · 켜짐 + 마지막 백업 · 실패(danger) · 도는 중
            "files-backup-off" to { BackupSheet(false, null, null) },
            "files-backup-on" to { BackupSheet(true, BackupResult("2026-11-20T18:12:00Z", 24), null) },
            "files-backup-failed" to { BackupSheet(true, BackupResult("2026-11-20T18:12:00Z", 0, "맥미니에 닿지 않아요"), null) },
            "files-backup-running" to { BackupSheet(true, BackupResult("2026-11-20T18:12:00Z", 24), BackupProgress(12, 40)) },
            // 휴지통·되돌리기(LEADER-1361 9번, UP-416 = C): 기기 카드 맨 아래 "휴지통" 줄(개수) · 휴지통 화면 · 폴더의 [되돌리기] 스낵바
            "files-home-trash" to { Home(trash = mapOf("server" to 3)) },
            "files-trash" to { Trash() },
            "files-undo-snackbar" to { Undo(trashedMessage(3)) { Folder(dir(), prefs()) } },
            "files-undo-nova" to { Undo(novaChangedMessage(14)) { Folder(dir(), prefs()) } },
            // 모든 기기에서 찾기(UX-434 4번, PR #1054 — 장면 보강 LEADER-1380): 찾기 칸만 연 첫 화면 ·
            // 결과 있음(맥미니 = 내용 일치 줄 포함, STELLA-PC = 일부만 + 못 찾은 기기 줄 둘) · 결과 없음 · 찾는 중(PC 끝, 맥미니 진행 표시) ·
            // 0개 기기(맥미니 N개, STELLA-PC 0개 — STELLA-PC는 맨 아래 "찾은 파일이 없어요" 회색 줄, issue #1094)
            "files-home-search" to { SearchHome(null) },
            "files-search-results" to { SearchHome(search("보고서", searchProblems + listOf(
                DeviceHits(mini, "/", "/", searching = false, entries = miniHits),
                DeviceHits(pc, "\\", "C:\\", searching = false, entries = pcHits, truncated = true),
            ))) },
            "files-search-empty" to { SearchHome(search("없는이름", listOf(
                DeviceHits(mini, "/", "/", searching = false), DeviceHits(pc, "\\", "C:\\", searching = false)) + searchProblems.take(1))) },
            "files-search-searching" to { SearchHome(search("보고서", listOf(
                DeviceHits(pc, "\\", "C:\\", searching = false, entries = pcHits, truncated = true), DeviceHits(mini, "/", "/")))) },
            "files-search-zero-device" to { SearchHome(search("보고서", listOf(
                DeviceHits(mini, "/", "/", searching = false, entries = miniHits),
                DeviceHits(pc, "\\", "C:\\", searching = false)))) },
        )
        for ((name, content) in phone) {
            File(out, "$name.phone.png").writeBytes(draw(ThemeMode.LIGHT, 360, 780, true, content))
            File(out, "$name.dark.phone.png").writeBytes(draw(ThemeMode.DARK, 360, 780, true, content))
        }
        // PDF·동영상 미리보기(LEADER-1361 6번): 목록·격자 작은 그림(동영상 ▶) · 미리보기 큰 그림 + "눌러서 보기" + [받아서 열기] · PDF 쪽 보기(3 / 12)
        val media: Map<String, @Composable () -> Unit> = mapOf(
            "files-dir-media" to { Folder(mediaDir(), prefs()) },
            "files-dir-media-grid" to { Folder(mediaDir(), prefs(grid = true)) },
            "files-view-pdf" to { MediaView(mediaEntries[0], pageImage) },
            "files-view-video" to { MediaView(mediaEntries[1], sceneImage) },
            "files-view-video-pc" to { MediaView(mediaEntries[1].copy(path = "C:\\Users\\stella\\Videos\\여행.mp4"), null) },  // PC 동영상: 장면 그림 없음 → 아이콘 + 눌러서 재생
            "files-pdf-pages" to {
                val ratios = remember { mutableMapOf<Int, Float>() }
                PdfView("가족여행 안내.pdf", 12, null, mapOf(1 to pageImage, 2 to pageImage), ratios, {}, {})
            },
            // 2배로 키운 첫 쪽 맨 위(#1188): 제목 줄이 앱 바에 가리지 않는다
            "files-pdf-pages-zoom" to { ZoomedPdf() },
        )
        // 데스크톱 두 칸의 오른쪽 칸(창 1600×881): 2배로 키워도 머리 줄(이름·뒤로)을 덮지 않는다(#1188)
        File(out, "files-pdf-pages-zoom.desktop.png").writeBytes(draw(ThemeMode.LIGHT, 980, 881, false, { ZoomedPdf() }, settle = true))
        File(out, "files-pdf-pages-zoom.dark.desktop.png").writeBytes(draw(ThemeMode.DARK, 980, 881, false, { ZoomedPdf() }, settle = true))
        for ((name, content) in media) {
            File(out, "$name.phone.png").writeBytes(draw(ThemeMode.LIGHT, 360, 780, true, content, settle = true))
            File(out, "$name.dark.phone.png").writeBytes(draw(ThemeMode.DARK, 360, 780, true, content, settle = true))
        }
        // 끝까지 내린 폴더(LEADER-971): 제스처 막대 24dp·탭 바 없음 — 마지막 줄이 🔍·[+] 위로 다 올라오고, 그 아래는 fade
        val ended: Map<String, @Composable () -> Unit> = mapOf(
            "files-dir-end" to { Folder(longDir(), prefs(), end = true) },
            "files-dir-grid-end" to { Folder(longDir(), prefs(grid = true), end = true) },
            "files-dir-end-dock" to { Docked { Folder(longDir(), prefs(), end = true) } },
        )
        for ((name, content) in ended) {
            File(out, "$name.phone.png").writeBytes(draw(ThemeMode.LIGHT, 360, 780, true, content, safe = 24.dp))
            File(out, "$name.dark.phone.png").writeBytes(draw(ThemeMode.DARK, 360, 780, true, content, safe = 24.dp))
        }
        for (grid in listOf(false, true)) {
            val tag = if (grid) "files-dir-grid-end" else "files-dir-end"
            val c: @Composable () -> Unit = { Folder(longDir(), prefs(grid), end = true) }
            File(out, "$tag.desktop.png").writeBytes(draw(ThemeMode.LIGHT, 1100, 720, false, c))
            File(out, "$tag.dark.desktop.png").writeBytes(draw(ThemeMode.DARK, 1100, 720, false, c))
        }
        // 넓은 창: 왼쪽 칸 = 기기·위치(첫 화면과 같은 묶음) · 오른쪽 칸 = 폴더 + 열 머리 정렬
        val wide: @Composable () -> Unit = {
            androidx.compose.foundation.layout.Row(Modifier.fillMaxSize()) {
                Box(Modifier.width(360.dp).fillMaxSize().background(MoonletTheme.colors.bgGrouped)) { Home() }
                Box(Modifier.weight(1f).fillMaxSize()) { Folder(dir(), prefs()) }
            }
        }
        // 우클릭 메뉴(LEADER-1016): 파일 = 받기·경로 복사·이름 바꾸기·휴지통으로, 폴더 = 받기 없이 같은 순서
        for ((tag, e) in listOf("files-dir-menu-file" to entries[3], "files-dir-menu-dir" to entries[0])) {
            val c: @Composable () -> Unit = { Folder(dir(), prefs(), menu = e) }
            File(out, "$tag.desktop.png").writeBytes(draw(ThemeMode.LIGHT, 1100, 720, false, c))
        }
        File(out, "files-wide.desktop.png").writeBytes(draw(ThemeMode.LIGHT, 1100, 720, false, wide))
        File(out, "files-wide.dark.desktop.png").writeBytes(draw(ThemeMode.DARK, 1100, 720, false, wide))
    }

    @Composable
    private fun Home(
        shown: List<TargetCard> = cards, nova: Boolean = false, waking: Set<String> = emptySet(), tidy: TidyBrief? = null,
        lists: Boolean = false, offline: Boolean = false, trash: Map<String, Int> = emptyMap(),
    ) {
        val opened = FILES_DIR to mapOf("t" to "server", "p" to "/Users/stella/Downloads")
        val all = cards.map { it.target }
        val favs = if (offline) listOf(FileFavorite("server", "/Users/stella/Documents/세금"), FileFavorite("lap-1", "C:\\Users\\stella\\Pictures\\2026 가족여행"))
            else listOf(FileFavorite("server", "/Users/stella/Documents/세금"), FileFavorite("server", "/Volumes/T7/사진/2026"),
                FileFavorite("pc-1", "C:\\Users\\stella\\Desktop\\학교"))
        val recent = listOf(
            FileRecent("server", "/Users/stella/Downloads/report.pdf", "report-2026-가족여행-일정표-최종본-진짜최종.pdf", "2026-11-20T18:39:30Z"),
            FileRecent(if (offline) "lap-1" else "pc-1", "C:\\Users\\stella\\Downloads\\IMG_2041.jpg", "IMG_2041.jpg", "2026-11-20T18:10:00Z"),
            FileRecent("server", "/Users/stella/Documents/메모.txt", "메모.txt", "2026-11-20T15:40:00Z"),
            FileRecent("pc-1", "C:\\Users\\stella\\Videos\\졸업식.mp4", "졸업식.mp4", "2026-11-19T11:00:00Z"),
            FileRecent("server", "/Users/stella/Documents/세금/2026 연말정산.xlsx", "2026 연말정산.xlsx", "2026-11-14T14:10:00Z"),
            FileRecent("server", "/Users/stella/Downloads/moonlet.dmg", "moonlet-0.1.90.dmg", "2026-11-10T01:00:00Z"),
        ).let { if (offline) it.take(2) else it }
        ScreenScaffold("파일", loading = false, error = null, background = MoonletTheme.colors.bgGrouped,
            actions = { if (nova) NovaButton(FILES_NOVA, { _, _ -> }) }) {
            LazyColumn(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(Space.MD)) {
                tidy?.let { t -> item { TidyRow(t) {} } }
                if (lists) {
                    item { FavoritesCard(favoriteRows(favs, all), {}, onMenu = {}) }
                    item { RecentCard(recentRows(recent, all, now), false, {}, {}, {}) }
                }
                items(shown) {
                    DeviceCard(it, opened, {}, {}, nowMillis = now, waking = it.target.id in waking, onWake = {},
                        trash = trash[it.target.id] ?: 0, onTrash = {})
                }
            }
        }
    }

    /** 휴지통 화면(맥미니) — 앱 바 "휴지통 · 맥미니", 위 안내 한 줄, 줄마다 [되살리기]. 노바가 지운 줄은 둘째 줄 끝 "노바". */
    @Composable
    private fun Trash() {
        val items = listOf(
            TrashEntry(3, "server", "IMG_2041.jpg", "/Users/stella/Pictures/2026 가족여행/IMG_2041.jpg", "owner", "2026-11-20T18:30:00Z"),
            TrashEntry(2, "server", "setup (1).exe", "/Users/stella/Downloads/setup (1).exe", "nova", "2026-11-20T09:40:00Z"),
            TrashEntry(1, "server", "2025 영수증 묶음 — 병원·약국·보험 청구용 최종본.pdf", "/Users/stella/Documents/가족/2025 영수증 묶음 — 병원·약국·보험 청구용 최종본.pdf",
                "owner", "2026-11-17T18:40:00Z"),
        )
        ScreenScaffold("휴지통 · 맥미니", loading = false, error = null, onBack = {}) {
            TrashBody(items, setOf(), {}, nowMillis = now)
        }
    }

    /** 앱 틀의 스낵바 자리에 [되돌리기] 스낵바를 띄운 화면. 앱 틀처럼 화면이 알린 🔍·[+] 위 끝 위에 뜬다(UX-447, issue #1096). */
    @Composable
    private fun Undo(message: String, content: @Composable () -> Unit) {
        val spot = remember { com.stellaforge.moonlet.ui.common.SnackbarSpot() }
        Box(Modifier.fillMaxSize()) {
            androidx.compose.runtime.CompositionLocalProvider(com.stellaforge.moonlet.ui.common.LocalSnackbar provides spot) { content() }
            com.stellaforge.moonlet.ui.common.FrameSnackbar(spot,
                com.stellaforge.moonlet.ui.common.snackbarBottom(0.dp, 0f, spot.composerHeight, spot.floatingTop), Modifier.align(Alignment.BottomCenter))
            androidx.compose.runtime.LaunchedEffect(Unit) {
                spot.host.showSnackbar(message, actionLabel = UNDO, duration = androidx.compose.material3.SnackbarDuration.Indefinite)
            }
        }
    }

    // ---- 모든 기기에서 찾기(UX-434 4번) ----
    private val miniHits = listOf(
        FileEntry("2026 가족여행 보고서.pdf", "/Users/stella/Documents/2026 가족여행 보고서.pdf", "file", size = 1_258_291, mtime = now, mime = "application/pdf", match = "name"),
        FileEntry("보고서", "/Users/stella/Desktop/보고서", "dir", mtime = now - 86_400_000, match = "name"),
        FileEntry("회의 메모.txt", "/Users/stella/Documents/회의 메모.txt", "file", size = 2_048, mtime = now - 3_600_000, mime = "text/plain", match = "content"),
    )
    private val pcHits = listOf(
        FileEntry("보고서_최종.hwp", "C:\\Users\\stella\\Documents\\보고서_최종.hwp", "file", size = 52_000, mtime = now - 7_200_000, match = "name"),
    )
    private val searchProblems = listOf(
        DeviceHits(laptop, "\\", null, searching = false, problem = "꺼져 있어 못 찾았어요"),
        DeviceHits(mac, "/", null, searching = false, problem = "업데이트해야 찾을 수 있어요"),
    )

    private fun search(q: String, devices: List<DeviceHits>) = AllSearch().apply { query = q; this.devices = devices }

    /** 앱 HomeScreen과 같은 짜임: 앱 바 + 목록(결과 또는 기기 카드) + 아래 떠 있는 찾기 칸. [s]가 null이면 찾기 전 첫 화면(🔍만). */
    @Composable
    private fun SearchHome(s: AllSearch?) {
        val search = remember { ScreenSearchState(open = s != null, query = s?.query.orEmpty()) }
        ScreenScaffold("파일", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
            Box(Modifier.fillMaxSize()) {
                LazyColumn(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(Space.MD)) {
                    if (s != null) searchResults(s, thumb = { _, _ -> null }, onOpen = { _, _ -> }, onOpenFolder = { _, _ -> })
                    else items(cards.take(3)) { DeviceCard(it, null, {}, {}, nowMillis = now) }
                }
                ScreenSearch(ALL_SEARCH_SPEC, search, Modifier.align(Alignment.BottomStart).padding(bottom = searchBottom(LocalBottomBarInset.current)))
            }
        }
    }

    /** 앱 BottomSheet 안의 SheetFrame(이름) + 기기 시트 본문 — 화면 아래에 붙여 그린다. */
    @Composable
    private fun DeviceSheet(t: FileTarget, storage: SheetUsage? = null, rename: Boolean = true) {
        Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bgGrouped)) {
            Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(MoonletTheme.colors.surface)) {
                com.stellaforge.moonlet.ui.sdui.SheetFrame(t.name, {}) {
                    DeviceSheetBody(t, onRename = if (rename) ({}) else null, nowMillis = now, onWake = {}, storage = storage, onAnalyze = {})
                }
            }
        }
    }

    // ---- 저장 공간 분석(파일 메뉴 개선 10번) ----
    private val gb = 1024L * 1024 * 1024
    private val mb = 1024L * 1024
    private val day = 86_400_000L

    private fun big(name: String, dir: String, size: Long, atimeDays: Long?, mtimeDays: Long = 400) =
        FileEntry(name, "/Users/stella/$dir/$name", "file", size, now - mtimeDays * day, atime = atimeDays?.let { now - it * day })

    private val largeFiles = listOf(
        big("가족여행 2024.mov", "Movies/2024", 38 * gb / 10, 95),
        big("macOS Sonoma.dmg", "Downloads", 13 * gb, null, 200),
        big("사진 백업.zip", "Documents/가족", 9 * gb, 400),
        big("졸업식.mp4", "Movies", 2 * gb + 300 * mb, 3),
        big("녹음 0312.m4a", "Music", 820 * mb, 30),
        big("보험 서류 모음.pdf", "Documents/보험", 240 * mb, 12),
    )

    private val dupGroups = listOf(
        DupGroup(12 * gb / 10, 24 * gb / 10, listOf(
            big("가족여행.mp4", "Movies", 12 * gb / 10, 90, 900),
            big("가족여행 (1).mp4", "Downloads", 12 * gb / 10, 20, 300),
            big("가족여행 사본.mp4", "Desktop/옮길 것", 12 * gb / 10, 5, 100))),
        DupGroup(300 * mb, 300 * mb, listOf(
            big("계약서.pdf", "Documents/집", 300 * mb, 40, 500),
            big("계약서.pdf", "Downloads", 300 * mb, 40, 60))),
    )

    private fun storage(kind: String = KIND_LARGE, path: String? = null, scanning: Boolean = false, partial: Boolean = false,
                        empty: Boolean = false) = StorageState("server", "맥미니", "/", path).apply {
        this.kind = kind
        if (scanning) this.scanning[kind] = true
        else results[kind] = if (kind == KIND_LARGE) FileScan("/", entries = if (empty) emptyList() else largeFiles, partial = partial)
        else FileScan("/", groups = if (empty) emptyList() else dupGroups, partial = partial)
    }

    @Composable
    private fun Storage(s: StorageState) {
        ScreenScaffold("저장 공간 · ${s.targetName}", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
            StorageList(s, rememberLazyListState(), now)
        }
    }

    /** Android 이 휴대폰 기기 시트 + 자동 백업 묶음(이름 바꾸기 없음 — 서버 기기 목록에 없다). */
    @Composable
    private fun BackupSheet(on: Boolean, last: BackupResult?, progress: BackupProgress?) {
        val phone = FileTarget(com.stellaforge.moonlet.core.files.LOCAL_TARGET, "이 휴대폰", "local", "android", online = true, ready = true)
        Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bgGrouped)) {
            Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(MoonletTheme.colors.surface)) {
                com.stellaforge.moonlet.ui.sdui.SheetFrame(phone.name, {}) {
                    DeviceSheetBody(phone, onRename = null, nowMillis = now, backup = { BackupSection(on, last, progress, {}, {}, nowMillis = now) })
                }
            }
        }
    }

    /** 받는 곳 시트 — 앱 BottomSheet 안 SheetFrame을 화면 아래에 붙여 그린다. */
    @Composable
    private fun SendSheet(title: String, body: @Composable () -> Unit) {
        Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bgGrouped)) {
            Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(MoonletTheme.colors.surface)) {
                com.stellaforge.moonlet.ui.sdui.SheetFrame(title, {}) { body() }
            }
        }
    }

    /** 보내기 중인 전송 띠 + 펼친 줄(맥미니로 보내는 중 · 기다리는 중). */
    @Composable
    private fun SendDock() {
        val label = "작업 PC → 맥미니 · 문서 · 3개"
        val items = listOf(
            TransferItem(1, "report.pdf", "server", "맥미니", up = false, size = 1_000, sent = 1_000, phase = "done", send = label),
            TransferItem(2, "IMG_2041.jpg", "server", "맥미니", up = false, size = 1_000, sent = 450, phase = "sending", send = label),
            TransferItem(3, "메모.txt", "server", "맥미니", up = false, size = 1_000, phase = "queued", send = label),
        )
        Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bgGrouped)) {
            Column(Modifier.fillMaxWidth().background(MoonletTheme.colors.surface).padding(vertical = 8.dp)) {
                items.forEach { TransferRow(it) {} }
            }
            TransferDock(label, 0.48f, {}, Modifier.align(Alignment.BottomCenter).padding(horizontal = 16.dp).padding(bottom = 88.dp), icon = null)
        }
    }

    /** 파일 보기(ViewScreen) 위 막대 `← 메모.txt [노바][⋮]` + 글 미리보기·정보 줄. */
    @Composable
    private fun FileView() {
        val c = MoonletTheme.colors
        ScreenScaffold("메모.txt", loading = false, error = null, onBack = {}, actions = {
            NovaButton(FILES_NOVA, { _, _ -> })
            androidx.compose.material3.IconButton(onClick = {}) { androidx.compose.material3.Icon(MoonletIcons.MoreVert, contentDescription = "더 보기") }
        }) {
            Column(Modifier.fillMaxSize().padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.MD)) {
                Column(Modifier.fillMaxWidth().background(c.surface).padding(Space.MD)) {
                    androidx.compose.material3.Text("장 보기: 우유, 달걀, 사과\n주말: 가족 나들이 일정 정하기", color = c.text)
                }
                androidx.compose.material3.Text("크기 2.0KB · 맥미니 · /Users/stella/Downloads/메모.txt", color = c.textMuted)
            }
        }
    }

    /** 코드 파일 보기 — ViewScreen 글 미리보기 상자와 같은 모양에 [highlightCode]를 입힌 것. */
    @Composable
    private fun CodeView(name: String, code: String) {
        val c = MoonletTheme.colors
        ScreenScaffold(name, loading = false, error = null, onBack = {}) {
            Column(Modifier.fillMaxSize().padding(Space.LG), verticalArrangement = Arrangement.spacedBy(Space.MD)) {
                Column(Modifier.fillMaxWidth().background(c.surface).padding(Space.MD)) {
                    androidx.compose.material3.Text(highlightCode(code, name, c)!!, color = c.text,
                        fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
                        style = androidx.compose.material3.MaterialTheme.typography.bodySmall)
                }
            }
        }
    }

    private val SAMPLE_PY = """
        |# 다운로드 폴더에서 30일 넘은 파일 찾기
        |import os, time
        |
        |def old_files(path: str, days: int = 30):
        |    limit = time.time() - days * 86400
        |    for name in os.listdir(path):
        |        if os.path.getmtime(os.path.join(path, name)) < limit:
        |            yield name  # 오래된 파일
        |
        |print("찾음:", list(old_files('/Users/stella/Downloads')))
    """.trimMargin()

    private val SAMPLE_KT = """
        |/* 장보기 목록 */
        |fun main() {
        |    val items = listOf("우유", "달걀", "사과")
        |    for (i in 0 until items.size) {
        |        // 번호를 붙여 보인다
        |        println("${'$'}{i + 1}. ${'$'}{items[i]}")
        |    }
        |    val total = 3.5e2
        |    if (total > 0x10) return
        |}
    """.trimMargin()

    /** 서재 첫 화면(LibraryScreen) 위 막대 `서재 [노바]` + 이어 읽기. */
    @Composable
    private fun Library() {
        val recs = listOf(
            ReadingRecord("server", "맥미니", "/Users/stella/책/삼국지 3권.txt", 2_100_000, "삼국지 3권.txt", KIND_TEXT, pos = 34, total = 100, openedAt = now - 86_400_000L),
            ReadingRecord("pc-1", "STELLA-PC", "C:\\만화\\원피스 01권.cbz", 48_000_000, "원피스 01권.cbz", KIND_COMIC, "\\", pos = 11, total = 180, openedAt = now - 2 * 86_400_000L),
        )
        ScreenScaffold("서재", loading = false, error = null, background = MoonletTheme.colors.bgGrouped,
            actions = { NovaButton(LIBRARY_NOVA, { _, _ -> }) }) {
            LibraryBody(recs, listOf(mini, pc), false, onOpen = {}, onLong = {}, onSource = {}, cover = { null }, now = now)
        }
    }

    /** 다운로드 폴더 안 퍼센트 인코딩된 이름들(집주인 캡처, LEADER-1077) + 보통 이름·그대로 둘 이름. */
    private val encodedPath = "/Users/stella/Downloads/%5B%EA%B0%80%EC%A1%B1%EC%95%A0+%EB%B2%88%EC%99%B8"
    private val encodedEntries = listOf(
        "%5B%EA%B0%80%EC%A1%B1%EC%95%A0+%EB%B2%88%EC%99%B8+2%5D" to "dir",
        "%EB%82%A8%ED%8E%B8%EC%9D%84+%EC%9C%84%ED%95%B4.txt" to "file",
        "%EA%B0%80%EC%A1%B1%EC%95%A0+1%EA%B6%8C.zip" to "file",
        "메모.txt" to "file",
        "C++ 입문.txt" to "file",
        "100% 완료.txt" to "file",
    ).map { (n, k) -> FileEntry(n, "$encodedPath/$n", k, size = 52_000, mtime = now) }

    private fun encodedDir() = DirState("server", "맥미니", encodedPath, "/", "/").also { s ->
        s.entries = encodedEntries
        s.total = encodedEntries.size
    }

    @Test
    fun encodedNamesSortAndFilterByShownName() {
        val p = prefs()
        // 보이는 이름 순서: 폴더 먼저, 그다음 "100%…" "C++…" "가족애…" "남편을…" "메모"
        assertEquals(listOf("[가족애 번외 2]", "100% 완료.txt", "C++ 입문.txt", "가족애 1권.zip", "남편을 위해.txt", "메모.txt"),
            p.arrange(encodedEntries, "").map { displayName(it.name) })
        // 한글로 찾아도, 원래 이름 조각으로 찾아도 걸린다
        assertEquals(listOf("남편을 위해.txt"), p.arrange(encodedEntries, "남편").map { displayName(it.name) })
        assertEquals(listOf("%EB%82%A8%ED%8E%B8%EC%9D%84+%EC%9C%84%ED%95%B4.txt"), p.arrange(encodedEntries, "%EB%82%A8").map { it.name })
        // 실제 이름·경로는 그대로(열기·이름 바꾸기는 이 값으로)
        assertEquals("$encodedPath/%EB%82%A8%ED%8E%B8%EC%9D%84+%EC%9C%84%ED%95%B4.txt", p.arrange(encodedEntries, "남편").single().path)
    }

    /** 폴더 하나에 줄이 화면을 넘게(끝까지 내리기 그림용). 이름 끝 숫자로 마지막 줄을 알아본다. */
    private fun longDir() = DirState("server", "맥미니", "/Users/stella/workspace", "/", "/").also { s ->
        s.entries = (1..30).map { FileEntry("폴더-%02d".format(it), "/Users/stella/workspace/$it", "dir", mtime = now - it * 3_600_000L) }
        s.total = 30
    }

    /** 앱 FilesFrame처럼 전송 띠를 버튼 줄 바로 위에 띄우고 그 높이를 폴더 화면에 넘긴다. */
    @Composable
    private fun Docked(content: @Composable () -> Unit) {
        var dock by remember { mutableStateOf(0.dp) }
        val density = LocalDensity.current
        Box(Modifier.fillMaxSize()) {
            // 띠 높이를 잰 뒤에 목록을 그린다 — 처음부터 끝까지 내린 자리가 띠 위 여백을 반영하게
            if (dock > 0.dp) CompositionLocalProvider(LocalFilesDock provides dock) { content() }
            TransferDock("⬆ 올리는 중 1/2 · 38%", 0.38f, {}, Modifier.align(Alignment.BottomCenter).padding(horizontal = 16.dp)
                .padding(bottom = filesFloatingTop(LocalBottomBarInset.current, 0.dp) + Space.SM)
                .onSizeChanged { dock = with(density) { it.height.toDp() } })
        }
    }

    @Composable
    private fun Folder(s: DirState, p: FileViewPrefs, selecting: Boolean = false, end: Boolean = false, menu: FileEntry? = null, nova: Boolean = false,
                       stale: Boolean = false) {
        val wide = LocalTopBar.current == null
        val first = if (end) 10_000 else 0
        val body = @Composable {
            // 꺼진 기기의 기억한 목록은 DirScreen처럼 받기·이름 바꾸기·휴지통·[+] 없이 + 안내 줄
            if (stale) FolderBody(s, rememberLazyListState(first), p.arrange(s.entries.orEmpty(), ""), wide, p, { _, _, _ -> }, {}, {}, menu, {},
                null, null, null, {}, null, gridState = rememberLazyGridState(first), notice = staleNotice(s.seenAt))
            else FolderBody(s, rememberLazyListState(first), p.arrange(s.entries.orEmpty(), ""), wide, p, { _, _, _ -> }, {}, {}, menu, {}, {}, {}, {}, {}, {},
                gridState = rememberLazyGridState(first))
        }
        if (selecting) SelectionScaffold(s.selected.size, onClear = {}, actions = {
            androidx.compose.material3.IconButton(onClick = {}) { androidx.compose.material3.Icon(MoonletIcons.ArrowDown, contentDescription = "받기") }
            androidx.compose.material3.IconButton(onClick = {}) { androidx.compose.material3.Icon(MoonletIcons.MoreVert, contentDescription = "더 보기") }
        }, content = body)
        else ScreenScaffold(displayName(s.path.substringAfterLast('/')), loading = false, error = null, onBack = {}, actions = {
            if (nova) NovaButton(FILES_NOVA, { _, _ -> })
            androidx.compose.material3.IconButton(onClick = {}) { androidx.compose.material3.Icon(MoonletIcons.MoreVert, contentDescription = "보기") }
        }, content = body)
    }

    @Composable
    private fun Transfers() {
        val items = listOf(
            TransferItem(1, "report.pdf", "server", "맥미니", up = true, size = 1_000, sent = 1_000, phase = "done"),
            TransferItem(2, "IMG_2041.jpg", "pc-1", "STELLA-PC", up = true, size = 1_000, sent = 1_000, delivered = 400, phase = "delivering"),
            TransferItem(3, "동영상.mp4", "server", "맥미니", up = true, size = 1_000, sent = 380, phase = "sending"),
            TransferItem(4, "큰파일.zip", "server", "맥미니", up = true, size = 1_000, sent = 200, phase = "failed", detail = "도중에 끊겼어요"),
        )
        Box(Modifier.fillMaxSize().background(MoonletTheme.colors.bgGrouped)) {
            Column(Modifier.fillMaxWidth().background(MoonletTheme.colors.surface).padding(vertical = 8.dp)) {
                items.forEach { TransferRow(it) {} }
            }
            TransferDock("⬆ 올리는 중 2/4 · 38%", 0.38f, {}, Modifier.align(Alignment.BottomCenter).padding(horizontal = 16.dp).padding(bottom = 88.dp),
                icon = null)
            // 탭 바 자리(nav) — 띠와 탭 바가 다크에서 명도로 갈리는지 잰다
            Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(72.dp).background(MoonletTheme.colors.nav))
        }
    }

    /** 가짜 PDF 쪽(흰 종이에 글 줄)·동영상 장면(하늘·땅) 그림 — 서버 thumb·page가 주는 JPEG 자리. */
    private fun fakeImage(w: Int, h: Int, page: Boolean): ByteArray {
        val surface = org.jetbrains.skia.Surface.makeRasterN32Premul(w, h)
        val canvas = surface.canvas
        val paint = org.jetbrains.skia.Paint()
        if (page) {
            canvas.clear(0xFFFFFFFF.toInt())
            paint.color = 0xFF2F3A4A.toInt()
            canvas.drawRect(org.jetbrains.skia.Rect.makeXYWH(w * 0.1f, h * 0.08f, w * 0.6f, h * 0.04f), paint)
            paint.color = 0xFF9AA0A6.toInt()
            for (i in 0 until 14) canvas.drawRect(org.jetbrains.skia.Rect.makeXYWH(w * 0.1f, h * (0.18f + i * 0.05f), w * (if (i % 5 == 4) 0.45f else 0.8f), h * 0.015f), paint)
        } else {
            canvas.clear(0xFF7FB2E5.toInt())
            paint.color = 0xFF4F8A4B.toInt()
            canvas.drawRect(org.jetbrains.skia.Rect.makeXYWH(0f, h * 0.62f, w.toFloat(), h * 0.38f), paint)
            paint.color = 0xFFF2C14E.toInt()
            canvas.drawCircle(w * 0.75f, h * 0.28f, h * 0.1f, paint)
        }
        return surface.makeImageSnapshot().encodeToData(EncodedImageFormat.PNG)!!.bytes
    }

    @Composable
    private fun ZoomedPdf() {
        val ratios = remember { mutableMapOf<Int, Float>() }
        PdfView("가족여행 안내.pdf", 12, null, mapOf(1 to pageImage, 2 to pageImage), ratios, {}, {}, initialZoom = 2f)
    }

    private val pageImage by lazy { fakeImage(226, 320, page = true) }
    private val sceneImage by lazy { fakeImage(320, 180, page = false) }

    private val mediaEntries = listOf(
        FileEntry("가족여행 안내.pdf", "/Users/stella/Documents/가족여행 안내.pdf", "file", size = 1_258_291, mtime = now, mime = "application/pdf"),
        FileEntry("여행.mp4", "/Users/stella/Documents/여행.mp4", "file", size = 1_288_490_189, mtime = now - 3_600_000, mime = "video/mp4"),
        FileEntry("IMG_2041.jpg", "/Users/stella/Documents/IMG_2041.jpg", "file", size = 3_400_000, mtime = now - 7_200_000, mime = "image/jpeg"),
        FileEntry("깨진 문서.pdf", "/Users/stella/Documents/깨진 문서.pdf", "file", size = 2_048, mtime = now - 9_000_000, mime = "application/pdf"),  // 그림을 못 만듦 → 아이콘
        FileEntry("메모.txt", "/Users/stella/Documents/메모.txt", "file", size = 2_048, mtime = now - 600_000, mime = "text/plain"),
    )

    private fun mediaDir() = DirState("server", "맥미니", "/Users/stella/Documents", "/", "/").also { s ->
        s.entries = mediaEntries
        s.total = mediaEntries.size
        s.thumbs[mediaEntries[0].path] = pageImage
        s.thumbs[mediaEntries[1].path] = sceneImage
        s.thumbs[mediaEntries[2].path] = sceneImage
        s.thumbs[mediaEntries[3].path] = null
    }

    /** 미리보기(ViewScreen) 위 막대 `← 이름 [노바][⋮]` + 실제 본문 [PreviewBody](앱 안 보기 됨). */
    @Composable
    private fun MediaView(e: FileEntry, img: ByteArray?) {
        ScreenScaffold(displayName(e.name), loading = false, error = null, onBack = {}, actions = {
            NovaButton(FILES_NOVA, { _, _ -> })
            androidx.compose.material3.IconButton(onClick = {}) { androidx.compose.material3.Icon(MoonletIcons.MoreVert, contentDescription = "더 보기") }
        }) {
            PreviewBody(e, "server", "맥미니", img, null, inApp = true, onOpen = {}, onDownload = {})
        }
    }

    /** [safe] = 제스처 막대 높이(앱 Shell처럼 탭 바 없는 화면은 barInset = 그 높이). [settle]이면 그림(coil)이 풀릴 때까지 기다렸다 그린다. */
    private fun draw(mode: ThemeMode, w: Int, h: Int, phone: Boolean, content: @Composable () -> Unit, safe: Dp = 0.dp, settle: Boolean = false): ByteArray {
        val scene = ImageComposeScene(w * 2, h * 2, Density(2f)) {
            CompositionLocalProvider(LocalExtraInsets provides WindowInsets(bottom = safe)) {
                MoonletTheme(mode, 1f) {
                    Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                        if (phone) {
                            val bar = remember { TopBarState() }
                            Box(Modifier.fillMaxSize()) {
                                CompositionLocalProvider(LocalTopBar provides bar, LocalBottomBarInset provides safe) {
                                    Box(Modifier.fillMaxSize().padding(top = 64.dp)) { content() }
                                }
                                MoonletTopBar(bar)
                                // 제스처 막대 자리 표시(앱에선 OS가 그 위에 그린다)
                                if (safe > 0.dp) Box(Modifier.align(Alignment.BottomCenter).padding(bottom = 8.dp).width(108.dp).height(4.dp)
                                    .background(MoonletTheme.colors.textMuted))
                            }
                        } else content()
                    }
                }
            }
        }
        try {
            scene.render(0)
            scene.render(16_000_000L)
            if (settle) {
                Thread.sleep(500)
                scene.render(500_000_000L)
                Thread.sleep(300)
            }
            return scene.render(1_000_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes
        } finally {
            scene.close()
        }
    }
}
