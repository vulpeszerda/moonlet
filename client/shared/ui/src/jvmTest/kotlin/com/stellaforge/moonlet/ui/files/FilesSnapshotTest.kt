package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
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
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileLink
import com.stellaforge.moonlet.core.files.FileRoot
import com.stellaforge.moonlet.core.files.FileRoots
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.TransferItem
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.components.SelectionScaffold
import com.stellaforge.moonlet.ui.components.TransferDock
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

    private val now = 1_795_200_000_000L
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
        )
        for ((name, content) in phone) {
            File(out, "$name.phone.png").writeBytes(draw(ThemeMode.LIGHT, 360, 780, true, content))
            File(out, "$name.dark.phone.png").writeBytes(draw(ThemeMode.DARK, 360, 780, true, content))
        }
        // 넓은 창: 왼쪽 칸 = 기기·위치(첫 화면과 같은 묶음) · 오른쪽 칸 = 폴더 + 열 머리 정렬
        val wide: @Composable () -> Unit = {
            androidx.compose.foundation.layout.Row(Modifier.fillMaxSize()) {
                Box(Modifier.width(360.dp).fillMaxSize().background(MoonletTheme.colors.bgGrouped)) { Home() }
                Box(Modifier.weight(1f).fillMaxSize()) { Folder(dir(), prefs()) }
            }
        }
        File(out, "files-wide.desktop.png").writeBytes(draw(ThemeMode.LIGHT, 1100, 720, false, wide))
        File(out, "files-wide.dark.desktop.png").writeBytes(draw(ThemeMode.DARK, 1100, 720, false, wide))
    }

    @Composable
    private fun Home(shown: List<TargetCard> = cards) {
        val opened = FILES_DIR to mapOf("t" to "server", "p" to "/Users/stella/Downloads")
        ScreenScaffold("파일", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
            LazyColumn(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(Space.MD)) {
                items(shown) { DeviceCard(it, opened, {}, {}) }
            }
        }
    }

    @Composable
    private fun Folder(s: DirState, p: FileViewPrefs, selecting: Boolean = false) {
        val wide = LocalTopBar.current == null
        val body = @Composable {
            FolderBody(s, rememberLazyListState(), p.arrange(s.entries.orEmpty(), ""), wide, p, { _, _, _ -> }, {}, {}, null, {}, {}, {}, {}, {}, {})
        }
        if (selecting) SelectionScaffold(s.selected.size, onClear = {}, actions = {
            androidx.compose.material3.IconButton(onClick = {}) { androidx.compose.material3.Icon(MoonletIcons.ArrowDown, contentDescription = "받기") }
            androidx.compose.material3.IconButton(onClick = {}) { androidx.compose.material3.Icon(MoonletIcons.MoreVert, contentDescription = "더 보기") }
        }, content = body)
        else ScreenScaffold("Downloads", loading = false, error = null, onBack = {}, actions = {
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

    private fun draw(mode: ThemeMode, w: Int, h: Int, phone: Boolean, content: @Composable () -> Unit): ByteArray {
        val scene = ImageComposeScene(w * 2, h * 2, Density(2f)) {
            MoonletTheme(mode, 1f) {
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                    if (phone) {
                        val bar = remember { TopBarState() }
                        Box(Modifier.fillMaxSize()) {
                            CompositionLocalProvider(LocalTopBar provides bar, LocalBottomBarInset provides 0.dp) {
                                Box(Modifier.fillMaxSize().padding(top = 64.dp)) { content() }
                            }
                            MoonletTopBar(bar)
                        }
                    } else content()
                }
            }
        }
        try {
            scene.render(0)
            scene.render(16_000_000L)
            return scene.render(1_000_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes
        } finally {
            scene.close()
        }
    }
}
