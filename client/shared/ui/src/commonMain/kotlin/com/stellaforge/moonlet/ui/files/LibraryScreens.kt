package com.stellaforge.moonlet.ui.files

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.stellaforge.moonlet.core.files.FileEntry
import com.stellaforge.moonlet.core.files.FileRoots
import com.stellaforge.moonlet.core.files.FileTarget
import com.stellaforge.moonlet.core.files.LOCAL_TARGET
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.common.LocalBottomBarInset
import com.stellaforge.moonlet.ui.common.LocalSnackbar
import com.stellaforge.moonlet.ui.common.LocalTopBarInset
import com.stellaforge.moonlet.ui.common.ScreenScaffold
import com.stellaforge.moonlet.ui.common.insetPadding
import com.stellaforge.moonlet.ui.components.CardVariant
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletCard
import com.stellaforge.moonlet.ui.components.NovaButton
import com.stellaforge.moonlet.ui.chat.chatNative
import com.stellaforge.moonlet.ui.components.StatusIndicator
import com.stellaforge.moonlet.ui.reader.ApiShelf
import com.stellaforge.moonlet.ui.reader.DROP_UNSUPPORTED
import com.stellaforge.moonlet.ui.reader.DropOpen
import com.stellaforge.moonlet.ui.reader.READING_LOG
import com.stellaforge.moonlet.ui.reader.ReaderDialog
import com.stellaforge.moonlet.ui.reader.ReadingCard
import com.stellaforge.moonlet.ui.reader.ReadingLog
import com.stellaforge.moonlet.ui.reader.ReadingRecord
import com.stellaforge.moonlet.ui.reader.ReadRequest
import com.stellaforge.moonlet.ui.reader.dropOpen
import com.stellaforge.moonlet.ui.reader.DropItem
import com.stellaforge.moonlet.ui.reader.DropPlan
import com.stellaforge.moonlet.ui.reader.KIND_COMIC
import com.stellaforge.moonlet.ui.reader.planDrop
import com.stellaforge.moonlet.ui.reader.readerKind
import com.stellaforge.moonlet.ui.reader.readingKey
import com.stellaforge.moonlet.ui.reader.request
import com.stellaforge.moonlet.ui.reader.rememberFileDrop
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.NativeChrome
import com.stellaforge.moonlet.ui.sdui.NativeHost
import com.stellaforge.moonlet.ui.sdui.NativeKind
import com.stellaforge.moonlet.ui.sdui.NativeScreen
import com.stellaforge.moonlet.ui.sdui.NativeScreens
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/*
 * '서재' 메뉴(집주인 지시 LEADER-1054, 화면 UX-304 안 B — 결정 UP-303 "둘 다").
 * 첫 화면 = "이어 읽기"(전부, 최근 순) + "어디서 열까요"(이 휴대폰/이 PC · 맥미니 · 연결된 PC들). 출처를 누르면 '파일'의 폴더 화면을
 * "읽을 것만 보기"로 연다(두 번째 목록을 만들지 않는다). 데스크톱·웹은 이 화면에 파일을 끌어다 놓아도 열린다(6절).
 */

/** '서재' 메뉴 키(서버 catalog `library`). */
internal const val LIBRARY_MENU = "library"

internal val LibraryScreens = NativeScreens { route, params ->
    when (route) {
        LIBRARY_MENU -> LibraryKind
        FILES_DIR -> DirKind
        FILES_VIEW -> ViewKind
        FILES_PDF -> PdfKind // 미리보기와 같은 앱 안 보기(LEADER-1361 6번)
        FILES_PLAY -> PlayKind
        else -> chatNative(route, params) // 노바 대화(UX-397) — 파일 스택과 같다
    }
}

private object LibraryKind : NativeKind {
    override fun create(host: NativeHost): NativeScreen = LibraryScreen(host)
}

/** 서재 출처 줄이 여는 폴더(그 기기 홈)의 링크 — 늘 "읽을 것만 보기"(ro). */
internal fun sourceParams(t: FileTarget, roots: FileRoots) = dirParams(t, roots.home, roots, reading = true)

/** "읽을 것만 보기": 폴더와 뷰어로 여는 파일(txt·zip·cbz·그림)만. */
internal fun readableOnly(entries: List<FileEntry>): List<FileEntry> = entries.filter { it.isDir || readerKind(it) != null }

/** 서재 폴더 줄 아래: "48MB · 다 읽음" · "2.1MB · 34%" · 안 읽었으면 "51MB". 폴더는 그림을 읽던 것만("40%"), 아니면 줄 없음. */
internal fun readingSupporting(target: String, e: FileEntry, log: ReadingLog = READING_LOG): String? {
    val r = log.get(readingKey(target, e.path, if (e.isDir) 0 else e.size))
    val progress = r?.let { if (it.done) "다 읽음" else "${it.percent}%" }
    return if (e.isDir) progress else listOfNotNull(sizeText(e.size), progress).joinToString(" · ")
}

private class LibraryScreen(private val host: NativeHost) : NativeScreen {
    var sources by mutableStateOf<List<FileTarget>?>(null)
    var error by mutableStateOf<String?>(null)
    var loading by mutableStateOf(false)
    var reading by mutableStateOf<ReadRequest?>(null)
    var dropped by mutableStateOf<DropOpen?>(null)
    var askAccess by mutableStateOf(false)
    var removing by mutableStateOf<ReadingRecord?>(null)
    var blocked by mutableStateOf<FileTarget?>(null)

    private suspend fun fetchSources(): List<FileTarget> {
        val files = host.core.files
        // 이 휴대폰/이 PC가 맨 앞. 이 PC가 있으면 서버를 거치는 자기 PC 줄은 숨긴다('파일' 첫 화면과 같다)
        val local = localTarget(files.localOs)
        return listOfNotNull(local) + files.targets().filter { local == null || it.id != host.core.device.deviceId }
    }

    /** 기기 상태만 다시 묻는다(LEADER-1293 — '파일' 첫 화면과 같다). 실패는 조용히 — 다음 간격에 다시. */
    suspend fun recheck() {
        if (loading) return
        val got = try { fetchSources() } catch (e: ApiException) { return }
        if (targetsChanged(sources, got)) { sources = got; error = null }
    }

    fun load() {
        host.scope.launch {
            loading = true
            try {
                sources = fetchSources()
                error = null
            } catch (e: ApiException) {
                host.apiError(e)
                error = e.message
            } finally {
                loading = false
            }
        }
    }

    /** 출처 줄 → 그 기기 홈을 "읽을 것만 보기"로. 이 휴대폰은 허용 전이면 안내부터. */
    fun openSource(t: FileTarget) {
        if (!t.ready) { blocked = t; return }
        val access = host.core.localAccess
        if (t.id == LOCAL_TARGET && access != null && !access.granted) { askAccess = true; return }
        host.scope.launch {
            try {
                val roots = host.core.files.roots(t.id)
                host.open(FILES_DIR, sourceParams(t, roots))
            } catch (e: ApiException) {
                host.apiError(e)
                host.toast(e.message)
            }
        }
    }

    @Composable
    override fun Content(chrome: NativeChrome) {
        LaunchedEffect(Unit) {
            if (sources == null) load() else recheck()
            while (true) { delay(TARGETS_RECHECK_MS); recheck() }
        }
        val snackbar = LocalSnackbar.current?.host ?: remember { SnackbarHostState() }
        val ui = rememberCoroutineScope()
        var hovering by remember { mutableStateOf(false) }
        val sep = if (host.core.files.localOs == "windows") "\\" else "/"
        val drop = rememberFileDrop(onHover = { hovering = it }) { items ->
            val plan = planDrop(items)
            if (plan == null) ui.launch { snackbar.showSnackbar(DROP_UNSUPPORTED, withDismissAction = true) }
            else dropped = dropOpen(plan, items, local = host.core.files.localOs != null, sep = sep)
        }
        // 탐색기 우클릭 "Moonlet으로 보기"·실행 인자로 받은 zip·cbz(UX-410 B4): 끌어다 놓기와 같이 "이 PC" 책으로 연다. 열린 뷰어는 새 책으로 바뀐다
        val desktop = com.stellaforge.moonlet.ui.reader.LocalDesktopViewer.current
        if (desktop != null) LaunchedEffect(desktop) {
            desktop.openBook.collect { book ->
                if (book == null) return@collect
                desktop.openBook.value = null
                val item = DropItem(book.name, book.path, book.size, isDir = false)
                reading = null
                dropped = dropOpen(DropPlan.One(item, KIND_COMIC), listOf(item), local = host.core.files.localOs != null, sep = sep)
            }
        }
        Box(Modifier.fillMaxSize().then(drop?.modifier ?: Modifier)) {
            ScreenScaffold(
                title = "서재", loading = loading, error = error, onBack = chrome.onBack, background = MoonletTheme.colors.bgGrouped,
                actions = {
                    // [노바]는 [닫기](창 모드일 때만) 바로 왼쪽(UX-397) — 노바는 이어 읽기 목록을 안다
                    NovaButton(LIBRARY_NOVA, host::open, context = { libraryHomeNova(READING_LOG.records) })
                    chrome.onClose?.let { IconButton(onClick = it) { Icon(MoonletIcons.Close, contentDescription = "닫기") } }
                },
                scrolled = host.listState.firstVisibleItemIndex > 0 || host.listState.firstVisibleItemScrollOffset > 0,
            ) {
                LibraryBody(
                    READING_LOG.records, sources.orEmpty(),
                    dropHint = drop != null && !drop.keepsRecord,
                    onOpen = { reading = it.request() }, onLong = { removing = it }, onSource = ::openSource,
                    listState = host.listState,
                )
            }
            if (hovering) DropOverlay()
        }
        if (askAccess) AccessSheet(onAllow = { askAccess = false; host.core.localAccess?.request() }, onClose = { askAccess = false })
        removing?.let { r ->
            val close = { removing = null }
            BottomSheet(close) {
                SheetFrame(displayName(r.name), close) {
                    Column(Modifier.padding(bottom = Space.LG)) {
                        ListRow("목록에서 빼기", supporting = "파일은 그대로 있어요", leading = { Icon(MoonletIcons.Close, contentDescription = null) },
                            modifier = Modifier.testTag("reading-remove"), onClick = { READING_LOG.remove(r.key); close() })
                    }
                }
            }
        }
        blocked?.let { t ->
            val close = { blocked = null }
            BottomSheet(close) {
                SheetFrame(t.name, close) {
                    Column(Modifier.padding(horizontal = Inset.PAGE).padding(bottom = Space.LG), verticalArrangement = Arrangement.spacedBy(Space.SM)) {
                        Text(t.detail ?: "이 기기는 지금 열 수 없어요", style = MaterialTheme.typography.bodyLarge, color = MoonletTheme.colors.text)
                        Text(reasonHint(t.reason, t.os), style = MaterialTheme.typography.bodyMedium, color = MoonletTheme.colors.textMuted)
                    }
                }
            }
        }
        reading?.let { r -> Reader(host, r, onChange = { reading = it }) }
        val api = remember(host) { ApiShelf(host.core) }
        dropped?.let { d ->
            ReaderDialog(d.request, d.dropShelf ?: api, keepRecord = d.keepRecord,
                // 놓은 이 PC 파일은 '파일 정보'를 연다. 브라우저 파일·그림 여러 장은 다시 열 경로가 없다
                onInfo = { f ->
                    if (d.dropShelf == null) { dropped = null; host.push(FILES_VIEW, mapOf("t" to f.source, "tn" to f.sourceName, "p" to f.path, "s" to f.sep)) }
                    else host.toast("끌어다 놓은 파일은 정보를 볼 수 없어요")
                },
                onOpen = { next -> dropped = DropOpen(next, d.dropShelf, d.keepRecord) }, onClose = { dropped = null })
        }
    }
}

/**
 * 서재 첫 화면 본문(시험이 그대로 그린다). 소제목 "이어 읽기" + 카드(전부) 또는 빈 줄, 소제목 "어디서 열까요" + 출처 카드,
 * 웹이면 그 아래 "파일을 여기로 끌어다 놓아도 열려요".
 */
@Composable
internal fun LibraryBody(
    records: List<ReadingRecord>,
    sources: List<FileTarget>,
    dropHint: Boolean,
    onOpen: (ReadingRecord) -> Unit,
    onLong: (ReadingRecord) -> Unit,
    onSource: (FileTarget) -> Unit,
    listState: androidx.compose.foundation.lazy.LazyListState = androidx.compose.foundation.lazy.rememberLazyListState(),
    cover: (String) -> ByteArray? = READING_LOG::cover,
    now: Long = com.stellaforge.moonlet.ui.reader.epochMillis(),
) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    LazyColumn(
        Modifier.fillMaxSize().testTag("library-home"),
        state = listState,
        contentPadding = insetPadding(LocalTopBarInset.current, bottom = LocalBottomBarInset.current + Space.LG),
        verticalArrangement = Arrangement.spacedBy(Space.SM),
    ) {
        item(key = "#reading-title") { Heading("이어 읽기") }
        if (records.isEmpty()) item(key = "#reading-empty") {
            Text("읽던 책이 여기에 모여요", style = type.bodyMedium, color = c.textMuted,
                modifier = Modifier.padding(horizontal = Space.XS, vertical = Space.SM).testTag("reading-empty"))
        } else item(key = "#reading") {
            ReadingCard(records, offline = { r -> sources.firstOrNull { it.id == r.source }?.ready == false }, cover = cover,
                onOpen = onOpen, title = null, onLong = onLong, now = now)
        }
        item(key = "#where-title") { Heading("어디서 열까요", top = Space.MD) }
        item(key = "#where") {
            MoonletCard(Modifier.fillMaxWidth().testTag("library-sources"), variant = CardVariant.ELEVATED) {
                sources.forEachIndexed { i, t ->
                    if (i > 0) HorizontalDivider(Modifier.padding(start = Inset.PAGE + 24.dp + Space.MD), thickness = 0.5.dp, color = c.line)
                    ListRow(t.name,
                        leading = { Icon(MoonletIcons.Computer, contentDescription = null, tint = if (t.ready) c.accent else c.textMuted, modifier = Modifier.size(24.dp)) },
                        trailing = {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                if (!t.ready) StatusIndicator(reasonPill(t.reason), if (t.reason == "offline") "idle" else "blocked")
                                Text("›", style = type.titleMedium, color = c.textMuted, modifier = Modifier.padding(start = Space.SM))
                            }
                        },
                        modifier = Modifier.alpha(if (t.ready) 1f else 0.7f).testTag("source-${t.id}"), onClick = { onSource(t) })
                }
            }
        }
        if (dropHint) item(key = "#drop-hint") {
            Text("파일을 여기로 끌어다 놓아도 열려요", style = type.labelMedium, color = c.textMuted,
                modifier = Modifier.padding(horizontal = Space.XS, vertical = Space.SM).testTag("drop-hint"))
        }
    }
}

@Composable
private fun Heading(text: String, top: androidx.compose.ui.unit.Dp = 0.dp) =
    Text(text, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.Bold, color = MoonletTheme.colors.textMuted,
        modifier = Modifier.padding(start = Space.XS, top = top))

/** 파일을 끌고 창 위에 있을 때: 화면 전체 점선 테두리(2dp, accent) + 가운데 "놓으면 열어요"(UX-304 6절). */
@Composable
internal fun DropOverlay() {
    val c = MoonletTheme.colors
    Box(
        Modifier.fillMaxSize().background(c.bg.copy(alpha = 0.85f)).padding(Space.SM)
            .drawBehind {
                val w = 2.dp.toPx()
                drawRoundRect(c.accent, style = Stroke(w, pathEffect = PathEffect.dashPathEffect(floatArrayOf(8.dp.toPx(), 6.dp.toPx()))),
                    cornerRadius = androidx.compose.ui.geometry.CornerRadius(16.dp.toPx()))
            }
            .testTag("drop-overlay"),
        contentAlignment = Alignment.Center,
    ) {
        Text("놓으면 열어요", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, color = c.accent)
    }
}
