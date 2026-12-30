package com.stellaforge.moonlet.ui.reader

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.add
import com.stellaforge.moonlet.ui.common.LocalExtraInsets
import com.stellaforge.moonlet.ui.common.SystemBarColors
import com.stellaforge.moonlet.ui.common.systemBarInsets
import com.stellaforge.moonlet.ui.common.appSafeInsets
import com.stellaforge.moonlet.ui.novel.needsLightInk
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.nestedscroll.NestedScrollConnection
import androidx.compose.ui.input.nestedscroll.NestedScrollSource
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.LineHeightStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.stellaforge.moonlet.ui.chat.ChatFind
import com.stellaforge.moonlet.ui.chat.FindBar
import com.stellaforge.moonlet.ui.chat.findWord
import com.stellaforge.moonlet.ui.chat.markWord
import com.stellaforge.moonlet.ui.components.ButtonVariant
import com.stellaforge.moonlet.ui.components.ListRow
import com.stellaforge.moonlet.ui.components.MoonletButton
import com.stellaforge.moonlet.ui.components.Segmented
import com.stellaforge.moonlet.ui.files.stampText
import com.stellaforge.moonlet.ui.sdui.BottomSheet
import com.stellaforge.moonlet.ui.sdui.SheetFrame
import com.stellaforge.moonlet.ui.theme.Inset
import com.stellaforge.moonlet.ui.theme.MoonletIcons
import com.stellaforge.moonlet.ui.theme.MoonletTheme
import com.stellaforge.moonlet.ui.theme.ReaderColors
import com.stellaforge.moonlet.ui.theme.Space
import com.stellaforge.moonlet.ui.theme.contrastRatio
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/*
 * 텍스트 뷰어(UX-304 4절). 본문이 화면 전체, 위 고정 영역 없음, 맨 아래 한 줄(24dp)에 파일 이름 · "34% · 14:03".
 * 쪽 넘김: 왼쪽 1/3·오른쪽으로 밀기 = 이전, 오른쪽 1/3·왼쪽으로 밀기 = 다음, 가운데 = 막대. 스크롤: 위아래로 밀기, 가운데 누르기 = 막대.
 * 막대 = 위 앱 바(← · 이름 · 🔍 · 🔖 · ⋮) + 아래(회차 · % · 쪽 / 진행 막대 · [Aa 보기 설정]).
 */

/** 시험·첫 그림용으로 처음 띄울 시트. */
internal enum class TextSheet { VIEW, MORE, ENCODING }

@Composable
internal fun TextReader(
    name: String,
    text: String,
    encoding: String,
    autoEncoding: String,
    record: ReadingRecord,
    prefs: TextPrefs,
    onRecord: (ReadingRecord) -> Unit,
    onEncoding: (String?) -> Unit,
    onInfo: () -> Unit,
    onClose: () -> Unit,
    initialBars: Boolean = false,
    initialSheet: TextSheet? = null,
    now: () -> Long = ::epochMillis,
    /** 위 막대 [노바](UX-397) — 읽는 위치와 지금 쪽 앞뒤 글을 넘긴다. null이면 버튼 없음(끌어다 놓은 파일). */
    onNova: ((String) -> Unit)? = null,
    find: ChatFind = remember { ChatFind() },
) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val (fg, bg) = prefs.colors(c.isDark)
    var bars by remember { mutableStateOf(initialBars || initialSheet != null) }
    var sheet by remember { mutableStateOf(initialSheet) }
    var pos by remember(text) { mutableStateOf(record.pos.coerceIn(0, text.length)) }
    val trail = remember(text) { ArrayList<Int>() }
    // 이음 없이 건너뛴 횟수(찾기·진행 막대·책갈피) — 스크롤 본문은 이것이 바뀔 때만 자리를 새로 맞춘다
    var jump by remember { mutableStateOf(0) }
    val input = remember { ReaderInput() }
    var rec by remember(record.key) { mutableStateOf(record) }
    var shownPct by remember { mutableStateOf(0) }
    val spot = remember(find) { FindSpot(find) }
    val word = findWord(find.query)
    val hits = remember(text, word) { findOffsets(text, word).map { it.toString() } }
    val heads = remember(text) { chapterHeads(text) }
    val measurer = rememberTextMeasurer(cacheSize = 8)
    val density = LocalDensity.current
    val style = TextStyle(color = fg, fontSize = prefs.size.sp, lineHeight = (prefs.size * prefs.line).sp, fontFamily = prefs.family)
    val scope = rememberCoroutineScope()
    // 창 위끝의 실제 바탕(막대를 열면 앱 바탕) → Windows 창 버튼 색
    val desktop = LocalDesktopViewer.current
    if (desktop != null) {
        SideEffect { desktop.darkBackdrop = needsLightInk(if (bars) c.bg else bg) }
        DisposableEffect(desktop) { onDispose { desktop.darkBackdrop = null } }
    }

    SystemBarColors(top = if (bars) c.bg else bg, bottom = bg)

    fun save(change: (ReadingRecord) -> ReadingRecord) {
        rec = change(rec)
        onRecord(rec)
    }

    fun moveTo(to: Int) { trail.clear(); pos = to; jump++ }

    Box(Modifier.fillMaxSize().background(bg).readerInput(input, prefs.scroll, blocked = sheet != null || find.open, bars).testTag("text-reader")) {
        // 바탕은 화면 끝까지, 글·막대 버튼은 시스템 바·데스크톱 제목 줄(창 버튼) 안쪽(issue #1202)
        val safe = systemBarInsets.add(LocalExtraInsets.current)
        val sides = WindowInsetsSides.Top + WindowInsetsSides.Horizontal
        BoxWithConstraints(Modifier.fillMaxSize().windowInsetsPadding(safe.only(WindowInsetsSides.Bottom)).padding(bottom = STATUS_HEIGHT)) {
            val dir = LocalLayoutDirection.current
            val side = with(density) { (safe.getLeft(density, dir) + safe.getRight(density, dir)).toDp() }
            val wPx = with(density) { (minOf(maxWidth - side, BODY_MAX) - Space.XL * 2).roundToPx() }
            val title = with(density) { safe.getTop(density).toDp() }
            val hPx = with(density) { (maxHeight - title - Space.LG * 2).roundToPx() }
            val pager = remember(text, wPx, hPx, style) { TextPager(text, measurer, style, wPx, hPx) }
            // 글씨·창 크기가 바뀌면 같은 글자가 든 쪽으로 맞춘다
            LaunchedEffect(pager) { trail.clear(); if (!prefs.scroll) pos = pager.pageContaining(spot.from(jump) ?: pos) }
            val end = remember(pager, pos) { if (prefs.scroll) pos else pager.pageEnd(pos) }
            // 찾은 자리를 고르면 그 쪽으로
            LaunchedEffect(find.picks) {
                find.at?.toIntOrNull()?.let { moveTo(if (prefs.scroll) it else pager.pageContaining(it)); spot.found(it, jump) }
            }
            // 이어 치면 지금 찾은 자리부터 뒤로, 처음이면 읽는 자리부터
            val nextOf = { nextHit(hits.map { it.toInt() }, spot.from(jump) ?: pos) }
            LaunchedEffect(word) { if (find.open) find.pick(if (word.isEmpty()) null else hits.getOrNull(nextOf()) ?: hits.firstOrNull()) }
            LaunchedEffect(find.open) { if (!find.open) spot.leave() }
            // 읽는 자리를 기록(손을 멈추고 0.4초 뒤에)
            LaunchedEffect(pos, end) {
                delay(400)
                val last = !prefs.scroll && end >= text.length
                save { it.copy(pos = pos, total = text.length, finished = it.finished || last) }
            }
            // 스크롤에는 쪽이 없어 쪽 보기였다면의 한 쪽으로 어림한다. 구를 때마다 재지 않고 열 때·건너뛸 때만(issue #1215)
            val perPage = if (prefs.scroll) remember(pager, jump) { pager.charsPerPage(pos, pager.pageEnd(pos)) }
                else remember(pager, pos, end) { pager.charsPerPage(pos, end) }
            val ui = TextUi(pos, end, text.length, perPage.coerceAtLeast(1), heads, now)
            androidx.compose.runtime.SideEffect { shownPct = ui.pct }
            val shown = pos
            val back = { spot.leave(); if (pos > 0) pos = trail.removeLastOrNull()?.takeIf { it < pos } ?: pager.pageStartBefore(pos) }
            val forward = { spot.leave(); if (end < text.length) { trail += pos; pos = end } }
            // 다시 그리기 전에 잇달아 온 키는 버린다 — [end]가 아직 앞 쪽의 것이라 쪽을 건너뛴다
            if (!prefs.scroll) input.Handle { d -> if (pos == shown) { if (d > 0) forward() else back() } }
            Box(Modifier.fillMaxSize().windowInsetsPadding(safe.only(sides)).then(spot.bodyEdge)) {
                if (prefs.scroll) ScrollBody(text, style, pos, jump, spot, input, onPos = { pos = it }, onBars = { bars = !bars }, word = word)
                // 넘겨 온 쪽 처음을 기억해 두고 뒤로 가면 그 자리로(되짚어 재면 줄바꿈이 몇 글자 어긋날 수 있다)
                else {
                    val page = text.substring(pos, end).trimEnd('\n')
                    // 찾은 줄이 [FindSpot.top]에 오게 이 쪽을 민다. 쪽 나누기는 그대로
                    val found = spot.shown(jump)?.let { it.pos - pos }?.takeIf { it in 0 until end - pos }
                    val top = spot.top(density)
                    val line = remember(page, found, style, wPx) { found?.let { lineTop(measurer, AnnotatedString(page), style, wPx, it) } }
                    PageBody(page, style, word, onPrev = back, onNext = forward, onBars = { bars = !bars },
                        shift = if (line == null || top == null) 0 else top - with(density) { Space.LG.roundToPx() } - line)
                }
            }
            if (bars) Bars(name, ui, rec, prefs, find, hits, onClose = onClose, onSearch = { find.open = true; find.focusAsks++ },
                onBookmark = {
                    val inPage = rec.bookmarks.filter { it in pos until maxOf(end, pos + 1) }
                    save { r -> r.copy(bookmarks = if (inPage.isNotEmpty()) r.bookmarks - inPage.toSet() else (r.bookmarks + pos).sorted()) }
                },
                onMore = { sheet = TextSheet.MORE }, onView = { sheet = TextSheet.VIEW },
                // 노바를 열기 전에 읽는 자리를 바로 기록한다(0.4초 기다리지 않고) — 돌아오면 이 쪽에서 다시 연다
                onNova = onNova?.let { f -> { save { it.copy(pos = pos, total = text.length) }; f(textNova(text, pos, end, ui)) } },
                onSeek = { f -> moveTo((f * text.length).toInt().let { if (prefs.scroll) pager.paragraphStart(it) else pager.pageContaining(it) }) })
            if (find.open) FindBar(find, hits, Modifier.align(Alignment.TopCenter).windowInsetsPadding(safe.only(sides))
                .padding(top = BAR_HEIGHT + Space.SM).padding(horizontal = Space.MD)
                .widthIn(max = BODY_MAX).then(spot.barEdge), placeholder = "이 글에서 찾기", next = nextOf)
        }
        // 맨 아래 한 줄: 파일 이름 · "34% · 14:03"
        Row(Modifier.align(Alignment.BottomCenter).windowInsetsPadding(safe.only(WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal)).fillMaxWidth().height(STATUS_HEIGHT).padding(horizontal = Inset.PAGE).testTag("text-status"),
            verticalAlignment = Alignment.CenterVertically) {
            val muted = if (contrastRatio(fg, bg) > 7) fg.copy(alpha = 0.72f) else fg
            Text(name, style = type.labelSmall, color = muted, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            Text("${shownPct}% · ${stampText(now()).substringAfter(' ').trim()}", style = type.labelSmall, color = muted)
        }
    }

    when (sheet) {
        TextSheet.VIEW -> ViewSheet(prefs) { sheet = null }
        TextSheet.MORE -> MoreSheet(rec, text, heads, encoding, autoEncoding,
            onJump = { b -> moveTo(b); sheet = null; bars = false },
            onEncoding = { sheet = TextSheet.ENCODING }, onInfo = { sheet = null; onInfo() }) { sheet = null }
        TextSheet.ENCODING -> EncodingSheet(encoding, autoEncoding, rec.enc == null, onPick = { e ->
            sheet = null
            save { it.copy(enc = e) }
            onEncoding(e)
            scope.launch { moveTo(0) }
        }) { sheet = null }
        null -> {}
    }
}

/**
 * 서재 노바에 넘길 읽는 위치(UX-397): 회차 · 쪽 n/N · % + 지금 쪽 글과 그 앞뒤(합쳐 [com.stellaforge.moonlet.ui.files.NOVA_TEXT]자까지).
 * 앞뒤는 남은 몫을 반씩(앞이 모자라면 뒤에 더) — 지금 쪽이 늘 들어간다.
 */
internal fun textNova(text: String, pos: Int, end: Int, at: String, budget: Int = com.stellaforge.moonlet.ui.files.NOVA_TEXT): String {
    val from = pos.coerceIn(0, text.length)
    val to = end.coerceIn(from, text.length)
    val page = text.substring(from, to).take(budget)
    val left = budget - page.length
    val before = text.substring(maxOf(0, from - left / 2), from)
    val after = text.substring(minOf(text.length, from + page.length), minOf(text.length, from + page.length + left - before.length))
    return buildString {
        appendLine("위치: $at")
        if (before.isNotEmpty()) { appendLine("## 앞 글"); appendLine(before.trim()) }
        appendLine("## 지금 보는 쪽"); appendLine(page.trim())
        if (after.isNotEmpty()) { appendLine("## 뒤 글"); append(after.trim()) }
    }.trimEnd()
}

private fun textNova(text: String, pos: Int, end: Int, ui: TextUi) =
    textNova(text, pos, end, listOfNotNull(chapterAt(ui.heads, pos), "쪽 ${ui.page}/${ui.pages}", "${ui.pct}%").joinToString(" · "))

/** 막대 아래쪽 글: "제1회 · 34%" + "1,204 / 3,540". 쪽 수는 한 쪽 글자 수 [perPage]로 어림한다(글 전체를 재지 않는다). */
private class TextUi(val pos: Int, val end: Int, val length: Int, val perPage: Int, val heads: List<Pair<Int, String>>, val now: () -> Long) {
    val pct: Int get() = if (length == 0) 100 else (end.coerceAtLeast(pos) * 100L / length).toInt()
    val page: Int get() = pos / perPage + 1
    val pages: Int get() = maxOf(page, (length + perPage - 1) / perPage)
    val head: String get() = listOfNotNull(chapterAt(heads, pos), "$pct%").joinToString(" · ")
}

/** [shift]: 쪽을 이만큼(px) 아래로 밀어 그린다(찾은 줄 맞추기). */
@Composable
internal fun PageBody(page: String, style: TextStyle, word: String, onPrev: () -> Unit, onNext: () -> Unit, onBars: () -> Unit, bold: Int = 0, shift: Int = 0) {
    var drag by remember { mutableStateOf(0f) }
    val swipe = with(LocalDensity.current) { 48.dp.toPx() }
    Box(
        Modifier.fillMaxSize()
            .pointerInputTaps(onPrev, onNext, onBars)
            .pointerInputSwipe({ drag = 0f }, { drag += it }) { if (drag > swipe) onPrev() else if (drag < -swipe) onNext() }
            .testTag("text-page"),
        contentAlignment = Alignment.TopCenter,
    ) {
        Box(Modifier.widthIn(max = BODY_MAX).fillMaxSize().padding(horizontal = Space.XL, vertical = Space.LG).clipToBounds()) {
            Text(page.marked(word, bold), style = style, modifier = Modifier.offset { IntOffset(0, shift) })
        }
    }
}

@Composable
private fun ScrollBody(text: String, style: TextStyle, pos: Int, jump: Int, spot: FindSpot, input: ReaderInput, onPos: (Int) -> Unit, onBars: () -> Unit, word: String) {
    val density = LocalDensity.current
    val measurer = rememberTextMeasurer(cacheSize = 8)
    val edge = with(density) { Space.LG.roundToPx() }
    val top = spot.top(density)
    val lines = remember(text) { text.split('\n') }
    val starts = remember(text) { IntArray(lines.size).also { var at = 0; lines.forEachIndexed { i, l -> it[i] = at; at += l.length + 1 } } }
    // 자리 p가 든 줄(시작 ≤ p인 마지막 줄). IntArray.binarySearch는 공용(common) 표준 라이브러리에 없다(wasm 컴파일).
    fun indexOf(p: Int): Int {
        var lo = 0; var hi = starts.size - 1; var ans = 0
        while (lo <= hi) { val mid = (lo + hi) ushr 1; if (starts[mid] <= p) { ans = mid; lo = mid + 1 } else hi = mid - 1 }
        return ans.coerceIn(0, (lines.size - 1).coerceAtLeast(0))
    }
    val list = rememberLazyListState(indexOf(pos), remember { if (top == null) 0 else top - edge })
    // 찾아서 온 자리: 굴리기 전까지는 (화면 맨 위가 아니라) 찾은 낱말의 문단이 읽는 자리다
    var held by remember { mutableStateOf(false) }
    val hand = remember(spot) {
        object : NestedScrollConnection {
            override fun onPreScroll(available: Offset, source: NestedScrollSource): Offset {
                if (available.y != 0f) { held = false; spot.leave() }
                return Offset.Zero
            }
        }
    }
    val keys = rememberKeyScroll(list, style)
    input.Handle(line = { held = false; keys.line(it) }, page = { held = false; keys.page(it) })
    // 바깥(찾기·진행 막대)에서 자리를 옮기면 그 줄로. 굴려서 바뀐 [pos]에는 맞추지 않는다 — 한 박자 늦은 자리로 되돌아가 구르기가 끊긴다
    LaunchedEffect(jump) {
        if (spot.shown(jump) != null) return@LaunchedEffect // 찾은 줄은 [AimAtFound]가 맞춘다
        held = false
        val i = indexOf(pos)
        if (i != (list.topItem(edge)?.index ?: list.firstVisibleItemIndex)) list.scrollToItem(i, if (top == null) 0 else top - edge)
    }
    LaunchedEffect(list, starts) {
        snapshotFlow { if (held) null else list.topItem(edge)?.index ?: list.firstVisibleItemIndex }.collect { if (it != null && starts.isNotEmpty()) onPos(starts[it]) }
    }
    val even = style.evenLines()
    BoxWithConstraints(Modifier.fillMaxSize().nestedScroll(hand).pointerInputTaps(null, null, onBars)) {
        val padding = findPadding(list, maxWidth, maxHeight, top)
        val found = spot.shown(jump)
        AimAtFound(list, found, maxWidth, top) { width ->
            val i = indexOf(found?.pos ?: 0)
            held = true
            onPos(starts[i])
            i to lineTop(measurer, AnnotatedString(lines[i]), even, width, (found?.pos ?: 0) - starts[i])
        }
        LazyColumn(Modifier.fillMaxSize().testTag("text-scroll"), state = list, contentPadding = padding) {
            itemsIndexed(lines) { _, line -> Text(line.marked(word), style = even) }
        }
    }
}

/**
 * 스크롤 본문의 글 모양: 문단마다 Text가 따로라, 첫 줄 위·마지막 줄 아래 여백을 자르면(기본값) 문단 사이가 줄 사이보다 좁아진다(#1198).
 * 쪽 넘김에는 쓰지 않는다 — 쪽 나누기([TextPager])가 달라진다.
 */
internal fun TextStyle.evenLines() = copy(lineHeightStyle = LineHeightStyle(LineHeightStyle.Alignment.Proportional, LineHeightStyle.Trim.None))

@Composable
internal fun String.marked(word: String, bold: Int = 0): AnnotatedString =
    if (word.isEmpty()) boldHead(this, bold) else remember(this, word, bold) { markWord(boldHead(this, bold), word, SpanStyle(background = ReaderColors.FIND)) }

@Composable
private fun Bars(
    name: String, ui: TextUi, rec: ReadingRecord, prefs: TextPrefs, find: ChatFind, hits: List<String>,
    onClose: () -> Unit, onSearch: () -> Unit, onBookmark: () -> Unit, onMore: () -> Unit, onView: () -> Unit, onSeek: (Float) -> Unit,
    onNova: (() -> Unit)? = null,
) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    val marked = rec.bookmarks.any { it in ui.pos until maxOf(ui.end, ui.pos + 1) }
    Box(Modifier.fillMaxSize()) {
        // 위: 앱 바 하나. 바탕은 창 위끝까지, 버튼은 데스크톱 제목 줄(Windows OS 창 버튼·macOS 신호등) 아래로 —
        // 안 피하면 [⋮]·찾기·책갈피가 Windows 최소화·최대화·닫기 버튼 밑에 깔려 눌리지 않는다(DV-9976)
        Row(Modifier.fillMaxWidth().background(c.bg).windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal))
            .height(BAR_HEIGHT).padding(horizontal = Space.XS).testTag("text-topbar"),
            verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onClose, modifier = Modifier.testTag("reader-back")) { Icon(MoonletIcons.Back, contentDescription = "닫기", tint = c.text) }
            Text(name, style = type.titleMedium, color = c.text, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
            IconButton(onClick = onSearch, modifier = Modifier.testTag("reader-find")) { Icon(MoonletIcons.Search, contentDescription = "찾기", tint = c.text) }
            IconButton(onClick = onBookmark, modifier = Modifier.testTag("reader-bookmark")) {
                Icon(if (marked) MoonletIcons.Bookmark else MoonletIcons.BookmarkBorder, contentDescription = if (marked) "책갈피 빼기" else "책갈피",
                    tint = if (marked) c.accent else c.text)
            }
            // [노바]는 [⋮] 바로 왼쪽(DS 노바 · UX-397) — 360dp에서 아이콘 다섯, 제목은 한 줄 말줄임
            onNova?.let { f -> com.stellaforge.moonlet.ui.components.NovaButton(com.stellaforge.moonlet.ui.files.LIBRARY_NOVA, { _, _ -> f() }) }
            IconButton(onClick = onMore, modifier = Modifier.testTag("reader-more")) { Icon(MoonletIcons.MoreVert, contentDescription = "더 보기", tint = c.text) }
        }
        // 아래: 회차·% · 쪽 / 진행 막대 / [Aa 보기 설정]
        Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(c.bg).windowInsetsPadding(appSafeInsets.only(WindowInsetsSides.Horizontal)).padding(horizontal = Inset.PAGE, vertical = Space.SM)
            .testTag("text-bottombar")) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(ui.head, style = type.labelMedium, color = c.text, modifier = Modifier.weight(1f), maxLines = 1)
                Text("${grouped(ui.page)} / ${grouped(ui.pages)}", style = type.labelMedium, color = c.textMuted)
            }
            var drag by remember { mutableStateOf<Float?>(null) }
            Slider(drag ?: (if (ui.length == 0) 0f else ui.pos.toFloat() / ui.length), { drag = it },
                onValueChangeFinished = { drag?.let(onSeek); drag = null }, modifier = Modifier.fillMaxWidth().testTag("text-seek"),
                colors = SliderDefaults.colors(thumbColor = c.accent, activeTrackColor = c.accent, inactiveTrackColor = c.track))
            MoonletButton("Aa 보기 설정", onView, Modifier.fillMaxWidth().height(44.dp).testTag("text-view"), variant = ButtonVariant.TONAL)
        }
    }
}

/** '앱 따라가기' 견본: 왼쪽 반 = 라이트일 때 바탕, 오른쪽 반 = 다크일 때 바탕. */
private val APP_SWATCH = ReaderColors.THEMES.associate { it.key to it.bg }.let { bg ->
    Brush.horizontalGradient(0f to bg.getValue("white"), 0.5f to bg.getValue("white"), 0.5f to bg.getValue("dark"), 1f to bg.getValue("dark"))
}

@Composable
internal fun ViewSheet(prefs: TextPrefs, close: () -> Unit) {
    val c = MoonletTheme.colors
    val type = MaterialTheme.typography
    BottomSheet(close) {
        SheetFrame("보기 설정", close) {
            // 스크롤은 BottomSheet가 한다(안에서 또 스크롤하면 높이가 무한이라 죽는다)
            Column(Modifier.padding(bottom = Space.LG).testTag("text-view-sheet"),
                verticalArrangement = Arrangement.spacedBy(Space.MD)) {
                Label("넘기기")
                Segmented(listOf("page" to "쪽 넘김", "scroll" to "스크롤"), if (prefs.scroll) "scroll" else "page", { prefs.scroll(it == "scroll") },
                    Modifier.fillMaxWidth().testTag("view-flow"))
                Label("글꼴")
                Segmented(listOf(TextPrefs.FONT_DEFAULT to "기본", TextPrefs.FONT_SERIF to "명조", TextPrefs.FONT_MONO to "고정폭"), prefs.font,
                    prefs::font, Modifier.fillMaxWidth().testTag("view-font"))
                Label("글자 크기")
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.MD)) {
                    MoonletButton("가−", { prefs.size(prefs.size - 2) }, Modifier.testTag("size-down"), variant = ButtonVariant.OUTLINED)
                    Text("${prefs.size}", style = type.titleMedium, color = c.text, modifier = Modifier.testTag("size-value"))
                    MoonletButton("가+", { prefs.size(prefs.size + 2) }, Modifier.testTag("size-up"), variant = ButtonVariant.OUTLINED)
                }
                Label("줄 간격")
                Segmented(TextPrefs.LINES.map { (v, l) -> v.toString() to "$l $v" }, prefs.line.toString(), { prefs.line(it.toFloat()) },
                    Modifier.fillMaxWidth().testTag("view-line"))
                Label("색")
                // 세 칸씩 두 줄 — 한 줄에 여섯이면 360dp에서 "앱 따라가기"가 꺾인다. 색이 null인 칸(앱 따라가기)은 라이트·다크 바탕을 반씩
                val swatches = listOf<Triple<String, String, Pair<Color, Color>?>>(Triple(TextPrefs.THEME_APP, "앱 따라가기", null)) +
                    ReaderColors.THEMES.map { Triple(it.key, it.label, it.text to it.bg) } + Triple("custom", "직접", prefs.customColors)
                swatches.chunked(3).forEach { line ->
                    Row(horizontalArrangement = Arrangement.spacedBy(Space.SM)) {
                        line.forEach { (key, label, pair) ->
                            val on = prefs.theme == key
                            Column(Modifier.weight(1f).clickable { prefs.theme(key) }.testTag("theme-$key"), horizontalAlignment = Alignment.CenterHorizontally) {
                                Box(Modifier.size(40.dp).then(if (pair == null) Modifier.background(APP_SWATCH, CircleShape) else Modifier.background(pair.second, CircleShape))
                                    .border(if (on) 2.dp else 1.dp, if (on) c.accent else c.line, CircleShape),
                                    contentAlignment = Alignment.Center) { if (pair != null) Text("가", color = pair.first, style = type.labelLarge) }
                                Text(label, style = type.labelSmall, color = if (on) c.text else c.textMuted, modifier = Modifier.padding(top = Space.XS))
                            }
                        }
                    }
                }
                if (prefs.theme == "custom") {
                    Swatches("바탕", prefs.customBg, prefs::customBg)
                    Swatches("글자", prefs.customText, prefs::customText)
                    val (fg, bg) = prefs.colors(c.isDark)
                    if (contrastRatio(fg, bg) < 4.5) Text("글자가 잘 안 보일 수 있어요", style = type.bodyMedium, color = c.warning,
                        modifier = Modifier.testTag("contrast-warning"))
                }
            }
        }
    }
}

@Composable
private fun Swatches(label: String, selected: Int, onPick: (Int) -> Unit) {
    val c = MoonletTheme.colors
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Space.XS)) {
        Text(label, style = MaterialTheme.typography.labelMedium, color = c.textMuted, modifier = Modifier.widthIn(min = 32.dp))
        ReaderColors.CUSTOM.forEachIndexed { i, color ->
            Box(Modifier.size(28.dp).clip(CircleShape).background(color, CircleShape).border(if (i == selected) 2.dp else 1.dp, if (i == selected) c.accent else c.line, CircleShape)
                .clickable { onPick(i) }.testTag("swatch-$label-$i"))
        }
    }
}

@Composable
private fun Label(text: String) = Text(text, style = MaterialTheme.typography.labelLarge, color = MoonletTheme.colors.textMuted)

@Composable
private fun MoreSheet(
    rec: ReadingRecord, text: String, heads: List<Pair<Int, String>>, encoding: String, autoEncoding: String,
    onJump: (Int) -> Unit, onEncoding: () -> Unit, onInfo: () -> Unit, close: () -> Unit,
) {
    val c = MoonletTheme.colors
    BottomSheet(close) {
        SheetFrame("더 보기", close) {
            Column(Modifier.padding(bottom = Space.LG).testTag("text-more-sheet")) {
                Text("책갈피", style = MaterialTheme.typography.labelLarge, color = c.textMuted, modifier = Modifier.padding(vertical = Space.XS))
                if (rec.bookmarks.isEmpty()) Text("아직 없어요 — 막대의 🔖로 이 쪽을 표시해요", style = MaterialTheme.typography.bodyMedium, color = c.textMuted,
                    modifier = Modifier.padding(vertical = Space.SM))
                rec.bookmarks.forEach { b ->
                    val pct = if (text.isEmpty()) 0 else (b * 100L / text.length).toInt()
                    ListRow(listOfNotNull(chapterAt(heads, b), "$pct%").joinToString(" · "),
                        supporting = text.substring(b.coerceAtMost(text.length), minOf(text.length, b + 40)).replace('\n', ' '),
                        leading = { Icon(MoonletIcons.Bookmark, contentDescription = null, tint = c.accent) },
                        modifier = Modifier.testTag("bookmark-$b"), onClick = { onJump(b) })
                }
                val auto = if (rec.enc == null) "자동: " else ""
                ListRow("글자 인코딩 ($auto${encodingLabel(encoding)})", trailing = { Icon(MoonletIcons.ChevronRight, contentDescription = null) },
                    modifier = Modifier.testTag("more-encoding"), onClick = onEncoding)
                ListRow("파일 정보", trailing = { Icon(MoonletIcons.ChevronRight, contentDescription = null) }, modifier = Modifier.testTag("more-info"), onClick = onInfo)
            }
        }
    }
}

@Composable
private fun EncodingSheet(encoding: String, autoEncoding: String, auto: Boolean, onPick: (String?) -> Unit, close: () -> Unit) {
    val c = MoonletTheme.colors
    BottomSheet(close) {
        SheetFrame("글자 인코딩", close) {
            Column(Modifier.padding(bottom = Space.LG)) {
                listOf(null to "자동(${encodingLabel(autoEncoding)})", ENC_UTF8 to "UTF-8", ENC_CP949 to "CP949(EUC-KR)").forEach { (e, label) ->
                    val on = if (e == null) auto else !auto && encoding == e
                    ListRow(label, trailing = if (on) ({ Icon(MoonletIcons.Check, contentDescription = "고름", tint = c.accent) }) else null,
                        modifier = Modifier.testTag("enc-${e ?: "auto"}"), onClick = { onPick(e) })
                }
            }
        }
    }
}

/** 누르는 칸: 왼쪽 1/3 [onPrev] · 오른쪽 1/3 [onNext] · 가운데 [onBars]. 앞뒤가 null이면 어디를 눌러도 가운데만(스크롤 — 가운데 누르기 = 막대). */
internal fun Modifier.pointerInputTaps(onPrev: (() -> Unit)?, onNext: (() -> Unit)?, onBars: () -> Unit): Modifier =
    pointerInput(onPrev, onNext, onBars) {
        detectTapGestures { o ->
            val third = size.width / 3f
            when {
                onPrev != null && o.x < third -> onPrev()
                onNext != null && o.x > third * 2 -> onNext()
                onPrev == null || (o.x >= third && o.x <= third * 2) -> onBars()
            }
        }
    }

private fun Modifier.pointerInputSwipe(onStart: () -> Unit, onDrag: (Float) -> Unit, onEnd: () -> Unit): Modifier =
    pointerInput(Unit) {
        detectHorizontalDragGestures(onDragStart = { onStart() }, onDragEnd = onEnd, onHorizontalDrag = { ch, d -> ch.consume(); onDrag(d) })
    }

internal val STATUS_HEIGHT = 24.dp
internal val BAR_HEIGHT = 64.dp
internal val BODY_MAX = 720.dp
