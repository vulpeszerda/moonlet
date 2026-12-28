package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.foundation.focusable
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.stellaforge.moonlet.core.network.ApiException
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.MoonletLinearProgress
import com.stellaforge.moonlet.ui.files.displayName
import com.stellaforge.moonlet.ui.shell.encodePng
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/*
 * 뷰어 한 벌(UX-304 큰 틀): '파일'·'서재'·끌어다 놓기가 모두 [ReaderDialog]로 연다. 창 전체를 덮는다(넓은 창도 — 본문 폭만 720dp까지).
 * 열 때 기록을 맨 앞으로 올리고(이어 읽기), 읽는 자리·책갈피·방향을 같은 기록에 쓴다.
 */

/** 앱 전체가 함께 쓰는 기록·설정(이 기기 하나). */
internal val READING_LOG by lazy { ReadingLog() }
internal val TEXT_PREFS by lazy { TextPrefs() }
internal val COMIC_PREFS by lazy { ComicPrefs() }

/** 불러온 책. */
private sealed interface Opened {
    class TextBook(val bytes: ByteArray, val auto: String) : Opened
    class Comic(val pages: ComicPages, val start: Int, val next: ReadRequest?, val prev: ReadRequest? = null) : Opened
}

/** 64MB 넘는 txt는 열지 않는다(한 번에 글로 풀어 메모리에 든다). */
private const val TEXT_MAX = 64L * 1024 * 1024

@Composable
internal fun ReaderDialog(
    req: ReadRequest,
    shelf: Shelf,
    onInfo: (ReadRequest) -> Unit,
    onOpen: (ReadRequest) -> Unit,
    onClose: () -> Unit,
    log: ReadingLog = READING_LOG,
    keepRecord: Boolean = true,
    onNova: ((String) -> Unit)? = null,
    onAskFiles: ((ReadRequest, String) -> Unit)? = null,
) {
    com.stellaforge.moonlet.ui.common.CoversWeb()
    // 데스크톱 만화는 Esc를 뷰어가 단계로 받는다(메뉴 → 전체화면 → 닫기, UX-410 A4 · UX-416 F). 휴대폰 뒤로·텍스트 뷰어는 그대로
    val comicKeys = LocalDesktopViewer.current != null && req.kind == KIND_COMIC
    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false, dismissOnBackPress = !comicKeys)) {
        ReaderSession(req, shelf, onInfo, onOpen, onClose, log, keepRecord, onNova, onAskFiles)
    }
}

/** 서재 노바에 넘길 '보던 화면' 머리: 책 이름 · 기기 · 경로(UX-397). 읽는 위치·글은 뷰어가 덧붙인다. */
internal fun readerNovaHead(req: ReadRequest): String =
    "화면: 서재 ${if (req.kind == KIND_COMIC) "만화" else "글"} 읽기\n책: ${displayName(req.name)}\n기기: ${req.sourceName}\n경로: ${req.path}"

/**
 * 불러오기 → 뷰어. [keepRecord]가 false면(웹 끌어다 놓기 — 브라우저는 다시 열 경로가 없다) 이어 읽기 목록에 남기지 않는다.
 * [onAskFiles]가 있으면(파일 메뉴에서 연 뷰어만) 열기 실패 화면의 [다시] 아래에 [노바에게 묻기] — 파일 노바가 (책, 오류 글)을 받는다(LEADER-1360, UX-433 ①').
 * 위 막대 [노바]([onNova])는 지금처럼 서재 노바다 — 실패 화면만 "파일이 안 열린 일"이라 파일 노바로 간다.
 */
@Composable
internal fun ReaderSession(
    req: ReadRequest,
    shelf: Shelf,
    onInfo: (ReadRequest) -> Unit,
    onOpen: (ReadRequest) -> Unit,
    onClose: () -> Unit,
    log: ReadingLog = READING_LOG,
    keepRecord: Boolean = true,
    onNova: ((String) -> Unit)? = null,
    onAskFiles: ((ReadRequest, String) -> Unit)? = null,
) {
    // 위 막대 [노바](UX-397): 뷰어가 읽는 위치를 붙여 부른다 — 머리(책·기기·경로)는 여기서
    val nova = onNova?.let { f -> { seen: String -> f(readerNovaHead(req) + "\n" + seen) } }
    var opened by remember(req) { mutableStateOf<Opened?>(null) }
    var error by remember(req) { mutableStateOf<String?>(null) }
    var wait by remember(req) { mutableStateOf<Float?>(null) }
    var tries by remember(req) { mutableStateOf(0) }
    var record by remember(req) {
        mutableStateOf(log.get(req.key) ?: ReadingRecord(req.source, req.sourceName, req.path, if (req.folder) 0 else req.size, req.name, req.kind, req.sep))
    }
    fun keep(r: ReadingRecord) { record = r; if (keepRecord) log.touch(r) }

    LaunchedEffect(req, tries) {
        error = null
        try {
            if (keepRecord) log.touch(record)
            val onWait = { f: Float -> wait = if (req.source == com.stellaforge.moonlet.core.files.SERVER_TARGET) null else f }
            opened = when {
                req.kind == KIND_TEXT -> {
                    if (req.size > TEXT_MAX) throw ApiException(0, "64MB 넘는 글 파일은 열 수 없어요")
                    val bytes = shelf.open(req.source, req.path, req.size, onWait).read(0, req.size.toInt())
                    Opened.TextBook(bytes, withContext(Dispatchers.Default) { detectEncoding(bytes) })
                }
                req.folder -> {
                    val entries = shelf.list(req.source, req.path)
                    val images = folderImages(entries)
                    if (images.isEmpty()) throw ApiException(0, "이 폴더에는 볼 그림이 없어요")
                    val at = req.start?.let { s -> images.indexOfFirst { it.name == s } }?.takeIf { it >= 0 } ?: record.pos
                    Opened.Comic(folderComic(shelf, req.source, entries), at, null)
                }
                else -> {
                    val src = shelf.open(req.source, req.path, req.size, onWait)
                    val pages = zipComic(src)
                    if (pages.names.isEmpty()) throw ApiException(0, "이 묶음에는 볼 그림이 없어요")
                    val siblings = runCatching { shelf.list(req.source, parentOf(req.path, req.sep)) }.getOrNull()
                    val asRequest = { e: com.stellaforge.moonlet.core.files.FileEntry -> ReadRequest(req.source, req.sourceName, e.path, e.name, e.size, req.sep, KIND_COMIC) }
                    Opened.Comic(pages, record.pos, siblings?.let { nextBundle(it, req.name) }?.let(asRequest), siblings?.let { prevBundle(it, req.name) }?.let(asRequest))
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            error = (e as? ApiException)?.message ?: e.message ?: "열지 못했어요"
        } finally {
            wait = null
        }
    }

    when (val o = opened) {
        is Opened.TextBook -> {
            val enc = record.enc ?: o.auto
            val text = remember(o, enc) { decodeText(o.bytes, enc) }
            TextReader(displayName(req.name), text, enc, o.auto, record, TEXT_PREFS, onRecord = ::keep, onEncoding = { e -> keep(record.copy(enc = e, pos = 0)) },
                onInfo = { onInfo(req) }, onClose = onClose, onNova = nova)
        }
        is Opened.Comic -> ComicReader(displayName(req.name), o.pages, record.copy(pos = o.start), COMIC_PREFS, next = o.next?.name?.let(::displayName),
            onNext = { o.next?.let(onOpen) }, onPrev = o.prev?.let { p -> { onOpen(p) } }, onRecord = ::keep, onClose = onClose, onNova = nova,
            onInfo = { i -> onInfo(if (req.folder) req.copy(path = com.stellaforge.moonlet.ui.files.child(req.path, o.pages.names[i], req.sep), folder = false) else req) },
            onCover = { bmp -> if (keepRecord && log.cover(req.key) == null) encodePng(bmp, 144)?.let { log.putCover(req.key, it.png) } })
        null -> Loading(displayName(req.name), wait, error, onRetry = { tries++ }, onClose = onClose,
            onAsk = onAskFiles?.let { ask -> { error?.let { ask(req, it) } } })
    }
}

/** 제목 줄 아래에서 시작한다. [windowed]: 따로 뜬 읽기 창 안 — 닫기는 ✕이고 Esc는 창이 받는다(전체 화면부터 나온다). */
@Composable
internal fun Loading(
    name: String, wait: Float?, error: String?, onRetry: () -> Unit, onClose: () -> Unit, onAsk: (() -> Unit)? = null, windowed: Boolean = false,
) {
    val c = MoonletTheme.colors
    // 데스크톱: 만화 Dialog가 Esc로 닫히지 않게 해 두었으니(뷰어가 단계로 받는다) 불러오는 동안은 여기서 Esc = 닫기
    val focus = remember { androidx.compose.ui.focus.FocusRequester() }
    val desktop = LocalDesktopViewer.current != null
    // 창이 포커스를 얻을 때도 다시(issue #1106 — 앱을 새로 켜며 책을 열면 창보다 먼저 떠 첫 요청을 놓친다)
    val windowFocused = androidx.compose.ui.platform.LocalWindowInfo.current.isWindowFocused
    if (desktop) LaunchedEffect(windowFocused) { runCatching { focus.requestFocus() } }
    val esc = if (!desktop) Modifier else Modifier.focusRequester(focus).focusable().onKeyEvent { e ->
        (!windowed && e.type == KeyEventType.KeyDown && e.key == Key.Escape).also { if (it) onClose() }
    }
    // 바탕은 창 위끝까지, ←는 데스크톱 창 버튼 아래(issue #1197 — Mac 신호등과 겹쳐 앱을 닫을 수 있었다). 휴대폰은 이 여백이 0
    Box(Modifier.fillMaxSize().background(c.bg).then(esc).windowInsetsPadding(LocalExtraInsets.current).testTag("reader-loading")) {
        IconButton(onClick = onClose, modifier = Modifier.padding(Space.XS).testTag("reader-back")) {
            Icon(if (windowed) MoonletIcons.Close else MoonletIcons.Back, contentDescription = "닫기", tint = c.text)
        }
        Column(Modifier.align(Alignment.Center).widthIn(max = 360.dp).padding(Inset.PAGE), horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(Space.MD)) {
            Text(name, style = MaterialTheme.typography.titleMedium, color = c.text, maxLines = 2)
            when {
                error != null -> {
                    Text(error, style = MaterialTheme.typography.bodyMedium, color = c.danger, modifier = Modifier.testTag("reader-error"))
                    MoonletButton("다시", onRetry, variant = ButtonVariant.TONAL)
                    // 파일 메뉴에서 연 뷰어만 — 파일 노바가 그 파일을 읽어 왜 안 열리는지 본다(UX-433 ①', 간격은 위와 같은 Space.MD)
                    onAsk?.let { MoonletButton("노바에게 묻기", it, Modifier.testTag("reader-ask-nova"), variant = ButtonVariant.TONAL) }
                }
                wait != null -> {
                    Text("PC에서 맥미니로 옮기는 중 ${(wait * 100).toInt()}%", style = MaterialTheme.typography.bodyMedium, color = c.textMuted)
                    MoonletLinearProgress(wait, Modifier.fillMaxWidth())
                }
                else -> CircularProgressIndicator(color = c.accent)
            }
        }
    }
}
