package com.stellaforge.moonlet.ui.novel

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.relocation.BringIntoViewRequester
import androidx.compose.foundation.relocation.bringIntoViewRequester
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.navigationevent.NavigationEventInfo
import androidx.navigationevent.compose.NavigationBackHandler
import androidx.navigationevent.compose.rememberNavigationEventState
import com.stellaforge.moonlet.core.novel.NovelEpisode
import com.stellaforge.moonlet.core.novel.NovelPlace
import com.stellaforge.moonlet.ui.chat.ChatFind
import com.stellaforge.moonlet.ui.chat.FindBar
import com.stellaforge.moonlet.ui.chat.findWord
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.common.SystemBarColors
import com.stellaforge.moonlet.ui.common.appSafeInsets
import com.stellaforge.moonlet.ui.common.systemBarInsets
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.files.stampText
import com.stellaforge.moonlet.ui.reader.AimAtFound
import com.stellaforge.moonlet.ui.reader.BAR_HEIGHT
import com.stellaforge.moonlet.ui.reader.BODY_MAX
import com.stellaforge.moonlet.ui.reader.FindPaint
import com.stellaforge.moonlet.ui.reader.FindSpot
import com.stellaforge.moonlet.ui.reader.Loading
import com.stellaforge.moonlet.ui.reader.LocalDesktopViewer
import com.stellaforge.moonlet.ui.reader.PageBody
import com.stellaforge.moonlet.ui.reader.ReaderInput
import com.stellaforge.moonlet.ui.reader.STATUS_HEIGHT
import com.stellaforge.moonlet.ui.reader.TextPager
import com.stellaforge.moonlet.ui.reader.TextPrefs
import com.stellaforge.moonlet.ui.reader.ViewSheet
import com.stellaforge.moonlet.ui.reader.epochMillis
import com.stellaforge.moonlet.ui.reader.evenLines
import com.stellaforge.moonlet.ui.reader.boldHead
import com.stellaforge.moonlet.ui.reader.findOffsets
import com.stellaforge.moonlet.ui.reader.findPadding
import com.stellaforge.moonlet.ui.reader.lineTop
import com.stellaforge.moonlet.ui.reader.marked
import com.stellaforge.moonlet.ui.reader.nextHit
import com.stellaforge.moonlet.ui.reader.pointerInputTaps
import com.stellaforge.moonlet.ui.reader.readerInput
import com.stellaforge.moonlet.ui.reader.rememberKeyScroll
import com.stellaforge.moonlet.ui.reader.topItem
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.contrastRatio
import kotlinx.coroutines.delay
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeMark
import kotlin.time.TimeSource

/*
 * 소설 이어 읽기(집주인 지시 LEADER-1507): 화가 끝나면 닫지 않고 다음 화로 이어진다. 글 모양·쪽 나누기·보기 설정은 서재 글 뷰어(TextReader)와
 * 같은 것을 쓰고, 다른 것은 여러 화를 잇는 것뿐이다. 스크롤은 화 사이에 짧은 선과 화 제목, 쪽 넘김은 마지막 쪽 다음이 다음 화 첫 쪽.
 */

internal enum class NovelSheet { EPISODES, VIEW, MARKS }

/** 화면에 보이는 글의 범위(본문 위치) — 책갈피가 이 안에 있으면 표시한다. */
private class Seen(val from: Int, val to: Int)

/** [windowed]: 데스크톱의 따로 뜬 읽기 창([NovelWindow]) 안 — 닫기는 ✕, 글은 제목 줄 아래에서 시작한다. [onBackdrop]은 창 위끝의 실제 바탕색. */
@Composable
internal fun NovelReader(
    book: NovelBook,
    prefs: TextPrefs,
    onClose: () -> Unit,
    initialBars: Boolean = false,
    initialSheet: NovelSheet? = null,
    now: () -> Long = ::epochMillis,
    windowed: Boolean = false,
    onBackdrop: (Color) -> Unit = {},
    find: ChatFind = remember { ChatFind() },
) {
    LaunchedEffect(book) { book.open() }
    val work = book.info
    val chromeBg = MoonletTheme.colors.bg
    if (work == null) {
        SideEffect { onBackdrop(chromeBg) }
        return Loading("소설", null, book.error, onRetry = book::open, onClose = onClose, windowed = windowed)
    }

    val type = MaterialTheme.typography
    val (fg, bg) = prefs.colors(MoonletTheme.colors.isDark)
    var bars by remember { mutableStateOf(initialBars) }
    var sheet by remember { mutableStateOf(initialSheet) }
    val spot = remember(find) { FindSpot(find) }
    SideEffect { onBackdrop(if (bars) chromeBg else bg) }
    SystemBarColors(top = if (bars) chromeBg else bg, bottom = bg)
    LaunchedEffect(book.picks) { if (book.picks > 0) { sheet = null; bars = false; find.close() } }
    // 찾기 칸 밖에 포커스가 있어도 Esc는 창보다 찾기를 먼저 닫는다
    if (windowed) NavigationBackHandler(rememberNavigationEventState(NavigationEventInfo.None), isBackEnabled = find.open, onBackCompleted = { find.close() })
    val input = remember { ReaderInput() }
    val retry = remember(book) { Retry(book) }
    val word = findWord(find.query)
    val at = book.at
    val chapter = book.chapter
    val style = TextStyle(color = fg, fontSize = prefs.size.sp, lineHeight = (prefs.size * prefs.line).sp, fontFamily = prefs.family)
    var seen by remember { mutableStateOf(Seen(0, 0)) }
    // 찾기는 지금 화 안에서. 화가 바뀌면 다른 key가 되게 화 번호를 붙인다
    val hits = remember(chapter, word) { chapter?.let { c -> findOffsets(c.body, word).map { "${c.n}:$it" } }.orEmpty() }
    // 다른 화로 넘어가면 고른 낱말은 [hits]에 없다 — 모두 노랑
    val paint = FindPaint(word, find.at?.takeIf { it in hits }?.substringAfter(':')?.toInt(), fg, bg)
    LaunchedEffect(find.picks) {
        val (n, pos) = find.at?.split(':')?.map { it.toInt() } ?: return@LaunchedEffect
        if (n == book.at.n) { book.go(NovelPlace(n, pos)); spot.found(pos, book.jump) }
    }
    // 이어 치면 지금 찾은 자리부터 뒤로, 처음이면 읽는 자리부터
    val nextOf = { nextHit(hits.map { it.substringAfter(':').toInt() }, spot.from(book.jump) ?: book.at.pos) }
    LaunchedEffect(word) { if (find.open) find.pick(if (word.isEmpty()) null else hits.getOrNull(nextOf()) ?: hits.firstOrNull()) }
    LaunchedEffect(find.open) { if (!find.open) spot.leave() }
    LaunchedEffect(at, chapter) { book.loadNear() }
    // 읽다 멈추면 자리를 저장한다(닫을 때는 화면이 한 번 더)
    LaunchedEffect(at, book.ended, chapter) { delay(SAVE_AFTER_MS); book.saveLater() }

    Box(Modifier.fillMaxSize().background(bg).readerInput(input, prefs.scroll, blocked = sheet != null || find.open, bars).testTag("novel-reader")) {
        // 바탕은 화면 끝까지, 글·막대 버튼은 시스템 바 안쪽(issue #1202). 위 막대는 상태 표시줄 자리까지 제 색으로 칠한다
        val safe = systemBarInsets
        val sides = WindowInsetsSides.Top + WindowInsetsSides.Horizontal
        Box(Modifier.fillMaxSize().windowInsetsPadding(safe.only(WindowInsetsSides.Bottom)).padding(bottom = STATUS_HEIGHT)) {
            Box(Modifier.fillMaxSize().windowInsetsPadding(safe.only(sides))
                .then(if (windowed) Modifier.windowInsetsPadding(LocalExtraInsets.current.only(WindowInsetsSides.Top)) else Modifier).then(spot.bodyEdge)) {
                if (prefs.scroll) {
                    if (chapter == null) Waiting(book, at.n, style, input, retry) { bars = !bars }
                    else key(book.jump) { ScrollPane(book, style, paint, spot, input, retry, onSeen = { seen = it }) { bars = !bars } }
                } else PagePane(book, style, paint, spot, input, retry, onSeen = { seen = it }) { bars = !bars }
            }
            if (bars) NovelBars(book, work.title, marked = book.marksHere().any { it.second in seen.from until maxOf(seen.to, seen.from + 1) },
                onClose = onClose, onSearch = { find.open = true; find.focusAsks++ }, onBookmark = { book.toggleMark(seen.from, seen.to) },
                onSheet = { sheet = it }, windowed = windowed)
            if (find.open) FindBar(find, hits, Modifier.align(Alignment.TopCenter).windowInsetsPadding(appSafeInsets.only(sides))
                .padding(top = BAR_HEIGHT + Space.SM).padding(horizontal = Space.MD).widthIn(max = BODY_MAX).then(spot.barEdge), placeholder = "이 화에서 찾기", next = nextOf)
        }
        // 맨 아래 한 줄: "24화 바다 안개" · "3% · 14:03"
        Row(Modifier.align(Alignment.BottomCenter).windowInsetsPadding(safe.only(WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal)).fillMaxWidth().height(STATUS_HEIGHT).padding(horizontal = Inset.PAGE).testTag("novel-status"),
            verticalAlignment = Alignment.CenterVertically) {
            val muted = if (contrastRatio(fg, bg) > 7) fg.copy(alpha = 0.72f) else fg
            Text(book.label(at.n), style = type.labelSmall, color = muted, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            Text("${book.percent}% · ${stampText(now()).substringAfter(' ').trim()}", style = type.labelSmall, color = muted)
        }
    }

    val close = { sheet = null }
    fun jumpTo(place: NovelPlace) { sheet = null; bars = false; find.close(); book.go(place) }
    when (sheet) {
        NovelSheet.EPISODES -> EpisodeSheet(book, onPick = { n -> if (n == book.at.n) { sheet = null; bars = false } else jumpTo(NovelPlace(n)) }, close)
        NovelSheet.VIEW -> ViewSheet(prefs, close)
        NovelSheet.MARKS -> MarkSheet(book, ::jumpTo, close)
        null -> {}
    }
}

/** 못 받은 화를 키·휠로 다시 받기. 누르고 있거나 잇달아 굴려도 1초에 한 번만 묻는다. */
private class Retry(private val book: NovelBook) {
    private var last: TimeMark? = null
    fun ask(n: Int?) {
        if (n == null || n !in book.failed || last?.let { it.elapsedNow() < 1.seconds } == true) return
        last = TimeSource.Monotonic.markNow()
        book.load(n, force = true)
    }
}

// ---- 쪽 넘김 ----

@Composable
private fun PagePane(
    book: NovelBook, style: TextStyle, paint: FindPaint, spot: FindSpot, input: ReaderInput, retry: Retry, onSeen: (Seen) -> Unit, onBars: () -> Unit,
) = BoxWithConstraints(Modifier.fillMaxSize()) {
    val measurer = rememberTextMeasurer(cacheSize = 8)
    val density = LocalDensity.current
    val wPx = with(density) { (minOf(maxWidth, BODY_MAX) - Space.XL * 2).roundToPx() }
    val hPx = with(density) { (maxHeight - Space.LG * 2).roundToPx() }
    val at = book.at
    val chapter = book.chapter
    val pager = remember(chapter, wPx, hPx, style) { chapter?.let { TextPager(it.page, measurer, style, wPx, hPx, bold = it.bold) } }
    // 넘겨 온 쪽 처음들 — 뒤로 가면 그 자리로(되짚어 재면 줄바꿈이 몇 글자 어긋날 수 있다). 화를 넘어도 이어진다
    val trail = remember { ArrayList<At>() }
    // 글씨·창 크기가 바뀌거나 건너뛰면 그 글자가 든 쪽으로 맞춘다. 쪽을 넘긴 자리는 이미 쪽 처음이라 다시 맞추지 않는다
    LaunchedEffect(wPx, hPx, style, book.jump) {
        trail.clear()
        if (pager != null && chapter != null && book.at.edge == Edge.NONE)
            book.align(chapter.toBody(pager.pageContaining(chapter.toPage(spot.from(book.jump) ?: book.at.pos))))
    }
    // 다음 화를 기다리던 자리: 받으면 바로 넘어간다
    val next = book.next(at.n)
    LaunchedEffect(at.edge, next, next?.let { it in book.chapters }) { if (at.edge == Edge.TAIL && next != null && next in book.chapters) book.advance() }

    if (pager == null || chapter == null) return@BoxWithConstraints Waiting(book, at.n, style, input, retry, onBars)

    val back = {
        spot.leave()
        val last = trail.removeLastOrNull()
        when {
            last != null -> book.turn(last)
            at.edge == Edge.TAIL -> book.turn(At(at.n, 0, Edge.LAST_PAGE))
            at.pos > 0 -> book.turn(At(at.n, chapter.toBody(pager.pageStartBefore(chapter.toPage(at.pos)))))
            else -> book.retreat()
        }
    }
    // 다시 그리기 전에 잇달아 온 키는 버린다 — 앞 쪽의 동작이 두 번 불리면 화 하나를 건너뛴다
    fun fresh() = book.at == at
    if (at.edge == Edge.TAIL) {
        input.Handle { d -> if (fresh()) { if (d > 0) retry.ask(next) else back() } }
        PageBody("", style, null, onPrev = back, onNext = { if (next != null) book.load(next, force = true) }, onBars = onBars)
        Box(Modifier.fillMaxSize().padding(horizontal = Space.XL), contentAlignment = Alignment.Center) { Tail(book, at.n, style) }
        LaunchedEffect(Unit) { onSeen(Seen(chapter.body.length, chapter.body.length)) }
        return@BoxWithConstraints
    }
    val start = remember(pager, at) { if (at.edge == Edge.LAST_PAGE) pager.pageStartBefore(pager.length) else chapter.toPage(at.pos) }
    val end = remember(pager, start) { pager.pageEnd(start) }
    LaunchedEffect(pager, at.edge) { if (at.edge == Edge.LAST_PAGE) book.align(chapter.toBody(start)) }
    LaunchedEffect(pager, start, end) { onSeen(Seen(chapter.toBody(start), chapter.toBody(end))) }
    val last = next == null && end >= pager.length
    LaunchedEffect(at, last) { book.lastPage(last) }
    LaunchedEffect(last, at.n) { if (last) book.refresh() }
    val forward = { spot.leave(); trail += At(at.n, chapter.toBody(start)); if (end < pager.length) book.turn(At(at.n, chapter.toBody(end))) else book.advance() }
    input.Handle { d -> if (fresh()) { if (d > 0) forward() else back() } }
    val page = chapter.page.substring(start, end).trimEnd('\n')
    // 찾은 줄이 [FindSpot.top]에 오게 이 쪽을 민다. 쪽 나누기는 그대로
    val found = spot.shown(book.jump)?.let { it.pos + chapter.head.length - start }?.takeIf { it in 0 until end - start }
    val top = spot.top(density)
    val line = remember(page, found, style, wPx) { found?.let { lineTop(measurer, boldHead(page, chapter.bold - start), style, wPx, it) } }
    val shift = if (line == null || top == null) 0 else top - with(density) { Space.LG.roundToPx() } - line
    PageBody(page, style, paint, onPrev = back, onNext = forward, onBars = onBars, start = start - chapter.head.length, bold = chapter.bold - start, shift = shift)
}

// ---- 스크롤 ----

/** 스크롤 목록의 한 줄. key "24:h"는 화 머리, "24:310"은 24화 310번째 글자부터의 문단, "tail"은 받은 데까지의 끝. */
private class Line(val key: String, val chapter: Chapter, val pos: Int, val text: String?)

private const val TAIL_KEY = "tail"

@Composable
private fun ScrollPane(
    book: NovelBook, style: TextStyle, paint: FindPaint, spot: FindSpot, input: ReaderInput, retry: Retry, onSeen: (Seen) -> Unit, onBars: () -> Unit,
) {
    val density = LocalDensity.current
    val measurer = rememberTextMeasurer(cacheSize = 8)
    val edge = with(density) { Space.LG.roundToPx() }
    val top = spot.top(density)
    // 기준 화에서 앞뒤로 끊기지 않고 받아 둔 화를 모두 잇는다. 앞에 화가 붙어도 목록이 key로 보던 줄을 지킨다
    val lines by remember(book) {
        derivedStateOf {
            val run = ArrayDeque<Chapter>()
            var n: Int? = book.anchor
            while (n != null) { run.addLast(book.chapters[n] ?: break); n = book.next(n) }
            n = book.prev(book.anchor)
            while (n != null) { run.addFirst(book.chapters[n] ?: break); n = book.prev(n) }
            run.flatMap { c -> listOf(Line("${c.n}:h", c, 0, null)) + c.lines.map { (p, t) -> Line("${c.n}:$p", c, p, t) } }
        }
    }
    val list = rememberLazyListState(remember {
        val at = book.at
        when {
            at.edge == Edge.TAIL -> lines.size
            at.pos <= 0 -> lines.indexOfFirst { it.chapter.n == at.n }
            else -> lines.indexOfLast { it.chapter.n == at.n && it.pos <= at.pos }
        }.coerceAtLeast(0)
    }, remember { if (top == null) 0 else top - edge }) // 찾는 동안 위 여백이 커져 있어도 건너뛴 자리는 화면 맨 위
    // 사람이 굴린 뒤에만 자리로 친다 — 처음 그릴 때나 다음 화가 붙을 때 목록이 스스로 맞춘 것은 세지 않는다
    var moved by remember { mutableStateOf(false) }
    // 찾아서 온 자리: 굴리기 전까지는 (화면 맨 위가 아니라) 찾은 낱말의 문단이 읽는 자리다
    val held = remember { spot.shown(book.jump)?.let { f -> lines.lastOrNull { it.chapter.n == book.at.n && it.pos <= f.pos }?.pos } }
    // 데스크톱: 받은 데까지의 끝에서 더 가려 하면 못 받은 화를 다시 받는다
    fun push(dir: Int) {
        if (dir > 0 && !list.canScrollForward) retry.ask(lines.lastOrNull()?.let { book.next(it.chapter.n) })
        if (dir < 0 && !list.canScrollBackward) retry.ask(lines.firstOrNull()?.let { book.prev(it.chapter.n) })
    }
    val desktop = LocalDesktopViewer.current != null
    val hand = remember {
        object : NestedScrollConnection {
            override fun onPreScroll(available: Offset, source: NestedScrollSource): Offset {
                if (available.y != 0f) { moved = true; spot.leave(); if (desktop) push(if (available.y < 0) 1 else -1) }
                return Offset.Zero
            }
        }
    }
    val keys = rememberKeyScroll(list, style)
    input.Handle(line = { moved = true; push(it); keys.line(it) }, page = { moved = true; push(it); keys.page(it) })
    LaunchedEffect(list) { snapshotFlow { list.isScrollInProgress }.collect { if (it) moved = true } }
    LaunchedEffect(list) {
        snapshotFlow {
            val shown = list.layoutInfo.visibleItemsInfo
            Triple(list.topItem(edge)?.key as? String, shown.lastOrNull()?.key == TAIL_KEY, moved)
        }.collect { (top, tail, byHand) ->
            val end = tail && book.next(lines.lastOrNull()?.chapter?.n ?: 0) == null
            if (top == null) return@collect
            // 글이 다 올라가 끝 안내만 보이면 마지막 화의 마지막 줄로 친다
            val (n, pos) = if (top == TAIL_KEY) (lines.lastOrNull() ?: return@collect).let { it.chapter.n to it.pos }
                else top.split(':').let { (a, b) -> a.toInt() to (b.toIntOrNull() ?: 0) }
            (if (byHand) pos else held ?: pos).let { onSeen(Seen(it, it)) }
            if (byHand) {
                val lastN = lines.last().chapter.n
                // 짧은 마지막 화는 앞 화가 위에 걸친 채 끝까지 보일 수 있다 — 끝이 보이면 마지막 화를 읽은 것이다
                if (end && n != lastN) book.scrolled(lastN, 0, true) else book.scrolled(n, pos, end)
            }
        }
    }
    val even = style.evenLines()
    BoxWithConstraints(Modifier.fillMaxSize().nestedScroll(hand).pointerInputTaps(null, null, onBars)) {
        val padding = findPadding(list, maxWidth, maxHeight, top)
        val found = spot.shown(book.jump)
        AimAtFound(list, found, maxWidth, top) { width ->
            val i = lines.indexOfLast { it.chapter.n == book.at.n && it.text != null && it.pos <= (found?.pos ?: 0) }
            val l = lines.getOrNull(i) ?: return@AimAtFound null
            val raw = l.text.orEmpty()
            val at = (found?.pos ?: 0) - l.pos
            // 그리는 것과 같은 글로 잰다 — 제 제목 줄은 앞뒤 빈칸을 떼고 굵게 그린다
            i to if (l.pos < l.chapter.ownTitle) lineTop(measurer, AnnotatedString(raw.trim()), titleStyle(even), width, at - (raw.length - raw.trimStart().length))
                else lineTop(measurer, AnnotatedString(raw), even, width, at)
        }
        LazyColumn(Modifier.fillMaxSize().testTag("novel-scroll"), state = list, contentPadding = padding) {
            items(lines, key = { it.key }, contentType = { it.text == null }) { l ->
                // 앞뒤 화도 함께 보인다 — 지금 낱말은 지금 화에만
                val mine = if (l.chapter.n == book.at.n) paint else paint.copy(at = null)
                if (l.text == null) Seam(book, l.chapter, even)
                else if (l.pos < l.chapter.ownTitle) Text(l.text.trim().marked(mine, l.pos + l.text.length - l.text.trimStart().length), style = titleStyle(even), modifier = Modifier.fillMaxWidth())
                else Text(l.text.marked(mine, l.pos), style = even)
            }
            item(key = TAIL_KEY) { lines.lastOrNull()?.let { Tail(book, it.chapter.n, style, Modifier.padding(top = Space.XL, bottom = Space.XXL)) } }
        }
    }
}

/** 화가 바뀌는 자리: 짧은 선 + "24화 바다 안개". 이 줄이 보이는데 앞 화가 없으면 받는다. */
@Composable
private fun Seam(book: NovelBook, chapter: Chapter, style: TextStyle) {
    val prev = book.prev(chapter.n)
    if (prev != null) LaunchedEffect(prev) { book.load(prev) }
    Column(Modifier.fillMaxWidth().testTag("novel-seam-${chapter.n}"), horizontalAlignment = Alignment.CenterHorizontally) {
        if (prev != null) {
            book.failed[prev]?.let { Failed("앞 화를 불러오지 못했어요", style) { book.load(prev, force = true) } }
            Rule(style.color, Modifier.padding(top = Space.XL, bottom = Space.MD))
        }
        if (chapter.titled) Text(chapter.episode.label, style = titleStyle(style), modifier = Modifier.fillMaxWidth().padding(bottom = Space.LG))
    }
}

/** 화 제목: 본문과 같은 크기로 굵게, 가운데. */
private fun titleStyle(style: TextStyle) = style.copy(fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)

@Composable
private fun Rule(color: Color, modifier: Modifier = Modifier) = Box(modifier.width(40.dp).height(1.dp).background(color.copy(alpha = 0.6f)))

/** [n]화 뒤: 다음 화를 받는 중이면 도는 표시, 실패면 안내 + [다시], 없으면 "70화까지 읽었어요". */
@Composable
private fun Tail(book: NovelBook, n: Int, style: TextStyle, modifier: Modifier = Modifier) {
    val next = book.next(n)
    Column(modifier.fillMaxWidth().testTag("novel-tail"), horizontalAlignment = Alignment.CenterHorizontally) {
        if (next == null) {
            LaunchedEffect(Unit) { book.refresh() }
            Rule(style.color, Modifier.padding(bottom = Space.MD))
            Text("${n}화까지 읽었어요", style = titleStyle(style))
            Text("새 화가 나오면 여기서 이어져요", style = MaterialTheme.typography.bodyMedium, color = style.color, textAlign = TextAlign.Center,
                modifier = Modifier.padding(top = Space.SM))
        } else {
            LaunchedEffect(next) { book.load(next) }
            if (next in book.failed) Failed("다음 화를 불러오지 못했어요", style) { book.load(next, force = true) }
            else CircularProgressIndicator(Modifier.size(24.dp), color = style.color, strokeWidth = 2.dp)
        }
    }
}

@Composable
private fun Failed(text: String, style: TextStyle, onRetry: () -> Unit) =
    Column(Modifier.fillMaxWidth().padding(vertical = Space.MD), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(Space.MD)) {
        Text(text, style = MaterialTheme.typography.bodyMedium, color = style.color, textAlign = TextAlign.Center)
        MoonletButton("다시", onRetry, Modifier.testTag("novel-retry"), variant = ButtonVariant.TONAL)
    }

/** 건너뛴 화를 받는 동안. 막대는 그대로 띄울 수 있다. */
@Composable
private fun Waiting(book: NovelBook, n: Int, style: TextStyle, input: ReaderInput, retry: Retry, onBars: () -> Unit) {
    input.Handle { retry.ask(n) }
    Box(Modifier.fillMaxSize().pointerInputTaps(null, null, onBars).padding(horizontal = Space.XL), contentAlignment = Alignment.Center) {
        if (n in book.failed) Failed("이 화를 불러오지 못했어요", style) { book.load(n, force = true) }
        else CircularProgressIndicator(color = style.color)
    }
}

// ---- 막대·시트 ----

@Composable
private fun NovelBars(book: NovelBook, title: String, marked: Boolean, onClose: () -> Unit, onSearch: () -> Unit, onBookmark: () -> Unit, onSheet: (NovelSheet) -> Unit,
    windowed: Boolean) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val at = book.at
    Box(Modifier.fillMaxSize()) {
        // 바탕은 창 위끝까지, 버튼은 데스크톱 제목 줄 아래로(DV-9976 — 서재 글 뷰어와 같다)
        Row(Modifier.fillMaxWidth().background(c.bg).windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal))
            .height(BAR_HEIGHT).padding(horizontal = Space.XS).testTag("novel-topbar"), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onClose, modifier = Modifier.testTag("reader-back")) {
                Icon(if (windowed) MoonletIcons.Close else MoonletIcons.Back, contentDescription = "닫기", tint = c.text)
            }
            Text(title, style = type.titleMedium, color = c.text, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            IconButton(onClick = onSearch, modifier = Modifier.testTag("reader-find")) { Icon(MoonletIcons.Search, contentDescription = "찾기", tint = c.text) }
            IconButton(onClick = onBookmark, modifier = Modifier.testTag("reader-bookmark")) {
                Icon(if (marked) MoonletIcons.Bookmark else MoonletIcons.BookmarkBorder, contentDescription = if (marked) "책갈피 빼기" else "책갈피",
                    tint = if (marked) c.accent else c.text)
            }
            IconButton(onClick = { onSheet(NovelSheet.MARKS) }, modifier = Modifier.testTag("reader-more")) {
                Icon(MoonletIcons.MoreVert, contentDescription = "더 보기", tint = c.text)
            }
        }
        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(c.bg).windowInsetsPadding(systemBarInsets.only(WindowInsetsSides.Horizontal)).padding(horizontal = Inset.PAGE, vertical = Space.SM)
            .testTag("novel-bottombar")) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("${book.label(at.n)} · ${book.percent}%", style = type.labelMedium, color = c.text, modifier = Modifier.weight(1f), maxLines = 1,
                    overflow = TextOverflow.Ellipsis)
                Text("${at.n} / ${book.episodes.lastOrNull()?.n ?: at.n}화", style = type.labelMedium, color = c.textMuted, modifier = Modifier.padding(start = Space.SM))
            }
            var drag by remember(at.n) { mutableStateOf<Float?>(null) }
            val body = book.chapter?.body.orEmpty()
            Slider(drag ?: (book.percent / 100f), { drag = it }, enabled = body.isNotEmpty(),
                onValueChangeFinished = {
                    drag?.let { f -> book.go(NovelPlace(at.n, (f * body.length).toInt().let { if (it <= 0) 0 else body.lastIndexOf('\n', (it - 1).coerceAtMost(body.length)) + 1 })) }
                    drag = null
                }, modifier = Modifier.fillMaxWidth().testTag("novel-seek"),
                colors = SliderDefaults.colors(thumbColor = c.accent, activeTrackColor = c.accent, inactiveTrackColor = c.track))
            Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                MoonletButton("화 목록", { onSheet(NovelSheet.EPISODES) }, Modifier.weight(1f).height(44.dp).testTag("novel-episodes"), variant = ButtonVariant.TONAL)
                MoonletButton("Aa 보기 설정", { onSheet(NovelSheet.VIEW) }, Modifier.weight(1f).height(44.dp).testTag("novel-view"), variant = ButtonVariant.TONAL)
            }
        }
    }
}

/** 화 목록 한 묶음의 크기 — 서버 화 목록(ui/screens/novel.py GROUP)과 같다. */
private const val GROUP = 10

/** 화 목록 시트: 서버 화 목록과 같은 10화 묶음. 지금 화가 든 묶음만 펼쳐 열고, 누른 화로 건너뛴다. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun EpisodeSheet(book: NovelBook, onPick: (Int) -> Unit, close: () -> Unit) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val now = book.at.n
    val last = book.episodes.lastOrNull()?.n ?: 0
    val here = remember { BringIntoViewRequester() }
    BottomSheet(close) {
        SheetFrame("화 목록", close) {
            Column(Modifier.padding(bottom = Space.LG).testTag("novel-episode-sheet")) {
                book.episodes.groupBy { maxOf(it.n - 1, 0) / GROUP }.forEach { (g, list) ->
                    val current = list.any { it.n == now }
                    var open by remember(g) { mutableStateOf(current) }
                    val from = g * GROUP + 1
                    val to = minOf(g * GROUP + GROUP, last)
                    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { open = !open }.testTag("novel-group-$from"), verticalAlignment = Alignment.CenterVertically) {
                        Text(if (from < to) "$from~${to}화" else "${to}화", style = type.titleSmall, color = c.text, modifier = Modifier.weight(1f))
                        val side = if (current) "읽는 중" else if (list.all { it.n in book.done }) "다 읽음" else null
                        if (side != null) Text(side, style = type.bodySmall, color = c.textMuted)
                        Spacer(Modifier.width(Space.XS))
                        Icon(MoonletIcons.ChevronRight, contentDescription = if (open) "접기" else "펼치기", tint = c.textMuted,
                            modifier = Modifier.size(18.dp).rotate(if (open) 90f else 0f))
                    }
                    if (open) list.forEach { EpisodeRow(it, book, it.n == now, if (it.n == now) Modifier.bringIntoViewRequester(here) else Modifier) { onPick(it.n) } }
                }
            }
        }
    }
    LaunchedEffect(Unit) { delay(300); here.bringIntoView() } // 시트가 올라온 뒤 지금 화가 보이게
}

@Composable
private fun EpisodeRow(e: NovelEpisode, book: NovelBook, now: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val c = MoonletTheme.colors
    val side: String? = if (now) "${book.percent}%" else if (e.n in book.done) "✓ 읽음" else null
    ListRow(e.label, modifier.testTag("novel-episode-${e.n}"), headlineColor = if (now) c.accent else Color.Unspecified, onClick = onClick,
        trailing = side?.let { { Text(it, style = MaterialTheme.typography.bodySmall, color = if (now) c.accent else c.textMuted) } })
}

/** ⋮: 이 작품의 책갈피. 글자 인코딩·파일 정보는 소설에 없다. */
@Composable
private fun MarkSheet(book: NovelBook, onJump: (NovelPlace) -> Unit, close: () -> Unit) {
    val c = MoonletTheme.colors
    BottomSheet(close) {
        SheetFrame("책갈피", close) {
            Column(Modifier.padding(bottom = Space.LG).testTag("novel-mark-sheet")) {
                if (book.marks.isEmpty()) Text("아직 없어요 — 막대의 책갈피 버튼으로 이 자리를 표시해요", style = MaterialTheme.typography.bodyMedium, color = c.textMuted,
                    modifier = Modifier.padding(vertical = Space.SM))
                book.marks.forEach { m ->
                    ListRow("${book.label(m.n)} · ${if (m.len > 0) m.pos * 100L / m.len else 0}%", supporting = m.snip.replace('\n', ' ').trim(),
                        leading = { Icon(MoonletIcons.Bookmark, contentDescription = null, tint = c.accent) },
                        modifier = Modifier.testTag("novel-mark-${m.n}-${m.pos}"), onClick = { onJump(m) })
                }
            }
        }
    }
}

private const val SAVE_AFTER_MS = 800L
