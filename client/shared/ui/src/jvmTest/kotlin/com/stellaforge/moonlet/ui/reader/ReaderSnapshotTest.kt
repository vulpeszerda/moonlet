package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.ImageComposeScene
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Canvas
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Paint
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.russhwolf.settings.PropertiesSettings
import androidx.compose.foundation.lazy.rememberLazyListState
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileRoot
import com.stellaforge.moonlet.core.files.FileRoots
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.ui.files.DirState
import com.stellaforge.moonlet.ui.files.DropOverlay
import com.stellaforge.moonlet.ui.files.FileViewPrefs
import com.stellaforge.moonlet.ui.files.FolderBody
import com.stellaforge.moonlet.ui.files.LibraryBody
import com.stellaforge.moonlet.ui.files.readableOnly
import com.stellaforge.moonlet.ui.files.readingSupporting
import com.stellaforge.moonlet.core.settings.ThemeMode
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.MoonletTopBar
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.TopBarState
import com.stellaforge.moonlet.ui.files.AccessSheet
import com.stellaforge.moonlet.ui.files.DeviceCard
import com.stellaforge.moonlet.ui.files.androidPlaces
import com.stellaforge.moonlet.ui.files.localTarget
import com.stellaforge.moonlet.ui.files.FILES_DIR
import com.stellaforge.moonlet.ui.files.Place
import com.stellaforge.moonlet.ui.files.TargetCard
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import org.jetbrains.skia.Bitmap
import org.jetbrains.skia.EncodedImageFormat
import java.io.File
import java.util.Properties
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 텍스트·만화 뷰어(UX-304 4·5절)와 '파일' 첫 화면 "이어 읽기"(2절) — 누르기 시험 + 스냅샷(MOONLET_UI_SNAPSHOT_DIR이 있을 때만 PNG).
 */
@OptIn(ExperimentalComposeUiApi::class)
class ReaderSnapshotTest {
    private val now = 1_795_200_000_000L
    private val novel = (1..30).joinToString("\n") { i ->
        "제${i}회\n" + "그는 오래된 골목을 지나 강가로 걸었다. 바람이 차가웠고, 멀리서 종소리가 들렸다. 어제의 약속을 떠올리며 발걸음을 재촉했다.\n".repeat(12)
    }
    private val talk = "\"어디 가세요?\"\n\"강가에요.\"\n\"이 추운 날에요?\"\n그는 웃기만 했다.\n".repeat(20)
    private val txt = ReadingRecord("server", "맥미니", "/Users/stella/책/달빛 소설.txt", 2_100_000, "달빛 소설.txt", KIND_TEXT, pos = 0, total = novel.length)
    private val cbz = ReadingRecord("server", "맥미니", "/Users/stella/만화/원피스 01권.cbz", 48_000_000, "원피스 01권.cbz", KIND_COMIC, pos = 0, total = 4)

    /** [theme]가 null이면 색을 고른 적 없는 기본값(앱 따라가기). */
    private fun textPrefs(theme: String? = "white", scroll: Boolean = false) =
        TextPrefs(PropertiesSettings(Properties())).also { p -> theme?.let(p::theme); p.scroll(scroll) }

    private fun comicPrefs(vertical: Boolean = false) = ComicPrefs(PropertiesSettings(Properties())).also { it.vertical(vertical) }

    private fun page(i: Int, w: Int = 600, h: Int = 900): ImageBitmap {
        val bmp = ImageBitmap(w, h)
        val canvas = Canvas(bmp)
        canvas.drawRect(Rect(0f, 0f, w.toFloat(), h.toFloat()), Paint().apply { color = Color.White })
        canvas.drawRect(Rect(40f, 40f, w - 40f, h / 2f), Paint().apply { color = Color(0xFF3B6EA5 + i * 0x101010) })
        canvas.drawRect(Rect(40f, h / 2f + 20f, w / 2f, h - 40f), Paint().apply { color = Color(0xFF444444) })
        return bmp
    }

    private val pages = ComicPages(listOf("1.jpg", "2.jpg", "3.jpg", "4.jpg")) { error("시험은 미리 그린 장만") }
    private fun cache() = PageCache(pages, (0..3).associateWith { page(it) })

    // ---- 누르기 ----

    @Test
    fun textTapsTurnPagesAndCenterShowsBars() {
        var saved: ReadingRecord? = null
        var closed = 0
        val scene = scene(360, 780) {
            TextReader("달빛 소설.txt", novel, ENC_UTF8, ENC_UTF8, txt, textPrefs(), onRecord = { saved = it }, onEncoding = {}, onInfo = {},
                onClose = { closed++ }, now = { now })
        }
        try {
            frames(scene)
            tap(scene, Offset(330f, 400f))      // 오른쪽 1/3 = 다음 쪽
            settle(scene)
            val first = saved!!.pos
            assertTrue(first > 0, "다음 쪽 자리 $first")
            tap(scene, Offset(30f, 400f))       // 왼쪽 1/3 = 이전 쪽
            settle(scene)
            assertEquals(0, saved!!.pos)
            tap(scene, Offset(180f, 400f))      // 가운데 = 막대 → 앱 바 [←]가 보인다
            frames(scene)
            tap(scene, Offset(24f, 32f))
            frames(scene)
            assertEquals(1, closed)
        } finally {
            scene.close()
        }
    }

    /** 읽는 중에 앱이 다크로 바뀌면 바탕이 바로 바뀌고, 읽던 글자가 든 쪽에 머문다. */
    @Test
    fun appThemeChangeRecolorsAndKeepsThePage() {
        var mode by mutableStateOf(ThemeMode.LIGHT)
        var saved: ReadingRecord? = null
        val prefs = textPrefs(null)
        val scene = scene(360, 780) {
            MoonletTheme(mode) { TextReader("달빛 소설.txt", novel, ENC_UTF8, ENC_UTF8, txt, prefs, onRecord = { saved = it }, onEncoding = {}, onInfo = {}, onClose = {}, now = { now }) }
        }
        try {
            frames(scene)
            repeat(3) { tap(scene, Offset(330f, 400f)); frames(scene) }
            settle(scene)
            val reading = saved!!.pos
            assertTrue(reading > 0)
            assertEquals(0xFFFFFFFF.toInt(), corner(scene))
            mode = ThemeMode.DARK
            settle(scene)
            assertEquals(0xFF1E1E1E.toInt(), corner(scene))
            val from = saved!!.pos
            tap(scene, Offset(330f, 400f)); settle(scene)
            assertTrue(reading in from until saved!!.pos, "읽던 글자 $reading 가 쪽 $from..${saved!!.pos} 안에")
        } finally {
            scene.close()
        }
    }

    @Test
    fun followAppSwatchIsSavedWhenPressed() {
        val props = Properties().also { it.setProperty("moonlet.reader.theme", "black") }
        val prefs = TextPrefs(PropertiesSettings(props))
        val scene = scene(360, 780) {
            TextReader("달빛 소설.txt", novel, ENC_UTF8, ENC_UTF8, txt, prefs, {}, {}, {}, {}, initialSheet = TextSheet.VIEW, now = { now })
        }
        try {
            frames(scene); Thread.sleep(400); frames(scene, 60)
            // 첫 칸을 아래에서 위로 — 둘째 줄 '어두움' 다음이 첫 줄 '앱 따라가기'
            val picked = LinkedHashSet<String>()
            var y = 776f
            while (prefs.theme != "app" && y > 400f) { tap(scene, Offset(66f, y)); picked += prefs.theme; y -= 8f }
            assertEquals(listOf("black", "dark", "app"), (listOf("black") + picked).distinct())
            assertEquals("app", props.getProperty("moonlet.reader.theme"))
        } finally {
            scene.close()
        }
    }

    @Test
    fun comicRightToLeftReversesTapZones() {
        for (rtl in listOf(false, true)) {
            var saved: ReadingRecord? = null
            val scene = scene(360, 780) {
                ComicReader("원피스 01권.cbz", pages, cbz.copy(rtl = rtl), comicPrefs(), next = "원피스 02권.cbz", onNext = {},
                    onRecord = { saved = it }, onInfo = {}, onClose = {}, cache = remember { cache() })
            }
            try {
                frames(scene)
                // 왼쪽→오른쪽: 오른쪽 칸 = 다음 · 오른쪽→왼쪽: 왼쪽 칸 = 다음
                tap(scene, Offset(if (rtl) 30f else 330f, 400f))
                Thread.sleep(400) // 두 번 누르기(확대)를 기다린 뒤에야 한 번 누르기로 친다
                frames(scene, 40)
                assertEquals(1, saved?.pos, "rtl=$rtl")
            } finally {
                scene.close()
            }
        }
    }

    @Test
    fun librarySourceRowOpensThatSource() {
        var opened: FileTarget? = null
        val scene = scene(360, 780) {
            ScreenScaffold("서재", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
                LibraryBody(emptyList(), sources(), dropHint = false, onOpen = {}, onLong = {}, onSource = { if (opened == null) opened = it }, now = now)
            }
        }
        try {
            frames(scene)
            // 위에서부터 눌러 내려가 처음 맞는 줄 = 첫 출처(이 휴대폰)
            var y = 0f
            while (opened == null && y < 780f) { tap(scene, Offset(180f, y)); y += 8f }
            assertEquals(LOCAL_TARGET, opened?.id)
        } finally {
            scene.close()
        }
    }

    // ---- 스냅샷 ----

    @Test
    fun drawReaders() {
        val dir = System.getenv("MOONLET_UI_SNAPSHOT_DIR")?.let(::File) ?: return
        val out = File(dir, "png").apply { mkdirs() }
        fun text(theme: String?, bars: Boolean = false, sheet: TextSheet? = null, scroll: Boolean = false): @Composable () -> Unit = {
            TextReader("달빛 소설.txt", novel, ENC_CP949, ENC_CP949, txt.copy(pos = novel.indexOf("제3회"), bookmarks = listOf(novel.indexOf("제3회"))),
                textPrefs(theme, scroll), {}, {}, {}, {}, initialBars = bars, initialSheet = sheet, now = { now })
        }
        val shots: Map<String, @Composable () -> Unit> = mapOf(
            "reader-text-white" to text("white"),
            "reader-text-paper" to text("paper"),
            "reader-text-dark" to text("dark"),
            "reader-text-black" to text("black"),
            "reader-text-bars" to text("paper", bars = true),
            "reader-text-scroll" to text("white", scroll = true),
            // 한 줄짜리 문단이 이어지는 글(대화) — 문단 사이도 줄 간격과 같다(#1198)
            "reader-text-scroll-lines" to {
                TextReader("대화.txt", talk, ENC_UTF8, ENC_UTF8, txt.copy(total = talk.length), textPrefs("white", scroll = true), {}, {}, {}, {}, now = { now })
            },
            "reader-text-view" to text("white", sheet = TextSheet.VIEW),
            "reader-text-more" to text("white", sheet = TextSheet.MORE),
            "reader-comic" to { ComicReader("원피스 01권.cbz", pages, cbz, comicPrefs(), "원피스 02권.cbz", {}, {}, {}, {}, cache = remember { cache() }) },
            "reader-comic-bars" to { ComicReader("원피스 01권.cbz", pages, cbz.copy(pos = 1), comicPrefs(), "원피스 02권.cbz", {}, {}, {}, {}, cache = remember { cache() }, initialBars = true) },
            "reader-comic-rtl-bars" to { ComicReader("원피스 01권.cbz", pages, cbz.copy(pos = 1, rtl = true), comicPrefs(), "원피스 02권.cbz", {}, {}, {}, {}, cache = remember { cache() }, initialBars = true) },
            "reader-comic-vertical" to { ComicReader("원피스 01권.cbz", pages, cbz, comicPrefs(vertical = true), null, {}, {}, {}, {}, cache = remember { cache() }) },
            "reader-comic-view" to { ComicReader("원피스 01권.cbz", pages, cbz, comicPrefs(vertical = true), null, {}, {}, {}, {}, cache = remember { cache() }, initialSheet = true) },
            // 이름 files-home은 FilesSnapshotTest가 쓴다(같은 이름이면 하나가 덮인다)
            "files-home-phone" to { Framed { FilesHome() } },
            "files-access-sheet" to { Framed { FilesHome(); AccessSheet({}, {}) } },
            "library-home" to { Framed { Library(libraryRecords(), sources()) } },
            "library-home-empty-web" to { Framed { Library(emptyList(), sources().drop(1), dropHint = true) } },
            "library-dir" to { Framed { LibraryDir() } },
        )
        for ((name, content) in shots) {
            File(out, "$name.phone.png").writeBytes(png(scene(360, 780, ThemeMode.LIGHT, content)))
            if (name in setOf("reader-text-bars", "reader-comic-bars", "files-home-phone", "reader-text-view", "library-home"))
                File(out, "$name.dark.phone.png").writeBytes(png(scene(360, 780, ThemeMode.DARK, content)))
        }
        // 색을 고른 적 없는 기본값(앱 따라가기)과 그 보기 설정 시트 — 글자 130%에서도 "앱 따라가기"가 한 줄
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) {
            val dark = if (mode == ThemeMode.DARK) ".dark" else ""
            File(out, "reader-text-app$dark.phone.png").writeBytes(png(scene(360, 780, mode, text(null))))
            File(out, "reader-text-app-view$dark.phone.png").writeBytes(png(scene(360, 780, mode, text(null, sheet = TextSheet.VIEW))))
            File(out, "reader-text-app-view-130$dark.phone.png").writeBytes(png(scene(360, 780, mode) {
                MoonletTheme(mode, 1.3f) { text(null, sheet = TextSheet.VIEW)() }
            }))
        }
        // 마지막 장에서 한 번 더 넘기면 "마지막 장이에요 / 다음: …" 카드(열 때는 마지막 장까지만 가므로 눌러서 넘긴다)
        scene(360, 780) {
            ComicReader("원피스 01권.cbz", pages, cbz.copy(pos = 3), comicPrefs(), "원피스 02권.cbz", {}, {}, {}, {}, cache = remember { cache() })
        }.let { scene ->
            frames(scene)
            tap(scene, Offset(330f, 400f))
            Thread.sleep(400)
            frames(scene, 40)
            File(out, "reader-comic-last.phone.png").writeBytes(png(scene))
        }
        // 넓은 창: 뷰어가 창 전체를 덮고 본문 폭은 720dp까지 가운데
        File(out, "reader-text-wide.desktop.png").writeBytes(png(scene(1100, 720, ThemeMode.LIGHT, text("paper", bars = true))))
        File(out, "reader-comic-wide.desktop.png").writeBytes(png(scene(1100, 720, ThemeMode.LIGHT, shots.getValue("reader-comic-bars"))))
        // 데스크톱 서재 홈에 파일을 끌고 올라왔을 때: 점선 테두리 + "놓으면 열어요"(UX-304 6절)
        val desktopSources = sources().let { s -> listOf(localTarget("macos")!!) + s.drop(1) }
        // 넓은 창은 셸 앱 바 없이 화면이 제목 줄을 직접 그린다(LocalTopBar = null)
        val drop: @Composable () -> Unit = {
            CompositionLocalProvider(LocalTopBar provides null) {
                Box(Modifier.fillMaxSize()) { Library(libraryRecords(), desktopSources); DropOverlay() }
            }
        }
        File(out, "library-drop.desktop.png").writeBytes(png(scene(1100, 720, ThemeMode.LIGHT, drop)))
        File(out, "library-drop.dark.desktop.png").writeBytes(png(scene(1100, 720, ThemeMode.DARK, drop)))
    }

    private fun sources() = listOf(
        localTarget("android")!!,
        FileTarget("server", "맥미니", "server", "macos", online = true, ready = true),
        FileTarget("pc-1", "STELLA-PC", "desktop", "windows", online = true, ready = true),
        FileTarget("lap-1", "STELLA-LAPTOP", "desktop", "windows", online = false, ready = false, reason = "offline"),
    )

    /** 서재 이어 읽기 = 전부, 최근 순, "다 읽음"도. */
    private fun libraryRecords() = listOf(
        txt.copy(pos = novel.length * 34 / 100, openedAt = now - 86_400_000L),
        cbz.copy(source = LOCAL_TARGET, sourceName = "이 휴대폰", pos = 11, total = 180, openedAt = now - 2 * 86_400_000L),
        ReadingRecord("pc-1", "STELLA-PC", "C:\\사진\\여행 2025", 0, "여행 2025", KIND_COMIC, "\\", pos = 39, total = 96, openedAt = now - 4 * 86_400_000L),
        // 퍼센트 인코딩 이름(LEADER-1077) → "남편을 위해.txt"로 보인다
        txt.copy(path = "/Users/stella/책/%EB%82%A8%ED%8E%B8%EC%9D%84+%EC%9C%84%ED%95%B4.txt", name = "%EB%82%A8%ED%8E%B8%EC%9D%84+%EC%9C%84%ED%95%B4.txt", finished = true, openedAt = now - 12 * 86_400_000L),
        ReadingRecord("lap-1", "STELLA-LAPTOP", "C:\\만화\\나루토 01.cbz", 30_000_000, "나루토 01.cbz", KIND_COMIC, "\\", pos = 3, total = 200, openedAt = now - 20 * 86_400_000L),
    )

    @Composable
    private fun Library(records: List<ReadingRecord>, sources: List<FileTarget>, dropHint: Boolean = false) {
        ScreenScaffold("서재", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
            LibraryBody(records, sources, dropHint, onOpen = {}, onLong = {}, onSource = {}, cover = { null }, now = now)
        }
    }

    /** 서재에서 연 맥미니 폴더 — 읽을 것만(pdf·mp4 안 보임), [+] 없음, 줄 아래 크기·진행. */
    @Composable
    private fun LibraryDir() {
        val log = remember {
            ReadingLog(PropertiesSettings(Properties())) { now }.also {
                it.touch(ReadingRecord("server", "맥미니", "/Users/stella/만화/원피스 01권.cbz", 48_000_000, "원피스 01권.cbz", KIND_COMIC, pos = 179, total = 180))
                it.touch(ReadingRecord("server", "맥미니", "/Users/stella/만화/삼국지 1권.txt", 2_100_000, "삼국지 1권.txt", KIND_TEXT, pos = 34, total = 100))
            }
        }
        val all = listOf(
            FileEntry("원피스", "/Users/stella/만화/원피스", "dir"),
            FileEntry("원피스 01권.cbz", "/Users/stella/만화/원피스 01권.cbz", "file", 48_000_000),
            FileEntry("원피스 02권.cbz", "/Users/stella/만화/원피스 02권.cbz", "file", 51_000_000),
            FileEntry("원피스 03권.zip", "/Users/stella/만화/원피스 03권.zip", "file", 47_000_000),
            FileEntry("삼국지 1권.txt", "/Users/stella/만화/삼국지 1권.txt", "file", 2_100_000),
            FileEntry("견적서.pdf", "/Users/stella/만화/견적서.pdf", "file", 300_000),
            FileEntry("영상.mp4", "/Users/stella/만화/영상.mp4", "file", 90_000_000),
        )
        val s = remember { DirState("server", "맥미니", "/Users/stella/만화", "/", "/").also { it.entries = all } }
        val p = remember { FileViewPrefs(PropertiesSettings(Properties())) }
        ScreenScaffold("만화", loading = false, error = null, onBack = {}, actions = {
            IconButton(onClick = {}) { Icon(MoonletIcons.MoreVert, contentDescription = "보기") }
        }) {
            FolderBody(s, rememberLazyListState(), p.arrange(readableOnly(all), ""), false, p, { _, _, _ -> }, {}, {}, null, {}, null, null, null, {}, null,
                supporting = { readingSupporting("server", it, log) })
        }
    }

    /** '파일' 첫 화면: 이어 읽기 카드 없이(LEADER-1076) 첫 줄부터 이 휴대폰 → 맥미니 → PC 카드. */
    @Composable
    private fun FilesHome() {
        val mini = FileTarget("server", "맥미니", "server", "macos", online = true, ready = true)
        val laptop = FileTarget("lap-1", "STELLA-LAPTOP", "desktop", "windows", online = false, ready = false, reason = "offline")
        val roots = FileRoots("/Users/stella", listOf(FileRoot("Macintosh HD", "/")), "/", "macos")
        val places = listOf(Place("홈", "/Users/stella", false), Place("다운로드", "/Users/stella/Downloads", false), Place("데스크톱", "/Users/stella/Desktop", false),
            Place("문서", "/Users/stella/Documents", false), Place("Macintosh HD", "/", true))
        ScreenScaffold("파일", loading = false, error = null, background = MoonletTheme.colors.bgGrouped) {
            LazyColumn(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(Space.MD)) {
                // 이 휴대폰(다운로드·문서·내장 저장소) → 맥미니 → PC(UX-304 2절)
                val phone = localTarget("android")!!
                val phoneCard = TargetCard(phone, FileRoots("/storage/emulated/0", emptyList(), "/", "android"), androidPlaces("/storage/emulated/0"), null)
                items(listOf(phoneCard, TargetCard(mini, roots, places, null), TargetCard(laptop, null, emptyList(), null))) {
                    DeviceCard(it, FILES_DIR to emptyMap(), {}, {})
                }
            }
        }
    }

    /** 폰 앱 틀(FilesSnapshotTest와 같음): 앱 바를 그리고 본문은 그 아래부터. 뷰어는 화면을 다 덮으니 쓰지 않는다. */
    @Composable
    private fun Framed(content: @Composable () -> Unit) {
        val bar = remember { TopBarState() }
        Box(Modifier.fillMaxSize()) {
            CompositionLocalProvider(LocalTopBar provides bar, LocalBottomBarInset provides 0.dp) {
                Box(Modifier.fillMaxSize().padding(top = 64.dp)) { content() }
            }
            MoonletTopBar(bar)
        }
    }

    private fun scene(w: Int, h: Int, mode: ThemeMode = ThemeMode.LIGHT, content: @Composable () -> Unit): ImageComposeScene =
        ImageComposeScene(w * 2, h * 2, Density(2f)) {
            MoonletTheme(mode, 1f) {
                Surface(Modifier.fillMaxSize(), color = MoonletTheme.colors.bg) {
                    val bar = remember { TopBarState() }
                    Box(Modifier.fillMaxSize()) {
                        CompositionLocalProvider(LocalTopBar provides bar) { Box(Modifier.fillMaxSize().padding(top = 0.dp)) { content() } }
                    }
                }
            }
        }

    private var clock = 0L

    private fun frames(scene: ImageComposeScene, n: Int = 4) = repeat(n) { clock += 16_000_000L; scene.render(clock) }

    /** 왼쪽 위 끝 = 본문 바탕(ARGB). */
    private fun corner(scene: ImageComposeScene): Int { clock += 16_000_000L; return Bitmap.makeFromImage(scene.render(clock)).getColor(4, 4) }

    /** 자리 기록은 손을 멈추고 0.4초 뒤에 남는다. */
    private fun settle(scene: ImageComposeScene) { frames(scene); Thread.sleep(600); frames(scene) }

    private fun tap(scene: ImageComposeScene, at: Offset) {
        val p = Offset(at.x * 2, at.y * 2)
        val t = clock / 1_000_000
        scene.sendPointerEvent(PointerEventType.Move, p, timeMillis = t)
        scene.sendPointerEvent(PointerEventType.Press, p, timeMillis = t + 5)
        frames(scene, 1)
        scene.sendPointerEvent(PointerEventType.Release, p, timeMillis = t + 40)
        frames(scene, 1)
    }

    private fun png(scene: ImageComposeScene): ByteArray = try {
        frames(scene, 3)
        Thread.sleep(200)
        frames(scene, 3)
        scene.render(clock + 1_000_000_000L).encodeToData(EncodedImageFormat.PNG)!!.bytes
    } finally {
        scene.close()
    }
}
