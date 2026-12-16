package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.isCtrlPressed
import androidx.compose.ui.input.pointer.isMetaPressed
import androidx.compose.ui.input.pointer.isSecondaryPressed
import androidx.compose.ui.input.pointer.isShiftPressed
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.ClipboardManager
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import com.stellaforge.moonlet.core.files.BackupProgress
import com.stellaforge.moonlet.core.files.BackupResult
import com.stellaforge.moonlet.core.files.Conflict
import com.stellaforge.moonlet.core.files.PhoneBackup
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileRoots
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.FileFavorite
import com.stellaforge.moonlet.core.files.FileText
import com.stellaforge.moonlet.core.files.FilesHome
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.files.SERVER_TARGET
import com.stellaforge.moonlet.core.files.TidyBrief
import com.stellaforge.moonlet.core.files.TransferItem
import com.stellaforge.moonlet.core.files.UploadSource
import com.stellaforge.moonlet.core.files.sentMessage
import com.stellaforge.moonlet.core.files.withRo
import androidx.compose.material3.SnackbarResult
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.ReportFloatingTop
import com.stellaforge.moonlet.ui.common.LocalTopBar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.ScreenSide
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.chat.chatNative
import com.stellaforge.moonlet.ui.components.BottomFade
import com.stellaforge.moonlet.ui.components.BottomFadeAbove
import com.stellaforge.moonlet.ui.components.NovaButton
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.EmptyState
import com.stellaforge.moonlet.ui.components.FileColumnDate
import com.stellaforge.moonlet.ui.components.FileColumnSize
import com.stellaforge.moonlet.ui.components.FileColumns
import com.stellaforge.moonlet.ui.components.FileTile
import com.stellaforge.moonlet.ui.components.FileTileSize
import com.stellaforge.moonlet.ui.components.FloatingAction
import com.stellaforge.moonlet.ui.components.FloatingHeight
import com.stellaforge.moonlet.ui.components.ListGroup
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.LocalListRowSide
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.MoonletChip
import com.stellaforge.moonlet.ui.components.MoonletDropdownMenu
import com.stellaforge.moonlet.ui.components.MoonletLinearProgress
import com.stellaforge.moonlet.ui.components.MoonletSwitch
import com.stellaforge.moonlet.ui.components.PathBar
import com.stellaforge.moonlet.ui.components.SORT_MTIME
import com.stellaforge.moonlet.ui.components.SORT_NAME
import com.stellaforge.moonlet.ui.components.SORT_SIZE
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.components.SelectionScaffold
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.components.TransferDock
import com.stellaforge.moonlet.ui.components.bleed
import com.stellaforge.moonlet.ui.reader.ApiShelf
import com.stellaforge.moonlet.ui.reader.KIND_COMIC
import com.stellaforge.moonlet.ui.reader.ReadRequest
import com.stellaforge.moonlet.ui.reader.ReaderDialog
import com.stellaforge.moonlet.ui.reader.isComicImage
import com.stellaforge.moonlet.ui.reader.readerKind
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.LocalOpenedLink
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.sdui.NativeScreens
import com.stellaforge.moonlet.ui.sdui.PickedImage
import com.stellaforge.moonlet.ui.sdui.ScreenSearch
import com.stellaforge.moonlet.ui.sdui.ScreenSearchState
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.sdui.fileVideoPlayer
import com.stellaforge.moonlet.ui.sdui.rememberImagePicker
import com.stellaforge.moonlet.ui.sdui.searchBottom
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/*
 * '파일' 메뉴(집주인 지시 LEADER-965, 설계 AR-51, 화면 UX-262 안 B — UP-281).
 * 첫 화면 = 기기마다 카드(위치 줄: 홈·다운로드·데스크톱·문서·드라이브). 넓은 창에서는 이 화면이 왼쪽 칸(사이드바)이 되고 줄을 누르면 오른쪽 칸에 폴더가 열린다.
 * 폴더 = 경로 표시줄 + 목록(또는 격자) · 🔍 거르기 · [+] 올리기·새 폴더 · 길게 눌러 여러 개 고르기. 미리보기 = 그림·글·정보 + [받기].
 * 전송은 앱 전체 하나(core.fileTransfers) — 파일 화면 아래 전송 띠(TransferDock)가 그린다.
 */

/** 노바 대화 화면(chat/new·chat/session·이전 대화)도 이 스택에 앱 화면으로 쌓는다 — 앱 바 [노바](UX-397)를 누르고 뒤로 가면 보던 화면으로. */
internal val FilesScreens = NativeScreens { route, params ->
    when (route) {
        FILES_MENU -> HomeKind
        FILES_DIR -> DirKind
        FILES_VIEW -> ViewKind
        FILES_STORAGE -> StorageKind
        FILES_PDF -> PdfKind
        FILES_PLAY -> PlayKind
        FILES_TRASH -> TrashKind
        else -> chatNative(route, params)
    }
}

private object HomeKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = HomeScreen(host)
}

/** 폴더·미리보기 화면 — '서재' 메뉴 스택(LibraryScreens)도 같은 화면을 쓴다(UX-304 5절, 두 번째 목록을 만들지 않는다). */
internal object DirKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = DirScreen(host)
}

internal object ViewKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = ViewScreen(host)
}

/**
 * 화면 사이에 넘기는 params: t 대상 · tn 대상 이름 · p 경로 · s 구분자 · r 기기 뿌리(경로 표시줄 맨 앞)
 * · ro "1"이면 "읽을 것만 보기"(서재 — txt·zip·cbz·그림·폴더만, [+]·선택·휴지통 없음).
 */
internal fun dirParams(t: FileTarget, path: String, roots: FileRoots, reading: Boolean = false) =
    mapOf("t" to t.id, "tn" to t.name, "p" to path, "s" to roots.sep, "r" to (roots.roots.firstOrNull()?.path ?: roots.sep)) +
        if (reading) mapOf(READING_ONLY to "1") else emptyMap()

internal const val READING_ONLY = "ro"

/** 서재에서 연 폴더인가(링크에 ro=1). */
internal fun isReadingOnly(link: Map<String, String>) = link[READING_ONLY] == "1"

/**
 * 폴더 화면에서 여는 다른 폴더(하위 폴더·경로 표시줄)의 링크 — 같은 기기·뿌리. 서재에서 연 폴더면 계속 "읽을 것만"(ro, LEADER-1076).
 * [link]는 지금 폴더 화면을 연 링크.
 */
internal fun nextDirParams(link: Map<String, String>, path: String): Map<String, String> {
    val sep = link["s"] ?: "/"
    return mapOf("t" to link["t"].orEmpty(), "tn" to link["tn"].orEmpty(), "p" to path, "s" to sep, "r" to (link["r"] ?: sep)) +
        if (isReadingOnly(link)) mapOf(READING_ONLY to "1") else emptyMap()
}

/** 폴더 화면에 보일 줄: 서재(ro)면 폴더와 뷰어로 여는 파일만 남기고, 그 위에서 정렬·숨김·🔍 거르기. */
internal fun dirShown(entries: List<FileEntry>, readingOnly: Boolean, prefs: FileViewPrefs, query: String): List<FileEntry> =
    prefs.arrange(if (readingOnly) readableOnly(entries) else entries, query)

private val FILES_PREFS = FileViewPrefs()

/** 기기마다 첫 화면 위치 줄(이름, 경로, 아이콘). */
internal class Place(val name: String, val path: String, val drive: Boolean)

internal class TargetCard(val target: FileTarget, val roots: FileRoots?, val places: List<Place>, val error: String?)

/** 이 기기 카드의 대상(서버 목록에는 없다). 이 기기 파일을 못 읽는 플랫폼(웹)이면 null. */
internal fun localTarget(os: String?): FileTarget? = os?.let {
    FileTarget(LOCAL_TARGET, if (it == "android") "이 휴대폰" else "이 PC", "local", it, online = true, ready = true)
}

/** 데스크톱 기기의 위치 줄: 홈 + 홈 목록([names])에 있는 다운로드·데스크톱·문서(기기가 많으면 다운로드만) + 드라이브. */
internal fun desktopPlaces(roots: FileRoots, names: Set<String>, few: Boolean): List<Place> {
    val wanted = if (few) listOf("Downloads" to "다운로드", "Desktop" to "데스크톱", "Documents" to "문서") else listOf("Downloads" to "다운로드")
    return buildList {
        add(Place("홈", roots.home, false))
        wanted.filter { it.first in names }.forEach { (dir, label) -> add(Place(label, child(roots.home, dir, roots.sep), false)) }
        roots.roots.forEach { add(Place(it.name, it.path, true)) }
    }
}

/** Android 이 휴대폰의 위치 줄(다운로드·문서·내장 저장소). */
internal fun androidPlaces(home: String) = listOf(
    Place("다운로드", child(home, "Download", "/"), false),
    Place("문서", child(home, "Documents", "/"), false),
    Place("내장 저장소", home, false),
)

/**
 * 파일 첫 화면·받는 곳 시트(LEADER-1361 7번)가 같이 쓰는 기기 목록. "이 휴대폰"/"이 PC"(UX-304 2절)는 맨 앞, 맥미니 앞.
 * 이 PC가 있으면 서버를 거치는 자기 PC 카드는 숨긴다.
 */
internal suspend fun filesTargets(host: NativeHost): List<FileTarget> {
    val files = host.core.files
    val local = localTarget(files.localOs)
    return listOfNotNull(local) + files.targets().filter { local == null || it.id != host.core.device.deviceId }
}

/** 기기마다 위치 줄을 붙인 카드(기기마다 나란히 묻는다). */
internal suspend fun targetCards(host: NativeHost, targets: List<FileTarget>): List<TargetCard> {
    val few = targets.count { it.ready } <= 4
    return coroutineScope { targets.map { t -> async { targetCard(host, t, few) } }.awaitAll() }
}

private suspend fun targetCard(host: NativeHost, t: FileTarget, few: Boolean): TargetCard {
    // 꺼진 기기도 서버가 기억한 시작 정보가 있으면 위치 줄을 보인다(누르면 마지막으로 본 목록, LEADER-1361 2번). 기억이 없으면 지금처럼 머리만
    if (!t.ready && t.reason != "offline") return TargetCard(t, null, emptyList(), null)
    return try {
        val roots = host.core.files.roots(t.id)
        // 이 휴대폰 = 다운로드·문서·내장 저장소(UX-304 2절). 허용 전에는 목록을 못 읽으니 있는지 보지 않는다
        if (t.os == "android") return TargetCard(t, roots, androidPlaces(roots.home), null)
        // 홈·다운로드·데스크톱·문서는 홈 목록에 그 폴더가 있을 때만(UX 2-2). 기기가 4대를 넘으면 홈·다운로드·드라이브만
        val names = runCatching { host.core.files.list(t.id, roots.home).entries.filter { it.isDir }.map { it.name }.toSet() }.getOrDefault(emptySet())
        TargetCard(t, roots, desktopPlaces(roots, names, few), null)
    } catch (e: ApiException) {
        if (!t.ready) TargetCard(t, null, emptyList(), null) else TargetCard(t, null, emptyList(), e.message)
    }
}

// ---- 첫 화면 ----

private class HomeScreen(private val host: NativeHost) : NativeScreen {
    var cards by mutableStateOf<List<TargetCard>?>(null)
    var error by mutableStateOf<String?>(null)
    var loading by mutableStateOf(false)
    var sheet by mutableStateOf<FileTarget?>(null)
    var naming by mutableStateOf<FileTarget?>(null)
    var askAccess by mutableStateOf(false)
    /** 아래 떠 있는 "모든 기기에서 파일 찾기"(UX-434 4번)와 그 결과. 결과 줄에서 띄운 뷰어. */
    val search = ScreenSearchState()
    val found = AllSearch()
    var reading by mutableStateOf<ReadRequest?>(null)
    /** 열린 주간 정리안(LEADER-1362 3번) — 있으면 맨 위 한 줄. 첫 받기·다시 보기 때마다 다시 묻는다(노바가 끝내면 사라지게). */
    var tidy by mutableStateOf<TidyBrief?>(null)
    /** 맨 위 즐겨찾기·최근 연 파일(LEADER-1361 5번). 서버 기기 목록 전체(자기 PC 포함 — 줄의 기기 이름·꺼짐을 알려고). */
    var home by mutableStateOf<FilesHome?>(null)
    var serverTargets by mutableStateOf<List<FileTarget>>(emptyList())
    var recentOpen by mutableStateOf(false)
    /** 길게 누른 줄(true = 즐겨찾기 줄). */
    var rowMenu by mutableStateOf<Pair<HomeRow, Boolean>?>(null)

    /** 기기마다 휴지통 줄 수(LEADER-1361 9번) — 30일 안에 Moonlet에서 지운 것이 있는 기기만 카드 맨 아래 "휴지통" 줄. */
    var trashCounts by mutableStateOf<Map<String, Int>>(emptyMap())

    fun loadHome() {
        host.scope.launch {
            try { home = host.core.files.home() } catch (e: ApiException) { /* 첫 화면은 기기 카드만으로도 쓸 수 있다 — 다음에 다시 */ }
        }
        host.scope.launch { trashCounts = host.core.files.trashCounts() }
    }

    /** 휴지통 화면 — 되살린 뒤 [열기]가 폴더 화면을 열 수 있게 구분자·뿌리를 넘긴다. */
    fun openTrash(card: TargetCard) {
        val t = card.target
        val sep = card.roots?.sep ?: "/"
        host.open(FILES_TRASH, mapOf("t" to t.id, "tn" to t.name, "s" to sep, "r" to (card.roots?.roots?.firstOrNull()?.path ?: sep)))
    }

    /** 줄의 대상(서버 목록에 없으면 null — 지운 기기). */
    private fun targetOf(id: String) = serverTargets.firstOrNull { it.id == id }

    /**
     * 꺼진 기기 줄: 그 폴더(최근 줄은 들어 있는 폴더)를 마지막으로 본 목록이 있으면 그 목록(LEADER-1361 2번),
     * 기억한 목록이 없으면 지금의 꺼짐 안내(기기 시트).
     */
    private fun offlineNotice(row: HomeRow, folder: String = row.path) {
        val t = targetOf(row.target) ?: run { host.toast("그 기기를 찾을 수 없어요"); return }
        host.scope.launch {
            val seen = try { host.core.files.list(t.id, folder); true } catch (x: ApiException) { false }
            if (seen) host.open(FILES_DIR, dirOf(t, folder)) else sheet = t
        }
    }

    private fun dirOf(t: FileTarget, path: String): Map<String, String> {
        val sep = sepOf(path)
        val roots = cards?.firstOrNull { it.target.id == t.id }?.roots
        return mapOf("t" to t.id, "tn" to t.name, "p" to path, "s" to (roots?.sep ?: sep), "r" to (roots?.roots?.firstOrNull()?.path ?: sep))
    }

    fun openFavorite(row: HomeRow) {
        val t = targetOf(row.target)
        if (t == null || row.offline) return offlineNotice(row)
        host.open(FILES_DIR, dirOf(t, row.path))
    }

    /** 최근 줄 누르기: 지금 파일 열기와 같게(뷰어로 여는 파일은 뷰어, 그 밖은 미리보기). 지워졌으면 그 이유를 토스트로. */
    fun openRecent(row: HomeRow) {
        val t = targetOf(row.target)
        if (t == null || row.offline) return offlineNotice(row, parentOf(row.path, sepOf(row.path)))
        host.scope.launch {
            val e = try { host.core.files.stat(t.id, row.path) } catch (x: ApiException) { host.toast(x.message); return@launch }
            val sep = sepOf(row.path)
            val req = readRequest(t.id, t.name, parentOf(row.path, sep), sep, e)
            recordRecent(host, t.id, row.path, e.name)
            if (req != null) reading = req else host.open(FILES_VIEW, mapOf("t" to t.id, "tn" to t.name, "p" to row.path, "s" to sep))
        }
    }

    fun openRecentFolder(row: HomeRow) {
        val t = targetOf(row.target)
        if (t == null || row.offline) return offlineNotice(row, parentOf(row.path, sepOf(row.path)))
        host.open(FILES_DIR, dirOf(t, parentOf(row.path, sepOf(row.path))))
    }

    fun removeRow(row: HomeRow, favorite: Boolean) {
        host.scope.launch {
            try {
                home = if (favorite) host.core.files.removeFavorite(row.target, row.path) else host.core.files.removeRecent(row.target, row.path)
                host.toast(if (favorite) "즐겨찾기에서 뺐어요" else "목록에서 지웠어요")
            } catch (x: ApiException) { host.toast(x.message) }
        }
    }

    private fun dirLink(d: DeviceHits, path: String) =
        mapOf("t" to d.target.id, "tn" to d.target.name, "p" to path, "s" to d.sep, "r" to (d.root ?: d.sep))

    /** 결과 줄 누르기: 폴더 → 폴더 화면, 파일 → 폴더 화면에서 누른 것과 같게(뷰어/미리보기). 넓은 창이면 오른쪽 칸에. */
    fun openHit(d: DeviceHits, e: FileEntry) {
        val t = d.target
        val req = if (e.isDir) null else readRequest(t.id, t.name, parentOf(e.path, d.sep), d.sep, e)
        if (!e.isDir) recordRecent(host, t.id, e.path, e.name)
        when {
            e.isDir -> host.open(FILES_DIR, dirLink(d, e.path))
            req != null -> reading = req
            else -> host.open(FILES_VIEW, mapOf("t" to t.id, "tn" to t.name, "p" to e.path, "s" to d.sep))
        }
    }

    /** 길게 누르기: 들어 있는 폴더 열기. */
    fun openHitFolder(d: DeviceHits, e: FileEntry) = host.open(FILES_DIR, dirLink(d, parentOf(e.path, d.sep)))

    /** 카드 목록은 [filesTargets]와 같게. 즐겨찾기·최근 줄은 서버 기기 전체(자기 PC 포함)에서 찾는다. */
    private suspend fun fetchTargets(): List<FileTarget> {
        val files = host.core.files
        val local = localTarget(files.localOs)
        val all = files.targets()
        serverTargets = all
        return listOfNotNull(local) + all.filter { local == null || it.id != host.core.device.deviceId }
    }

    private suspend fun build(targets: List<FileTarget>) {
        cards = targetCards(host, targets)
    }

    fun load() {
        host.scope.launch {
            loading = true
            launch { tidy = host.core.files.tidy() }
            try {
                build(fetchTargets())
                error = null
            } catch (e: ApiException) {
                host.apiError(e)
                error = e.message
            } finally {
                loading = false
            }
        }
    }

    /** 기기 상태만 다시 묻고, 켜짐·꺼짐 등이 바뀐 기기가 있으면 카드를 다시 만든다(LEADER-1293). 실패는 조용히 — 다음 간격에 다시. */
    suspend fun recheck() {
        if (loading) return
        tidy = host.core.files.tidy()
        trashCounts = host.core.files.trashCounts()
        val targets = try { fetchTargets() } catch (e: ApiException) { return }
        if (targetsChanged(cards?.map { it.target }, targets)) {
            try { build(targets); error = null } catch (e: ApiException) { host.apiError(e) }
        }
    }

    /** 켜는 중인 기기 id — [켜기]가 "켜는 중…"으로 바뀐다. */
    val waking = mutableStateListOf<String>()

    /**
     * [켜기](LEADER-1361 2번): 맥미니가 깨우기 신호를 보내고, [WAKE_WAIT_MS] 안에 기기가 연결되면 카드를 다시 만들어 연다.
     * 넘으면 스낵바로 그 PC 설정을 안내한다.
     */
    fun wake(t: FileTarget) {
        if (t.id in waking) return
        waking += t.id
        host.scope.launch {
            try {
                host.core.files.wake(t.id)
                val until = WAKE_WAIT_MS / WAKE_POLL_MS
                for (i in 0 until until) {
                    delay(WAKE_POLL_MS)
                    recheck()
                    val now = cards?.firstOrNull { it.target.id == t.id }?.target
                    if (now?.online == true) {
                        if (sheet?.id == t.id) sheet = now
                        return@launch
                    }
                }
                host.toast(WAKE_FAILED)
            } catch (e: ApiException) {
                host.toast(e.message)
            } finally {
                waking -= t.id
            }
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        // 화면이 보이는 동안 기기 상태를 다시 본다 — 처음 연 순간의 "꺼져 있음"이 남지 않게(LEADER-1293)
        LaunchedEffect(Unit) {
            if (cards == null) load() else recheck()
            while (true) { delay(TARGETS_RECHECK_MS); recheck() }
        }
        // 즐겨찾기·최근은 화면에 올 때마다, 그리고 옆 칸(넓은 창 폴더)에서 넣고 빼거나 파일을 열 때마다 다시 읽는다
        LaunchedEffect(FilesHomeSignal.version) { loadHome() }
        // 2자 이상 + 0.5초 멈춤이면 기기마다 찾는다. 글을 바꾸면 앞 찾기는 취소, 비우거나 닫으면 기기 카드로
        LaunchedEffect(search.open, search.query, cards != null) {
            val q = search.query.trim()
            val list = cards
            if (!search.open || q.length < SEARCH_MIN_CHARS || list == null) { found.clear(); return@LaunchedEffect }
            delay(ALL_SEARCH_DELAY_MS)
            val access = host.core.localAccess
            runAllSearch(found, q, list, localBlocked = access != null && !access.granted) { t, text -> host.core.files.search(t, text) }
        }
        val c = MoonletTheme.colors
        val opened = LocalOpenedLink.current
        FilesFrame(host, notices = false) {
            ScreenScaffold(
                title = "파일", loading = loading, error = error, onBack = chrome.onBack, background = c.bgGrouped,
                actions = {
                    // [노바]는 [닫기](창 모드일 때만) 바로 왼쪽(UX-397) — 노바는 카드에 보이는 기기 목록을 안다
                    NovaButton(FILES_NOVA, FilesNova.open(host::open), context = { filesHomeNova(cards.orEmpty()) })
                    chrome.onClose?.let { IconButton(onClick = it) { Icon(MoonletIcons.Close, contentDescription = "닫기") } }
                },
                scrolled = host.listState.firstVisibleItemIndex > 0 || host.listState.firstVisibleItemScrollOffset > 0,
            ) {
                val list = cards
                val barInset = LocalBottomBarInset.current
                Box(Modifier.fillMaxSize()) {
                    LazyColumn(
                        Modifier.fillMaxSize().testTag("files-home"),
                        state = host.listState,
                        contentPadding = insetPadding(LocalTopBarInset.current, bottom = barInset + Space.LG + FloatingHeight),
                        verticalArrangement = Arrangement.spacedBy(Space.MD),
                    ) {
                        // 찾는 중이면 기기 카드 대신 결과(UX-434 4번)
                        if (found.active) searchResults(found, thumb = { t, p -> runCatching { host.core.files.thumb(t, p) }.getOrNull() },
                            onOpen = ::openHit, onOpenFolder = ::openHitFolder)
                        else if (list != null) {
                            // 맨 위 = 열린 주간 정리안 한 줄(LEADER-1362 3번, UX-435) → 즐겨찾기 → 최근 연 파일(LEADER-1361 5번, UP-411 = A, 있을 때만) → 기기 카드.
                            // 찾는 중에는 결과가 이 자리까지 대신한다.
                            // 책 이어 읽기 카드는 '서재' 첫 화면에만 둔다(집주인 지시 LEADER-1076) — 즐겨찾기·최근은 그 결정과 다른 것(파일 메뉴의 폴더·파일)
                            tidy?.let { t ->
                                item(key = "tidy") {
                                    TidyRow(t) { FilesNova.open(host::open)(com.stellaforge.moonlet.ui.components.NOVA_NEW_ROUTE, tidyNovaParams(t.id)) }
                                }
                            }
                            val h = home
                            if (h != null && h.favorites.isNotEmpty()) item(key = "#favorites") {
                                FavoritesCard(favoriteRows(h.favorites, serverTargets), ::openFavorite, onMenu = { rowMenu = it to true })
                            }
                            if (h != null && h.recent.isNotEmpty()) item(key = "#recent") {
                                RecentCard(recentRows(h.recent, serverTargets), recentOpen, { recentOpen = true }, ::openRecent, { rowMenu = it to false },
                                    thumb = { t, p -> runCatching { host.core.files.thumb(t, p) }.getOrNull() })
                            }
                            items(list, key = { it.target.id }) { card ->
                                DeviceCard(card, opened, onPlace = { place ->
                                    // 이 휴대폰을 처음 열 때(허용 전) 한 번 "모든 파일 접근" 안내(UX-304 3절)
                                    val access = host.core.localAccess
                                    if (card.target.id == LOCAL_TARGET && access != null && !access.granted) askAccess = true
                                    else host.open(FILES_DIR, dirParams(card.target, place.path, card.roots!!))
                                }, onHead = { sheet = card.target },
                                    waking = card.target.id in waking, onWake = { wake(card.target) },
                                    trash = trashCounts[card.target.id] ?: 0, onTrash = { openTrash(card) })
                            }
                        }
                    }
                    // 폴더 화면의 🔍와 같은 자리·같은 부품 — 바닥에 떠 있다(고정 영역은 앱 바 하나 그대로)
                    ScreenSearch(ALL_SEARCH_SPEC, search, Modifier.align(Alignment.BottomStart).padding(bottom = searchBottom(barInset)).testTag("files-search"))
                    // 스낵바는 🔍 위에 뜬다(UX-447)
                    ReportFloatingTop(searchBottom(barInset) + FloatingHeight)
                }
            }
        }
        reading?.let { r -> Reader(host, r, onChange = { reading = it }, filesMenu = true) }
        sheet?.let { t ->
            val close = { sheet = null }
            // 저장 공간(파일 메뉴 개선 10번): 시트를 열 때만 사용량을 묻는다(기기 목록에는 붙이지 않는다). 꺼진 기기는 묻지 않는다
            var usage by remember(t.id) { mutableStateOf(SheetUsage(loading = t.online)) }
            if (t.online) LaunchedEffect(t.id) {
                usage = SheetUsage(loading = true)  // [켜기]로 켜진 뒤 시트가 그대로 열려 있을 때도
                usage = try { SheetUsage(usage = host.core.files.usage(t.id)) } catch (e: ApiException) { SheetUsage(error = e.message) }
            }
            val card = cards?.firstOrNull { it.target.id == t.id }
            BottomSheet(close) {
                SheetFrame(t.name, close) {
                    val backup = host.core.backup
                    DeviceSheetBody(t, onRename = if (t.id == LOCAL_TARGET) null else ({ naming = t }), waking = t.id in waking, onWake = { wake(t) },
                        storage = usage, onAnalyze = {
                            close()
                            val access = host.core.localAccess
                            if (t.id == LOCAL_TARGET && access != null && !access.granted) askAccess = true
                            else host.open(FILES_STORAGE, storageParams(t, card?.roots))
                        },
                        backup = if (backup != null && hasBackupSheet(t, true)) ({ BackupControls(host, backup) }) else null)
                }
            }
        }
        naming?.let { t ->
            NameDialog("기기 이름", t.name, onDismiss = { naming = null }, allowBlank = true) { typed ->
                naming = null
                host.scope.launch {
                    try {
                        val renamed = host.core.files.renameTarget(t.id, typed)
                        if (sheet?.id == t.id) sheet = renamed
                        host.toast(renamedToast(typed))
                        load()
                    } catch (e: ApiException) {
                        host.toast(e.message)
                    }
                }
            }
        }
        if (askAccess) AccessSheet(onAllow = { askAccess = false; host.core.localAccess?.request() }, onClose = { askAccess = false })
        rowMenu?.let { (row, favorite) ->
            val close = { rowMenu = null }
            BottomSheet(close) {
                SheetFrame(row.title, close) {
                    HomeRowSheetBody(favorite, onRemove = { close(); removeRow(row, favorite) }, onOpenFolder = { close(); openRecentFolder(row) })
                }
            }
        }
    }
}

/** Android "모든 파일 접근" 안내. [허용하러 가기]는 설정 화면을 연다 — 돌아와 다시 누르면 열린다. */
@Composable
internal fun AccessSheet(onAllow: () -> Unit, onClose: () -> Unit) {
    val c = MoonletTheme.colors
    BottomSheet(onClose) {
        SheetFrame("이 휴대폰 파일 열기", onClose) {
            Column(Modifier.padding(horizontal = Inset.PAGE).padding(bottom = Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                Text("다운로드·문서 폴더의 책과 그림을 열려면 '모든 파일 접근'을 한 번 허용해 주세요.", style = MaterialTheme.typography.bodyLarge, color = c.text)
                Text("설정에서 Moonlet을 켜고 돌아오면 돼요. 파일은 이 휴대폰 안에서만 읽어요.", style = MaterialTheme.typography.bodyMedium, color = c.textMuted)
                MoonletButton("허용하러 가기", onAllow, Modifier.fillMaxWidth().testTag("access-allow"))
            }
        }
    }
}

/**
 * 뷰어 한 벌을 이 화면 위에 띄운다. "파일 정보"는 뷰어를 닫고 지금의 미리보기 화면(fs_preview)을 연다(UX-304 3절).
 * 위 막대 [노바]는 서재 노바(그 책)를 스택 맨 위에 연다(UX-397). 뷰어는 창(Dialog)이라 위에 대화 화면이 쌓인 동안은 내린다 — 노바가 뷰어 뒤에 깔리지 않고,
 * 뒤로 오면 같은 책을 다시 띄워 기록한 자리(읽는 자리는 쪽을 넘길 때마다 기록)에서 연다. 그림 폴더는 처음 누른 그림(start) 대신 기록한 쪽으로.
 */
@Composable
internal fun Reader(host: NativeHost, r: ReadRequest, onChange: (ReadRequest?) -> Unit, filesMenu: Boolean = false) {
    val shelf = remember(host) { ApiShelf(host.core) }
    if (host.covered { route, params -> chatNative(route, params) != null }) return
    ReaderDialog(r, shelf,
        onInfo = { f -> onChange(null); host.push(FILES_VIEW, mapOf("t" to f.source, "tn" to f.sourceName, "p" to f.path, "s" to f.sep)) },
        onOpen = { onChange(it) }, onClose = { onChange(null) },
        onNova = { seen ->
            onChange(r.copy(start = null))
            host.push(com.stellaforge.moonlet.ui.components.NOVA_NEW_ROUTE,
                com.stellaforge.moonlet.ui.components.novaParams(novaPlace(LIBRARY_NOVA, "book", r.source, r.path), seen))
        },
        // 열기 실패 화면의 [노바에게 묻기](UX-433 ①'): 파일 메뉴에서 연 뷰어만. 뷰어를 닫고 파일 노바 새 대화 — 첫 질문은 채워만 둔다
        onAskFiles = if (!filesMenu) null else { f, error ->
            onChange(null)
            FilesNova.open(host::push)(com.stellaforge.moonlet.ui.components.NOVA_NEW_ROUTE, askWhyNotOpen(f, error))
        })
}

/** 열리지 않은 파일을 파일 노바에게 묻는 새 대화 params: 대상 `files:file:<기기>:<경로>` · 보던 화면(파일 정보 + 뷰어 오류) · 첫 질문(채워만 둠). */
internal fun askWhyNotOpen(f: ReadRequest, error: String): Map<String, String> =
    com.stellaforge.moonlet.ui.components.novaParams(novaPlace(FILES_NOVA, "file", f.source, f.path),
        fileNova(f.sourceName, f.path, FileEntry(f.name, f.path, if (f.folder) "dir" else "file", f.size), null) + "\n뷰어 열기 실패: $error") +
        (com.stellaforge.moonlet.ui.components.NOVA_PROMPT_PARAM to WHY_NOT_OPEN)

internal const val WHY_NOT_OPEN = "이 파일이 왜 안 열리는지 봐 줘"

/** 분석 화면 params(기기 홈 또는 [path] 폴더로 좁혀). */
internal fun storageParams(t: FileTarget, roots: FileRoots?, path: String? = null): Map<String, String> {
    val sep = roots?.sep ?: "/"
    return mapOf("t" to t.id, "tn" to t.name, "s" to sep, "r" to (roots?.roots?.firstOrNull()?.path ?: sep)) +
        if (path != null) mapOf("p" to path) else emptyMap()
}

/**
 * 기기 시트(LEADER-1361 1번): 준비 안 됐으면 이유 두 줄 → 정보 줄(OS·상태·마지막 연결·원래 이름) → 저장 공간(개선 10번, 켜진 기기만)
 * → 자동 백업(8번, Android "이 휴대폰"만 [backup]) → [이름 바꾸기].
 * 이 휴대폰/이 PC 시트는 [onRename] = null — 서버 기기 목록에 없어 이름을 못 바꾼다.
 */
@Composable
internal fun DeviceSheetBody(
    t: FileTarget, onRename: (() -> Unit)?, nowMillis: Long? = null, waking: Boolean = false, onWake: (() -> Unit)? = null,
    storage: SheetUsage? = null, onAnalyze: (() -> Unit)? = null, backup: (@Composable () -> Unit)? = null,
) {
    val c = MoonletTheme.colors
    Column(Modifier.padding(horizontal = Inset.PAGE).padding(bottom = Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
        if (!t.ready) {
            Text(t.detail ?: "이 기기는 지금 열 수 없어요", style = MaterialTheme.typography.bodyLarge, color = c.text)
            Text(reasonHint(t.reason, t.os), style = MaterialTheme.typography.bodyMedium, color = c.textMuted)
        }
        (if (nowMillis != null) deviceInfoLines(t, nowMillis) else deviceInfoLines(t)).forEach {
            Text(it, style = MaterialTheme.typography.bodyMedium, color = c.text)
        }
        // 깨울 수 있는 꺼진 PC면 카드 머리와 같은 [켜기](LEADER-1361 2번)
        if (canWake(t) && onWake != null) WakeButton(waking, onWake, Modifier.fillMaxWidth().testTag("sheet-wake"))
        // 꺼진 기기는 묶음을 숨긴다 — 위 "꺼져 있음"이 이미 있다
        if (t.online && storage != null && onAnalyze != null) Box(Modifier.padding(vertical = Space.SM)) { DeviceStorage(storage, onAnalyze) }
        backup?.invoke()
        onRename?.let { MoonletButton("이름 바꾸기", it, Modifier.fillMaxWidth().testTag("device-rename"), variant = ButtonVariant.TONAL) }
    }
}

/**
 * 기기 시트의 "자동 백업" 묶음(LEADER-1361 8번, UX-434 #8): 스위치 줄 → 마지막 백업 한 줄(처음이면 없음) → [지금 백업].
 * 늘 보이는 버튼은 늘지 않는다 — 시트 안에만 있다.
 */
@Composable
internal fun BackupSection(
    on: Boolean, last: BackupResult?, progress: BackupProgress?, onToggle: (Boolean) -> Unit, onRunNow: () -> Unit, nowMillis: Long? = null,
) {
    val c = MoonletTheme.colors
    CompositionLocalProvider(LocalListRowSide provides 0.dp) {
        ListRow("자동 백업", Modifier.testTag("backup-row"), supporting = BACKUP_HINT, supportingStyle = MaterialTheme.typography.labelSmall,
            trailing = { MoonletSwitch(on, onToggle, Modifier.testTag("backup-switch")) })
    }
    (if (nowMillis != null) backupLastLine(last, nowMillis) else backupLastLine(last))?.let {
        Text(it, style = MaterialTheme.typography.bodyMedium, color = if (last?.error != null) c.danger else c.text, modifier = Modifier.testTag("backup-last"))
    }
    MoonletButton(backupButtonLabel(progress), onRunNow, Modifier.fillMaxWidth().testTag("backup-now"), variant = ButtonVariant.TONAL,
        loading = progress != null)
}

/** 이 휴대폰 시트에 싣는 자동 백업 — 스위치(처음 켤 때 사진 권한)와 [지금 백업](맥미니 꺼짐·로그인 풀림은 스낵바로). */
@Composable
internal fun BackupControls(host: NativeHost, backup: PhoneBackup) {
    val on by backup.enabled.collectAsState()
    val last by backup.last.collectAsState()
    val progress by backup.progress.collectAsState()
    BackupSection(on, last, progress,
        onToggle = { want ->
            host.scope.launch { if (!backup.setEnabled(want) && want) host.toast(BACKUP_DENIED) }
        },
        // 시트를 닫거나 폴더로 들어가도 이어 돈다(메뉴 범위). 도는 중에 다시 누르면 run이 null — 아무 일 없음
        onRunNow = {
            host.work.launch {
                val r = backup.run("now") ?: return@launch
                r.error?.let { host.toast(it) }
            }
        })
}

/** Android "이 휴대폰" 카드 머리가 기기 시트(자동 백업)를 여나 — 백업이 있는 앱(Android)만. 데스크톱 "이 PC"는 지금처럼 안 연다. */
internal fun hasBackupSheet(t: FileTarget, backupAvailable: Boolean) = backupAvailable && t.id == LOCAL_TARGET && t.os == "android"

/** 꺼져 있고 맥미니가 깨울 수 있는 데스크톱인가 — [켜기]를 보인다. */
internal fun canWake(t: FileTarget) = !t.online && t.wakeable && t.kind == "desktop"

/** [켜기] — 누르면 "켜는 중…"(진행 원)으로 바뀌고 다시 눌러도 무시한다. */
@Composable
internal fun WakeButton(waking: Boolean, onWake: () -> Unit, modifier: Modifier = Modifier, small: Boolean = false) =
    MoonletButton(if (waking) "켜는 중…" else "켜기", onWake, modifier, variant = ButtonVariant.TONAL, loading = waking,
        padding = if (small) PaddingValues(horizontal = Space.MD) else null)

/** 기기 이름 창의 [확인]: 빈 칸이면 별칭을 지워 원래 이름으로 돌린다. 결과 토스트 글. */
internal fun renamedToast(typed: String) = if (typed.isBlank()) "원래 이름으로 돌렸어요" else "이름을 바꿨어요"

@Composable
internal fun DeviceCard(
    card: TargetCard, opened: Pair<String, Map<String, String>>?, onPlace: (Place) -> Unit, onHead: (() -> Unit)?,
    nowMillis: Long? = null,
    waking: Boolean = false,
    onWake: (() -> Unit)? = null,
    /** Moonlet에서 지운 것(30일 안) 수 — 0보다 크면 위치 줄 맨 아래 "휴지통" 줄(LEADER-1361 9번). */
    trash: Int = 0,
    onTrash: (() -> Unit)? = null,
) {
    val c = MoonletTheme.colors
    val t = card.target
    val sub = if (nowMillis != null) deviceSubline(t, nowMillis) else deviceSubline(t)
    MoonletCard(Modifier.fillMaxWidth().testTag("device-${t.id}"), variant = CardVariant.ELEVATED) {
        // 머리 = 기기 이름 + OS(꺼졌으면 마지막 연결). 준비 안 된 기기는 머리만 흐리게(글자는 4.5:1 넘게 — text_muted) + 상태 알약.
        // 머리를 누르면(데스크톱은 우클릭도) 기기 시트 — 이 휴대폰/이 PC는 onHead = null(LEADER-1361 1번)
        Row(
            Modifier.fillMaxWidth().testTag("device-head-${t.id}")
                .let { m ->
                    if (onHead == null) m
                    else m.combinedClickable(onClick = onHead).pointerInput(t.id) {
                        awaitPointerEventScope {
                            while (true) {
                                val ev = awaitPointerEvent()
                                if (ev.type == PointerEventType.Press && ev.buttons.isSecondaryPressed) { onHead(); ev.changes.forEach { it.consume() } }
                            }
                        }
                    }
                }
                .padding(horizontal = Inset.PAGE, vertical = Space.MD),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(MoonletIcons.Computer, contentDescription = null, tint = if (t.ready) c.accent else c.textMuted, modifier = Modifier.size(20.dp))
            Column(Modifier.weight(1f).padding(start = Space.SM)) {
                Text(t.name, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold, color = if (t.ready) c.text else c.textMuted)
                // 한 줄 고정 — [켜기]가 "켜는 중…"으로 넓어져도 줄이 꺾여 카드 높이가 바뀌지 않게(DV-14343)
                sub?.let { Text(it, style = MaterialTheme.typography.labelSmall, color = c.textMuted, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.testTag("device-sub-${t.id}")) }
            }
            // 깨울 수 있는 꺼진 PC는 알약 자리에 [켜기](LEADER-1361 2번), 그 밖은 지금처럼 알약
            if (canWake(t) && onWake != null) WakeButton(waking, onWake, Modifier.testTag("wake-${t.id}"), small = true)
            else if (!t.ready) StatusIndicator(reasonPill(t.reason), if (t.reason == "offline") "idle" else "blocked")
        }
        card.error?.let { Text(it, color = c.danger, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(horizontal = Inset.PAGE).padding(bottom = Space.MD)) }
        val trashRow = trash > 0 && onTrash != null
        if (card.places.isNotEmpty() || trashRow) {
            HorizontalDivider(thickness = 0.5.dp, color = c.line)
            ListGroup(card.places.map { place ->
                @Composable {
                    val selected = opened?.first == FILES_DIR && opened.second["t"] == t.id && opened.second["p"] == place.path
                    ListRow(place.name, leading = { Icon(if (place.drive) MoonletIcons.Computer else placeIconOf(place.name), contentDescription = null, modifier = Modifier.size(24.dp)) },
                        modifier = (if (selected) Modifier.background(c.accentSoft) else Modifier).testTag("place-${t.id}-${place.name}"),
                        onClick = { onPlace(place) })
                }
            } + if (!trashRow) emptyList() else listOf<@Composable () -> Unit>(@Composable {
                // 위치 줄 맨 아래 "휴지통" + 끝에 개수 — Moonlet에서 지운 것이 30일 안에 있을 때만(LEADER-1361 9번)
                val selected = opened?.first == FILES_TRASH && opened.second["t"] == t.id
                ListRow("휴지통", leading = { Icon(MoonletIcons.Delete, contentDescription = null, modifier = Modifier.size(24.dp)) },
                    trailing = { Text("$trash", style = MaterialTheme.typography.labelMedium, color = c.textMuted) },
                    modifier = (if (selected) Modifier.background(c.accentSoft) else Modifier).testTag("trash-${t.id}"),
                    onClick = { onTrash?.invoke() })
            }))
        }
    }
}

// ---- 폴더 ----

/**
 * 파일 노바가 파일을 바꿀 수 있어(이름 바꾸기·옮기기·휴지통·새 폴더, LEADER-1361) 폴더 목록을 다시 읽을 때를 센다.
 * - 노바를 연 뒤 폴더로 돌아오면(휴대폰 — 폴더 화면이 다시 그려진다) 다시 읽는다: [opened]가 본 값과 다르면.
 * - 넓은 창에서 폴더가 옆 칸에 남아 있으면 서버 ui 알림 주제 [TOPIC](노바가 쓴 뒤 서버가 보냄)으로 다시 읽는다.
 */
internal object FilesNova {
    const val TOPIC = "files"
    var opened = 0
        private set

    fun open(push: (String, Map<String, String>) -> Unit): (String, Map<String, String>) -> Unit = { route, params ->
        opened++
        push(route, params)
    }
}

/** 폴더 화면 상태(화면 스택과 떼어 둬 시험에서 그대로 그린다). */
internal open class DirState(val target: String, val targetName: String, val path: String, val sep: String, val root: String?) {
    /** 마지막으로 읽을 때의 [FilesNova.opened] — 다르면 노바를 다녀온 것이라 다시 읽는다. */
    var novaSeen = FilesNova.opened

    /** 처음 그릴 때 또는 노바를 다녀왔을 때 읽는다. 읽었으면 true. */
    fun loadIfStale(): Boolean {
        if (entries != null && novaSeen == FilesNova.opened) return false
        novaSeen = FilesNova.opened
        load()
        return true
    }

    var entries by mutableStateOf<List<FileEntry>?>(null)
    var total by mutableStateOf(0)
    var truncated by mutableStateOf(false)
    var error by mutableStateOf<String?>(null)
    var loading by mutableStateOf(false)
    /** 기기가 꺼져 서버가 기억한 목록([seenAt]에 본 것)을 보이는 중 — 폴더 들어가기만 된다(LEADER-1361 2번). */
    var stale by mutableStateOf(false)
    var seenAt by mutableStateOf<String?>(null)
    val selected = mutableStateListOf<String>()
    var anchor: String? = null
    val search = ScreenSearchState()
    val thumbs = mutableStateMapOf<String, ByteArray?>()
    open fun load() {}
    open suspend fun thumb(path: String): ByteArray? = null
}

private class DirScreen(val host: NativeHost) : NativeScreen,
    DirState(host.link["t"].orEmpty(), host.link["tn"].orEmpty(), host.link["p"].orEmpty(), host.link["s"] ?: "/", host.link["r"]) {

    /** 띄운 뷰어 — 화면 상태에 둔다: 뷰어에서 노바를 열었다 돌아와도 같은 책을 다시 띄운다(UX-397). */
    var reading by mutableStateOf<ReadRequest?>(null)

    override suspend fun thumb(path: String): ByteArray? = if (stale) null else runCatching { host.core.files.thumb(target, path) }.getOrNull()

    override fun load() {
        host.scope.launch {
            loading = true
            try {
                val l = host.core.files.list(target, path)
                entries = l.entries
                total = l.total
                truncated = l.truncated
                stale = l.stale
                seenAt = l.seenAt
                if (stale) selected.clear()
                error = null
            } catch (e: ApiException) {
                host.apiError(e)
                error = e.message
            } finally {
                loading = false
            }
        }
    }

    /** 노바 알림이 몰려 와도(쓰기마다 한 번) 마지막 것만 — 묶음 하나에 스낵바 하나. */
    private var novaCheck: Job? = null

    /**
     * 노바가 파일을 바꾼 뒤 다시 읽을 때(LEADER-1361 9번): 마지막 노바 묶음을 아직 안 알렸으면 "노바가 N개를 바꿨어요" + [되돌리기].
     * 되돌리기는 서버가 묶음 전부를 한꺼번에.
     */
    private fun checkNova(snackbar: SnackbarHostState) {
        novaCheck?.cancel()
        novaCheck = host.scope.launch {
            delay(NOVA_SETTLE_MS)
            val change = host.core.files.novaChange() ?: return@launch
            if (change.undone || change.logId <= FilesUndo.novaShown) return@launch
            FilesUndo.novaShown = change.logId
            showUndo(snackbar, UndoNotice(novaChangedMessage(change.count)) { host.core.files.undo(change.logId) }) { load() }
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        val snackbar = LocalSnackbar.current?.host ?: remember { SnackbarHostState() }
        LaunchedEffect(Unit) {
            val novaBack = entries != null && novaSeen != FilesNova.opened  // 노바를 다녀와 다시 읽는다
            if (loadIfStale() && novaBack) checkNova(snackbar)
        }
        LaunchedEffect(Unit) { host.core.fileTransfers.changed.collect { (t, d) -> if (t == target && d == path) load() } }
        LaunchedEffect(Unit) { host.core.ui.invalidations.collect { if (FilesNova.TOPIC in it) { load(); checkNova(snackbar) } } }
        // 미리보기에서 휴지통으로 보내고 떠나 온 경우 — 그 [되돌리기]를 여기서 띄운다
        LaunchedEffect(FilesUndo.pending) {
            val n = FilesUndo.pending ?: return@LaunchedEffect
            FilesUndo.pending = null  // 키가 바뀌어 이 효과는 다시 돈다 — 스낵바는 화면 scope에서 띄운다(취소되지 않게)
            load()
            host.scope.launch { showUndo(snackbar, n) { load() } }
        }
        val c = MoonletTheme.colors
        val prefs = FILES_PREFS
        var viewSheet by remember { mutableStateOf(false) }
        var addSheet by remember { mutableStateOf(false) }
        var menuFor by remember { mutableStateOf<FileEntry?>(null) }
        var selMenu by remember { mutableStateOf(false) }
        var renaming by remember { mutableStateOf<FileEntry?>(null) }
        var mkdir by remember { mutableStateOf(false) }
        var trashing by remember { mutableStateOf<List<FileEntry>?>(null) }
        var sending by remember { mutableStateOf<List<FileEntry>?>(null) }
        // 서재의 "읽을 것만 보기"(UX-304 5절): txt·zip·cbz·그림·폴더만, [+]·선택·휴지통 없음, 줄 아래 크기·진행
        val readingOnly = isReadingOnly(host.link)
        val shown = remember(entries, prefs.sort, prefs.desc, prefs.hidden, search.query) {
            dirShown(entries.orEmpty(), readingOnly, prefs, search.query)
        }
        val byPath = remember(entries) { entries.orEmpty().associateBy { it.path } }
        val chosen = selected.mapNotNull { byPath[it] }
        val wide = LocalTopBar.current == null
        val name = displayName(path.trimEnd(sep.first()).substringAfterLast(sep.first()).ifEmpty { path })
        val transfers = host.core.fileTransfers
        // 이 기기 폴더: 받기·올리기 없음(서버를 거치지 않는다). 새 폴더·이름 바꾸기·휴지통은 그대로
        val local = target == LOCAL_TARGET
        val conflict = remember { mutableStateOf<ConflictAsk?>(null) }
        val clipboard = LocalClipboardManager.current
        fun copyPaths(paths: List<String>) = copyPathsTo(clipboard, paths)?.let { host.toast(it) }
        val picker = rememberImagePicker(max = 50, anyFile = true) { picked ->
            transfers.upload(target, targetName, path, picked.map { it.source() }) { file, rest ->
                val ask = ConflictAsk(file, rest)
                conflict.value = ask
                ask.answer.await().also { conflict.value = null }
            }
        }
        // 처음 폴더 화면을 열 때 한 번만(UX 2-5)
        LaunchedEffect(Unit) {
            if (!prefs.hintShown && !readingOnly) {
                prefs.hintShown()
                snackbar.showSnackbar("길게 누르면 여러 개를 고를 수 있어요", withDismissAction = true)
            }
        }
        fun open(e: FileEntry) {
            // txt → 텍스트 뷰어 · zip·cbz → 만화 뷰어 · 그림 → 그 폴더 그림 전부를 그 장부터 · 그 밖 → 지금처럼 미리보기(UX-304 4절)
            val req = readRequest(target, targetName, path, sep, e)
            // 파일 메뉴에서 연 파일만 최근 목록에(LEADER-1361 5번) — 서재(ro)에서 연 책·만화는 넣지 않는다
            if (!e.isDir && !readingOnly) recordRecent(host, target, e.path, e.name)
            when {
                e.isDir -> host.push(FILES_DIR, nextDirParams(host.link, e.path))
                req != null -> reading = req
                else -> host.push(FILES_VIEW, mapOf("t" to target, "tn" to targetName, "p" to e.path, "s" to sep) +
                    if (readingOnly) mapOf(READING_ONLY to "1") else emptyMap())
            }
        }
        fun download(e: FileEntry) {
            transfers.download(target, targetName, e)
            recordRecent(host, target, e.path, e.name)
        }
        // 폴더 ⋮(보기) 시트의 "즐겨찾기에 넣기/빼기" 한 줄 — 파일 메뉴의 서버 기기 폴더만(이 기기·서재 아님)
        val canFavorite = !local && !readingOnly
        var favorites by remember { mutableStateOf<List<FileFavorite>?>(null) }
        LaunchedEffect(viewSheet) {
            if (viewSheet && canFavorite) favorites = try { host.core.files.home().favorites } catch (x: ApiException) { null }
        }
        val isFavorite = favorites?.any { it.target == target && it.path == path }
        fun toggleFavorite(on: Boolean) {
            host.scope.launch {
                try {
                    favorites = (if (on) host.core.files.addFavorite(target, path) else host.core.files.removeFavorite(target, path)).favorites
                    FilesHomeSignal.bump()
                    host.toast(if (on) "즐겨찾기에 넣었어요" else "즐겨찾기에서 뺐어요")
                } catch (x: ApiException) { snackbar.showSnackbar(x.message, withDismissAction = true) }
            }
        }
        fun tap(e: FileEntry, toggle: Boolean = false, range: Boolean = false) {
            when {
                readingOnly -> open(e)
                range && anchor != null -> {
                    val keys = shown.map { it.path }
                    val a = keys.indexOf(anchor)
                    val b = keys.indexOf(e.path)
                    if (a >= 0 && b >= 0) keys.subList(minOf(a, b), maxOf(a, b) + 1).forEach { if (it !in selected) selected += it }
                }
                toggle || selected.isNotEmpty() -> { if (e.path in selected) selected -= e.path else selected += e.path; anchor = e.path }
                else -> open(e)
            }
        }
        // 꺼진 기기의 기억한 목록: 기억한 폴더만 들어간다(먼저 물어 보고, 없으면 스낵바). 파일 누르기·받기·바꾸기는 없다
        fun openStale(p: String) {
            host.scope.launch {
                try {
                    host.core.files.list(target, p)
                    host.push(FILES_DIR, nextDirParams(host.link, p))
                } catch (x: ApiException) {
                    snackbar.showSnackbar(if (x.code == "offline") STALE_UNSEEN else x.message, withDismissAction = true)
                }
            }
        }
        val body: @Composable () -> Unit = {
            if (stale) FolderBody(this, host.listState, shown, wide, prefs, onTap = { e, _, _ -> if (e.isDir) openStale(e.path) }, onLong = {},
                onMenu = { menuFor = it }, menuFor = menuFor, closeMenu = { menuFor = null }, download = null, rename = null, trash = null,
                onPath = ::openStale, onAdd = null, copyPath = { copyPaths(listOf(it.path)) }, notice = staleNotice(seenAt))
            else if (readingOnly) FolderBody(this, host.listState, shown, wide, prefs, onTap = ::tap, onLong = {},
                onMenu = { menuFor = it }, menuFor = menuFor, closeMenu = { menuFor = null }, download = null, rename = null, trash = null,
                onPath = { p -> host.push(FILES_DIR, nextDirParams(host.link, p)) },
                onAdd = null, copyPath = { copyPaths(listOf(it.path)) }, supporting = { readingSupporting(target, it) })
            else FolderBody(this, host.listState, shown, wide, prefs, onTap = ::tap, onLong = { e -> if (e.path !in selected) selected += e.path; anchor = e.path },
                onMenu = { menuFor = it }, menuFor = menuFor, closeMenu = { menuFor = null },
                download = if (local) null else { e -> download(e) }, rename = { renaming = it }, trash = { trashing = listOf(it) },
                onPath = { p -> host.push(FILES_DIR, nextDirParams(host.link, p)) },
                onAdd = { addSheet = true }, copyPath = { copyPaths(listOf(it.path)) }, send = { sending = listOf(it) })
        }
        FilesFrame(host) {
            if (selected.isNotEmpty()) SelectionScaffold(selected.size, onClear = { selected.clear() }, actions = {
                if (!local) IconButton(onClick = { chosen.filter { !it.isDir }.forEach { download(it) }; selected.clear() },
                    modifier = Modifier.testTag("sel-download")) { Icon(MoonletIcons.ArrowDown, contentDescription = "받기") }
                Box {
                    IconButton(onClick = { selMenu = true }, modifier = Modifier.testTag("sel-menu")) { Icon(MoonletIcons.MoreVert, contentDescription = "더 보기") }
                    MoonletDropdownMenu(selMenu, onDismissRequest = { selMenu = false }) {
                        DropdownMenuItem(text = { Text("경로 복사") }, modifier = Modifier.testTag("sel-copy-path"),
                            onClick = { selMenu = false; copyPaths(chosen.map { it.path }); selected.clear() })
                        // 기기끼리 보내기(LEADER-1361 7번) — 고른 것 중 파일만(폴더는 보내지 않는다)
                        DropdownMenuItem(text = { Text("다른 기기로 보내기") }, enabled = chosen.any { !it.isDir }, modifier = Modifier.testTag("sel-send"),
                            onClick = { selMenu = false; sending = chosen.filter { !it.isDir }; selected.clear() })
                        // 고른 것을 파일 노바에게(UX-433 ③): 그 폴더 대상 새 대화, '보던 화면' 맨 앞에 고른 파일 경로. 폴더만 골라도 보인다
                        DropdownMenuItem(text = { Text("노바에게 묻기") }, modifier = Modifier.testTag("sel-ask-nova"), onClick = {
                            selMenu = false
                            val paths = chosen.map { it.path }
                            selected.clear()
                            FilesNova.open(host::push)(com.stellaforge.moonlet.ui.components.NOVA_NEW_ROUTE,
                                com.stellaforge.moonlet.ui.components.novaParams(novaPlace(FILES_NOVA, "dir", target, path),
                                    chosenNova(paths, dirNova(targetName, path, shown, total, false))))
                        })
                        DropdownMenuItem(text = { Text("이름 바꾸기") }, enabled = chosen.size == 1, onClick = { selMenu = false; renaming = chosen.firstOrNull() })
                        DropdownMenuItem(text = { Text("모두 선택") }, onClick = { selMenu = false; shown.forEach { if (it.path !in selected) selected += it.path } })
                        DropdownMenuItem(text = { Text("휴지통으로") }, onClick = { selMenu = false; trashing = chosen })
                    }
                }
            }, content = body)
            else ScreenScaffold(
                title = name, loading = loading, error = error, onBack = chrome.onBack ?: chrome.onClose,
                actions = {
                    // [노바]는 [⋮] 바로 왼쪽(UX-397). 서재에서 연 폴더(ro)는 서재 노바 — 읽을거리 이름만 넘긴다
                    NovaButton(novaPlace(if (readingOnly) LIBRARY_NOVA else FILES_NOVA, "dir", target, path), FilesNova.open(host::push),
                        context = { dirNova(targetName, path, shown, total, readingOnly) })
                    IconButton(onClick = { viewSheet = true }, modifier = Modifier.testTag("dir-menu")) { Icon(MoonletIcons.MoreVert, contentDescription = "보기") }
                },
                scrolled = host.listState.firstVisibleItemIndex > 0,
                content = body,
            )
        }
        // 서재(읽을 것만)·꺼진 기기의 기억한 목록에서는 분석을 열지 않는다
        if (viewSheet) ViewSheet(prefs, favorite = if (canFavorite) isFavorite else null,
            onFavorite = { on -> viewSheet = false; toggleFavorite(on) },
            onBigFiles = if (readingOnly || stale) null else ({
                host.push(FILES_STORAGE, mapOf("t" to target, "tn" to targetName, "s" to sep, "r" to (root ?: sep), "p" to path))
            })) { viewSheet = false }
        if (addSheet) {
            val close = { addSheet = false }
            BottomSheet(close) {
                SheetFrame("$name 에 더하기", close) {
                    Column(Modifier.padding(bottom = Space.LG)) {
                        if (picker != null && !local) ListRow("파일 올리기(여러 개)", leading = { Icon(MoonletIcons.ArrowUp, contentDescription = null) },
                            modifier = Modifier.testTag("add-upload"), onClick = { close(); picker() })
                        ListRow("새 폴더", leading = { Icon(MoonletIcons.Folder, contentDescription = null) }, modifier = Modifier.testTag("add-folder"),
                            onClick = { close(); mkdir = true })
                    }
                }
            }
        }
        renaming?.let { e ->
            RenameDialog(e.name, onClose = { renaming = null }) { to ->
                host.scope.launch {
                    try {
                        val renamed = host.core.files.rename(target, e.path, to)
                        selected.clear()
                        load()
                        // 바로 [되돌리기](LEADER-1361 9번) — 원래 이름으로
                        showUndo(snackbar, UndoNotice("이름을 바꿨어요") { host.core.files.undoRename(target, renamed, e.name) }) { load() }
                    } catch (x: ApiException) { snackbar.showSnackbar(x.message, withDismissAction = true) }
                }
            }
        }
        if (mkdir) NameDialog("새 폴더", "새 폴더", onDismiss = { mkdir = false }) { new ->
            mkdir = false
            host.scope.launch {
                try { host.core.files.mkdir(target, child(path, new, sep)); load() }
                catch (x: ApiException) { snackbar.showSnackbar(x.message, withDismissAction = true) }
            }
        }
        trashing?.let { list ->
            AlertDialog(
                onDismissRequest = { trashing = null },
                text = { Text("${list.size}개를 휴지통으로 옮길까요?") },
                confirmButton = {
                    TextButton(onClick = {
                        trashing = null
                        host.scope.launch {
                            try {
                                val r = host.core.files.trash(target, list.map { it.path })
                                selected.clear()
                                load()
                                FilesHomeSignal.bump()  // 첫 화면 "휴지통" 줄
                                // 바로 [되돌리기](LEADER-1361 9번) — 보낸 것 전부를 원래 자리로. 못 보낸 것이 있으면 그 이유는 다음 스낵바로
                                if (r.done.isNotEmpty()) launch { showUndo(snackbar, UndoNotice(trashedMessage(r.done.size)) { host.core.files.undoTrash(target, r) }) { load() } }
                                r.failed.firstOrNull()?.let { f -> launch { snackbar.showSnackbar(f.message, withDismissAction = true) } }
                            } catch (x: ApiException) { snackbar.showSnackbar(x.message, withDismissAction = true) }
                        }
                    }, Modifier.testTag("trash-confirm")) { Text("휴지통으로") }
                },
                dismissButton = { TextButton(onClick = { trashing = null }) { Text("취소") } },
            )
        }
        conflict.value?.let { ConflictSheet(it) }
        sending?.let { list -> SendFlow(host, target, targetName, list) { sending = null } }
        // 서재에서 연 폴더(readingOnly)의 뷰어에는 [노바에게 묻기]가 없다(UX-433 ①' — 파일 메뉴 뷰어만)
        reading?.let { r -> Reader(host, r, onChange = { reading = it }, filesMenu = !readingOnly) }
    }
}

/** 폴더 [dir]에서 [e]를 누르면 열 뷰어 요청(뷰어로 안 여는 파일이면 null). 그림은 그 폴더 그림 전부를 그 장부터. */
internal fun readRequest(target: String, targetName: String, dir: String, sep: String, e: FileEntry): ReadRequest? {
    val kind = readerKind(e) ?: return null
    if (isComicImage(e.name)) {
        val folder = dir.trimEnd(sep.first()).substringAfterLast(sep.first()).ifEmpty { dir }
        return ReadRequest(target, targetName, dir, folder, 0, sep, KIND_COMIC, folder = true, start = e.name)
    }
    return ReadRequest(target, targetName, e.path, e.name, e.size, sep, kind)
}

/**
 * [경로 복사](집주인 지시 LEADER-1016): 그 기기에서의 절대 경로를 고른 순서대로 줄바꿈으로 이어 클립보드에 넣고,
 * 띄울 짧은 알림 글을 돌려준다(경로가 없으면 null — 아무것도 안 함).
 */
internal fun copyPathsTo(clipboard: ClipboardManager, paths: List<String>): String? {
    if (paths.isEmpty()) return null
    clipboard.setText(AnnotatedString(paths.joinToString("\n")))
    return if (paths.size == 1) "경로를 복사했어요" else "경로 ${paths.size}개를 복사했어요"
}

/** 같은 이름 충돌 물음(UX 2-8). 남은 파일 수 [rest]가 있으면 "남은 N개도 같게". */
internal class ConflictAsk(val name: String, val rest: Int) {
    val answer = CompletableDeferred<Pair<Conflict, Boolean>>()
}

@Composable
internal fun ConflictSheet(ask: ConflictAsk) {
    val c = MoonletTheme.colors
    var all by remember { mutableStateOf(false) }
    val pick = { k: Conflict -> ask.answer.complete(k to all); Unit }
    BottomSheet({ pick(Conflict.SKIP) }) {
        SheetFrame("같은 이름이 있어요: ${displayName(ask.name)}", { pick(Conflict.SKIP) }) {
            Column(Modifier.padding(horizontal = Inset.PAGE).padding(bottom = Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                MoonletButton("둘 다 두기(이름 바꿈)", { pick(Conflict.RENAME) }, Modifier.fillMaxWidth().testTag("conflict-rename"))
                MoonletButton("바꾸기 — 있던 파일은 휴지통", { pick(Conflict.REPLACE) }, Modifier.fillMaxWidth().testTag("conflict-replace"), variant = ButtonVariant.OUTLINED)
                MoonletButton("건너뛰기", { pick(Conflict.SKIP) }, Modifier.fillMaxWidth(), variant = ButtonVariant.TEXT)
                if (ask.rest > 0) Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(all, { all = it })
                    Text("남은 ${ask.rest}개도 같게", color = c.text, style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun FolderBody(
    s: DirState,
    listState: androidx.compose.foundation.lazy.LazyListState,
    shown: List<FileEntry>,
    wide: Boolean,
    prefs: FileViewPrefs,
    onTap: (FileEntry, Boolean, Boolean) -> Unit,
    onLong: (FileEntry) -> Unit,
    onMenu: (FileEntry) -> Unit,
    menuFor: FileEntry?,
    closeMenu: () -> Unit,
    /** null이면 받기 없음(이 기기 폴더 — 이미 이 기기에 있다). */
    download: ((FileEntry) -> Unit)?,
    /** null이면 이름 바꾸기·휴지통 없음(서재 "읽을 것만 보기"). */
    rename: ((FileEntry) -> Unit)?,
    trash: ((FileEntry) -> Unit)?,
    onPath: (String) -> Unit,
    /** null이면 [+] 없음(서재). */
    onAdd: (() -> Unit)?,
    copyPath: (FileEntry) -> Unit = {},
    /** 줄 아래 글(서재 = 크기·진행, 돌려준 값이 null이면 줄 없음). 이 칸이 null이면 지금의 크기·수정일. */
    supporting: ((FileEntry) -> String?)? = null,
    gridState: androidx.compose.foundation.lazy.grid.LazyGridState = androidx.compose.foundation.lazy.grid.rememberLazyGridState(),
    /** 목록 맨 위 안내 한 줄(꺼진 기기의 "…에 본 목록", LEADER-1361 2번). */
    notice: String? = null,
    /** 파일 줄 ⋮의 "다른 기기로 보내기"(LEADER-1361 7번). null이면 없음(서재). */
    send: ((FileEntry) -> Unit)? = null,
) {
    val c = MoonletTheme.colors
    val barInset = LocalBottomBarInset.current
    val top = LocalTopBarInset.current
    // 🔍·[+] 줄 위 끝(전송 띠가 보이면 띠 위 끝) — SDUI 화면(ServerScreen)과 같은 식. 목록 아래 여백은 그 위 [BottomFadeAbove]까지라
    // 끝까지 내리면 마지막 줄이 버튼·제스처 막대에 가리지 않고 fade도 받지 않는다(LEADER-971).
    val floatingTop = filesFloatingTop(barInset, LocalFilesDock.current)
    val bottom = floatingTop + BottomFadeAbove
    val parts = pathParts(s.targetName, s.path, s.sep, s.root).mapIndexed { i, (label, p) -> (if (i == 0) label else displayName(label)) to p }
    // 줄: 우클릭(데스크톱)은 메뉴, ⌘/Ctrl 클릭은 하나 더 고르기, Shift 클릭은 범위 — 그 밖은 열기(선택 중이면 고르기)
    fun Modifier.pointer(e: FileEntry) = pointerInput(e.path) {
        awaitPointerEventScope {
            while (true) {
                val ev = awaitPointerEvent()
                if (ev.type != PointerEventType.Press) continue
                val m = ev.keyboardModifiers
                when {
                    ev.buttons.isSecondaryPressed -> { onMenu(e); ev.changes.forEach { it.consume() } }
                    m.isCtrlPressed || m.isMetaPressed -> { onTap(e, true, false); ev.changes.forEach { it.consume() } }
                    m.isShiftPressed -> { onTap(e, false, true); ev.changes.forEach { it.consume() } }
                }
            }
        }
    }
    @Composable
    fun ContextMenu(e: FileEntry) {
        MoonletDropdownMenu(menuFor?.path == e.path, onDismissRequest = closeMenu) {
            if (!e.isDir && download != null) DropdownMenuItem(text = { Text("받기") }, onClick = { closeMenu(); download(e) })
            if (!e.isDir && send != null) DropdownMenuItem(text = { Text("다른 기기로 보내기") }, onClick = { closeMenu(); send(e) },
                modifier = Modifier.testTag("menu-send"))
            DropdownMenuItem(text = { Text("경로 복사") }, onClick = { closeMenu(); copyPath(e) }, modifier = Modifier.testTag("menu-copy-path"))
            rename?.let { f -> DropdownMenuItem(text = { Text("이름 바꾸기") }, onClick = { closeMenu(); f(e) }) }
            trash?.let { f -> DropdownMenuItem(text = { Text("휴지통으로") }, onClick = { closeMenu(); f(e) }) }
        }
    }
    @Composable
    fun Picture(e: FileEntry, size: Dp) {
        // 그림·PDF 첫 장·동영상 한 장면(LEADER-1361 6번) — 못 만들면 아이콘
        if (e.hasPicture) {
            val bytes by produceState(s.thumbs[e.path], e.path) {
                if (!s.thumbs.containsKey(e.path)) {
                    s.thumbs[e.path] = null
                    value = s.thumb(e.path)
                    s.thumbs[e.path] = value
                }
            }
            if (bytes != null) {
                Box(contentAlignment = Alignment.Center) {
                    AsyncImage(bytes, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.size(size).clip(RoundedCornerShape(if (size > 48.dp) 12.dp else 6.dp)))
                    if (e.isVideo) PlayBadge(if (size > 48.dp) 40.dp else 20.dp)
                }
                return
            }
        }
        Icon(e.icon(), contentDescription = null, tint = if (e.isDir) c.accent else c.textMuted, modifier = Modifier.size(if (size > 48.dp) 40.dp else 24.dp))
    }
    val headItems: @Composable () -> Unit = {
        PathBar(parts, onPath, Modifier.padding(horizontal = Inset.PAGE - 6.dp))
        notice?.let {
            Text(it, style = MaterialTheme.typography.labelMedium, color = c.textMuted,
                modifier = Modifier.padding(horizontal = Inset.PAGE, vertical = Space.XS).testTag("stale-note"))
        }
        if (wide && !prefs.grid) FileColumns(prefs.sort, prefs.desc, prefs::sortBy)
    }
    Box(Modifier.fillMaxSize().bleed(ScreenSide)) {
        val list = s.entries
        when {
            list == null && s.error == null -> {}
            s.error != null && list == null -> Column(Modifier.padding(insetPadding(top)).padding(Inset.PAGE)) {
                EmptyState(s.error.orEmpty(), icon = MoonletIcons.Warning, error = true, button = { MoonletButton("다시", { s.load() }, variant = ButtonVariant.TONAL) })
            }
            prefs.grid -> LazyVerticalGrid(
                GridCells.Adaptive(FileTileSize), Modifier.fillMaxSize().padding(horizontal = Inset.PAGE).testTag("files-grid"),
                state = gridState,
                contentPadding = insetPadding(top, bottom = bottom),
                horizontalArrangement = Arrangement.spacedBy(Space.SM), verticalArrangement = Arrangement.spacedBy(Space.MD),
            ) {
                item(span = { GridItemSpan(maxLineSpan) }) { Column { headItems() } }
                if (shown.isEmpty()) item(span = { GridItemSpan(maxLineSpan) }) { EmptyState("빈 폴더예요", icon = MoonletIcons.Folder) }
                items(shown, key = { it.path }) { e ->
                    Box {
                        FileTile(displayName(e.name), e.path in s.selected, onClick = { onTap(e, false, false) }, onLongClick = { onLong(e) },
                            modifier = Modifier.pointer(e).testTag("tile-${e.name}")) { Picture(e, FileTileSize) }
                        ContextMenu(e)
                    }
                }
                if (s.truncated) item(span = { GridItemSpan(maxLineSpan) }) { TruncatedNote(s.total) }
            }
            else -> LazyColumn(
                Modifier.fillMaxSize().testTag("files-list"),
                state = listState,
                contentPadding = insetPadding(top, bottom = bottom),
            ) {
                item(key = "#head") { Column { headItems() } }
                if (shown.isEmpty()) item(key = "#empty") { Box(Modifier.padding(Inset.PAGE)) { EmptyState(if (s.search.query.isBlank()) "빈 폴더예요" else "‘${s.search.query.trim()}’에 맞는 것이 없어요", icon = MoonletIcons.Folder) } }
                items(shown, key = { it.path }) { e ->
                    val on = e.path in s.selected
                    Box {
                        Column {
                            ListRow(
                                displayName(e.name),
                                supporting = if (supporting != null) supporting(e) else if (wide) null else e.supporting(),
                                // 고른 줄은 앞 아이콘 자리에 키 컬러 체크(바탕 accentSoft만으론 3:1이 안 남, 격자 FileTile과 같은 표시)
                                leading = {
                                    // 고른 표시 칸은 고르기 전 앞 칸과 같은 폭 — 그림을 실제로 받았을 때만 40dp, 아이콘이면 24dp(PR #1066 뒤 16dp 밀림, DV-14528)
                                    if (on) Box(Modifier.size(if (e.hasPicture && s.thumbs[e.path] != null) 40.dp else 24.dp), contentAlignment = Alignment.Center) {
                                        Box(Modifier.size(24.dp).clip(RoundedCornerShape(12.dp)).background(c.accentFill), contentAlignment = Alignment.Center) {
                                            Icon(MoonletIcons.Check, contentDescription = "선택됨", tint = c.onAccent, modifier = Modifier.size(16.dp))
                                        }
                                    } else Picture(e, if (e.hasPicture) 40.dp else 24.dp)
                                },
                                trailing = if (wide) ({
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text(stampText(e.mtime), color = c.textMuted, style = MaterialTheme.typography.bodySmall, modifier = Modifier.width(FileColumnDate))
                                        Text(if (e.isDir) "" else sizeText(e.size), color = c.textMuted, style = MaterialTheme.typography.bodySmall,
                                            modifier = Modifier.width(FileColumnSize), textAlign = androidx.compose.ui.text.style.TextAlign.End)
                                    }
                                }) else null,
                                modifier = Modifier.background(if (on) c.accentSoft else c.bg.copy(alpha = 0f)).pointer(e)
                                    .combinedClickable(onClick = { onTap(e, false, false) }, onLongClick = { onLong(e) }).testTag("row-${e.name}"),
                            )
                            HorizontalDivider(Modifier.padding(start = Inset.PAGE), thickness = 0.5.dp, color = c.line)
                        }
                        ContextMenu(e)
                    }
                }
                if (s.truncated) item(key = "#more") { TruncatedNote(s.total) }
            }
        }
        // 본문이 떠 있는 버튼·제스처 막대 뒤로 바탕색에 옅어지며 들어간다(LEADER-862) — 목록 다음, 버튼보다 앞에 한 겹
        BottomFade(c.bg, barInset, floatingTop)
        // 스낵바(되돌리기 등)는 🔍·[+]·전송 띠 위에 뜬다 — 누르려는 버튼을 덮지 않는다(UX-447)
        ReportFloatingTop(floatingTop)
        // 🔍 왼쪽 아래 거르기 · [+] 오른쪽 아래(UX 2-3) — 둘 다 56dp 원, 같은 아래 끝(LEADER-971)
        ScreenSearch(SEARCH_SPEC, s.search, Modifier.align(Alignment.BottomStart).padding(horizontal = Inset.PAGE).padding(bottom = searchBottom(barInset)))
        if (!s.search.open && onAdd != null) FloatingAction("", onAdd, Modifier.align(Alignment.BottomEnd).padding(end = Inset.PAGE, bottom = searchBottom(barInset)).testTag("files-add"),
            icon = MoonletIcons.Add, contentDescription = "올리기·새 폴더")
    }
}

@Composable
private fun TruncatedNote(total: Int) =
    Text("5000개까지만 보여요(전체 ${total}개)", color = MoonletTheme.colors.textMuted, style = MaterialTheme.typography.bodySmall,
        modifier = Modifier.padding(Inset.PAGE).testTag("truncated"))

private val SEARCH_SPEC = JsonObject(mapOf("placeholder" to JsonPrimitive("이 폴더에서 이름 거르기")))

/** 폴더 ⋮ 보기 시트. [onBigFiles]가 있으면 맨 아래 "이 폴더에서 큰 파일 찾기"(개선 10번 — 분석 화면을 이 폴더로 좁혀 연다). */
@Composable
private fun ViewSheet(prefs: FileViewPrefs, favorite: Boolean? = null, onFavorite: (Boolean) -> Unit = {},
                      onBigFiles: (() -> Unit)? = null, close: () -> Unit) {
    BottomSheet(close) {
        SheetFrame("보기", close) { ViewSheetBody(prefs, favorite, onBigFiles?.let { f -> { close(); f() } }, onFavorite) }
    }
}

/**
 * 보기 시트 본문: 목록/격자 · 정렬 · 숨김 파일 · (파일 메뉴 폴더면) "즐겨찾기에 넣기"/"즐겨찾기에서 빼기" 한 줄(LEADER-1361 5번).
 * [favorite]이 null이면 그 줄 없음(이 기기·서재 폴더, 또는 아직 목록을 못 읽음).
 * [onBigFiles]가 있으면 맨 아래 "이 폴더에서 큰 파일 찾기"(개선 10번).
 */
@Composable
internal fun ViewSheetBody(prefs: FileViewPrefs, favorite: Boolean?, onBigFiles: (() -> Unit)? = null, onFavorite: (Boolean) -> Unit) {
    val c = MoonletTheme.colors
    Column(Modifier.padding(horizontal = Inset.PAGE).padding(bottom = Space.LG), verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        Segmented(listOf("list" to "목록", "grid" to "격자"), if (prefs.grid) "grid" else "list", onSelect = { prefs.grid(it == "grid") },
            modifier = Modifier.fillMaxWidth().testTag("view-mode"))
        Text("정렬", color = c.textMuted, style = MaterialTheme.typography.labelLarge)
        Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
            listOf(SORT_NAME to "이름", SORT_SIZE to "크기", SORT_MTIME to "수정일").forEach { (k, label) ->
                val on = prefs.sort == k
                MoonletChip(on, { prefs.sortBy(k) }, if (on) "$label ${if (prefs.desc) "▼" else "▲"}" else label, Modifier.testTag("sort-$k"))
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("숨김 파일 보이기", color = c.text, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
            MoonletSwitch(prefs.hidden, { prefs.hidden(it) }, Modifier.testTag("show-hidden"))
        }
        favorite?.let { on ->
            Row(Modifier.fillMaxWidth().combinedClickable(onClick = { onFavorite(!on) }).testTag("dir-favorite"),
                verticalAlignment = Alignment.CenterVertically) {
                Icon(if (on) MoonletIcons.Close else MoonletIcons.Folder, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(24.dp))
                Text(if (on) "즐겨찾기에서 빼기" else "즐겨찾기에 넣기", color = c.text, style = MaterialTheme.typography.bodyLarge,
                    modifier = Modifier.padding(start = Space.MD))
            }
        }
        onBigFiles?.let { f ->
            ListRow("이 폴더에서 큰 파일 찾기", leading = { Icon(MoonletIcons.Search, contentDescription = null, modifier = Modifier.size(24.dp)) },
                modifier = Modifier.bleed(Inset.PAGE).testTag("view-big-files"), onClick = f)
        }
    }
}

/** 이름 바꾸기 창: 처음 값 = 보이는 이름(인코딩 이름이면 "확인" 한 번으로 한글 이름이 된다, UX-312 5절). [raw]와 다를 때만 [onRename]. */
@Composable
internal fun RenameDialog(raw: String, onClose: () -> Unit, onRename: (String) -> Unit) {
    NameDialog("이름 바꾸기", displayName(raw), onDismiss = onClose) { typed ->
        onClose()
        renameTo(raw, typed)?.let(onRename)
    }
}

@Composable
internal fun NameDialog(title: String, initial: String, onDismiss: () -> Unit, allowBlank: Boolean = false, onOk: (String) -> Unit) {
    var value by remember { mutableStateOf(initial) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = { OutlinedTextField(value, { value = it }, singleLine = true, modifier = Modifier.testTag("name-field")) },
        confirmButton = { TextButton(onClick = { if (allowBlank || value.isNotBlank()) onOk(value.trim()) }, Modifier.testTag("name-ok")) { Text("확인") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}

// ---- 미리보기 ----

private class ViewScreen(private val host: NativeHost) : NativeScreen {
    val target = host.link["t"].orEmpty()
    val targetName = host.link["tn"].orEmpty()
    val path = host.link["p"].orEmpty()
    val sep = host.link["s"] ?: "/"
    var entry by mutableStateOf<FileEntry?>(null)
    var text by mutableStateOf<FileText?>(null)
    var thumb by mutableStateOf<ByteArray?>(null)
    var error by mutableStateOf<String?>(null)

    fun load() {
        host.scope.launch {
            try {
                val e = host.core.files.stat(target, path)
                entry = e
                when {
                    e.hasPicture -> thumb = runCatching { host.core.files.thumb(target, path) }.getOrNull()
                    e.isText -> text = runCatching { host.core.files.text(target, path) }.getOrNull()
                }
            } catch (x: ApiException) {
                host.apiError(x)
                error = x.message
            }
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        LaunchedEffect(Unit) { if (entry == null) load() }
        val c = MoonletTheme.colors
        var menu by remember { mutableStateOf(false) }
        var renaming by remember { mutableStateOf(false) }
        var trashing by remember { mutableStateOf(false) }
        var sending by remember { mutableStateOf(false) }
        var askBig by remember { mutableStateOf(false) }
        val metered = rememberMeteredCheck()
        val snackbar = LocalSnackbar.current?.host ?: remember { SnackbarHostState() }
        val clipboard = LocalClipboardManager.current
        val name = entry?.name ?: path.substringAfterLast(sep.first())
        FilesFrame(host) {
            ScreenScaffold(
                title = displayName(name), loading = entry == null && error == null, error = error, onBack = chrome.onBack ?: chrome.onClose,
                actions = {
                    // [노바]는 [⋮] 바로 왼쪽(UX-397) — 이 파일 정보와 글 파일이면 앞부분을 넘긴다
                    NovaButton(novaPlace(FILES_NOVA, "file", target, path), FilesNova.open(host::push),
                        context = { fileNova(targetName, entry?.path ?: path, entry, text?.text) })
                    Box {
                        IconButton(onClick = { menu = true }, modifier = Modifier.testTag("view-menu")) { Icon(MoonletIcons.MoreVert, contentDescription = "더 보기") }
                        MoonletDropdownMenu(menu, onDismissRequest = { menu = false }) {
                            DropdownMenuItem(text = { Text("경로 복사") }, modifier = Modifier.testTag("view-copy-path"),
                                onClick = { menu = false; copyPathsTo(clipboard, listOf(entry?.path ?: path))?.let { host.toast(it) } })
                            // 기기끼리 보내기(LEADER-1361 7번) — 정보를 읽은 파일만
                            if (entry?.isDir == false) DropdownMenuItem(text = { Text("다른 기기로 보내기") }, modifier = Modifier.testTag("view-send"),
                                onClick = { menu = false; sending = true })
                            DropdownMenuItem(text = { Text("이름 바꾸기") }, onClick = { menu = false; renaming = true })
                            DropdownMenuItem(text = { Text("휴지통으로") }, onClick = { menu = false; trashing = true })
                        }
                    }
                },
            ) {
                val e = entry
                if (e != null) PreviewBody(e, target, targetName, thumb, text, opensInApp(e, target, fileVideoPlayer != null),
                    onOpen = {
                        val params = mediaParams(target, targetName, e.path, sep, e.name)
                        when {
                            e.isPdf -> host.push(FILES_PDF, params)
                            e.size > ASK_VIDEO_BYTES && metered() -> askBig = true
                            else -> host.push(FILES_PLAY, params)
                        }
                    },
                    onDownload = {
                        host.core.fileTransfers.download(target, targetName, e)
                        // 파일 메뉴에서 받은 파일은 최근 목록에(LEADER-1361 5번) — 서재 폴더에서 연 미리보기(ro)는 빼고
                        if (!isReadingOnly(host.link)) recordRecent(host, target, e.path, e.name)
                    })
            }
        }
        if (sending) entry?.let { f -> SendFlow(host, target, targetName, listOf(f)) { sending = false } }
        if (renaming) RenameDialog(name, onClose = { renaming = false }) { to ->
            host.scope.launch {
                try {
                    val old = entry?.name ?: name
                    val renamed = host.core.files.rename(target, entry?.path ?: path, to)
                    entry = renamed
                    // 토스트 대신 스낵바 + [되돌리기](LEADER-1361 9번)
                    showUndo(snackbar, UndoNotice("이름을 바꿨어요") { host.core.files.undoRename(target, renamed, old) }) {
                        host.scope.launch { entry = runCatching { host.core.files.stat(target, child(parentOf(renamed.path, sep), old, sep)) }.getOrNull() ?: entry }
                    }
                } catch (x: ApiException) { snackbar.showSnackbar(x.message, withDismissAction = true) }
            }
        }
        // 모바일 데이터에서 100MB 넘는 동영상: 한 번 묻는다(LEADER-1361 6번)
        entry?.takeIf { askBig }?.let { e ->
            AlertDialog(
                onDismissRequest = { askBig = false },
                text = { Text(bigVideoQuestion(e.size)) },
                confirmButton = {
                    TextButton(onClick = { askBig = false; host.push(FILES_PLAY, mediaParams(target, targetName, e.path, sep, e.name)) },
                        Modifier.testTag("big-video-play")) { Text("재생") }
                },
                dismissButton = { TextButton(onClick = { askBig = false }) { Text("취소") } },
            )
        }
        if (trashing) AlertDialog(
            onDismissRequest = { trashing = false },
            text = { Text("1개를 휴지통으로 옮길까요?") },
            confirmButton = {
                TextButton(onClick = {
                    trashing = false
                    host.scope.launch {
                        try {
                            val r = host.core.files.trash(target, listOf(entry?.path ?: path))
                            r.failed.firstOrNull()?.let { snackbar.showSnackbar(it.message, withDismissAction = true) } ?: run {
                                // 떠난 폴더 화면이 [되돌리기] 스낵바를 띄운다(LEADER-1361 9번)
                                FilesUndo.pending = UndoNotice(trashedMessage(1)) { host.core.files.undoTrash(target, r) }
                                FilesHomeSignal.bump()
                                host.leave()
                            }
                        } catch (x: ApiException) { snackbar.showSnackbar(x.message, withDismissAction = true) }
                    }
                }) { Text("휴지통으로") }
            },
            dismissButton = { TextButton(onClick = { trashing = false }) { Text("취소") } },
        )
    }
}

/**
 * 미리보기 본문: 큰 그림(그림·PDF 첫 장·동영상 장면 + ▶) 또는 글 · 정보 줄 · [받기]/[받아서 열기].
 * [inApp]이면 큰 그림을 누르면 [onOpen](PDF 쪽 보기·재생 — LEADER-1361 6번)이고 그림 아래 "눌러서 보기" 한 줄.
 */
@Composable
internal fun PreviewBody(e: FileEntry, target: String, targetName: String, img: ByteArray?, t: FileText?, inApp: Boolean,
                         onOpen: () -> Unit, onDownload: () -> Unit) {
    val c = MoonletTheme.colors
    val tap = if (inApp) Modifier.clickable(onClickLabel = "앱에서 보기", onClick = onOpen).testTag("preview-open") else Modifier
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(insetPadding(LocalTopBarInset.current,
        bottom = LocalBottomBarInset.current + Space.LG)), verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        when {
            img != null -> Box(Modifier.fillMaxWidth().then(tap), contentAlignment = Alignment.Center) {
                AsyncImage(img, contentDescription = displayName(e.name), contentScale = ContentScale.FillWidth,
                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).testTag("preview-image"))
                if (e.isVideo) PlayBadge(56.dp)
            }
            t != null -> Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(c.surface).padding(Space.MD)) {
                // 코드 파일은 기존 색 토큰으로 하이라이트(UX-434 6번) — 그 밖 글 파일은 한 색 그대로
                val code = remember(t.text, e.name, c) { highlightCode(t.text, e.name, c) }
                SelectionContainer {
                    Text(code ?: AnnotatedString(t.text), fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall, color = c.text,
                        modifier = Modifier.horizontalScroll(rememberScrollState()).testTag("preview-text"))
                }
                if (t.truncated) Text("앞 64KB만 보여요", color = c.textMuted, style = MaterialTheme.typography.labelSmall, modifier = Modifier.padding(top = Space.SM))
            }
            else -> Box(Modifier.fillMaxWidth().height(160.dp).then(tap), contentAlignment = Alignment.Center) {
                Icon(e.icon(), contentDescription = null, tint = c.textMuted, modifier = Modifier.size(72.dp))
            }
        }
        if (inApp) Text("눌러서 보기", color = c.textMuted, style = MaterialTheme.typography.labelSmall, modifier = Modifier.testTag("preview-hint"))
        Column(verticalArrangement = Arrangement.spacedBy(Space.XS)) {
            Info("크기", sizeText(e.size))
            Info("수정일", stampText(e.mtime))
            Info("경로", "$targetName · ${e.path}")
        }
        // 이 기기 파일은 이미 여기 있다 — 받기 없음.
        // PDF·동영상은 [받아서 열기](받은 뒤 기기 기본 앱으로 — 앱 안 보기와 가르려고), 그 밖은 [받기]. 자리는 같다
        if (target != LOCAL_TARGET) MoonletButton(if (e.isPdf || e.isVideo) "받아서 열기" else "받기", onDownload,
            Modifier.fillMaxWidth().testTag("preview-download"), icon = MoonletIcons.ArrowDown)
    }
}

@Composable
private fun Info(label: String, value: String) {
    val c = MoonletTheme.colors
    Row {
        Text(label, color = c.textMuted, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.width(64.dp))
        Text(value, color = c.text, style = MaterialTheme.typography.bodyMedium)
    }
}

// ---- 공통: 전송 띠 ----

/**
 * 파일 화면 공통 틀 — 받기 링크를 브라우저로 열고, 아래에 전송 띠(TransferDock)를 띄운다.
 * [notices]면(폴더·미리보기 — 넓은 창에서 오른쪽 칸) 보내기가 끝난 알림 "맥미니 문서로 보냈어요" + [열기]와 보내기의 같은 이름 물음도 그린다
 * (LEADER-1361 7번). 첫 화면은 false — 넓은 창에서 두 칸이 같은 알림을 두 번 띄우지 않게.
 */
@Composable
private fun FilesFrame(host: NativeHost, notices: Boolean = true, content: @Composable () -> Unit) {
    val uri = LocalUriHandler.current
    val transfers = host.core.fileTransfers
    LaunchedEffect(Unit) { transfers.opens.collect { runCatching { uri.openUri(it) } } }
    val snackbar = LocalSnackbar.current?.host
    if (notices && snackbar != null) LaunchedEffect(Unit) {
        transfers.sent.collect { d ->
            launch {
                val r = snackbar.showSnackbar(sentMessage(d), actionLabel = if (d.done > 0) "열기" else null, withDismissAction = true)
                if (r == SnackbarResult.ActionPerformed) {
                    val dest = d.dest
                    host.push(FILES_DIR, mapOf("t" to dest.target, "tn" to dest.targetName, "p" to dest.dir, "s" to dest.sep, "r" to (dest.root ?: dest.sep)))
                }
            }
        }
    }
    var dock by remember { mutableStateOf(0.dp) }
    Box(Modifier.fillMaxSize()) {
        CompositionLocalProvider(LocalFilesDock provides dock) { content() }
        Dock(host, Modifier.align(Alignment.BottomCenter)) { dock = it }
    }
    if (notices) SendConflictSheet()
}

/** 파일 화면 전송 띠(TransferDock) 높이 — 안 보이면 0. 폴더 화면이 목록 여백·fade를 띠 위까지 올린다(LEADER-971). */
internal val LocalFilesDock = compositionLocalOf { 0.dp }

/** 🔍·[+] 줄 위 끝(화면 아래에서) — 전송 띠가 보이면([dock] > 0) 띠 위 끝. 전송 띠는 버튼 줄 바로 위 [Space.SM]에 뜬다. */
@Composable
internal fun filesFloatingTop(barInset: Dp, dock: Dp): Dp =
    floatingTopOf(searchBottom(barInset), dock)

/** [buttonsBottom] = 🔍·[+] 아래 끝(searchBottom). */
internal fun floatingTopOf(buttonsBottom: Dp, dock: Dp): Dp =
    buttonsBottom + FloatingHeight + if (dock > 0.dp) dock + Space.SM else 0.dp

@Composable
private fun BoxScope.Dock(host: NativeHost, modifier: Modifier, onHeight: (Dp) -> Unit) {
    val transfers = host.core.fileTransfers
    val items by transfers.items.collectAsState()
    var sheet by remember { mutableStateOf(false) }
    if (items.isEmpty()) return
    val density = LocalDensity.current
    DisposableEffect(Unit) { onDispose { onHeight(0.dp) } }
    val active = items.filter { !it.ended }
    val ups = items.filter { it.up }
    val doneUps = ups.count { it.phase == "done" }
    LaunchedEffect(active.isEmpty(), items.size) {
        if (active.isEmpty() && items.none { it.phase == "failed" }) { delay(3_000); transfers.clearEnded() }
    }
    val total = active.sumOf { it.size }.coerceAtLeast(1)
    val sent = active.sumOf { if (it.toDevice && it.phase == "delivering") (it.sent + it.delivered) / 2 else it.sent }
    val sends = items.filter { it.send != null }
    val label = when {
        // 기기끼리 보내기는 묶음 한 줄(UX-434 7번): "작업 PC → 맥미니 · 문서 · 3개"
        active.any { it.send != null } -> active.first { it.send != null }.send.orEmpty()
        active.any { it.up } -> "⬆ 올리는 중 ${ups.count { it.ended } + 1}/${ups.size} · ${sent * 100 / total}%"
        active.isNotEmpty() -> if (active.any { it.phase == "preparing" && it.target != SERVER_TARGET }) "⬇ 받기 준비 중 · ${sent * 100 / total}%" else "⬇ 받는 중"
        items.any { it.phase == "failed" } -> "실패한 전송이 있어요 — 눌러서 보기"
        ups.isNotEmpty() -> "✓ ${doneUps}개 올렸어요"
        sends.isNotEmpty() -> "✓ ${sends.count { it.phase == "done" }}개 보냈어요"
        else -> "✓ 받기 링크를 열었어요"
    }
    TransferDock(label, if (active.isEmpty()) null else sent.toFloat() / total, { sheet = true },
        modifier.padding(horizontal = Inset.PAGE).padding(bottom = filesFloatingTop(LocalBottomBarInset.current, 0.dp) + Space.SM)
            .onSizeChanged { onHeight(with(density) { it.height.toDp() }) })
    if (sheet) {
        val close = { sheet = false }
        BottomSheet(close) {
            SheetFrame("전송", close) {
                Column(Modifier.padding(bottom = Space.LG)) {
                    items.forEach { TransferRow(it) { transfers.retry(it.key) } }
                    if (active.isNotEmpty()) TextButton(onClick = { transfers.cancelAll() }, Modifier.padding(horizontal = Inset.PAGE).testTag("cancel-all")) { Text("모두 취소") }
                }
            }
        }
    }
}

@Composable
internal fun TransferRow(item: TransferItem, retry: () -> Unit) {
    val c = MoonletTheme.colors
    val pct = { n: Long -> if (item.size <= 0) 100 else (n * 100 / item.size).toInt() }
    val detail = if (item.send != null) when (item.phase) {
        // 보내기 줄: 받는 기기까지의 진행 한 줄(맥미니를 거쳐도 한 숫자)
        "failed" -> item.detail ?: "보내지 못했어요"
        "canceled" -> item.detail ?: "취소됨"
        "done" -> "${withRo(item.targetName)} 보냈어요"
        "queued" -> "기다리는 중 · ${withRo(item.targetName)}"
        else -> "${withRo(item.targetName)} 보내는 중 ${pct(item.sent)}%"
    } else when (item.phase) {
        "failed" ->"${item.detail ?: "실패"} — 눌러서 이어 올리기".takeIf { item.up } ?: item.detail ?: "실패"
        "canceled" -> item.detail ?: "취소됨"
        "done" -> if (item.up) "다 올렸어요" else "받기 링크를 열었어요"
        "preparing" -> if (item.target != SERVER_TARGET) "준비 중 · ${item.targetName}에서 맥미니까지 ${pct(item.sent)}%" else "준비 중"
        else -> if (item.toDevice) "맥미니까지 ${pct(item.sent)}% → ${item.targetName}까지 ${pct(item.delivered)}%" else "${pct(item.sent)}%"
    }
    Column(Modifier.fillMaxWidth().let { if (item.phase == "failed" && item.up) it.combinedClickable(onClick = retry) else it }
        .padding(horizontal = Inset.PAGE, vertical = Space.SM).testTag("transfer-${item.key}")) {
        Text(displayName(item.name), color = c.text, style = MaterialTheme.typography.bodyLarge, maxLines = 1)
        Text(detail, color = if (item.phase == "failed") c.danger else c.textMuted, style = MaterialTheme.typography.bodySmall)
        if (!item.ended) MoonletLinearProgress(
            (if (item.toDevice && item.phase == "delivering") (item.sent + item.delivered) / 2f else item.sent.toFloat()) / item.size.coerceAtLeast(1),
            Modifier.fillMaxWidth().padding(top = Space.XS), c.accent,
        )
    }
}

/** 고른 파일 → 올릴 원본. 끊겨 앞으로 되돌아가면 처음부터 다시 열어 건너뛴다(고르기 창 내용은 앞에서부터만 읽힌다). */
private fun PickedImage.source(): UploadSource {
    var chunks = open()
    var at = 0L
    val lock = kotlinx.coroutines.sync.Mutex()
    return UploadSource(name, size ?: bytes().size.toLong()) { offset, max ->
        lock.withLockSafe {
            withContext(Dispatchers.Default) {
                if (offset < at) { chunks.close(); chunks = open(); at = 0 }
                while (at < offset) { val skip = chunks.next(minOf(max.toLong(), offset - at).toInt()) ?: break; at += skip.size }
                val bytes = chunks.next(max) ?: ByteArray(0)
                at += bytes.size
                bytes
            }
        }
    }
}

private suspend fun <T> kotlinx.coroutines.sync.Mutex.withLockSafe(block: suspend () -> T): T {
    lock()
    try { return block() } finally { unlock() }
}
